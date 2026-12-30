"""Single transport boundary for motion, with explicit leases and a migration profile.

The default policy implements motion-protection.md. Session adapters retain the
existing controllers' checks and timing (see the documented migration deviations).
Only a caller issuing a command or calling renew can extend a wheel lease.
"""
from cozmonaute.i18n import _, N_
from cozmonaute import i18n
from collections import deque
from dataclasses import dataclass, field, replace
import math
import threading
import time
from .self_righting import SELF_RIGHT_CLIP, SELF_RIGHT_MAX_S

LEASE_S = 0.6
OBSERVATION_MAX_AGE_S = 1.5
# Provisional limits: validate against measurements on the robot.
PROVISIONAL_LEARNING_SPEED_MMPS = 40.0
PROVISIONAL_LEARNING_DISTANCE_MM = 100.0
PROVISIONAL_LEARNING_ANGLE_DEG = 90.0
PROVISIONAL_LEARNING_DURATION_S = 3.0
PROVISIONAL_LEARNING_CLEARANCE_MM = 150.0
PROVISIONAL_TRACK_WIDTH_MM = 45.0
PROVISIONAL_FLOOR_STEP_MM = 5.0
PROVISIONAL_FLOOR_STEP_DEG = 5.0
WHEEL_PACKETS = frozenset({'AnimTreads', 'AnimBody', 'DriveWheels', 'TurnInPlace',
    'DriveArc', 'TurnInPlaceAtAngularSpeed', 'DriveStraight', 'GotoPose',
    'GoToPose', 'GoalPose', 'TurnToRecordedHeading', 'DockWithObject'})
BODY_PACKETS = frozenset({'AnimHead', 'AnimLift', 'SetHeadAngle', 'SetLiftHeight',
                          'MoveHead', 'MoveLift', 'DriveHead', 'DriveLift'})
LEARNING_TRIALS = 20
# Speech is kept from being cut until the robot reports that it played it (PyCozmo's sound_pending()). Without that
# report: the sentence plus a margin for the controller's lead and the start latency measured on 2026-12-22
# (provisional), and at most SPEECH_MAX_EXTRA_S past a 25 % slower playback.
SPEECH_LATENCY_S = 1.0
SPEECH_MAX_EXTRA_S = 3.0
# The reports underestimate what the robot still has to play by the frames buffered and in flight when PyCozmo took
# its first report as a base, plus the report delay: speech is held this much longer (provisional, 0.2 to 0.35 s
# estimated from the start latency measured on 2026-12-22).
SPEECH_TAIL_S = 0.5
# These cut speech: Stop, safety, physical reactions and the user's own commands.
SPEECH_PREEMPTING = frozenset({'arret', 'securite', 'secousse', 'redressement', 'interface'})
LEARNING_SESSION_S = 600.0
PRIORITIES = {'arret': 0, 'securite': 1, 'secousse': 1.5, 'redressement': 1.6, 'interface': 2, 'sequence': 3,
              'compagnon': 4, 'animation': 4, 'apprentissage': 5}
REASONS = {
    'stop_latched': N_('Stop requested: explicitly resume the controls.'),
    'disconnected': N_('Connection to the robot lost.'),
    'state_stale': N_('Robot state too old.'),
    'body_unsafe': N_('Robot picked up, falling or overturned.'),
    'cliff_unconfirmed': N_('Cliff protection unconfirmed.'),
    'cliff': N_('Cliff detected.'), 'edge': N_('Movement too close to a known edge.'),
    'battery': N_('Critical battery: return to charger only.'),
    'wheels_disabled': N_('Companion wheels disabled.'),
    'speed_limit': N_('Maximum speed exceeded.'),
    'distance_limit': N_('Maximum lease distance exceeded.'),
    'angle_limit': N_('Maximum lease angle exceeded.'),
    'duration_limit': N_('Maximum lease duration reached.'),
    'observation_stale': N_('The observation guiding movement is too old.'),
    'unknown_floor': N_('Previously traveled ground required.'),
    'clearance': N_('150 mm of free space required.'),
    'learning_budget': N_('Learning session budget exhausted.'),
    'learning_autonomous': N_('Autonomous discovery allows only the head and arm.'),
    'busy': N_('A movement of equal or higher priority is in progress.'),
    'preempted': N_('Movement interrupted by a priority request.'),
    'lease_expired': N_('Movement lease expired.'),
    'finished': N_('Movement finished.'), 'command_failed': N_('Unable to send movement.'),
    'stop_not_confirmed': N_('Motor stop unconfirmed.'),
    'invalid': N_('Invalid movement request.'),
    'check_failed': N_('Unable to check movement.'),
    'speaking': N_('Cozmo is speaking: wait for the end of the sentence.'),
}


def _keep_wheel_clip(client):
    """Let a wheel clip outlive the thread that queued it.

    PyCozmo cancels such a clip when that thread exits. Clips here are queued
    from short-lived request and worker threads, and the motion gate owns their
    lifetime, so hand them to the animation thread. PyCozmo's other checks
    (fresh state, pickup, cliff, pose origin) stay in force.
    """
    from cozmonaute.pycozmo_ext.anim_controller import AnimationController
    controller = getattr(client, 'anim_controller', None)
    if not isinstance(controller, AnimationController):
        return
    with controller._stream_lock:
        pending = controller._wheel_animation
        if pending is not None and controller.thread is not None:
            controller._wheel_animation = (controller.thread, pending[1])


@dataclass(frozen=True)
class Limits:
    speed_mmps: float = math.inf
    distance_mm: float = math.inf
    angle_deg: float = math.inf
    duration_s: float = math.inf


LIMITS = {
    'redressement': Limits(duration_s=SELF_RIGHT_MAX_S),
    'secousse': Limits(duration_s=2.0),
    'interface': Limits(speed_mmps=220),
    'sequence': Limits(distance_mm=200, angle_deg=180, duration_s=60),
    'compagnon': Limits(speed_mmps=100, duration_s=30),
    'animation': Limits(duration_s=20),
    'apprentissage': Limits(PROVISIONAL_LEARNING_SPEED_MMPS, PROVISIONAL_LEARNING_DISTANCE_MM,
                            PROVISIONAL_LEARNING_ANGLE_DEG, PROVISIONAL_LEARNING_DURATION_S),
}


@dataclass(frozen=True)
class Motion:
    kind: str = 'wheels'
    left: float = 0.0
    right: float = 0.0
    value: object = None
    kwargs: dict = field(default_factory=dict)
    distance_mm: float = 0.0
    angle_deg: float = 0.0
    duration_s: float = 0.0
    observed_at: float | None = None
    perception_guided: bool = False
    returning_to_charger: bool = False
    retreat: bool = False


@dataclass(frozen=True)
class Refusal:
    code: str
    reason: str
    accepted: bool = False

    def __bool__(self):
        return False


@dataclass(eq=False)
class SpeechHold:
    """Speech queued on a client, kept from lower-priority clips until the robot has played it."""
    origin: str
    client: object
    estimate_until: float
    latest_until: float
    played_at: float | None = None


@dataclass(eq=False)
class Lease:
    origin: str
    motion: Motion
    client: object
    limits: Limits
    started_at: float
    renewed_at: float
    migration: bool = False
    deadline_at: float | None = None
    stopped_by: str | None = None
    reason: str | None = None
    stop_not_confirmed: bool = False
    distance_mm: float = 0.0
    angle_deg: float = 0.0
    accepted: bool = True
    expiry_wheels_only: bool = True

    @property
    def active(self):
        return self.stopped_by is None


class MotionGate:
    def __init__(self, client=None, *, state=None, clock=None, journal=None, migration=False,
                 migration_state=None):
        self._client = client
        self._state = state or (lambda: {})
        self._migration_state = migration_state
        self.clock = clock or (lambda: time.monotonic())
        self.journal = journal
        self.migration = migration
        self.lock = threading.RLock()
        self._stopped = threading.Event()
        self._epoch = 0
        self.active = None
        self.history = deque(maxlen=128)
        self.learning_started_at = None
        self.learning_trials = 0
        self.learning_autonomous = False
        self._closed = threading.Event()
        self._monitor = None
        self._self_right_clip = None
        self.speech = None
        self.speech_ended = None

    @property
    def stop_latched(self):
        return self._stopped.is_set()

    @property
    def origin(self):
        lease = self.active
        return lease.origin if lease else None

    def start_monitor(self, *, stop_event=None):
        if self._monitor is None:
            self._monitor = threading.Thread(target=self._watch, args=(stop_event,), name='motion-leases', daemon=True)
            self._monitor.start()

    def _watch(self, stop_event):
        while not self._closed.wait(.05):
            if stop_event is not None and stop_event.is_set():
                return
            # A blocked session/controller never prevents the independent lease check.
            self.tick()

    def close(self):
        self._closed.set()
        lease = self.active
        if lease:
            self.stop(lease.client)
        if self._monitor and self._monitor is not threading.current_thread():
            self._monitor.join(timeout=1)

    def resume(self, *, user=False):
        if not user:
            return False
        self._stopped.clear()
        return True

    def start_learning_session(self, *, user=False, autonomous=False):
        if user == autonomous:
            return False
        with self.lock:
            if self.active and self.active.origin == 'apprentissage':
                return False
            # Re-enter a live budget with body-only permissions, without renewal.
            if autonomous and self.learning_started_at is not None:
                if (self.clock() >= self.learning_started_at + LEARNING_SESSION_S
                        or self.learning_trials >= LEARNING_TRIALS):
                    return False
                self.learning_autonomous = True
                return True
            self.learning_started_at, self.learning_trials = self.clock(), 0
            self.learning_autonomous = autonomous
        return True

    def _record(self, code, origin=None, *, revoked=False):
        entry = {'at': self.clock(), 'origin': origin, 'stopped_by': code,
                 'reason': i18n._(REASONS[code]), 'revoked': revoked}
        self.history.append(entry)
        if self.journal:
            self.journal(entry)

    def _refuse(self, code, origin):
        self._record(code, origin)
        return Refusal(code, i18n._(REASONS[code]))

    @staticmethod
    def _bounded_limits(origin, limits):
        base = LIMITS.get(origin, Limits())
        if limits is None:
            return base
        requested = Limits(**limits) if isinstance(limits, dict) else limits
        return Limits(*(min(getattr(base, key), getattr(requested, key))
                        for key in ('speed_mmps', 'distance_mm', 'angle_deg', 'duration_s')))

    def _check(self, lease, now):
        try:
            return self._checks(lease, now)
        except Exception:
            # Missing or changing sensor evidence never grants permission to move.
            return 'check_failed'

    def has_forward_wheels(self, move):
        """A wheel movement that is not a straight retreat."""
        wheels = move.kind == 'wheels' and bool(move.left or move.right)
        return wheels and not self._backing(move)

    @staticmethod
    def _backing(move):
        return move.kind == 'wheels' and move.left <= 0 and move.right <= 0 and move.left + move.right < 0

    def _checks(self, lease, now):
        origin, move = lease.origin, lease.motion
        if self.stop_latched and origin not in ('securite', 'arret'):
            return 'stop_latched'
        state = (self._migration_state() if lease.migration and self._migration_state else self._state())
        if origin == 'redressement':
            if (move.kind != 'animation' or move.value is not self._self_right_clip
                    or not 0 < move.duration_s <= lease.limits.duration_s):
                return 'invalid'
            if not state.get('connected', False):
                return 'disconnected'
            at = state.get('state_at')
            if at is None or not 0 <= now - at < .1:
                return 'state_stale'
            if state.get('battery_critical', True):
                return 'battery'
            if not state.get('companion_wheels', False):
                return 'wheels_disabled'
            if state.get('falling', True) or not state.get('self_right_permitted', False):
                return 'body_unsafe'
            return None
        if origin == 'secousse':
            # This explicit exception accepts only short, bounded reaction tracks.
            # It still owns a monitored lease; falling, stale state and Stop revoke it.
            if move.duration_s > lease.limits.duration_s:
                return 'duration_limit'
            if not self._bounded_reaction(move):
                return 'invalid'
            if not state.get('connected', False):
                return 'disconnected'
            at = state.get('state_at')
            if at is None or not 0 <= now - at < LEASE_S:
                return 'state_stale'
            if state.get('falling', False):
                return 'body_unsafe'
            return None
        wheel_motion = (move.kind == 'wheels' or bool(move.left or move.right)
                        or move.kind == 'animation' and self.has_wheels(move.value)
                        or move.kind == 'packet' and type(move.value).__name__ in WHEEL_PACKETS)
        if wheel_motion and not state.get('cliff_protection_confirmed', True):
            return 'cliff_unconfirmed'
        # The legacy controllers retain their individual checks during migration.
        if lease.migration:
            # A drop ahead stops every wheel movement except a straight retreat, legacy
            # controllers included (robot test of 5 December 2026: manual driving ran
            # off a table). Charger exit, climb and search cross the platform edge and
            # keep their own rules.
            if (wheel_motion and state.get('cliff') and state.get('connected', True)
                    and origin not in ('securite', 'arret')
                    and not state.get('charger_motion') and not self._backing(move)):
                return 'cliff'
            if wheel_motion and state.get('charger_motion'):
                if not state.get('connected'):
                    return 'disconnected'
                at = state.get('state_at')
                if at is None or not 0 <= now - at < .5:
                    return 'state_stale'
                if any(state.get(key, False) for key in ('picked_up', 'falling', 'upside_down')):
                    return 'body_unsafe'
                if state.get('charger_void', False):
                    return 'cliff'
            # One-shot legacy controllers own an explicit deadline. Keep their
            # telemetry tolerance, but never let that deadline mask a safety stop.
            if lease.deadline_at is not None:
                if not state.get('connected', True):
                    return 'disconnected'
                at = state.get('state_at', now)
                if at is None or not 0 <= now - at < state.get('telemetry_timeout', LEASE_S):
                    return 'state_stale'
                if any(state.get(key, False) for key in ('picked_up', 'falling', 'upside_down')):
                    return 'body_unsafe'
                if state.get('cliff') and origin != 'securite':
                    return 'cliff'
            if (wheel_motion and origin in ('compagnon', 'apprentissage')
                    and not state.get('companion_wheels', True)):
                return 'wheels_disabled'
            return None
        if not state.get('connected', False):
            return 'disconnected'
        at = state.get('state_at')
        if at is None or not 0 <= now - at < LEASE_S:
            return 'state_stale'
        if any(state.get(key, False) for key in ('picked_up', 'falling', 'upside_down')):
            return 'body_unsafe'
        backing = move.kind == 'wheels' and move.left <= 0 and move.right <= 0 and move.left + move.right < 0
        if state.get('cliff') and not (origin == 'securite' and move.retreat and backing):
            return 'cliff'
        edges_safe = state.get('edges_safe', False)
        if callable(edges_safe):
            edges_safe = edges_safe(move)
        if not edges_safe:
            return 'edge'
        if state.get('battery_critical') and origin not in ('arret', 'securite', 'interface') and not move.returning_to_charger:
            return 'battery'
        if (origin in ('compagnon', 'apprentissage') and wheel_motion
                and not state.get('companion_wheels', True)):
            return 'wheels_disabled'
        limits = lease.limits
        if max(abs(move.left), abs(move.right)) > limits.speed_mmps:
            return 'speed_limit'
        if max(abs(move.distance_mm), lease.distance_mm) > limits.distance_mm:
            return 'distance_limit'
        if max(abs(move.angle_deg), lease.angle_deg) > limits.angle_deg:
            return 'angle_limit'
        if move.duration_s > limits.duration_s or now - lease.started_at >= limits.duration_s:
            return 'duration_limit'
        if origin == 'apprentissage' and wheel_motion:
            if self.learning_autonomous:
                return 'learning_autonomous'
            known = state.get('known_floor', False)
            if callable(known):
                known = known(move)
            if not known:
                return 'unknown_floor'
            if state.get('clearance_mm', 0) < PROVISIONAL_LEARNING_CLEARANCE_MM:
                return 'clearance'
        if (move.perception_guided or move.observed_at is not None) and (move.observed_at is None or not 0 <= now - move.observed_at <= OBSERVATION_MAX_AGE_S):
            return 'observation_stale'
        if origin == 'apprentissage':
            allowed = state.get('learning_motion_allowed')
            if callable(allowed) and not allowed(now):
                return 'learning_budget'
            if (self.learning_started_at is None or now >= self.learning_started_at + LEARNING_SESSION_S
                    or self.learning_trials > LEARNING_TRIALS):
                return 'learning_budget'
        return None

    @staticmethod
    def _resolve_client(client):
        return client() if callable(client) and not hasattr(client, 'stop_all_motors') else client

    @staticmethod
    def has_wheels(clip):
        return any(type(packet).__name__ in WHEEL_PACKETS
            for packets in clip.keyframes.values() for packet in packets)

    @staticmethod
    def _bounded_reaction(move):
        if move.kind != 'animation' or not 0 < move.duration_s <= 2.0:
            return False
        tracks = {'AnimHead': [], 'AnimLift': []}
        allowed = {'DisplayImage', 'OutputAudio', 'AnimHead', 'AnimLift'}
        for at, packets in sorted(move.value.keyframes.items()):
            if not math.isfinite(at) or at < 0:
                return False
            for packet in packets:
                name = type(packet).__name__
                if name not in allowed:
                    return False
                if name in tracks:
                    head = name == 'AnimHead'
                    value = packet.angle_deg if head else packet.height_mm
                    low, high = (12, 26) if head else (34, 44)
                    duration = packet.duration_ms
                    # First targets use >=350 ms even from the actuator's full
                    # physical range (<=200 deg/s head, <=180 mm/s lift).
                    if not low <= value <= high or not 300 <= duration <= 600 or at + duration > 1000:
                        return False
                    prior = tracks[name]
                    if not prior and (at != 0 or duration < 350):
                        return False
                    if prior and (at + 34 < prior[-1][0] + prior[-1][1]
                                  or abs(value - prior[-1][2]) / (duration / 1000) > (90 if head else 40)):
                        return False
                    prior.append((at, duration, value))
        return all(tracks.values())

    @staticmethod
    def _wheel_rates(packet):
        name = type(packet).__name__
        if name == 'DriveWheels':
            return packet.lwheel_speed_mmps, packet.rwheel_speed_mmps
        if name == 'DockWithObject':
            return packet.speed_mmps, packet.speed_mmps
        if name in ('AnimBody', 'DriveArc'):
            # AnimBody turns in place in deg/s, DriveArc in rad/s.
            speed, radius = packet.speed, packet.radius_mm
            if radius == 0:
                rate = math.radians(speed) if name == 'AnimBody' else speed
                half = rate * PROVISIONAL_TRACK_WIDTH_MM / 2
                return -half, half
            if radius == 0x7fff:
                return speed, speed
            half = speed * PROVISIONAL_TRACK_WIDTH_MM / (2 * radius)
            return speed - half, speed + half
        return None

    def _normalize(self, move):
        # Derive bounds from transport payloads; callers cannot hide speed in a packet.
        if move.kind == 'packet':
            rates = self._wheel_rates(move.value)
            if rates is not None:
                return replace(move, left=rates[0], right=rates[1])
            if type(move.value).__name__ not in {'CheckLiftLoad', 'DockingErrorSignal',
                    'AnimHead', 'AnimLift', 'SetHeadAngle', 'SetLiftHeight', 'MoveHead', 'MoveLift'}:
                raise ValueError()
        if move.kind == 'animation':
            frames = move.value.keyframes
            duration = max(move.duration_s, max(frames, default=0) / 1000 + 1 / 30)
            speed = linear = angular = 0.0
            for packets in frames.values():
                for packet in packets:
                    rates = self._wheel_rates(packet)
                    if rates is None:
                        if type(packet).__name__ in WHEEL_PACKETS:
                            raise ValueError()
                        continue
                    left, right = rates
                    speed = max(speed, abs(left), abs(right))
                    linear = max(linear, abs((left + right) / 2))
                    angular = max(angular, math.degrees(abs(right - left) / PROVISIONAL_TRACK_WIDTH_MM))
            # Conservative bounds for a queued clip: assume its peak rates throughout.
            return replace(move, left=speed, right=speed, duration_s=duration,
                           distance_mm=max(abs(move.distance_mm), linear * duration),
                           angle_deg=max(abs(move.angle_deg), angular * duration))
        return move

    def request(self, origine, mouvement, limites=None, *, client=None, _migration=False,
                _deadline=None, _expiry_wheels_only=True):
        """Accept and send a movement, or return a false Refusal with a French reason."""
        legacy = self.migration and _migration and origine not in ('apprentissage', 'secousse', 'redressement')
        try:
            move = Motion(**mouvement) if isinstance(mouvement, dict) else mouvement
            if origine not in PRIORITIES or not isinstance(move, Motion):
                raise ValueError()
            if move.kind not in ('wheels', 'head', 'lift', 'lift_speed', 'animation', 'packet'):
                raise ValueError()
            if not legacy:
                move = self._normalize(move)
                if move.kind in ('head', 'lift', 'lift_speed') and (
                        isinstance(move.value, bool) or not math.isfinite(move.value)):
                    raise ValueError()
            if move.kind == 'wheels' and move.kwargs.get('duration') is not None:
                raise ValueError()
            if move.duration_s < 0:
                raise ValueError()
            if _deadline is not None and (not legacy or not math.isfinite(_deadline)):
                raise ValueError()
            if not all(math.isfinite(v) for v in (move.left, move.right, move.distance_mm, move.angle_deg, move.duration_s)):
                raise ValueError()
            limits = self._bounded_limits(origine, limites)
            if any(math.isnan(v) or v < 0 for v in vars(limits).values()):
                raise ValueError()
        except (TypeError, ValueError, AttributeError, OverflowError):
            return self._refuse('invalid', origine)
        if origine == 'arret':
            target = self._resolve_client(client if client is not None else self._client)
            self.stop(target)
            now = self.clock()
            lease = Lease(origine, move, target, limits, now, now)
            lease.stopped_by, lease.reason = 'stop_latched', i18n._(REASONS['stop_latched'])
            return lease
        with self.lock:
            now = self.clock()
            self._expire(now)
            epoch = self._epoch
            target = self._resolve_client(client if client is not None else self._client)
            lease = Lease(origine, move, target, limits, now, now, legacy)
            lease.expiry_wheels_only = _expiry_wheels_only
            if origine in ('secousse', 'redressement'):
                lease.deadline_at = now + move.duration_s
            if _deadline is not None:
                lease.deadline_at = min(_deadline, now + limits.duration_s)
                if lease.deadline_at <= now:
                    return self._refuse('duration_limit', origine)
            code = self._check(lease, now)
            if code:
                return self._refuse(code, origine)
            if self.active:
                if PRIORITIES[origine] >= PRIORITIES[self.active.origin]:
                    return self._refuse('busy', origine)
                if not self._finish(self.active, 'preempted'):
                    return self._refuse('stop_not_confirmed', origine)
            if origine == 'apprentissage':
                if self.learning_trials >= LEARNING_TRIALS:
                    return self._refuse('learning_budget', origine)
                self.learning_trials += 1
            if epoch != self._epoch:
                return self._refuse('stop_latched', origine)
            self.active = lease
            try:
                self._dispatch(lease)
            except Exception:
                self._finish(lease, 'command_failed')
                if legacy:
                    raise
                return self._refuse('command_failed', origine)
            if epoch != self._epoch:
                self._finish(lease, 'stop_latched')
                return self._refuse('stop_latched', origine)
            return lease

    def _dispatch(self, lease):
        c, move = lease.client, lease.motion
        if move.kind == 'wheels':
            c.drive_wheels(move.left, move.right, **move.kwargs)
        elif move.kind == 'head':
            c.set_head_angle(move.value, **move.kwargs)
        elif move.kind == 'lift':
            c.set_lift_height(move.value, **move.kwargs)
        elif move.kind == 'lift_speed':
            c.move_lift(move.value)
        elif move.kind == 'animation' and lease.origin == 'redressement':
            # Turning back over needs the wheels while the robot reports a state
            # PyCozmo refuses; this gate supervises the movement itself.
            c.play_anim_ppclip(move.value, supervised=True)
        elif move.kind == 'animation':
            c.play_anim_ppclip(move.value)
            _keep_wheel_clip(c)
        else:
            c.conn.send(move.value)

    def renew(self, bail):
        if not isinstance(bail, Lease):
            return self._refuse('invalid', None)
        with self.lock:
            now = self.clock()
            self._expire(now)
            if bail is not self.active or not bail.active:
                return self._refuse(bail.stopped_by or 'finished', bail.origin)
            self._account(bail, now)
            code = self._check(bail, now)
            if code:
                self._finish(bail, code)
                return self._refuse(code, bail.origin)
            if bail is not self.active:
                return self._refuse(bail.stopped_by or 'finished', bail.origin)
            bail.renewed_at = now
            return bail

    def _expire(self, now):
        lease = self.active
        if lease and (now >= lease.deadline_at if lease.deadline_at is not None
                      else now - lease.renewed_at >= LEASE_S):
            self._finish(lease, 'lease_expired')

    @staticmethod
    def _account(lease, now):
        if not lease.migration and lease.motion.kind in ('wheels', 'packet'):
            elapsed = max(0, now - lease.started_at)
            lease.distance_mm = abs((lease.motion.left + lease.motion.right) / 2) * elapsed
            lease.angle_deg = math.degrees(abs(lease.motion.right - lease.motion.left)
                                           * elapsed / PROVISIONAL_TRACK_WIDTH_MM)

    def tick(self):
        # Never renew here: this monitor only revokes permission.
        with self.lock:
            now = self.clock()
            self._expire(now)
            lease = self.active
            if lease:
                self._account(lease, now)
                code = self._check(lease, now)
                if code:
                    self._finish(lease, code)

    state_updated = tick

    def _finish(self, lease, reason, *, stop=True, abort_docking=True):
        if self.active is lease:
            self.active = None
        lease.stopped_by, lease.reason = reason, i18n._(REASONS[reason])
        confirmed = True
        if abort_docking and lease.motion.kind == 'packet' and type(lease.motion.value).__name__ == 'DockWithObject':
            try:
                from pycozmo.protocol_encoder import AbortDocking
                lease.client.conn.send(AbortDocking())
            except Exception:
                confirmed = False
        if (stop and lease.migration and lease.motion.kind == 'wheels'
                and reason == 'lease_expired' and lease.expiry_wheels_only):
            # A routine wheel timeout must leave concurrent head/lift controllers running.
            try:
                lease.client.drive_wheels(0, 0)
            except Exception:
                confirmed = False
                try:
                    lease.client.stop_all_motors()
                except Exception:
                    pass
        elif stop:
            # Cancel queued animation/audio as well as the physical motor controllers.
            try:
                if hasattr(lease.client, 'cancel_anim') and lease.motion.kind in ('animation', 'packet'):
                    lease.client.cancel_anim()
            except Exception:
                confirmed = False
            try:
                lease.client.stop_all_motors()
            except Exception:
                confirmed = False
        if not confirmed:
            lease.stop_not_confirmed = True
            self._record('stop_not_confirmed', lease.origin)
        self._record(reason, lease.origin, revoked=True)
        return confirmed

    def finish(self, lease, *, stop=True):
        with self.lock:
            if self.active is lease:
                # stop=False acknowledges a received controller result.
                return self._finish(lease, 'finished', stop=stop, abort_docking=stop)
        return False

    def stop(self, client=None, *, motors_first=False, latch=True):
        """Stop without the arbitration lock; link teardown need not latch user Stop."""
        if latch:
            self._stopped.set()
        self._epoch += 1
        if self.speech is not None:
            self.speech, self.speech_ended = None, 'stopped'
        lease, self.active = self.active, None
        target = client if client is not None else (lease.client if lease else self._client)
        target = self._resolve_client(target)
        reason = 'stop_latched' if latch else 'disconnected'
        if lease:
            lease.stopped_by, lease.reason = reason, i18n._(REASONS[reason])
        confirmed = True
        if target:
            if lease and lease.motion.kind == 'packet' and type(lease.motion.value).__name__ == 'DockWithObject':
                try:
                    from pycozmo.protocol_encoder import AbortDocking
                    target.conn.send(AbortDocking())
                except Exception:
                    confirmed = False
            operations = ('stop_all_motors', 'cancel_anim') if motors_first else ('cancel_anim', 'stop_all_motors')
            for operation in operations:
                try:
                    if hasattr(target, operation):
                        getattr(target, operation)()
                except Exception:
                    confirmed = False
        if not confirmed:
            if lease:
                lease.stop_not_confirmed = True
            self._record('stop_not_confirmed', lease.origin if lease else 'arret')
        self._record(reason, lease.origin if lease else 'arret')
        return confirmed

    def halt(self, client):
        """Legacy explicit motor stop: retain exceptions for existing error reporting."""
        lease = self.active
        if lease and lease.client is client:
            self._finish(lease, 'finished', stop=False)
        try:
            client.stop_all_motors()
        except Exception:
            if lease:
                lease.stop_not_confirmed = True
                lease.stopped_by, lease.reason = 'stop_not_confirmed', i18n._(REASONS['stop_not_confirmed'])
            self._record('stop_not_confirmed', lease.origin if lease else None)
            raise

    def wheels(self, origin, client, left, right, *, deadline=None, expiry_wheels_only=True, **kwargs):
        if left == right == 0:
            lease = self.active
            if lease and lease.client is client:
                self._finish(lease, 'finished', stop=False)
            try:
                client.drive_wheels(left, right, **kwargs)
            except Exception:
                if lease:
                    lease.stop_not_confirmed = True
                    lease.stopped_by, lease.reason = 'stop_not_confirmed', i18n._(REASONS['stop_not_confirmed'])
                self._record('stop_not_confirmed', origin)
                try:
                    client.stop_all_motors()
                except Exception:
                    pass
                raise
            return None
        move = Motion(left=left, right=right, kwargs=kwargs)
        with self.lock:
            now = self.clock()
            previous = self.active
            if (previous and previous.origin == origin and previous.client is client
                    and previous.migration and previous.motion.kind == 'wheels'
                    and (now >= previous.deadline_at if previous.deadline_at is not None
                         else now - previous.renewed_at >= LEASE_S)):
                # An explicit replacement already supplies the next wheel command.
                # The independent monitor still stops any owner that stays silent.
                self._finish(previous, 'lease_expired', stop=False)
            self._expire(now)
            lease = self.active
            if (lease and lease.origin == origin and lease.client is client
                    and lease.motion.kind == 'packet'
                    and type(lease.motion.value).__name__ == 'DockWithObject'):
                if not self._finish(lease, 'finished', stop=False):
                    return self._refuse('stop_not_confirmed', origin)
                lease = None
            # A new command from this owner is an explicit renewal, never a timer renewal.
            if lease and lease.origin == origin and lease.client is client and lease.migration:
                epoch = self._epoch
                lease.motion = move
                renewed = self.renew(lease)
                if epoch != self._epoch:
                    self._finish(lease, 'stop_latched')
                    return self._refuse('stop_latched', origin)
                if not renewed:
                    return renewed
                lease.deadline_at = (min(deadline, self.clock() + lease.limits.duration_s)
                                     if deadline is not None else None)
                lease.expiry_wheels_only = expiry_wheels_only
                try:
                    self._dispatch(lease)
                except Exception:
                    self._finish(lease, 'command_failed')
                    raise
                if epoch != self._epoch:
                    self._finish(lease, 'stop_latched')
                    return self._refuse('stop_latched', origin)
                return lease
            return self.request(origin, move, client=client, _migration=self.migration and origin != 'apprentissage',
                                _deadline=deadline, _expiry_wheels_only=expiry_wheels_only)

    def _instant(self, origin, client, move):
        """Legacy head/lift/face controllers can share their owner's wheel lease."""
        if origin not in PRIORITIES:
            return self._refuse('invalid', origin)
        if origin == 'arret':
            return self.request(origin, move, client=client)
        if not self.migration or origin == 'apprentissage':
            return self.request(origin, move, client=client)
        if move.kind in ('head', 'lift', 'lift_speed'):
            try:
                finite = math.isfinite(move.value)
            except (TypeError, OverflowError):
                finite = False
            if not finite:
                return self._refuse('invalid', origin)
        with self.lock:
            lease = Lease(origin, move, client, Limits(), self.clock(), self.clock(), True)
            epoch = self._epoch
            code = self._check(lease, self.clock())
            if code:
                return self._refuse(code, origin)
            if epoch != self._epoch:
                return self._refuse('stop_latched', origin)
            try:
                self._dispatch(lease)
            except Exception:
                active = self.active
                if active and active.origin == origin:
                    self._finish(active, 'command_failed')
                raise
            if epoch != self._epoch:
                self._finish(lease, 'stop_latched')
                return self._refuse('stop_latched', origin)
            self._finish(lease, 'finished', stop=False)
            return lease

    def head(self, origin, client, value, **kwargs):
        return self._instant(origin, client, Motion('head', value=value, kwargs=kwargs))

    def lift(self, origin, client, value, **kwargs):
        return self._instant(origin, client, Motion('lift', value=value, kwargs=kwargs))

    def lift_speed(self, origin, client, speed):
        if speed == 0:
            return client.move_lift(0.)
        return self._instant(origin, client, Motion('lift_speed', value=speed))

    def play_clip(self, origin, client, clip, *, lifecycle=False):
        if not lifecycle:
            refusal = self.speech_refusal(origin, client)
            if refusal is not None:
                return refusal
        result = self._play_clip(origin, client, clip, lifecycle=lifecycle)
        if result is None or result:
            # A clip cancels what was queued before it, speech included.
            hold = self.speech
            if hold is not None and hold.client is client:
                self.speech, self.speech_ended = None, 'cut'
            if origin == 'interface' and any(type(p).__name__ == 'OutputAudio'
                                             for packets in clip.keyframes.values() for p in packets):
                # A creation with a voice: the companion waits until the robot has played it.
                self.hold_speech(origin, client, max(clip.keyframes, default=0) * 30 / 1000 + 1)
        return result

    def hold_speech(self, origin, client, frames):
        """Keep speech of ``frames`` audio frames from lower-priority clips until the robot has played it."""
        now, seconds = self.clock(), frames / 30
        self.speech = SpeechHold(origin, client, now + seconds + SPEECH_LATENCY_S,
                                 now + seconds * 1.25 + SPEECH_MAX_EXTRA_S)
        self.speech_ended = None

    def speaking(self, client=None):
        """Whether held speech is still to be played by the robot (by its reports when PyCozmo has them)."""
        hold = self.speech
        if hold is None or client is not None and hold.client is not client:
            return False
        now = self.clock()
        pending = getattr(getattr(hold.client, 'anim_controller', None), 'sound_pending', None)
        ended = 'elapsed'
        if now < hold.latest_until:
            if callable(pending):
                try:
                    if pending():
                        hold.played_at = None
                        return True
                    if hold.played_at is None:
                        hold.played_at = now
                    if now < hold.played_at + SPEECH_TAIL_S:
                        return True
                    ended = 'played'
                except Exception:
                    if now < hold.estimate_until:
                        return True
            elif now < hold.estimate_until:
                return True
        if self.speech is hold:
            self.speech, self.speech_ended = None, ended
        return False

    def speech_blocks(self, origin, client):
        """Whether a clip of ``origin`` would cut held speech of the same or a higher priority."""
        hold = self.speech
        return not (origin in SPEECH_PREEMPTING or hold is None or hold.client is not client
                    or PRIORITIES.get(origin, 99) < PRIORITIES.get(hold.origin, 99) or not self.speaking(client))

    def speech_refusal(self, origin, client):
        """The refusal of a clip that would cut held speech, or None."""
        return self._refuse('speaking', origin) if self.speech_blocks(origin, client) else None

    def _play_clip(self, origin, client, clip, *, lifecycle=False):
        names = {type(p).__name__ for packets in clip.keyframes.values() for p in packets}
        wheels = self.has_wheels(clip)
        motors = wheels or bool(names & BODY_PACKETS)
        if origin in ('secousse', 'redressement'):
            return self.request(origin, Motion('animation', value=clip), client=client)
        if lifecycle and not wheels:
            # Safety displays may remain available; Stop blocks every motor.
            if self.stop_latched and not (origin == 'securite' and not motors):
                return self._refuse('stop_latched', origin)
            epoch = self._epoch
            client.play_anim_ppclip(clip)
            if epoch != self._epoch:
                client.cancel_anim()
                client.stop_all_motors()
                return self._refuse('stop_latched', origin)
            return None
        if not motors:
            if self.stop_latched and origin not in ('securite', 'arret'):
                return self._refuse('stop_latched', origin)
            epoch = self._epoch
            try:
                client.play_anim_ppclip(clip)
            except Exception:
                lease = self.active
                if lease and lease.origin == origin and lease.client is client:
                    self._finish(lease, 'command_failed')
                raise
            if epoch != self._epoch:
                client.cancel_anim()
                return self._refuse('stop_latched', origin)
            return None
        move = Motion('animation', value=clip)
        if wheels:
            deadline = None
            if self.migration and origin != 'apprentissage':
                deadline = self.clock() + min(max(clip.keyframes, default=0) / 1000 + 1 / 30,
                                              LIMITS['animation'].duration_s)
            return self.request(origin, move, client=client, _migration=self.migration and origin != 'apprentissage',
                                _deadline=deadline)
        return self._instant(origin, client, move)

    def prepare_self_right_clip(self, name, clip):
        """Trust only the original turtle clip loaded by the session, never a command."""
        if name != SELF_RIGHT_CLIP:
            raise ValueError(_('Recovery animation forbidden.'))
        allowed = {'AnimBody', 'AnimHead', 'AnimLift', 'DisplayImage', 'OutputAudio', 'AnimBackpackLights'}
        if not self.has_wheels(clip):
            raise ValueError(_('Tracks missing from recovery.'))
        for at, packets in clip.keyframes.items():
            if not math.isfinite(at) or not 0 <= at < SELF_RIGHT_MAX_S * 1000:
                raise ValueError(_('Recovery animation too long.'))
            for packet in packets:
                if type(packet).__name__ not in allowed:
                    raise ValueError(_('Recovery track forbidden.'))
                duration = getattr(packet, 'duration_ms', 0)
                if not 0 <= duration <= SELF_RIGHT_MAX_S * 1000 - at:
                    raise ValueError(_('Recovery track too long.'))
        self._self_right_clip = clip
        return clip

    def audio(self, origin, client, packets):
        """Keep a companion worker from re-queuing speech across an emergency stop.

        A clip lease of the same or a lower priority ends first: its expiry or its
        cancellation would clear the speech queued after it. The speech is then held
        (see hold_speech) until the robot has played it.
        """
        if self.stop_latched and origin not in ('securite', 'interface'):
            return self._refuse('stop_latched', origin)
        with self.lock:
            lease = self.active
            if (lease and lease.client is client and lease.motion.kind == 'animation'
                    and PRIORITIES.get(lease.origin, 99) >= PRIORITIES.get(origin, 99)):
                self._finish(lease, 'preempted')
        epoch = self._epoch
        try:
            client.anim_controller.play_audio(packets)
        except Exception:
            lease = self.active
            if lease and lease.origin == origin and lease.client is client:
                self._finish(lease, 'command_failed')
            raise
        if epoch != self._epoch:
            client.cancel_anim()
            return self._refuse('stop_latched', origin)
        self.hold_speech(origin, client, len(packets))
        return None

    def send(self, origin, client, packet, *, deadline=None):
        name = type(packet).__name__
        if name == 'AbortDocking':
            lease = self.active
            if lease and lease.client is client:
                self._finish(lease, 'finished', stop=False, abort_docking=False)
            try:
                return client.conn.send(packet)
            except Exception:
                self._record('stop_not_confirmed', origin)
                try:
                    client.stop_all_motors()
                except Exception:
                    pass
                raise
        move = Motion('packet', value=packet)
        if name == 'CheckLiftLoad':
            return self._instant(origin, client, move)
        if name == 'DockingErrorSignal':
            with self.lock:
                lease = self.active
                if lease and lease.client is client and lease.origin == origin:
                    epoch = self._epoch
                    renewed = self.renew(lease)
                    if epoch != self._epoch:
                        self._finish(lease, 'stop_latched')
                        return self._refuse('stop_latched', origin)
                    if not renewed:
                        return renewed
                    try:
                        result = client.conn.send(packet)
                    except Exception:
                        self._finish(lease, 'command_failed')
                        raise
                    if epoch != self._epoch:
                        self._finish(lease, 'stop_latched')
                        return self._refuse('stop_latched', origin)
                    return result
                return self._refuse('finished', origin)
        return self.request(origin, move, client=client, _migration=self.migration and origin != 'apprentissage',
                            _deadline=deadline)
