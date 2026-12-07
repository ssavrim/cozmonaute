"""Synthetic body discovery only; these tests do not validate physical thresholds."""
import copy
import json
import math
import unittest

import numpy as np

from cozmonaute.apprentissage import (
    BODY_SAMPLES_TO_CALIBRATE, BODY_WHEEL_MAX_MM, BODY_WHEEL_SPEED_MM_S,
    HEAD_BOUNDS_DEG, HEAD_RATE_DEG_S, HEAD_STEP_DEG, LIFT_BOUNDS,
    LIFT_RATE_S, LIFT_STEP, MAX_SESSION_TRIALS, MAX_TRIAL_DURATION_S,
    REQUIRED_CLEARANCE_MM, BodyLearner, BodyObservation, BodyTrial, BudgetExceeded, CubeObservation,
    LearningSession, LearningState,
)


class BodyLearningTests(unittest.TestCase):
    def test_identity_without_data(self):
        body = BodyLearner()
        for actuator in ('head', 'lift', 'wheels'):
            self.assertEqual(body.predict(actuator, 12.), 12.)
            model = body.model(actuator)
            self.assertFalse(model['calibre'])
            self.assertIsNone(model['depuis'])
            self.assertIsNone(model['erreur_ajustement_mediane'])

    def test_discovery_head_lift_before_wheels_and_known_floor_required(self):
        body = BodyLearner()
        kinds = []
        for i in range(8):
            trial = body.plan(known_floor=False)
            self.assertEqual(trial, body.plan(known_floor=False))
            self.assertIn(trial.actuator, ('head', 'lift'))
            kinds.append(trial.actuator)
            if trial.actuator == 'head':
                self.assertLessEqual(abs(trial.target - trial.start), HEAD_STEP_DEG)
                self.assertLessEqual(trial.speed, HEAD_RATE_DEG_S)
                observation = BodyObservation(head_deg=.86 * trial.target + .4)
            else:
                self.assertLessEqual(abs(trial.target - trial.start), LIFT_STEP + 1e-9)
                self.assertLessEqual(trial.speed, LIFT_RATE_S + 1e-9)
                observation = BodyObservation(lift_height=.9 * trial.target + .02)
            body.observe(trial, observation, at=i)
        self.assertEqual(kinds, ['head', 'lift'] * 4)
        self.assertIsNone(body.plan(known_floor=False))
        for i in range(4):
            trial = body.plan(known_floor=True)
            self.assertEqual(trial.actuator, 'wheels')
            self.assertLessEqual(trial.target, BODY_WHEEL_MAX_MM)
            self.assertLessEqual(trial.speed, BODY_WHEEL_SPEED_MM_S)
            body.observe(trial, BodyObservation(odometry_mm=.7 * trial.target + 1), at=8 + i)
        self.assertIsNone(body.plan(known_floor=True))
        for actuator, gain, offset, target in (('head', .86, .4, 3.), ('lift', .9, .02, .4),
                                                ('wheels', .7, 1., 25.)):
            model = body.model(actuator)
            self.assertTrue(model['calibre'])
            self.assertEqual(model['essais'], BODY_SAMPLES_TO_CALIBRATE)
            self.assertAlmostEqual(model['gain'], gain)
            self.assertAlmostEqual(model['offset'], offset)
            learned_error = abs(body.predict(actuator, target) - (gain * target + offset))
            self.assertLess(learned_error, abs(target - (gain * target + offset)))
            self.assertLess(model['erreur_ajustement_mediane'], 1e-10)

    def test_camera_expected_observed_gain_and_offset(self):
        body = BodyLearner()
        for i, head in enumerate((-6., -3., 3., 6.)):
            body.observe(BodyTrial('head', 0., head, 1.5),
                         BodyObservation(head_deg=.8 * head + 1,
                                         expected_camera_shift_px=(head, -head),
                                         camera_shift_px=(2 * head + 3, -3 * head - 4)), at=i)
        model = body.model('head')
        self.assertAlmostEqual(model['camera'][0]['gain'], 2.)
        self.assertAlmostEqual(model['camera'][0]['offset'], 3.)
        self.assertAlmostEqual(model['camera'][1]['gain'], 3.)
        self.assertAlmostEqual(model['camera'][1]['offset'], -4.)
        self.assertGreater(model['erreur_prediction_mediane'], model['erreur_ajustement_mediane'])
        self.assertEqual(model['depuis'], 3.)

    def test_constant_input_does_not_claim_identifiable_gain(self):
        body = BodyLearner()
        for i in range(5):
            body.observe(BodyTrial('head', 0, 3, 1), BodyObservation(head_deg=4), at=i)
        self.assertFalse(body.model('head')['calibre'])
        self.assertEqual(body.model('head')['gain'], 1.)
        self.assertEqual(body.model('head')['offset'], 1.)

    def test_stalled_actuators_never_calibrate_or_appear_known_in_progress(self):
        state = LearningState()
        for i in range(12):
            trial = state.body.plan(known_floor=True)
            observation = {'head': BodyObservation(head_deg=0),
                           'lift': BodyObservation(lift_height=.3),
                           'wheels': BodyObservation(odometry_mm=0)}[trial.actuator]
            state.body.observe(trial, observation, at=i)
        for model in state.progress()['corps'].values():
            self.assertFalse(model['calibre'])
            self.assertIsNone(model['depuis'])
            self.assertIn('does not vary enough', model['raison'])
            self.assertLess(model['erreur_ajustement_mediane'], 1e-10)

    def test_implausible_gains_and_tiny_observed_spread_are_not_calibrated(self):
        for gain in (-1., .1, 3.):
            body = BodyLearner()
            for i, target in enumerate((-6., -3., 3., 6.)):
                body.observe(BodyTrial('head', 0, target, 1.5),
                             BodyObservation(head_deg=gain * target), at=i)
            self.assertFalse(body.model('head')['calibre'])
            self.assertIn('gain', body.model('head')['raison'])
        body = BodyLearner()
        for i in range(4):
            target = .001 * i
            body.observe(BodyTrial('head', 0, target, 1), BodyObservation(head_deg=target), at=i)
        self.assertAlmostEqual(body.model('head')['gain'], 1.)
        self.assertFalse(body.model('head')['calibre'])
        self.assertIn('does not vary enough', body.model('head')['raison'])

    def test_bounds_at_all_body_start_positions(self):
        for head in HEAD_BOUNDS_DEG:
            for lift in LIFT_BOUNDS:
                body = BodyLearner()
                for i in range(8):
                    trial = body.plan(head_deg=head, lift_height=lift)
                    obs = (BodyObservation(head_deg=trial.target) if trial.actuator == 'head'
                           else BodyObservation(lift_height=trial.target))
                    body.observe(trial, obs, at=i)
                    self.assertGreater(trial.duration_s, 0)
                    self.assertLessEqual(trial.duration_s, MAX_TRIAL_DURATION_S)

    def test_bad_data_rejected_without_mutation(self):
        body = BodyLearner()
        trial = body.plan()
        with self.assertRaises(ValueError):
            body.observe(trial, BodyObservation(lift_height=.3), at=0)
        self.assertEqual(body.model('head')['essais'], 0)
        for fields in ({'head_deg': math.nan}, {'lift_height': 1.1}, {'odometry_mm': -1},
                       {'camera_shift_px': (1., 2.)}, {'camera_shift_px': (1., math.inf),
                                                      'expected_camera_shift_px': (1., 2.)}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                BodyObservation(**fields)
        body.observe(trial, BodyObservation(head_deg=trial.target), at=10)
        with self.assertRaises(ValueError):
            body.observe(trial, BodyObservation(head_deg=trial.target), at=9)
        self.assertEqual(body.model('head')['essais'], 1)
        self.assertIsNone(body.plan(stopped=True, head_deg=math.nan))

    def test_unsafe_body_commands_rejected(self):
        for args in (('head', 0, 20, 3), ('head', 0, 5, .1), ('head', -11, -5, 2),
                     ('lift', .3, .5, 3), ('lift', .3, .4, .1), ('lift', .1, .2, 2),
                     ('wheels', 0, 31, 3), ('wheels', 0, 20, 1), ('wheels', 1, 15, 2),
                     ('head', 0, 2, 0), ('head', 0, 2, 4), ('unknown', 0, 1, 1)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                BodyTrial(*args)


class BudgetTests(unittest.TestCase):
    WHEELS = BodyTrial('wheels', 0., 15., 1.)

    def test_twentieth_active_trial_can_finish_then_all_origins_exhausted(self):
        session = LearningSession(100.)
        for i in range(MAX_SESSION_TRIALS):
            trial = BodyTrial('head', 0., 2., 1.) if i % 2 else self.WHEELS
            now = 100. + 2 * i
            session.begin(trial, now=now, known_floor=True, clearance_mm=150.)
            self.assertTrue(session.motion_allowed(now + .5))
            self.assertFalse(session.motion_allowed(now + 1.))
            self.assertFalse(session.motion_allowed(now + .1, stopped=True))
            session.finish(now=now + 1.)
        self.assertEqual(session.snapshot(140.)['essais_restants'], 0)
        with self.assertRaises(BudgetExceeded):
            session.begin(BodyTrial('lift', .3, .35, 1), now=140.)
        self.assertIn('20 trials', session.snapshot(140.)['raison'])

    def test_time_cap_is_session_wall_time_and_gate_renewal_deadline(self):
        session = LearningSession(10.)
        trial = self.WHEELS
        with self.assertRaises(BudgetExceeded):
            session.begin(trial, now=609.5, known_floor=True, clearance_mm=150)
        self.assertEqual(session.snapshot(609.5)['essais'], 0)
        session.begin(trial, now=609., known_floor=True, clearance_mm=150)
        self.assertTrue(session.motion_allowed(609.9))
        self.assertFalse(session.motion_allowed(610.))
        session.finish(now=610.)
        self.assertIn('10 minutes', session.snapshot(610.)['raison'])
        self.assertEqual(session.snapshot(611.)['secondes_restantes'], 0.)

    def test_known_floor_clearance_stop_and_active_trial_are_enforced(self):
        session = LearningSession(0)
        for floor, clearance in ((False, 200), (True, 149), (1, 200)):
            with self.assertRaises(BudgetExceeded):
                session.begin(self.WHEELS, now=0, known_floor=floor, clearance_mm=clearance)
        with self.assertRaises(BudgetExceeded):
            session.begin(BodyTrial('head', 0, 2, 1), now=0, stopped=True)
        with self.assertRaises(ValueError):
            session.begin(object(), now=0)
        self.assertEqual(session.snapshot(0)['essais'], 0)
        session.begin(BodyTrial('head', 0, 2, 1), now=0)
        with self.assertRaises(BudgetExceeded):
            session.begin(BodyTrial('lift', .3, .35, 1), now=.1)
        session.finish(now=.1)  # Aborted trials are not refunded.
        self.assertEqual(session.snapshot(.1)['essais'], 1)
        with self.assertRaises(ValueError):
            session.begin(BodyTrial('head', 0, 2, 1), now=0)
        self.assertFalse(session.motion_allowed(.1))

    def test_expired_reservation_recovers_without_refunding_trial(self):
        session = LearningSession(0)
        trial = BodyTrial('head', 0, 2, 1)
        for i in range(MAX_SESSION_TRIALS):
            session.begin(trial, now=float(i))
            self.assertTrue(session.motion_allowed(i + .5))
            self.assertFalse(session.motion_allowed(i + 1.))
            self.assertEqual(session.snapshot(i + 1.)['essais'], i + 1)
        with self.assertRaisesRegex(BudgetExceeded, '20 trials'):
            session.begin(trial, now=20.)

    def test_provisional_clearance_boundary(self):
        session = LearningSession(0)
        with self.assertRaises(BudgetExceeded):
            session.begin(self.WHEELS, now=0, known_floor=True, clearance_mm=REQUIRED_CLEARANCE_MM - .001)
        session.begin(self.WHEELS, now=0, known_floor=True, clearance_mm=REQUIRED_CLEARANCE_MM)
        self.assertEqual(session.snapshot(0)['essais'], 1)


class CubeObservationTests(unittest.TestCase):
    def test_camera_positions_are_finite_labelled_and_dated(self):
        seen = CubeObservation((np.int64(200), 20., 22.), 'table-1', 'LIGHTCUBE1', np.int64(3))
        self.assertEqual(seen.position_mm, (200., 20., 22.))
        for bad in (((math.nan, 0, 0), 'f', 'c', 0), ((0, 0), 'f', 'c', 0), ((0, 0, 0), '', 'c', 0),
                    ((0, 0, 0), 'f', 'c', -1)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                CubeObservation(*bad)


class StateAndProgressTests(unittest.TestCase):
    def make_state(self):
        state = LearningState()
        for i in range(12):
            trial = state.body.plan(known_floor=True)
            obs = {'head': BodyObservation(head_deg=trial.target),
                   'lift': BodyObservation(lift_height=.3),
                   'wheels': BodyObservation(odometry_mm=20)}[trial.actuator]
            state.body.observe(trial, obs, at=i)
        return state

    def test_round_trip_versioned_json_preserves_predictions_and_progress(self):
        state = self.make_state()
        packed = json.dumps(state.to_dict(), allow_nan=False)
        restored = LearningState.from_dict(json.loads(packed))
        self.assertEqual(restored.to_dict(), state.to_dict())
        self.assertEqual(restored.progress(), state.progress())
        self.assertEqual(restored.body.predict('head', 3.), state.body.predict('head', 3.))
        self.assertEqual(restored.body.plan(known_floor=True), state.body.plan(known_floor=True))

    def test_older_states_with_other_histories_keep_their_body_evidence(self):
        state = self.make_state().to_dict()
        state['push'] = {'learning': [], 'tests': [], 'evaluation_at': None, 'evidence': 'hors ligne'}
        self.assertEqual(LearningState.from_dict(state).to_dict(), self.make_state().to_dict())

    def test_numpy_real_inputs_export_as_plain_json_values(self):
        state = LearningState()
        state.body.observe(BodyTrial('head', np.int64(0), np.float32(3), np.int64(1)),
                           BodyObservation(head_deg=np.float32(3)), at=np.int64(0))
        json.dumps(state.to_dict(), allow_nan=False)
        for invalid in (np.complex128(1 + 2j), True, np.bool_(True)):
            with self.assertRaises(ValueError):
                BodyTrial('head', invalid, 1, 1)

    def test_progress_has_since_and_error_without_claiming_physical_validation(self):
        progress = self.make_state().progress()
        self.assertEqual(set(progress), {'corps'})
        self.assertTrue(progress['corps']['head']['calibre'])
        for actuator in ('lift', 'wheels'):
            self.assertFalse(progress['corps'][actuator]['calibre'])
            self.assertIsNone(progress['corps'][actuator]['depuis'])
            self.assertIn('does not vary enough', progress['corps'][actuator]['raison'])
        self.assertEqual(progress['corps']['head']['depuis'], 6.)
        json.dumps(progress, allow_nan=False)

    def test_exported_data_and_progress_cannot_mutate_learned_state(self):
        state = self.make_state()
        before = state.to_dict()
        exported = state.to_dict()
        exported['body'][0]['trial']['target'] = 99
        progress = state.progress()
        progress['corps']['head']['camera'][0]['gain'] = 99
        self.assertEqual(state.to_dict(), before)

    def test_bad_serialized_data_rejected(self):
        good = LearningState().to_dict()
        cases = [None, [], {}, dict(good, version=2), dict(good, version=True), dict(good, body={}),
                 dict(good, body=[{}]), {'version': 1}]
        bad = copy.deepcopy(self.make_state().to_dict())
        bad['body'][0]['observation']['head_deg'] = math.nan
        cases.append(bad)
        too_long = copy.deepcopy(good)
        too_long['body'] = [None] * 1000
        cases.append(too_long)
        for bad in cases:
            with self.subTest(bad=str(bad)[:100]), self.assertRaises(ValueError):
                LearningState.from_dict(bad)


if __name__ == '__main__':
    unittest.main()
