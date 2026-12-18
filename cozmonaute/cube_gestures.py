"""Pure, bounded streaming recognition of cube radio gestures.

``CubeGestureRecognizer.feed(message_type, fields, host_time)`` accepts the fields
of the cube radio messages (including object_id) and a monotonic host time in seconds.
It returns dictionaries with geste, cube, confiance and at (the detection time).
No radio subscription or robot I/O is performed here; ObjectAccel must be streamed
by the caller. ObjectMoved's active acceleration is not raw gravity and cannot
replace that stream. ObjectStoppedMoving alone cannot establish an inertial rest.

ENABLED contains only tape and secoue by default. Secoue is a PROVISIONAL exception
to the measurement gate, with provisional energy and alternation margins above
the shared provisional thresholds; it is not a measured skill. All other gestures are
computed but marked "not validated" in last_candidates and never emitted by default.
A thresholds_file must be an external JSON validation report, not a bare
parameter file: only a classifier's verdict ``retenu`` (accepted) enables its gesture.
The instance's enabled and validation expose this distinction to callers.

The pure classifiers and PARAMS are reused. Other accelerometer episodes need an
initial confirmed rest; online shakes also work when streaming starts in hand.
Gravity is either supplied in stream units or inferred as the median norm of the bounded initial sample window, Once a
rest is confirmed it is frozen until a stream gap. Shake detection is online;
other inertial labels wait for a confirmed final rest. Each movement emits at most
one inertial gesture. Immediate radio taps cannot be retracted if a later movement
turns into a shake (unlike offline analysis). Confidence is a fixed evidence score,
not a calibrated probability. No thresholds here have been validated on hardware.
"""
from cozmonaute.i18n import _
from collections import OrderedDict, deque
import json
import math
from pathlib import Path
import statistics

from .signal_analysis import (PARAMS, SITUATIONS, _angle, _norm, _vec,
                           classify_accel, classify_events, decide, likely_unit)

ENABLED = frozenset(('tape', 'secoue'))
# PROVISIONAL conservative margins, relative to the shared provisional thresholds.
PROVISIONAL_SHAKE_ENERGY_FACTOR = 1.25
PROVISIONAL_SHAKE_EXTRA_ALTERNATIONS = 1
PROVISIONAL_SHAKE_MIN_SECONDS = .18
MAX_SAMPLES = 128
MAX_CUBES = 16


class _Cube:
    def __init__(self, g):
        self.g = g
        self.norms = deque(maxlen=MAX_SAMPLES)
        self.before = deque(maxlen=MAX_SAMPLES)
        self.motion = deque(maxlen=MAX_SAMPLES)
        self.online = deque(maxlen=MAX_SAMPLES)
        self.rest = deque(maxlen=MAX_SAMPLES)
        self.previous = None
        self.last_accel = None
        self.last_time = None
        self.face = None
        self.emitted = False
        self.last_gesture = {}


class CubeGestureRecognizer:
    """Independent state per object_id, with LRU eviction after max_cubes cubes.

    Invalid messages and backwards host times are ignored. A gap longer than two
    shake windows resets inertial history so disconnected samples cannot combine.
    Malformed threshold reports raise ValueError; unvalidated reports enable no
    additional gestures. The caller may inspect last_candidates after each feed.
    """

    def __init__(self, *, gravity=None, thresholds_file=None, max_cubes=MAX_CUBES):
        if gravity is not None and (not math.isfinite(gravity) or gravity <= 0):
            raise ValueError('gravity must be finite and positive')
        if not isinstance(max_cubes, int) or max_cubes < 1:
            raise ValueError('max_cubes must be positive')
        self.gravity = gravity
        self.max_cubes = max_cubes
        self.params = dict(PARAMS)
        self._validated = {'evenements': set(), 'accelerometre': set()}
        if thresholds_file is not None:
            self._load(thresholds_file)
        if 'secoue' not in self._validated['accelerometre']:
            self.params['secoue_ecart'] *= PROVISIONAL_SHAKE_ENERGY_FACTOR
            self.params['secoue_alternances'] += PROVISIONAL_SHAKE_EXTRA_ALTERNATIONS
        self.enabled = frozenset(ENABLED.union(*self._validated.values()))
        validated = set().union(*self._validated.values())
        self.validation = {g: _('validated') if g in validated else
                           _('provisional') if g in ENABLED else _('not validated') for g in SITUATIONS}
        self._cubes = OrderedDict()
        self.last_candidates = []

    def _load(self, path):
        report = json.loads(Path(path).read_text(encoding='utf-8'))
        if not isinstance(report, dict) or not isinstance(report.get('parametres'), dict):
            raise ValueError('expected a JSON threshold validation report')
        params = report['parametres']
        if set(params) != set(PARAMS):
            raise ValueError('report must contain all classifier parameters and no unknown parameters')
        for key, value in params.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                raise ValueError('invalid classifier parameter: ' + key)
            if key in ('repos_echantillons', 'secoue_alternances') and int(value) != value:
                raise ValueError('sample counts must be integers')
        if params['repos_echantillons'] > MAX_SAMPLES:
            raise ValueError('rest window exceeds sample capacity')
        classifiers = report.get('classifieurs', {})
        if not isinstance(classifiers, dict):
            raise ValueError('invalid classifiers')
        for name in self._validated:
            classifier = classifiers.get(name, {})
            if not isinstance(classifier, dict):
                raise ValueError('invalid classifier')
            entries = classifier.get('situations', {})
            if not isinstance(entries, dict):
                raise ValueError('invalid situations')
            self._validated[name] = {g for g in SITUATIONS if isinstance(entries.get(g), dict)
                                     and entries[g].get('verdict') == 'retenu'}
        # The events classifier only recognises taps and face changes.
        self._validated['evenements'].intersection_update(('tape', 'retourne'))
        self.params.update(params)

    def _candidate(self, state, cube, label, at, source):
        allowed = label in ENABLED or label in self._validated[source]
        candidate = {'geste': label, 'cube': cube, 'confiance': .95 if label == 'tape' else .75, 'at': at}
        self.last_candidates.append({**candidate, 'validation': self.validation[label], 'enabled': allowed})
        last = state.last_gesture.get(label)
        if not allowed or (last is not None and at - last < self.params['refractaire_s']):
            return []
        state.last_gesture[label] = at
        return [candidate]

    def feed(self, message_type, fields, host_time):
        """Return zero or more gesture events; never retain the caller's fields."""
        self.last_candidates = []
        if message_type not in ('ObjectAccel', 'ObjectMoved', 'ObjectStoppedMoving',
                                'ObjectUpAxisChanged', 'ObjectTapped'):
            return []
        cube = fields.get('object_id')
        if isinstance(cube, bool) or not isinstance(cube, int):
            return []
        if not isinstance(host_time, (int, float)) or not math.isfinite(host_time):
            return []
        state = self._cubes.get(cube)
        if state is None:
            state = self._cubes[cube] = _Cube(self.gravity)
            if len(self._cubes) > self.max_cubes:
                self._cubes.popitem(last=False)
        if state.last_time is not None and host_time < state.last_time:
            return []
        self._cubes.move_to_end(cube)
        state.last_time = host_time
        sample = {'type': message_type, 't': host_time}
        if message_type == 'ObjectTapped':
            detections, _unused = classify_events([sample], self.params)
            result = self._candidate(state, cube, detections[0][1], host_time, 'evenements')
            # Keep the shared debounce: every tap, including suppressed taps,
            # extends the quiet period required for the next tap.
            state.last_gesture['tape'] = host_time
            return result
        if message_type == 'ObjectMoved':
            axis = getattr(fields.get('axis_of_accel'), 'name', fields.get('axis_of_accel'))
            if state.face is None and axis not in (None, 'UnknownAxis', 'NumAxes'):
                state.face = axis
        elif message_type == 'ObjectUpAxisChanged':
            axis = getattr(fields.get('axis'), 'name', fields.get('axis'))
            if axis not in (None, 'UnknownAxis', 'NumAxes'):
                samples = [{'type': 'ObjectMoved', 'axis_of_accel': state.face, 't': host_time},
                           {**sample, 'axis': axis}]
                state.face = axis
                detections, _unused = classify_events(samples, self.params)
                if detections:
                    return self._candidate(state, cube, detections[0][1], host_time, 'evenements')
        elif message_type == 'ObjectAccel':
            vector = _vec(fields)
            if vector is not None:
                sample.update(zip(('accel_x', 'accel_y', 'accel_z'), vector))
                return self._accel(state, cube, sample, vector)
        return []

    def _accel(self, state, cube, sample, vector):
        now = sample['t']
        if state.last_accel is not None and now - state.last_accel > 2 * self.params['secoue_fenetre_s']:
            state.before.clear()
            state.motion.clear()
            state.online.clear()
            state.rest.clear()
            state.norms.clear()
            state.previous = None
            state.g = self.gravity
            state.emitted = False
        state.last_accel = now
        state.norms.append(_norm(vector))
        g = state.g or statistics.median(state.norms)
        state.online.append((now, vector))
        while state.online and now - state.online[0][0] > self.params['secoue_fenetre_s']:
            state.online.popleft()
        if (state.emitted and g > 0 and len(state.online) >= self.params['repos_echantillons']
                and now - state.online[0][0] >= self.params['secoue_fenetre_s'] - .05):
            # In-hand pauses need not match a gravity norm inferred while shaking.
            # Rearm from sustained low variation, without inventing a resting baseline.
            mean = tuple(sum(v[k] for _unused, v in state.online) / len(state.online) for k in range(3))
            energy = math.sqrt(sum(sum((v[k] - mean[k]) ** 2 for k in range(3))
                                   for _unused, v in state.online) / len(state.online))
            if energy / g < self.params['repos_ecart']:
                state.emitted = False
        resting = g > 0 and abs(_norm(vector) / g - 1) < self.params['repos_ecart'] and (
            state.previous is None or _angle(vector, state.previous) < self.params['repos_angle_deg'])
        state.previous = vector
        if resting:
            state.rest.append(sample)
            if len(state.rest) < self.params['repos_echantillons']:
                return []
            result = []
            if state.motion and state.before and not state.emitted:
                detections, moved = classify_accel(list(state.before) + list(state.motion) + list(state.rest), g, self.params)
                label = decide(detections, moved)
                # Shake is exclusively online, including its minimum burst duration.
                if label in SITUATIONS and label != 'secoue':
                    result = self._candidate(state, cube, label, now, 'accelerometre')
            state.g = g
            state.online.clear()
            state.before.clear()
            state.before.extend(state.rest)
            state.motion.clear()
            state.emitted = False
            return result
        if state.before:
            if len(state.rest) < self.params['repos_echantillons']:
                state.motion.extend(state.rest)
            state.motion.append(sample)
        state.rest.clear()
        if not state.emitted and self._online_shake(state.online, g):
            state.emitted = True
            return self._candidate(state, cube, 'secoue', now, 'accelerometre')
        return []

    def _online_shake(self, samples, g):
        """Window energy and repeated reversals; a single knock cannot qualify.

        Mean subtraction removes gravity even without a resting baseline. Keep
        the rest-based classifier for all other gestures; no fake rest is added.
        """
        if (not g or len(samples) < self.params['secoue_alternances'] + 1
                or samples[-1][0] - samples[0][0] < PROVISIONAL_SHAKE_MIN_SECONDS):
            return False
        mean = tuple(sum(v[k] for _unused, v in samples) / len(samples) for k in range(3))
        dynamic = [tuple((v[k] - mean[k]) / g for k in range(3)) for _unused, v in samples]
        energy = math.sqrt(sum(sum(d * d for d in v) for v in dynamic) / len(dynamic))
        if energy <= self.params['secoue_ecart']:
            return False
        axis = max(range(3), key=lambda k: sum(v[k] ** 2 for v in dynamic))
        # A short knock followed by still samples must not gain burst duration.
        # Median centering keeps the quiet tail out of the reversal evidence.
        center = statistics.median(v[axis] for v in dynamic)
        sides = [(t, 1 if v[axis] > center else -1)
                 for (t, _unused), v in zip(samples, dynamic) if abs(v[axis] - center) > .2]
        if len(sides) < 2 or sides[-1][0] - sides[0][0] < PROVISIONAL_SHAKE_MIN_SECONDS:
            return False
        signs = [side for _unused, side in sides]
        return sum(a != b for a, b in zip(signs, signs[1:])) >= self.params['secoue_alternances']

    def unit(self, cube):
        """Return the probable stream unit for a tracked cube, or None."""
        state = self._cubes.get(cube)
        return likely_unit(state.g) if state else None

    def forget(self, cube):
        """A connection slot changed owner: never combine two cubes' samples."""
        self._cubes.pop(cube, None)
