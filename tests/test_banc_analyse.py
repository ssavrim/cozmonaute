"""Offline analysis of a cube bench session, on synthetic trials."""
import io
import json
import math
import random
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from cozmonaute import banc_analyse
from cozmonaute.banc_analyse import analyse, classify_accel, classify_events, decide

G = 9.81
STEP = .03


class Trial:
    """Signals of one synthetic trial, at the ≈ 33 samples per second of the cube stream."""
    def __init__(self, rng):
        self.t, self.signals, self.rng = 0.0, [], rng

    def accel(self, v):
        noise = [self.rng.gauss(0, .01 * G) for _ in range(3)]
        self.signals.append({'t': round(self.t, 4), 'type': 'ObjectAccel', 'object_id': 1,
                             'timestamp': int(self.t * 1000),
                             **{'accel_' + a: v[i] + noise[i] for i, a in enumerate('xyz')}})
        self.t += STEP

    def event(self, kind, **data):
        self.signals.append({'t': round(self.t, 4), 'type': kind, 'object_id': 1, 'timestamp': int(self.t * 1000),
                             **data})

    def rest(self, seconds, up=(0, 0, 1)):
        for _ in range(int(seconds / STEP)):
            self.accel(tuple(G * c for c in up))

    def move(self, seconds, dynamic, up=(0, 0, 1)):
        """`dynamic(fraction)` = acceleration in g added to gravity."""
        n = int(seconds / STEP)
        for i in range(n):
            d = dynamic(i / n)
            self.accel(tuple(G * (up[k] + d[k]) for k in range(3)))


def gesture(name, rng):
    trial = Trial(rng)
    trial.rest(.6 + rng.random() * .3)
    if name == 'immobile':
        trial.rest(1.4)
    elif name == 'tape':
        trial.event('ObjectTapped', num_taps=1, tap_time=3, tap_neg=-20, tap_pos=30)
        trial.event('ObjectTapFiltered', time=3, intensity=40)
    elif name == 'secoue':
        trial.event('ObjectMoved', active_accel_x=1.0, active_accel_y=0.0, active_accel_z=0.0, axis_of_accel='ZPositive')
        amplitude = 1.5 + rng.random()
        trial.move(1.0, lambda f: (amplitude * math.sin(2 * math.pi * 5 * f), 0, 0))
        trial.event('ObjectStoppedMoving')
    elif name == 'lache':
        trial.event('ObjectMoved', active_accel_x=0.0, active_accel_y=0.0, active_accel_z=1.0, axis_of_accel='ZPositive')
        trial.move(.06, lambda f: (0, 0, -.97))
        trial.move(.03, lambda f: (0, 0, 2.5))
        trial.event('ObjectStoppedMoving')
    elif name == 'retourne':
        trial.event('ObjectMoved', active_accel_x=0.0, active_accel_y=0.0, active_accel_z=0.5, axis_of_accel='ZPositive')
        trial.move(.6, lambda f: (math.sin(math.pi * f), 0, math.cos(math.pi * f) - 1))
        trial.event('ObjectUpAxisChanged', axis='ZNegative')
        trial.event('ObjectStoppedMoving')
        trial.rest(.6, up=(0, 0, -1))
        return trial.signals
    elif name in ('souleve', 'glisse'):
        trial.event('ObjectMoved', active_accel_x=0.2, active_accel_y=0.0, active_accel_z=0.2, axis_of_accel='ZPositive')
        a = .3 + rng.random() * .2
        shape = (lambda f: (0, 0, a if f < .5 else -a)) if name == 'souleve' else (lambda f: (a if f < .5 else -a, 0, 0))
        trial.move(.6, shape)
        trial.event('ObjectStoppedMoving')
    trial.rest(.6)
    return trial.signals


def session(people=('A', 'B'), per_person=20, manipulation_s=610.0, manipulation=None, rng=None):
    rng = rng or random.Random(4)
    trials, number = [], 0
    for person in people:
        for name in banc_analyse.SITUATIONS + ('immobile',):
            for _ in range(per_person if name != 'immobile' else 3):
                number += 1
                signals = gesture(name, rng)
                trials.append({'numero': number, 'geste': name, 'personne': person, 'fin': 'termine',
                               'duree_s': signals[-1]['t'] + STEP, 'signaux': signals,
                               'comptes': {k: sum(1 for s in signals if s['type'] == k) for k in banc_analyse.SIGNALS},
                               'changements_face': sum(1 for s in signals if s['type'] == 'ObjectUpAxisChanged'),
                               'tapes': sum(1 for s in signals if s['type'] == 'ObjectTapped')})
    t = Trial(rng)
    t.rest(manipulation_s)
    for at in manipulation or ():
        t.signals.append({'t': at, 'type': 'ObjectTapped', 'object_id': 1, 'timestamp': 0, 'num_taps': 1})
    t.signals.sort(key=lambda s: s['t'])
    trials.append({'numero': number + 1, 'geste': 'manipulation', 'personne': 'A', 'fin': 'termine',
                   'duree_s': manipulation_s, 'signaux': t.signals,
                   'comptes': {k: sum(1 for s in t.signals if s['type'] == k) for k in banc_analyse.SIGNALS}})
    return {'format': 'cozmonaute.banc-cubes', 'version': 1, 'seance': None, 'essais': trials}


class ClassifierTests(unittest.TestCase):
    def test_each_synthetic_gesture_is_recognised_from_the_stream(self):
        rng = random.Random(1)
        for name in banc_analyse.SITUATIONS:
            with self.subTest(name):
                self.assertEqual(decide(*classify_accel(gesture(name, rng), G)), name)
        self.assertEqual(decide(*classify_accel(gesture('immobile', rng), G)), 'immobile')

    def test_events_alone_tell_taps_and_turns_and_nothing_else(self):
        rng = random.Random(2)
        self.assertEqual(decide(*classify_events(gesture('tape', rng))), 'tape')
        self.assertEqual(decide(*classify_events(gesture('retourne', rng))), 'retourne')
        self.assertEqual(decide(*classify_events(gesture('secoue', rng))), 'indetermine')
        self.assertEqual(decide([], False), 'immobile')

    def test_a_tap_inside_a_stronger_movement_belongs_to_it(self):
        signals = gesture('lache', random.Random(3))
        fall = next(s['t'] for s in signals if s['type'] == 'ObjectAccel' and s['accel_z'] < G / 2)
        signals.append({'t': fall + .03, 'type': 'ObjectTapped', 'num_taps': 1})
        signals.sort(key=lambda s: s['t'])
        self.assertEqual([label for _, label in classify_accel(signals, G)[0]], ['lache'])


class ReportTests(unittest.TestCase):
    def test_complete_session_meets_the_criterion_with_the_stream_only(self):
        report = analyse(session())
        self.assertEqual((report['gravite'] > 9.5, report['unite_probable']), (True, 'm/s²'))
        accel = report['classifieurs']['accelerometre']['situations']
        for name in banc_analyse.SITUATIONS:
            with self.subTest(name):
                self.assertEqual(accel[name]['verdict'], 'retenu', accel[name])
                self.assertEqual(accel[name]['essais'], 40)
        events = report['classifieurs']['evenements']['situations']
        self.assertEqual((events['tape']['verdict'], events['retourne']['verdict']), ('retenu', 'retenu'))
        self.assertEqual(events['secoue']['verdict'], 'non retenu')
        self.assertEqual(events['souleve']['verdict'], 'abandonné')
        stats = report['par_geste']['secoue']
        self.assertAlmostEqual(stats['accel_intervalle_ms']['mediane'], 30, delta=1)
        self.assertEqual(stats['accel_pas_horodatage_robot'], 30)
        self.assertEqual(stats['personnes'], ['A', 'B'])
        self.assertGreater(stats['debits_par_s']['ObjectAccel'], 30)

    def test_short_sessions_and_one_person_are_not_conclusive(self):
        report = analyse(session(people=('A',), per_person=10, manipulation_s=60))
        for entry in report['classifieurs']['accelerometre']['situations'].values():
            self.assertEqual(entry['verdict'], 'non conclu')

    def test_false_taps_during_ordinary_manipulation_fail_the_tap(self):
        report = analyse(session(manipulation=(10.0, 100.0, 300.0)))
        tap = report['classifieurs']['accelerometre']['situations']['tape']
        self.assertEqual((tap['intempestifs'], tap['verdict']), (3, 'non retenu'))
        self.assertAlmostEqual(tap['intempestifs_par_10_min'], 3 / 610 * 600, places=2)

    @staticmethod
    def tap_trials(counts):
        trials = []
        for person, count in counts.items():
            for _ in range(count):
                trials.append({'geste': 'tape', 'personne': person, 'fin': 'termine', 'duree_s': 2.,
                               'signaux': [{'t': 1., 'type': 'ObjectTapped'}],
                               'comptes': {kind: int(kind == 'ObjectTapped') for kind in banc_analyse.SIGNALS}})
        trials.append({'geste': 'manipulation', 'duree_s': 600., 'fin': 'termine', 'signaux': [],
                       'comptes': {kind: 0 for kind in banc_analyse.SIGNALS}})
        return trials

    def test_each_of_two_people_needs_twenty_trials_per_gesture(self):
        for counts, expected in (({'A': 39, 'B': 1}, 'non conclu'),
                                 ({'A': 20, 'B': 19, 'C': 1}, 'non conclu'),
                                 ({'A': 40, '': 20}, 'non conclu'),
                                 ({'A': 20, 'B': 20}, 'retenu'),
                                 ({'A': 20, 'B': 20, 'C': 1}, 'retenu')):
            with self.subTest(counts=counts):
                result = banc_analyse.evaluate(self.tap_trials(counts), classify_events)['situations']['tape']
                self.assertEqual(result['verdict'], expected)

    def test_rejected_or_interrupted_trials_do_not_complete_a_persons_twenty(self):
        for invalid in ({'rejete': True}, {'fin': 'arret'}):
            with self.subTest(invalid=invalid):
                trials = self.tap_trials({'A': 21, 'B': 20})
                trials[-2].update(invalid)
                report = analyse({'essais': trials})
                result = report['classifieurs']['evenements']['situations']['tape']
                self.assertEqual(result['essais'], 40)
                self.assertEqual(result['verdict'], 'non conclu')

    def test_lifted_is_abandoned_when_it_looks_like_slid(self):
        document = session()
        rng = random.Random(9)
        for trial in document['essais']:
            if trial['geste'] == 'souleve':
                trial['signaux'] = gesture('glisse', rng)
        lifted = analyse(document)['classifieurs']['accelerometre']['situations']['souleve']
        self.assertEqual(lifted['verdict'], 'abandonné')
        self.assertEqual(lifted['contre_glisse']['rappel'], 0)

    def test_rejected_and_interrupted_trials_are_left_out(self):
        document = session(per_person=1, manipulation_s=5)
        document['essais'][0]['rejete'] = True
        document['essais'][1]['fin'] = 'arret'
        report = analyse(document)
        self.assertEqual(report['exclus'], 2)
        self.assertEqual(report['essais'], len(document['essais']) - 2)

    def test_command_line_reads_both_file_forms_and_frozen_parameters(self):
        document = session(per_person=2, manipulation_s=30)
        with tempfile.TemporaryDirectory() as folder:
            exported = Path(folder) / 'seance.json'
            exported.write_text(json.dumps(document), encoding='utf-8')
            lines = Path(folder) / 'seance.jsonl'
            lines.write_text('\n'.join([json.dumps({'type': 'seance', 'id': 'x'})]
                                       + [json.dumps({'type': 'essai', **t}) for t in document['essais']]
                                       + [json.dumps({'type': 'rejet', 'numero': 1}), '{"cut']), encoding='utf-8')
            params = Path(folder) / 'seuils.json'
            params.write_text(json.dumps({'secoue_ecart': .4}), encoding='utf-8')
            out = io.StringIO()
            with redirect_stdout(out):
                banc_analyse.main([str(exported)])
            self.assertIn('Matrice de confusion', out.getvalue())
            self.assertIn('secoué', out.getvalue())
            out = io.StringIO()
            with redirect_stdout(out):
                banc_analyse.main([str(lines), '--json', '--parametres', str(params)])
            report = json.loads(out.getvalue())
            self.assertEqual((report['exclus'], report['parametres']['secoue_ecart']), (1, .4))
            params.write_text(json.dumps({'inconnu': 1}), encoding='utf-8')
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                banc_analyse.main([str(lines), '--parametres', str(params)])


if __name__ == '__main__':
    unittest.main()
