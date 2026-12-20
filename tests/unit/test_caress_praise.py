"""Pure isolation and rate limiting; no sensor or motor side effects."""
import unittest
from cozmonaute.reactions import CaressPraise, gentle_touch, PROVISIONAL_CARESS_PRAISE_INTERVAL_S


class CaressPraiseTests(unittest.TestCase):
    def test_isolated_touch_waits_then_rewards_once(self):
        gate = CaressPraise()
        gate.touch(10, gentle=True)
        self.assertFalse(gate.step(12))
        self.assertTrue(gate.step(13.1))
        self.assertFalse(gate.step(14))

    def test_repeated_taps_never_praise(self):
        gate = CaressPraise()
        for now in (10, 11, 12, 14):
            gate.touch(now, gentle=True)
            self.assertFalse(gate.step(now))
        self.assertFalse(gate.step(20))

    def test_shake_activity_and_hard_contact_cancel(self):
        for reason in ('shake', 'game', 'program', 'motion', 'stop', 'sleep'):
            with self.subTest(reason=reason):
                gate = CaressPraise()
                gate.touch(10, gentle=True)
                self.assertFalse(gate.step(12, blocked=True))
                self.assertFalse(gate.step(20))
        gate.touch(30, gentle=False)
        self.assertFalse(gate.step(40))

    def test_praise_interval_and_quiet_after_activity(self):
        gate = CaressPraise()
        gate.touch(10, gentle=True)
        self.assertTrue(gate.step(14))
        gate.touch(20, gentle=True)
        self.assertFalse(gate.step(24))
        gate.touch(20 + PROVISIONAL_CARESS_PRAISE_INTERVAL_S, gentle=True)
        self.assertTrue(gate.step(24 + PROVISIONAL_CARESS_PRAISE_INTERVAL_S))
        gate.step(300, blocked=True)
        gate.touch(301, gentle=True)
        self.assertFalse(gate.step(305))


class GentleTouchTests(unittest.TestCase):
    def test_gentle_and_hard_samples(self):
        self.assertTrue(gentle_touch((0, 0, 11000), (.1, -.2, .4)))
        self.assertFalse(gentle_touch((0, 0, 15000), (0, 0, 0)))
        self.assertFalse(gentle_touch((0, 0, 9810), (0, .41, 0)))
        for accel, gyro in ((None, None), ((0, 0), (0, 0, 0)), ((0, 0, float('nan')), (0, 0, 0))):
            self.assertFalse(gentle_touch(accel, gyro))


