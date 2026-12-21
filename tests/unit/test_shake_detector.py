"""Synthetic body IMU scenarios and session latency/safety checks without sockets."""
import unittest

from cozmonaute.shake_detector import ShakeDetector
from support.shake import head_track


# Deterministic IMU scenarios replace hardware recordings in the lean tree.
class DetectorTests(unittest.TestCase):

    def test_gyro_or_acceleration_can_trigger(self):
        for accel, gyro in (((0, 0, 9810), (4, 0, 0)), ((20000, 0, 9810), (0, 0, 0))):
            detector = ShakeDetector()
            detector.update(0, (0, 0, 9810), (0, 0, 0))
            self.assertTrue(any(detector.update(.03 * i, accel, gyro) for i in range(1, 25)))

    def test_three_samples_one_event_per_burst_and_quiet_rearm(self):
        detector = ShakeDetector()
        detector.update(0, (0, 0, 9810), (0, 0, 0))
        # Large enough to cross the window threshold at the first sample.
        self.assertFalse(detector.update(.03, (30000, 0, 9810), (4, 0, 0)))
        self.assertFalse(detector.update(.06, (-30000, 0, 9810), (4, 0, 0)))
        self.assertTrue(detector.update(.09, (30000, 0, 9810), (4, 0, 0)))
        for i in range(4, 100):
            self.assertFalse(detector.update(i * .03, ((-1)**i * 30000, 0, 9810), (4, 0, 0)))
        for i in range(100, 180):
            self.assertFalse(detector.update(i * .03, (0, 0, 9810), (0, 0, 0)))
        events = [detector.update(i * .03, ((-1)**i * 30000, 0, 9810), (4, 0, 0))
                  for i in range(180, 190)]
        self.assertEqual(sum(events), 1)

    def test_gravity_follows_a_new_quiet_orientation(self):
        d = ShakeDetector()
        for i in range(10):
            d.update(i * .03, (0, 0, 9810), (0, 0, 0))
        for i in range(10, 200):
            self.assertFalse(d.update(i * .03, (9810, 0, 0), (0, 0, 0)))
        self.assertAlmostEqual(d.gravity[0], 9810, delta=1)
        self.assertAlmostEqual(d.gravity[2], 0, delta=1)

    def test_first_sample_spike_recovers_then_detects_another_shake(self):
        d = ShakeDetector()
        d.update(0, (0, 0, 18000), (4, 0, 0))
        self.assertIsNone(d.gravity)
        for i in range(1, 50):
            self.assertFalse(d.update(i * .03, (0, 0, 9810), (0, 0, 0)))
        self.assertAlmostEqual(d.gravity_norm, 9810, delta=1)
        # A gyro pulse at rest must not combine with the initial spike.
        for i in range(50, 60):
            self.assertFalse(d.update(i * .03, (0, 0, 9810), (1.3, 0, 0)))
        self.assertEqual(sum(d.update(i * .03, ((-1)**i * 30000, 0, 9810), (4, 0, 0))
                             for i in range(60, 85)), 1)
        for i in range(85, 165):
            self.assertFalse(d.update(i * .03, (9810, 0, 0), (0, 0, 0)))
        self.assertFalse(d.latched)
        self.assertEqual(sum(d.update(i * .03, (9810, 0, (-1)**i * 30000), (4, 0, 0))
                             for i in range(165, 190)), 1)

    def test_gap_discards_gravity_and_accepts_a_new_orientation(self):
        d = ShakeDetector()
        d.update(0, (0, 0, 9810), (0, 0, 0))
        self.assertFalse(d.update(2, (9810, 0, 0), (0, 0, 0)))
        self.assertEqual(d.gravity, (9810, 0, 0))
        for i in range(1, 30):
            self.assertFalse(d.update(2 + .03 * i, (9810, 0, 0), (1.3, 0, 0)))

    def test_gaps_invalid_and_own_motion_reset_history(self):
        for reset in ('gap', 'invalid', 'own_motion'):
            with self.subTest(reset=reset):
                d = ShakeDetector()
                d.update(0, (0, 0, 9810), (0, 0, 0))
                d.update(.03, (30000, 0, 9810), (4, 0, 0))
                d.update(.06, (-30000, 0, 9810), (4, 0, 0))
                if reset == 'invalid':
                    d.update(.07, (float('nan'), 0, 0), (4, 0, 0))
                elif reset == 'own_motion':
                    d.update(.07, (0, 0, 9810), (4, 0, 0), own_motion=True)
                now = 2 if reset == 'gap' else .09
                self.assertFalse(d.update(now, (30000, 0, 9810), (4, 0, 0)))
                self.assertFalse(d.update(now, (-30000, 0, 9810), (4, 0, 0)))

    def test_excluded_motion_and_gaps_preserve_burst_latch_and_refractory(self):
        for interruption in ('own_motion', 'gap', 'invalid'):
            with self.subTest(interruption=interruption):
                d = ShakeDetector()
                d.update(0, (0, 0, 9810), (0, 0, 0))
                for i in range(1, 4):
                    detected = d.update(i * .03, ((-1)**i * 30000, 0, 9810), (4, 0, 0))
                self.assertTrue(detected)
                last_shake = d.last_shake
                if interruption == 'own_motion':
                    d.update(.12, (0, 0, 9810), (0, 0, 0), own_motion=True)
                elif interruption == 'invalid':
                    d.update(.12, (float('nan'), 0, 0), (0, 0, 0))
                # Even past the refractory time, an unbroken burst stays latched.
                for i in range(100, 160):
                    self.assertFalse(d.update(i * .03, ((-1)**i * 30000, 0, 9810), (4, 0, 0)))
                self.assertEqual(d.last_shake, last_shake)
                self.assertTrue(d.latched)
                for i in range(160, 245):
                    d.update(i * .03, (0, 0, 9810), (0, 0, 0))
                self.assertFalse(d.latched)
                self.assertTrue(any(d.update(i * .03, ((-1)**i * 30000, 0, 9810), (4, 0, 0))
                                    for i in range(245, 255)))


class OwnHeadTrackTests(unittest.TestCase):
    """Regression: our own groggy head track must never start a shake episode."""

    def replay(self, rows, **flags):
        detector = ShakeDetector()
        detector.update(-.03, (0, 0, 9810), (0, 0, 0))
        return detector, [at for at, accel, gyro in rows
                          if detector.update(at, accel, gyro, own_motion=True, reaction_motion=True, **flags)]

    def test_head_pitch_track_is_not_a_shake(self):
        detector, onsets = self.replay(head_track())
        self.assertEqual(onsets, [])
        self.assertFalse(detector.still_shaking)
        self.assertFalse(detector.shaking_now)

    def test_same_energy_off_the_pitch_axis_or_held_still_counts(self):
        # Control: the signal is strong enough to start an episode once the
        # rotation is outside head pitch, or a person holds the robot.
        self.assertTrue(self.replay(head_track(axis=0))[1])
        self.assertTrue(self.replay(head_track(), held=True)[1])


class RearmTests(unittest.TestCase):
    def test_a_new_shake_counts_after_the_episode_even_without_perfect_calm(self):
        detector, onsets = ShakeDetector(), []
        for i in range(600):
            at = round(i * .03, 3)
            shaking = 1 <= at < 3 or 8 <= at < 14
            recovery = 3 <= at < 7
            if detector.update(at, ((-1)**i * 18000 if shaking else 0, 0, 9810),
                               (5 if shaking else 0, 0, 0), own_motion=recovery,
                               reaction_motion=recovery):
                onsets.append(at)
        self.assertEqual(len(onsets), 2)
        self.assertTrue(1 <= onsets[0] <= 1.3)
        self.assertTrue(8 <= onsets[1] <= 8.3)


if __name__ == '__main__':
    unittest.main()
