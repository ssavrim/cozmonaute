"""Offline analysis of a cube bench session (docs/specs/protocoles-evaluation.md, « Banc des cubes »).

Reads a session exported by the interface (JSON) or kept in the data folder (JSON Lines) and prints, per gesture, the
rate of each radio message and the statistics of the accelerometer, then the confusion matrix of the two proposed
classifiers and the protocol's criterion for each situation:

- « événements » uses only what the robot computes (tapped, face up changed, moved, stopped);
- « accéléromètre » adds the raw stream (ObjectAccel), cut into movements between two rests.

The thresholds of the classifiers are those of the protocol (PARAMS). They are set on a tuning session, then frozen
before the test session, whose trials are new; a file given with --parametres replaces them (and makes a new protocol).

    python -m cozmonaute.banc_analyse ~/.local/share/cozmo-console/bancs/banc-cubes-….jsonl
"""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import statistics
import sys

from .banc_cubes import GESTURE_LABELS, SIGNALS, read_session


SITUATIONS = ('tape', 'secoue', 'retourne', 'glisse', 'souleve', 'lache')
# Priority when one trial shows several movements: the most specific first.
PRIORITY = ('lache', 'retourne', 'secoue', 'tape', 'souleve', 'glisse')
UNDECIDED = 'indetermine'          # something moved, no situation recognised
NOTHING = 'immobile'

# Criterion of the protocol.
RECALL_MIN = .9
PRECISION_MIN = .9
FALSE_PER_10_MIN = 1.0
MANIPULATION_MIN_S = 600.0
TRIALS_MIN = 40                    # 2 people × 20 trials
PEOPLE_MIN = 2
TRIALS_PER_PERSON_MIN = 20

# Proposed thresholds, in multiples of the gravity measured on the session (unit-free). Provisional: set on a
# tuning session, then frozen before the test trials.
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


def usable(trial):
    if trial.get('rejete'):
        return False
    return trial.get('fin') == 'termine' or (trial.get('geste') == 'manipulation' and trial.get('fin') == 'duree_max')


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


def gravity(document):
    """The norm of gravity in the unit of the stream: median norm of all raw samples of the session."""
    norms = [_norm(v) for t in document.get('essais', []) if usable(t)
             for s in t.get('signaux', []) if s.get('type') == 'ObjectAccel' and (v := _vec(s)) is not None]
    return statistics.median(norms) if norms else None


def likely_unit(g):
    if g is None:
        return None
    for unit, value in (('g', 1.0), ('m/s²', 9.81), ('mm/s²', 9810.0), ('mg', 1000.0)):
        if abs(g / value - 1) < .2:
            return unit
    return None


# --- Classifiers -------------------------------------------------------------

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


# --- Report ------------------------------------------------------------------

def _percentile(values, q):
    if not values:
        return None
    values = sorted(values)
    return values[min(len(values) - 1, int(round(q * (len(values) - 1))))]


def _r(value, digits=3):
    return round(value, digits) if value is not None else None


def signal_statistics(trials, g):
    by_label = {}
    for trial in trials:
        by_label.setdefault(trial['geste'], []).append(trial)
    result = {}
    for label, group in by_label.items():
        durations = [t.get('duree_s') or 0 for t in group]
        rates = {}
        for kind in SIGNALS:
            values = [t['comptes'].get(kind, 0) / t['duree_s'] for t in group if t.get('duree_s')]
            rates[kind] = _r(statistics.mean(values), 2) if values else None
        intervals, steps, peaks, stops = [], [], [], []
        for t in group:
            last = {}
            moved_at = None
            peak = None
            for s in t.get('signaux', []):
                kind = s.get('type')
                if kind == 'ObjectAccel':
                    key = s.get('object_id')
                    if key in last:
                        intervals.append((s['t'] - last[key][0]) * 1000)
                        steps.append((s.get('timestamp', 0) - last[key][1]) % 2 ** 32)
                    last[key] = (s['t'], s.get('timestamp', 0))
                    v = _vec(s)
                    if v is not None and g:
                        peak = max(peak or 0.0, _norm(v) / g)
                elif kind == 'ObjectMoved' and moved_at is None:
                    moved_at = s['t']
                elif kind == 'ObjectStoppedMoving' and moved_at is not None:
                    stops.append(s['t'] - moved_at)
                    moved_at = None
            if peak is not None:
                peaks.append(peak)
        result[label] = {
            'essais': len(group), 'duree_moyenne_s': _r(statistics.mean(durations), 2),
            'personnes': sorted({t.get('personne') or '?' for t in group}),
            'debits_par_s': rates,
            'accel_intervalle_ms': {'mediane': _r(_percentile(intervals, .5), 1),
                                    'p95': _r(_percentile(intervals, .95), 1)},
            'accel_pas_horodatage_robot': _r(_percentile(steps, .5), 1),
            'accel_max_g': {'mediane': _r(_percentile(peaks, .5), 2), 'max': _r(max(peaks), 2) if peaks else None},
            'changements_face_moyen': _r(statistics.mean(t.get('changements_face', 0) for t in group), 2),
            'tapes_moyen': _r(statistics.mean(t.get('tapes', 0) for t in group), 2),
            'mouvement_vers_arret_s': _r(_percentile(stops, .5), 2),
        }
    return result


def evaluate(trials, classify):
    """Confusion matrix on the gesture trials, false detections during ordinary manipulation, and the verdicts."""
    labels = SITUATIONS + (NOTHING,)
    predicted_all = SITUATIONS + (UNDECIDED, NOTHING)
    matrix = {true: {pred: 0 for pred in predicted_all} for true in labels}
    answers = []
    for trial in trials:
        if trial['geste'] not in labels:
            continue
        answer = decide(*classify(trial.get('signaux', [])))
        matrix[trial['geste']][answer] += 1
        answers.append((trial['geste'], answer, trial.get('personne') or ''))
    manipulation_s, false = 0.0, {label: 0 for label in SITUATIONS}
    for trial in trials:
        if trial['geste'] != 'manipulation':
            continue
        manipulation_s += trial.get('duree_s') or 0
        for _, label in classify(trial.get('signaux', []))[0]:
            false[label] += 1
    situations = {}
    for label in SITUATIONS:
        true_positive = matrix[label][label]
        actual = sum(matrix[label].values())
        claimed = sum(matrix[true][label] for true in labels)
        recall = true_positive / actual if actual else None
        precision = true_positive / claimed if claimed else None
        per_10 = false[label] / manipulation_s * 600 if manipulation_s else None
        people = Counter(p for true, _, p in answers if true == label and p)
        entry = {'essais': actual, 'personnes': len(people), 'rappel': _r(recall), 'precision': _r(precision),
                 'essais_par_personne': dict(people), 'intempestifs': false[label],
                 'intempestifs_par_10_min': _r(per_10, 2)}
        passed = (recall is not None and recall >= RECALL_MIN and precision is not None
                  and precision >= PRECISION_MIN and per_10 is not None and per_10 <= FALSE_PER_10_MIN)
        if label == 'souleve':
            pair = [(t, a) for t, a, _ in answers if t in ('souleve', 'glisse')]
            lifted = [a for t, a in pair if t == 'souleve']
            said = [t for t, a in pair if a == 'souleve']
            entry['contre_glisse'] = {
                'rappel': _r(lifted.count('souleve') / len(lifted)) if lifted else None,
                'precision': _r(said.count('souleve') / len(said)) if said else None}
            pair_ok = (lifted and said and lifted.count('souleve') / len(lifted) >= RECALL_MIN
                       and said.count('souleve') / len(said) >= PRECISION_MIN)
            passed = passed and bool(pair_ok)
        complete = (actual >= TRIALS_MIN
                    and sum(count >= TRIALS_PER_PERSON_MIN for count in people.values()) >= PEOPLE_MIN
                    and manipulation_s >= MANIPULATION_MIN_S)
        if not complete:
            entry['verdict'] = 'non conclu'
        elif passed:
            entry['verdict'] = 'retenu'
        else:
            entry['verdict'] = 'abandonné' if label == 'souleve' else 'non retenu'
        situations[label] = entry
    return {'matrice': matrix, 'situations': situations, 'manipulation_s': round(manipulation_s, 1)}


def analyse(document, params=None):
    params = {**PARAMS, **(params or {})}
    trials = [t for t in document.get('essais', []) if usable(t)]
    g = gravity(document)
    excluded = len(document.get('essais', [])) - len(trials)
    return {'essais': len(trials), 'exclus': excluded, 'tronques': sum(1 for t in trials if t.get('ignores')),
            'gravite': _r(g, 4), 'unite_probable': likely_unit(g), 'parametres': params,
            'par_geste': signal_statistics(trials, g),
            'classifieurs': {
                'evenements': evaluate(trials, lambda samples: classify_events(samples, params)),
                'accelerometre': evaluate(trials, lambda samples: classify_accel(samples, g, params)),
            }}


def _fmt(value, suffix=''):
    return '—' if value is None else f'{value}{suffix}'


def text_report(report):
    lines = [f"Essais retenus : {report['essais']} (écartés ou interrompus : {report['exclus']}, "
             f"tronqués : {report['tronques']})",
             f"Gravité mesurée : {_fmt(report['gravite'])} (unité probable : {_fmt(report['unite_probable'])})", '']
    lines.append('Débits par geste (messages par seconde)')
    short = {'ObjectMoved': 'Moved', 'ObjectStoppedMoving': 'Stopped', 'ObjectUpAxisChanged': 'UpAxis',
             'ObjectAccel': 'Accel', 'ObjectTapped': 'Tapped', 'ObjectTapFiltered': 'TapFilt',
             'ObjectConnectionState': 'Connex'}
    lines.append('  {:<14}{:>7}'.format('geste', 'essais') + ''.join(f'{short[k]:>9}' for k in SIGNALS))
    for label, stats in report['par_geste'].items():
        lines.append('  {:<14}{:>7}'.format(label, stats['essais'])
                     + ''.join(f"{_fmt(stats['debits_par_s'][k]):>9}" for k in SIGNALS))
    lines.append('')
    lines.append('Accéléromètre et événements par geste')
    for label, stats in report['par_geste'].items():
        interval = stats['accel_intervalle_ms']
        lines.append(f"  {label} : intervalle {_fmt(interval['mediane'], ' ms')} (p95 {_fmt(interval['p95'], ' ms')}), "
                     f"pas d’horodatage robot {_fmt(stats['accel_pas_horodatage_robot'])}, "
                     f"pic {_fmt(stats['accel_max_g']['mediane'], ' g')} (max {_fmt(stats['accel_max_g']['max'], ' g')}), "
                     f"faces {stats['changements_face_moyen']}, tapes {stats['tapes_moyen']}, "
                     f"bougé → arrêté {_fmt(stats['mouvement_vers_arret_s'], ' s')}, "
                     f"personnes {', '.join(stats['personnes'])}")
    for name, title in (('evenements', 'Classifieur « événements » (signaux calculés par le robot)'),
                        ('accelerometre', 'Classifieur « accéléromètre » (flux brut et tapes)')):
        result = report['classifieurs'][name]
        lines += ['', title, '  Matrice de confusion (lignes : geste fait ; colonnes : réponse)']
        columns = list(next(iter(result['matrice'].values())).keys())
        lines.append('  {:<12}'.format('') + ''.join(f'{c[:9]:>10}' for c in columns))
        for true, row in result['matrice'].items():
            lines.append('  {:<12}'.format(true) + ''.join(f'{row[c]:>10}' for c in columns))
        lines.append(f"  Manipulation ordinaire : {result['manipulation_s'] / 60:.1f} min")
        for label, entry in result['situations'].items():
            counts = ', '.join(f'{person} : {count}' for person, count in sorted(entry['essais_par_personne'].items()))
            extra = ''
            if 'contre_glisse' in entry:
                extra = (f", contre glissé : rappel {_fmt(entry['contre_glisse']['rappel'])}, "
                         f"précision {_fmt(entry['contre_glisse']['precision'])}")
            lines.append(f"  {GESTURE_LABELS[label]} : {entry['verdict']} — {entry['essais']} essais, "
                         f"{entry['personnes']} personne(s) ({counts or 'aucune identifiée'}), rappel {_fmt(entry['rappel'])}, "
                         f"précision {_fmt(entry['precision'])}, intempestifs "
                         f"{_fmt(entry['intempestifs_par_10_min'])} par 10 min{extra}")
    lines += ['', f'Critère : rappel ≥ {RECALL_MIN}, précision ≥ {PRECISION_MIN}, au plus {FALSE_PER_10_MIN:g} '
                  f'déclenchement intempestif par 10 min ; « non conclu » sous {TRIALS_MIN} essais, '
                  f'{PEOPLE_MIN} personnes avec chacune au moins {TRIALS_PER_PERSON_MIN} essais par geste '
                  f'ou {MANIPULATION_MIN_S / 60:.0f} min de manipulation.']
    return '\n'.join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Analyse d’une séance du banc des cubes.')
    parser.add_argument('fichier', type=Path, help='séance exportée (.json) ou gardée localement (.jsonl)')
    parser.add_argument('--parametres', type=Path, help='seuils figés (JSON) à la place des seuils proposés')
    parser.add_argument('--json', action='store_true', help='rapport complet en JSON')
    args = parser.parse_args(argv)
    params = json.loads(args.parametres.read_text(encoding='utf-8')) if args.parametres else None
    if params is not None and (not isinstance(params, dict) or set(params) - set(PARAMS)):
        parser.error('paramètres inconnus : ' + ', '.join(sorted(set(params) - set(PARAMS))))
    report = analyse(read_session(args.fichier), params)
    if args.json:
        json.dump(report, sys.stdout, ensure_ascii=False, indent=2)
        print()
    else:
        print(text_report(report))
    return 0


if __name__ == '__main__':
    sys.exit(main())
