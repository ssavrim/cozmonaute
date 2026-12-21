"""Bounded turtle recovery, without motors, sockets or original assets."""
import math
import unittest
from unittest.mock import Mock

from pycozmo.anim import PreprocessedClip
from pycozmo.protocol_encoder import AnimBody, AnimHead
from cozmonaute.protection import Motion, MotionGate
from cozmonaute.self_righting import SelfRighting, SELF_RIGHT_CLIP, SELF_RIGHT_MAX_S
from support.self_righting import turtle_clip


class SelfRightingPolicyTests(unittest.TestCase):
    def sample(self, controller, now, **overrides):
        values = dict(accel=[2000, 0, -9000], gyro=[0, 0, 0], pitch=math.pi,
                      permitted=True, wheels_still=True)
        values.update(overrides)
        return controller.update(now, **values)

    def test_requires_continuous_stillness_then_announces_before_attempt(self):
        controller = SelfRighting()
        for i in range(100):
            self.assertIsNone(self.sample(controller, i * .03))
        self.assertEqual(self.sample(controller, 3), 'announce')
        self.assertIsNone(self.sample(controller, 3.3))
        self.assertEqual(self.sample(controller, 3.42), None)  # gap resets stillness
        for i in range(1, 102):
            action = self.sample(controller, 3.42 + i * .03)
        self.assertEqual(controller.phase, 'announcing')
        for i in range(102, 116):
            action = self.sample(controller, 3.42 + i * .03)
        self.assertEqual(action, 'attempt')

    def test_held_gyro_and_acceleration_noise_never_qualify(self):
        for kind in ('gyro', 'accel', 'missing', 'pitch'):
            controller = SelfRighting()
            for i in range(1000):
                overrides = {'gyro': [.2 if i % 4 == 0 else 0, 0, 0]} if kind == 'gyro' else (
                    {'accel': [2000 + (200 if i % 2 else -200), 0, -9000]} if kind == 'accel' else
                    {'gyro': None} if kind == 'missing' else {'pitch': .2})
                self.assertIsNone(self.sample(controller, i * .03, **overrides), kind)

    def test_upright_uses_three_distinct_samples_then_cancels(self):
        controller = SelfRighting()
        controller.started()
        self.assertIsNone(self.sample(controller, 0, accel=[0, 0, 8000]))
        self.assertIsNone(self.sample(controller, 0, accel=[0, 0, 8000]))
        self.assertIsNone(self.sample(controller, .03, accel=[0, 0, 8000]))
        self.assertEqual(self.sample(controller, .06, accel=[0, 0, 8000]), 'cancel')
        self.assertEqual(controller.attempts, 0)

    def test_interrupted_before_any_attempt_tries_after_lying_still(self):
        controller = SelfRighting()
        controller.interrupt()
        self.assertEqual(controller.phase, 'help')
        for i in range(190):                       # about 5.7 s of stillness: not enough yet
            self.assertIsNone(self.sample(controller, i * .03))
        self.assertEqual(controller.phase, 'help')
        actions = [self.sample(controller, i * .03) for i in range(190, 260)]
        self.assertIn('announce', actions, 'lying still for 6 s earns a new announcement and attempt')
        # Being handled in between starts the wait again.
        controller = SelfRighting()
        controller.interrupt()
        for i in range(150):
            self.sample(controller, i * .03)
        self.sample(controller, 4.6, gyro=[.5, 0, 0])
        for i in range(1, 150):
            self.assertIsNone(self.sample(controller, 4.6 + i * .03))
        self.assertEqual(controller.phase, 'help')

    def test_two_failures_help_and_no_retry_before_upright(self):
        controller = SelfRighting()
        controller.started()
        self.assertIsNone(controller.finished())
        controller.started()
        self.assertEqual(controller.finished(), 'help')
        for i in range(300):
            self.assertIsNone(self.sample(controller, i * .03))
        self.assertEqual(controller.attempts, 2)
        for i in range(3):
            self.sample(controller, 9.03 + i * .03, accel=[0, 0, 10000])
        self.assertEqual(controller.attempts, 0)


class SelfRightingGateTests(unittest.TestCase):
    def setUp(self):
        self.now = 10
        self.state = dict(connected=True, state_at=self.now, falling=False,
                          picked_up=True, upside_down=True, cliff=True,
                          self_right_permitted=True, battery_critical=False, companion_wheels=True)
        self.client = Mock()
        self.gate = MotionGate(self.client, state=lambda: self.state, clock=lambda: self.now,
                               migration=True)
        self.clip = self.gate.prepare_self_right_clip(SELF_RIGHT_CLIP, turtle_clip())

    def test_the_real_clip_length_is_accepted_and_longer_ones_are_not(self):
        # Measured on the original clip: 12.54 s long, wheels rolling from 6.9 s on.
        real = PreprocessedClip({6864: [AnimBody(speed=200, curvature_radius_mm=32767)],
                                 12540: [AnimBody(speed=0, curvature_radius_mm=32767)]})
        self.assertIs(self.gate.prepare_self_right_clip(SELF_RIGHT_CLIP, real), real)
        too_long = PreprocessedClip({6864: [AnimBody(speed=200, curvature_radius_mm=32767)],
                                     SELF_RIGHT_MAX_S * 1000 + 1: [AnimBody(speed=0, curvature_radius_mm=32767)]})
        with self.assertRaises(ValueError):
            self.gate.prepare_self_right_clip(SELF_RIGHT_CLIP, too_long)

    def test_only_prepared_original_clip_gets_exception(self):
        for move in (Motion(left=20, right=20), Motion('head', value=.1),
                     Motion('animation', value=turtle_clip())):
            self.assertFalse(self.gate.request('redressement', move))
        self.assertEqual(self.gate.request('compagnon', Motion('animation', value=self.clip)).code, 'body_unsafe')
        lease = self.gate.play_clip('redressement', self.client, self.clip)
        self.assertTrue(lease)
        self.assertFalse(lease.migration)
        self.client.play_anim_ppclip.assert_called_once_with(self.clip, supervised=True)
        self.now += .7
        self.state['state_at'] = self.now
        self.gate.tick()
        self.assertTrue(lease.active)  # fixed clip deadline, not the wheel lease
        self.now = lease.deadline_at
        self.state['state_at'] = self.now
        self.gate.tick()
        self.assertFalse(lease.active)
        self.client.cancel_anim.assert_called()
        self.client.stop_all_motors.assert_called()

    def test_refusals_and_independent_monitor_revoke(self):
        for key, value in (('connected', False), ('falling', True), ('battery_critical', True),
                           ('self_right_permitted', False), ('state_at', 9), ('companion_wheels', False)):
            with self.subTest(key=key):
                original = self.state[key]
                self.state[key] = value
                self.assertFalse(self.gate.play_clip('redressement', self.client, self.clip))
                self.state[key] = original
                lease = self.gate.play_clip('redressement', self.client, self.clip)
                self.assertTrue(lease)
                self.state[key] = value
                self.gate.tick()
                self.assertFalse(lease.active)
                self.state[key] = original
        lease = self.gate.play_clip('redressement', self.client, self.clip)
        self.gate.stop()
        self.assertFalse(lease.active)
        self.assertFalse(self.gate.play_clip('redressement', self.client, self.clip))

    def test_other_names_missing_treads_and_unbounded_clips_refused(self):
        for name in ('anim_reacttocliff_turtleroll_01', 'anim_reacttocliff_turtleroll_03', 'other'):
            with self.assertRaises(ValueError):
                self.gate.prepare_self_right_clip(name, turtle_clip())
        with self.assertRaises(ValueError):
            self.gate.prepare_self_right_clip(SELF_RIGHT_CLIP, PreprocessedClip({0: [AnimHead()]}))
        with self.assertRaises(ValueError):
            self.gate.prepare_self_right_clip(SELF_RIGHT_CLIP, turtle_clip(SELF_RIGHT_MAX_S * 1000))

    def test_missing_wheel_consent_refuses_the_exception(self):
        del self.state['companion_wheels']
        self.assertEqual(self.gate.play_clip('redressement', self.client, self.clip).code,
                         'wheels_disabled')


class StillGyroCalibrationTests(unittest.TestCase):
    def test_measured_on_back_gyro_noise_still_qualifies(self):
        # Real robot, lying still on his back, 2026-12-18: gyro noise to 0.087.
        controller = SelfRighting()
        actions = []
        for i in range(140):
            gyro = [.11 if i % 3 == 0 else .015, .02, 0]
            actions.append(controller.update(i * .03, accel=[2951, 372, -8735],
                                             gyro=gyro, pitch=2.902, permitted=True))
        self.assertIn('announce', actions)

    def test_above_calibrated_gyro_never_qualifies(self):
        controller = SelfRighting()
        for i in range(300):
            self.assertIsNone(controller.update(i * .03, accel=[2951, 372, -8735],
                                                gyro=[.13, 0, 0], pitch=2.902, permitted=True))
