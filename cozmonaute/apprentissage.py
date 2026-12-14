"""Pure body discovery; no robot, clock, randomness or storage access.

Head angles are degrees, lift heights normalized (0..1), wheel distances mm,
durations seconds. ``at`` is a caller supplied durable timestamp; session
``now`` is monotonic time. Camera positions must already share a fixed world
frame: subtracting positions in two moving camera frames is invalid.

Typical use: ask ``state.body.plan``, reserve the trial with ``session.begin``,
submit it through MotionGate, then record observations and ``session.finish``.
An interrupted/failed trial still consumes its budget. The gate must also check
``session.motion_allowed`` on every renewal/state update. A proposal or
reservation is never permission to bypass MotionGate. Session budgets are
deliberately not restored with learned state (their clock is process local).
"""
from __future__ import annotations

from cozmonaute.i18n import _
from dataclasses import asdict, dataclass, field
import math
from numbers import Real
from statistics import median

import numpy as np


VERSION = 1
MAX_TRIAL_DURATION_S = 3.0
MAX_TRAVEL_MM = 100.0
MAX_SESSION_TRIALS = 20
MAX_SESSION_DURATION_S = 600.0
REQUIRED_CLEARANCE_MM = 150.0  # Provisional: clearance to measure on the robot.
# Provisional body, camera and fitting limits: to be measured on the robot.
HEAD_BOUNDS_DEG = (-10.0, 20.0)
OBSERVED_HEAD_BOUNDS_DEG = (-30.0, 50.0)
HEAD_STEP_DEG = 6.0
HEAD_RATE_DEG_S = 5.0
LIFT_BOUNDS = (.15, .55)
LIFT_STEP = .12
LIFT_RATE_S = .08
BODY_WHEEL_SPEED_MM_S = 15.0
BODY_WHEEL_MAX_MM = 30.0
BODY_SAMPLES_TO_CALIBRATE = 4
BODY_GAIN_BOUNDS = (.5, 2.0)
BODY_MIN_OBSERVED_SPREAD = {'head': 1.0, 'lift': .02, 'wheels': 2.0}
MAX_BODY_SAMPLES = 128
MAX_CAMERA_SHIFT_PX = 640.0


def _number(value, name, low=None, high=None):
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(_('{name} must be a finite number.', name=name))
    value = float(value)
    if not math.isfinite(value) or (low is not None and value < low) or (high is not None and value > high):
        raise ValueError(_('{name} out of bounds.', name=name))
    return value


def _vector(value, name, size):
    if not isinstance(value, (list, tuple)) or len(value) != size:
        raise ValueError(_('{name} must have {size} components.', name=name, size=size))
    return tuple(_number(x, name) for x in value)


def _label(value, name):
    if not isinstance(value, str) or not value.strip() or len(value) > 200:
        raise ValueError(_('Invalid {name}.', name=name))
    return value


@dataclass(frozen=True)
class BodyTrial:
    """Absolute head/lift target, or forward wheel distance from zero."""

    actuator: str
    start: float
    target: float
    duration_s: float

    def __post_init__(self):
        start = _number(self.start, _('Start'))
        target = _number(self.target, 'Cible')
        duration = _number(self.duration_s, _('Duration'), 0, MAX_TRIAL_DURATION_S)
        if duration <= 0:
            raise ValueError(_('Duration must be positive.'))
        limits = {'head': (HEAD_BOUNDS_DEG, HEAD_STEP_DEG, HEAD_RATE_DEG_S),
                  'lift': (LIFT_BOUNDS, LIFT_STEP, LIFT_RATE_S),
                  'wheels': ((0., BODY_WHEEL_MAX_MM), BODY_WHEEL_MAX_MM, BODY_WHEEL_SPEED_MM_S)}
        if not isinstance(self.actuator, str) or self.actuator not in limits:
            raise ValueError(_('Unknown actuator.'))
        bounds, step, rate = limits[self.actuator]
        if not bounds[0] <= start <= bounds[1] or not bounds[0] <= target <= bounds[1]:
            raise ValueError(_('Body position out of bounds.'))
        if abs(target - start) > step + 1e-9 or abs(target - start) / duration > rate + 1e-9:
            raise ValueError(_('Body movement too large or too fast.'))
        if self.actuator == 'wheels' and (start != 0 or target <= 0):
            raise ValueError(_('The wheel trial must move forward a few centimeters.'))
        for name, value in (('start', start), ('target', target), ('duration_s', duration)):
            object.__setattr__(self, name, value)

    @property
    def speed(self):
        return abs(self.target - self.start) / self.duration_s


@dataclass(frozen=True)
class BodyObservation:
    head_deg: float | None = None
    lift_height: float | None = None
    odometry_mm: float | None = None
    expected_camera_shift_px: tuple | None = None
    camera_shift_px: tuple | None = None

    def __post_init__(self):
        for field_name, name, low, high in (('head_deg', _('Observed angle'), *OBSERVED_HEAD_BOUNDS_DEG),
                                           ('lift_height', _('Observed height'), 0, 1),
                                           ('odometry_mm', _('Observed odometry'), 0, MAX_TRAVEL_MM)):
            value = getattr(self, field_name)
            if value is not None:
                object.__setattr__(self, field_name, _number(value, name, low, high))
        if (self.camera_shift_px is None) != (self.expected_camera_shift_px is None):
            raise ValueError(_('Expected and observed camera movements are both required.'))
        for name in ('camera_shift_px', 'expected_camera_shift_px'):
            value = getattr(self, name)
            if value is not None:
                value = _vector(value, name, 2)
                if max(map(abs, value)) > MAX_CAMERA_SHIFT_PX:
                    raise ValueError(_('Camera displacement out of bounds.'))
                object.__setattr__(self, name, value)


def _affine(samples):
    """Identity before observations; an offset until gain is identifiable."""
    if not samples:
        return 1., 0.
    x, y = np.asarray(samples, dtype=float).T
    if float(np.ptp(x)) < 1e-9:
        return 1., float(np.mean(y - x))
    gain, offset = np.linalg.lstsq(np.column_stack((x, np.ones(len(x)))), y, rcond=None)[0]
    return float(gain), float(offset)


class BodyLearner:
    def __init__(self):
        self._records = []

    def _for(self, actuator):
        return [r for r in self._records if r['trial']['actuator'] == actuator]

    @staticmethod
    def _observed(actuator, observation):
        field_name = {'head': 'head_deg', 'lift': 'lift_height', 'wheels': 'odometry_mm'}[actuator]
        value = getattr(observation, field_name)
        if value is None:
            raise ValueError(_('A measurement of the tested actuator is required.'))
        return float(value)

    def plan(self, *, head_deg=0., lift_height=.3, known_floor=False, stopped=False, allow_wheels=True):
        """Four head/lift trials each, then four forward wheel trials on known floor.

        Repeated proposals do not advance the sequence; only observations do.
        Unknown floor never prevents the head/lift phase.
        """
        if stopped:
            return None
        head = _number(head_deg, _('Current angle'), *HEAD_BOUNDS_DEG)
        lift = _number(lift_height, _('Current height'), *LIFT_BOUNDS)
        counts = {a: len(self._for(a)) for a in ('head', 'lift', 'wheels')}
        for actuator in sorted(('head', 'lift'), key=lambda a: counts[a]):
            n = counts[actuator]
            if n >= BODY_SAMPLES_TO_CALIBRATE:
                continue
            if actuator == 'head':
                start, step, bounds, rate = head, (-6., 6., -4., 4.)[n], HEAD_BOUNDS_DEG, HEAD_RATE_DEG_S
            else:
                start, step, bounds, rate = lift, (.08, -.08, .12, -.12)[n], LIFT_BOUNDS, LIFT_RATE_S
            target = min(bounds[1], max(bounds[0], start + step))
            if target == start:
                target = start - step
            return BodyTrial(actuator, start, target, max(1., abs(target - start) / rate))
        if allow_wheels and known_floor is True and counts['wheels'] < BODY_SAMPLES_TO_CALIBRATE:
            distance = (10., 20., 30., 15.)[counts['wheels']]
            return BodyTrial('wheels', 0., distance, distance / BODY_WHEEL_SPEED_MM_S)
        return None

    def observe(self, trial: BodyTrial, observation: BodyObservation, *, at):
        if not isinstance(trial, BodyTrial) or not isinstance(observation, BodyObservation):
            raise ValueError(_('Invalid body trial or observation.'))
        at = _number(at, 'Date', 0)
        if self._records and at < self._records[-1]['at']:
            raise ValueError(_('Body observations must be chronological.'))
        if len(self._for(trial.actuator)) >= MAX_BODY_SAMPLES:
            raise ValueError(_('Enough body measurements have been kept.'))
        self._observed(trial.actuator, observation)
        self._records.append({'trial': asdict(trial), 'observation': asdict(observation), 'at': at})

    @staticmethod
    def _calibration_reason(actuator, samples):
        if len(samples) < BODY_SAMPLES_TO_CALIBRATE:
            return _('Not enough measurements.')
        if np.ptp([x for x, _unused in samples]) <= 1e-9:
            return _('Targets do not vary enough.')
        if np.ptp([y for _unused, y in samples]) < BODY_MIN_OBSERVED_SPREAD[actuator]:
            return _('Observed movement does not vary enough.')
        gain, _unused = _affine(samples)
        if not BODY_GAIN_BOUNDS[0] <= gain <= BODY_GAIN_BOUNDS[1]:
            return _('Observed gain is outside the provisional plausible limits.')
        return None

    def model(self, actuator):
        if actuator not in ('head', 'lift', 'wheels'):
            raise ValueError(_('Unknown actuator.'))
        records = self._for(actuator)
        samples = [(r['trial']['target'], self._observed(actuator, BodyObservation(**r['observation'])))
                   for r in records]
        gain, offset = _affine(samples)
        residuals = [abs(gain * x + offset - y) for x, y in samples]
        # Prequential error is honest about prediction before seeing each outcome.
        prior_errors = []
        for i, (x, y) in enumerate(samples):
            g, b = _affine(samples[:i])
            prior_errors.append(abs(g * x + b - y))
        reason = self._calibration_reason(actuator, samples)
        ready = reason is None
        camera = []
        for axis in range(2):
            pairs = [(r['observation']['expected_camera_shift_px'][axis], r['observation']['camera_shift_px'][axis])
                     for r in records if r['observation']['camera_shift_px'] is not None]
            g, b = _affine(pairs)
            camera.append({'gain': g, 'offset': b, 'essais': len(pairs)})
        calibrated_at = None
        for i in range(BODY_SAMPLES_TO_CALIBRATE, len(samples) + 1):
            if ready and self._calibration_reason(actuator, samples[:i]) is None:
                calibrated_at = records[i - 1]['at']
                break
        return {'gain': gain, 'offset': offset, 'essais': len(samples), 'calibre': ready,
                'raison': reason, 'depuis': calibrated_at, 'premier_essai_a': records[0]['at'] if records else None,
                'erreur_ajustement_mediane': median(residuals) if residuals else None,
                'erreur_prediction_mediane': median(prior_errors) if prior_errors else None,
                'camera': camera}

    def predict(self, actuator, expected):
        expected = _number(expected, _('Expected effect'))
        model = self.model(actuator)
        return model['gain'] * expected + model['offset']

    def to_dict(self):
        # Reconstruct to detach every nested list/dict from internal state.
        return [{'trial': dict(r['trial']), 'observation': asdict(BodyObservation(**r['observation'])), 'at': r['at']}
                for r in self._records]


@dataclass(frozen=True)
class CubeObservation:
    """Camera-measured position in an immutable, common world frame."""

    position_mm: tuple
    frame: str
    cube: str
    at: float

    def __post_init__(self):
        object.__setattr__(self, 'position_mm', _vector(self.position_mm, _('Camera position'), 3))
        _label(self.frame, _('Reference frame'))
        _label(self.cube, 'Cube')
        object.__setattr__(self, 'at', _number(self.at, _('Camera date'), 0))


class BudgetExceeded(ValueError):
    pass


@dataclass
class LearningSession:
    """Session budget; reserve before any trial reaches the gate.

    Failed/interrupted trials count. A twentieth active trial may finish, but a
    twenty-first cannot start. ``motion_allowed`` checks the active reservation
    and the ten-minute deadline, including during a gate lease renewal. Expired
    reservations allow another trial without a refund, even if finish was lost.
    """

    started_at: float
    _trials: int = field(default=0, init=False, repr=False)
    _active_until: float | None = field(default=None, init=False, repr=False)
    _last_at: float = field(init=False, repr=False)

    def __post_init__(self):
        self.started_at = _number(self.started_at, _('Session start'), 0)
        self._last_at = self.started_at

    def _time(self, now):
        return _number(now, _('Monotonic time'), self._last_at)

    def reason(self, now, *, duration_s=0.):
        now = self._time(now)
        duration = _number(duration_s, _('Duration'), 0, MAX_TRIAL_DURATION_S)
        if now >= self.started_at + MAX_SESSION_DURATION_S or now + duration > self.started_at + MAX_SESSION_DURATION_S:
            return _("The session's 10 minutes have elapsed.")
        if self._active_until is not None and now < self._active_until:
            return _('The previous trial must be finished.')
        if self._trials >= MAX_SESSION_TRIALS:
            return _("The session's 20 trials have been used.")
        return None

    def begin(self, trial, *, now, known_floor=False, clearance_mm=0., stopped=False):
        if stopped:
            raise BudgetExceeded(_('Stop prevents a new trial.'))
        if not isinstance(trial, BodyTrial):
            raise ValueError(_('Unknown motor trial.'))
        now = self._time(now)
        reason = self.reason(now, duration_s=trial.duration_s)
        if reason:
            raise BudgetExceeded(reason)
        if trial.actuator == 'wheels':
            if known_floor is not True or _number(clearance_mm, _('Free space'), 0) < REQUIRED_CLEARANCE_MM:
                raise BudgetExceeded(_('Known ground and 150 mm of free space are required.'))
        self._trials += 1
        self._last_at = now
        self._active_until = now + trial.duration_s

    def motion_allowed(self, now, *, stopped=False):
        if stopped:
            return False
        now = self._time(now)
        return (self._active_until is not None and now < self._active_until
                and now < self.started_at + MAX_SESSION_DURATION_S)

    def finish(self, *, now):
        now = self._time(now)
        self._active_until = None
        self._last_at = now

    def snapshot(self, now):
        now = self._time(now)
        return {'essais': self._trials, 'essais_restants': MAX_SESSION_TRIALS - self._trials,
                'secondes_restantes': max(0., self.started_at + MAX_SESSION_DURATION_S - now),
                'mouvement_autorise': self.motion_allowed(now), 'raison': self.reason(now)}


class LearningState:
    def __init__(self):
        self.body = BodyLearner()

    def progress(self):
        """Detached UI/memory facts."""
        return {'corps': {a: self.body.model(a) for a in ('head', 'lift', 'wheels')}}

    def to_dict(self):
        return {'version': VERSION, 'body': self.body.to_dict()}

    @classmethod
    def from_dict(cls, data):
        """Validate and replay raw facts; never trust stored coefficients/scores."""
        try:
            if not isinstance(data, dict) or type(data.get('version')) is not int or data['version'] != VERSION:
                raise ValueError(_('Unknown learning version.'))
            body = data['body']
            if not isinstance(body, list) or len(body) > 3 * MAX_BODY_SAMPLES:
                raise ValueError(_('Invalid body history.'))
            state = cls()
            for r in body:
                state.body.observe(BodyTrial(**r['trial']), BodyObservation(**r['observation']), at=r['at'])
            return state
        except (KeyError, TypeError, AttributeError, OverflowError) as exc:
            raise ValueError(_('Invalid learning state.')) from exc
