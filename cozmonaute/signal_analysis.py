"""Pure cube signal classifiers shared by streaming recognition.

Thresholds remain provisional; no collection, session analysis or command line
measurement tool is shipped. Only validated external thresholds may enable
additional gestures in gestes_cube.
"""
from cozmonaute.i18n import N_
import math

GESTURE_LABELS = {
    'immobile': 'immobile',
    'tape': N_('tapped'),
    'secoue': N_('shaken'),
    'retourne': N_('turned onto another face'),
    'glisse': N_('slid without lifting'),
    'souleve': N_('lifted 5 cm then put down'),
    'lache': N_('dropped from 2 cm'),
    'manipulation': N_('ordinary handling'),
}


SITUATIONS = ('tape', 'secoue', 'retourne', 'glisse', 'souleve', 'lache')


PRIORITY = ('lache', 'retourne', 'secoue', 'tape', 'souleve', 'glisse')


UNDECIDED = 'indetermine'          # something moved, no situation recognised


NOTHING = 'immobile'


PARAMS = {
    'repos_ecart': .08,            # a sample is at rest when its norm is within this of 1 g
    'repos_angle_deg': 4.0,        # ...and its direction moved less than this since the previous sample
    'repos_echantillons': 5,       # consecutive samples at rest that make a rest (≈ 150 ms at 33 per second)
    'chute_norme': .4,             # free fall: norm below this...
    'choc_norme': 1.8,             # ...then a shock above this...
    'choc_delai_s': .25,           # ...within this delay
    'retourne_angle_deg': 60.0,    # gravity direction before and after the movement
    'secoue_fenetre_s': .5,
    'secoue_ecart': .5,            # root mean square of the dynamic acceleration over the window
    'secoue_alternances': 4,       # changes of direction (beyond ±0.2 g) along the main axis in the window
    'mouvement_min': .15,          # dynamic acceleration that makes a movement
    'souleve_rapport': 1.5,        # vertical peak / horizontal peak of the dynamic acceleration
    'refractaire_s': 1.0,          # two taps or two face changes closer than this count once
}


def _vec(sample):
    try:
        values = tuple(float(sample['accel_' + axis]) for axis in 'xyz')
    except (KeyError, TypeError, ValueError):
        return None
    return values if all(math.isfinite(v) for v in values) else None


def _norm(v):
    return math.sqrt(sum(c * c for c in v))


def _mean(vectors):
    n = len(vectors)
    return tuple(sum(v[i] for v in vectors) / n for i in range(3))


def _angle(a, b):
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return 0.0
    cos = max(-1.0, min(1.0, sum(x * y for x, y in zip(a, b)) / (na * nb)))
    return math.degrees(math.acos(cos))


def likely_unit(g):
    if g is None:
        return None
    for unit, value in (('g', 1.0), ('m/s²', 9.81), ('mm/s²', 9810.0), ('mg', 1000.0)):
        if abs(g / value - 1) < .2:
            return unit
    return None


def _taps(samples, refractory):
    times, last = [], None
    for s in samples:
        if s.get('type') == 'ObjectTapped':
            if last is None or s['t'] - last >= refractory:
                times.append(s['t'])
            last = s['t']
    return times


def classify_events(samples, params=PARAMS):
    """Detections from the robot's own events: [(time, situation)], plus whether anything moved."""
    detections = [(t, 'tape') for t in _taps(samples, params['refractaire_s'])]
    face, last_change, moved = None, None, False
    for s in samples:
        kind = s.get('type')
        if kind == 'ObjectMoved':
            moved = True
            if face is None and s.get('axis_of_accel') not in (None, 'UnknownAxis'):
                face = s['axis_of_accel']
        elif kind == 'ObjectUpAxisChanged':
            moved = True
            axis = s.get('axis')
            if axis in (None, 'UnknownAxis', 'NumAxes'):
                continue
            if face is not None and axis != face and (last_change is None
                                                      or s['t'] - last_change >= params['refractaire_s']):
                detections.append((s['t'], 'retourne'))
                last_change = s['t']
            face = axis
    return sorted(detections), moved


def _episodes(samples, g, params):
    """Movements of the raw stream between two rests: [(rest before, movement, rest after)] as sample lists."""
    stream = [(s['t'], v) for s in samples if s.get('type') == 'ObjectAccel' and (v := _vec(s)) is not None]
    runs, current, previous = [], [], None
    for t, v in stream:
        rest = abs(_norm(v) / g - 1) < params['repos_ecart'] and (
            previous is None or _angle(v, previous) < params['repos_angle_deg'])
        previous = v
        if current and current[0] != rest:
            runs.append(current)
            current = []
        if not current:
            current = [rest, []]
        current[1].append((t, v))
    if current:
        runs.append(current)
    # Short rests (a sample crossing 1 g in the middle of a shake) belong to the movement.
    merged = []
    for rest, points in runs:
        rest = rest and len(points) >= params['repos_echantillons']
        if merged and merged[-1][0] == rest:
            merged[-1][1].extend(points)
        else:
            merged.append([rest, list(points)])
    episodes = []
    for i, (rest, points) in enumerate(merged):
        if rest:
            continue
        before = merged[i - 1][1] if i > 0 else None
        after = merged[i + 1][1] if i + 1 < len(merged) else None
        episodes.append((before, points, after))
    return episodes


def _label(before, points, after, g, params):
    norms = [_norm(v) / g for _, v in points]
    # Dropped: free fall then a shock.
    for i, (t, _) in enumerate(points):
        if norms[i] < params['chute_norme'] and any(
                norms[j] > params['choc_norme'] for j in range(i + 1, len(points))
                if points[j][0] - t <= params['choc_delai_s']):
            return 'lache'
    # Turned over: another gravity direction at rest after the movement.
    if before and after:
        if _angle(_mean([v for _, v in before[-5:]]), _mean([v for _, v in after[:5]])) > params['retourne_angle_deg']:
            return 'retourne'
    # Dynamic acceleration, in g, with gravity taken from the rest before (or after) the movement.
    reference = _mean([v for _, v in (before[-5:] if before else after[:5] if after else points)])
    up = tuple(c / (_norm(reference) or 1) for c in reference)
    dynamic = [tuple((v[i] - reference[i]) / g for i in range(3)) for _, v in points]
    # Shaken: energy over a short window, and back-and-forth along the main axis of the movement.
    window = params['secoue_fenetre_s']
    for i, (t, _) in enumerate(points):
        part = [dynamic[j] for j in range(i, len(points)) if points[j][0] - t <= window]
        if len(part) < 4:
            continue
        energy = math.sqrt(sum(_norm(d) ** 2 for d in part) / len(part))
        if energy < params['secoue_ecart']:
            continue
        axis = max(range(3), key=lambda k: sum(d[k] ** 2 for d in part))
        sides = [1 if d[axis] > 0 else -1 for d in part if abs(d[axis]) > .2]
        if sum(1 for a, b in zip(sides, sides[1:]) if a != b) >= params['secoue_alternances']:
            return 'secoue'
    # Lifted or slid: vertical against horizontal dynamic acceleration.
    vertical = horizontal = 0.0
    for d in dynamic:
        vz = sum(d[i] * up[i] for i in range(3))
        vh = _norm(tuple(d[i] - vz * up[i] for i in range(3)))
        vertical, horizontal = max(vertical, abs(vz)), max(horizontal, vh)
    if max(vertical, horizontal) < params['mouvement_min']:
        return None
    return 'souleve' if vertical >= params['souleve_rapport'] * horizontal else 'glisse'


def classify_accel(samples, g, params=PARAMS):
    """Detections from the raw stream, with the taps of the robot: [(time, situation)], plus whether anything moved."""
    detections, moved = [], False
    spans = []
    if g:
        for before, points, after in _episodes(samples, g, params):
            moved = True
            label = _label(before, points, after, g, params)
            if label is not None:
                detections.append((points[0][0], label))
                spans.append((points[0][0], points[-1][0], label))
    for t in _taps(samples, params['refractaire_s']):
        # A tap during a stronger movement is part of it.
        if not any(start - .1 <= t <= end + .1 and PRIORITY.index(label) < PRIORITY.index('tape')
                   for start, end, label in spans):
            detections.append((t, 'tape'))
    return sorted(detections), moved


def decide(detections, moved):
    """One answer for a trial: the most specific situation detected."""
    labels = {label for _, label in detections}
    for label in PRIORITY:
        if label in labels:
            return label
    return UNDECIDED if moved else NOTHING
