"""Streaming cube gesture recognition, with synthetic radio messages only."""
import json
import math
from pathlib import Path
import tempfile
import unittest

from cozmonaute.signal_analysis import PARAMS, SITUATIONS
from cozmonaute.cube_gestures import CubeGestureRecognizer, ENABLED, MAX_SAMPLES


class Stream:
    def __init__(self, recognizer, cube=1, g=1):
        self.recognizer, self.cube, self.g = recognizer, cube, g
        self.t = 0.0
        self.events = []
        self.candidates = []

    def event(self, kind, **fields):
        result = self.recognizer.feed(kind, {'object_id': self.cube, **fields}, self.t)
        self.events.extend(result)
        self.candidates.extend(self.recognizer.last_candidates)
        self.t += .03
        return result

    def accel(self, x=0, y=0, z=1):
        return self.event('ObjectAccel', accel_x=x*self.g, accel_y=y*self.g, accel_z=z*self.g)

    def rest(self, n=8, up=1):
        for _ in range(n):
            self.accel(z=up)

    def shake(self, n=24, amplitude=1.5):
        for i in range(n):
            self.accel(x=amplitude if i % 2 else -amplitude)


def report_file(directory, retained=(), source='accelerometre', **params):
    # Use the real analyser's output schema, including non-conclusive verdicts.
    report = {'parametres': dict(PARAMS), 'classifieurs': {name: {
        'situations': {g: {'verdict': 'non conclu'} for g in SITUATIONS}}
        for name in ('evenements', 'accelerometre')}}
    report['parametres'].update(params)
    for gesture in retained:
        report['classifieurs'][source]['situations'][gesture]['verdict'] = 'retenu'
    path = Path(directory) / 'thresholds.json'
    path.write_text(json.dumps(report), encoding='utf-8')
    return path


class GestureTests(unittest.TestCase):
    def test_default_gate_and_all_synthetic_gestures(self):
        self.assertEqual(ENABLED, {'tape', 'secoue'})
        for label in SITUATIONS:
            with self.subTest(label=label):
                recognizer = CubeGestureRecognizer(gravity=1)
                stream = Stream(recognizer)
                stream.rest()
                if label == 'tape':
                    stream.event('ObjectTapped')
                elif label == 'secoue':
                    stream.shake()
                elif label == 'retourne':
                    for z in (.7, .3, -.3, -.7, -1):
                        stream.accel(x=.5, z=z)
                elif label == 'lache':
                    stream.accel(z=.05)
                    stream.accel(z=3)
                elif label == 'souleve':
                    stream.accel(z=1.5)
                    stream.accel(z=.6)
                elif label == 'glisse':
                    stream.accel(x=.4)
                    stream.accel(x=-.4)
                if label == 'secoue':
                    self.assertEqual([e['geste'] for e in stream.events], ['secoue'])
                stream.rest(up=-1 if label == 'retourne' else 1)
                self.assertIn(label, [e['geste'] for e in stream.candidates])
                if label in ENABLED:
                    self.assertEqual([e['geste'] for e in stream.events], [label])
                else:
                    self.assertEqual(stream.events, [])
                    candidate = next(c for c in stream.candidates if c['geste'] == label)
                    self.assertEqual(candidate['validation'], 'not validated')
                    self.assertFalse(candidate['enabled'])

    def test_shake_without_initial_rest_in_each_unit(self):
        for g in (1, 9.81, 9810, 1000):
            with self.subTest(g=g):
                s = Stream(CubeGestureRecognizer(), g=g)
                s.shake(n=12, amplitude=1.0)
                self.assertEqual([e['geste'] for e in s.events], ['secoue'])
                # Sustained shaking remains one episode.
                s.shake(n=24)
                self.assertEqual(len(s.events), 1)

    def test_single_knock_without_initial_rest_is_not_a_shake(self):
        for pattern in ((3, 0, -.5, 0), (0, 4, -2, 0, 0), (4, -3, 2, -1, .7, -.5)):
            for initial_rest in (False, True):
                s = Stream(CubeGestureRecognizer())
                if initial_rest:
                    s.rest()
                for x in pattern:
                    s.accel(x=x)
                s.rest(20)
                self.assertNotIn('secoue', [e['geste'] for e in s.events])

    def test_two_shakes_separated_by_a_pause_in_hand_without_initial_rest(self):
        for g in (1, 9.81, 9810, 1000):
            with self.subTest(g=g):
                r = CubeGestureRecognizer()
                s = Stream(r, g=g)
                s.shake(n=30)
                self.assertEqual(len(s.events), 1)
                # Slow hand drift: quiet variation, but not the inflated norm
                # inferred during the initial shake. No confirmed resting baseline.
                for i in range(30):
                    s.accel(x=.15 + .001 * i, z=.98)
                self.assertFalse(r._cubes[1].before)
                self.assertFalse(r._cubes[1].emitted)
                s.shake(n=30)
                self.assertEqual([e['geste'] for e in s.events], ['secoue', 'secoue'])

    def test_reduced_provisional_margins_accept_moderate_shake(self):
        s = Stream(CubeGestureRecognizer(gravity=1))
        s.rest()
        s.shake(n=8, amplitude=.7)
        self.assertEqual([e['geste'] for e in s.events], ['secoue'])

    def test_tap_debounce_and_cube_independence(self):
        r = CubeGestureRecognizer()
        self.assertEqual(len(r.feed('ObjectTapped', {'object_id': 1}, 0)), 1)
        self.assertEqual(r.feed('ObjectTapped', {'object_id': 1}, .8), [])
        self.assertEqual(r.feed('ObjectTapped', {'object_id': 1}, 1.1), [])
        self.assertEqual(len(r.feed('ObjectTapped', {'object_id': 2}, 1.1)), 1)
        event = r.feed('ObjectTapped', {'object_id': 1}, 2.2)[0]
        self.assertEqual(event, {'geste': 'tape', 'cube': 1, 'confiance': .95, 'at': 2.2})

    def test_shake_refractory_and_one_event_per_episode(self):
        r = CubeGestureRecognizer(gravity=1)
        s = Stream(r)
        s.rest()
        s.shake(12)
        s.rest(5)
        s.shake(12)
        self.assertEqual(len(s.events), 1)
        s.rest(40)
        s.shake(40)
        self.assertEqual([e['geste'] for e in s.events], ['secoue', 'secoue'])
        self.assertTrue(all(0 <= e['confiance'] <= 1 for e in s.events))

    def test_no_shake_for_tap_or_ordinary_handling(self):
        for pattern in ('tap', 'slide', 'lift', 'turn', 'weak', 'few_reversals', 'drop'):
            with self.subTest(pattern=pattern):
                s = Stream(CubeGestureRecognizer(gravity=1))
                s.rest()
                if pattern == 'tap':
                    s.event('ObjectTapped')
                    s.accel(x=3)
                elif pattern == 'drop':
                    s.accel(z=.05)
                    s.accel(z=3)
                elif pattern == 'turn':
                    for i in range(20):
                        s.accel(x=math.sin(i/19*math.pi), z=math.cos(i/19*math.pi))
                elif pattern == 'weak':
                    s.shake(amplitude=.6)
                elif pattern == 'few_reversals':
                    s.shake(n=4)
                else:
                    for i in range(20):
                        v = .6*math.sin(i/19*2*math.pi)
                        s.accel(x=v if pattern == 'slide' else 0, z=1+v if pattern == 'lift' else 1)
                s.rest(up=-1 if pattern == 'turn' else 1)
                self.assertNotIn('secoue', [e['geste'] for e in s.events])

    def test_units_and_gravity_inference(self):
        for g, unit in ((1, 'g'), (9.81, 'm/s²'), (9810, 'mm/s²'), (1000, 'mg')):
            with self.subTest(g=g):
                r = CubeGestureRecognizer()
                s = Stream(r, g=g)
                s.rest()
                self.assertEqual(r.unit(1), unit)
                s.shake()
                self.assertEqual([e['geste'] for e in s.events], ['secoue'])
        self.assertIsNone(r.unit(99))

    def test_validated_report_enables_inertial_gestures(self):
        with tempfile.TemporaryDirectory() as directory:
            path = report_file(directory, ('souleve', 'glisse', 'retourne', 'lache', 'secoue'))
            for label in ('souleve', 'glisse', 'lache', 'retourne'):
                with self.subTest(label=label):
                    r = CubeGestureRecognizer(gravity=1, thresholds_file=path)
                    self.assertEqual(r.params, PARAMS)
                    self.assertEqual(r.validation[label], 'validated')
                    s = Stream(r)
                    s.rest()
                    if label == 'souleve':
                        s.accel(z=1.5)
                    elif label == 'glisse':
                        s.accel(x=.5)
                    elif label == 'lache':
                        s.accel(z=.05)
                        s.accel(z=3)
                    else:
                        s.accel(x=.5, z=.5)
                    s.rest(up=-1 if label == 'retourne' else 1)
                    self.assertEqual([e['geste'] for e in s.events], [label])

    def test_classifier_specific_validation_and_face_refractory(self):
        with tempfile.TemporaryDirectory() as directory:
            path = report_file(directory, ('retourne',), source='evenements')
            r = CubeGestureRecognizer(thresholds_file=path)
            r.feed('ObjectMoved', {'object_id': 1, 'axis_of_accel': 'ZPositive'}, 0)
            result = r.feed('ObjectUpAxisChanged', {'object_id': 1, 'axis': 'ZNegative'}, .1)
            self.assertEqual(result[0]['geste'], 'retourne')
            self.assertEqual(r.feed('ObjectUpAxisChanged', {'object_id': 1, 'axis': 'ZPositive'}, .2), [])
            self.assertEqual(r.feed('ObjectUpAxisChanged', {'object_id': 1, 'axis': 'UnknownAxis'}, 1.3), [])
            self.assertEqual(len(r.feed('ObjectUpAxisChanged', {'object_id': 1, 'axis': 'ZNegative'}, 1.4)), 1)
            s = Stream(r, cube=2)
            s.rest()
            s.accel(x=.5, z=.5)
            s.rest(up=-1)
            self.assertEqual(s.events, [])

    def test_unvalidated_or_invalid_reports(self):
        with tempfile.TemporaryDirectory() as directory:
            path = report_file(directory)
            r = CubeGestureRecognizer(thresholds_file=path)
            self.assertEqual(r.enabled, ENABLED)
            for document in (PARAMS, {'parametres': {**PARAMS, 'secoue_ecart': -1}},
                             {'parametres': {**PARAMS, 'repos_echantillons': 1.5}}):
                path.write_text(json.dumps(document), encoding='utf-8')
                with self.assertRaises(ValueError):
                    CubeGestureRecognizer(thresholds_file=path)

    def test_bounded_memory_during_long_motion_and_many_cubes(self):
        r = CubeGestureRecognizer(gravity=1, max_cubes=3)
        s = Stream(r)
        s.rest(200)
        s.shake(400)
        state = r._cubes[1]
        for buffer in (state.before, state.rest, state.motion, state.norms):
            self.assertLessEqual(len(buffer), MAX_SAMPLES)
        self.assertEqual(len(s.events), 1)
        for cube in range(10):
            r.feed('ObjectTapped', {'object_id': cube}, 100)
        self.assertEqual(len(r._cubes), 3)
        self.assertEqual(set(r._cubes), {7, 8, 9})

    def test_gap_backwards_and_invalid_samples_do_not_form_shake(self):
        r = CubeGestureRecognizer(gravity=1)
        s = Stream(r)
        s.rest()
        s.shake(4)
        s.t += 10
        s.shake(4)
        self.assertEqual(s.events, [])
        self.assertEqual(r.feed('ObjectAccel', {'object_id': 1, 'accel_x': float('nan')}, s.t), [])
        self.assertEqual(r.feed('ObjectTapped', {'object_id': 1}, 0), [])
        self.assertEqual(r.feed('ObjectTapped', {}, s.t), [])
        self.assertEqual(r.feed('ObjectTapped', {'object_id': 1}, float('inf')), [])
        # Active acceleration cannot establish gravity or recognise a shake.
        for i in range(20):
            self.assertEqual(r.feed('ObjectMoved', {'object_id': 2, 'active_accel_x': (-1)**i*4}, i*.03), [])
        self.assertFalse(r._cubes[2].before)


if __name__ == '__main__':
    unittest.main()
