"""Orientation from the head IMU and reaction choice from the local trigger map."""
import json
import random
import tempfile
import unittest
from pathlib import Path

from cozmonaute.pycozmo_ext.anim_library import AnimationLibrary
from cozmonaute.reactions import ImpactDetector, REACTIONS, TapDetector, TriggerLibrary, body_gravity, choose, orientation


class OrientationTests(unittest.TestCase):
    def test_measured_flat_readings_are_upright_at_any_head_angle(self):
        # Robot flat on a desk (2026-11-13): (head °, accel in the head, mm/s²).
        for head, accel in ((-24.5, (-4348, 263, 9429)), (-0.4, (-460, 195, 10331)), (29.9, (4610, 216, 9139))):
            x, _, z = body_gravity(accel, head)
            self.assertLess(abs(x), 700)
            self.assertGreater(z, 9500)
            self.assertEqual(orientation(accel, head, -0.01), 'upright')

    def test_flips_sides_and_pitch(self):
        self.assertEqual(orientation((0, 0, -10000), 0, 0.0), 'upside_down')
        self.assertEqual(orientation((0, 9800, 300), 0, 0.0), 'on_left')
        self.assertEqual(orientation((0, -9800, 300), 0, 0.0), 'on_right')
        self.assertEqual(orientation((0, 0, 10000), 0, 1.4), 'on_back')
        self.assertEqual(orientation((0, 0, 10000), 0, -1.4), 'on_face')
        self.assertEqual(orientation(None, 0, None, 'on_left'), 'on_left')

    def test_hysteresis_on_a_tilted_surface(self):
        tilted = (0, 6500, 7300)           # ~42° roll: still upright when coming from upright
        self.assertEqual(orientation(tilted, 0, 0.0, 'upright'), 'upright')
        self.assertEqual(orientation(tilted, 0, 0.0, 'on_left'), 'on_left')


class ImpactTests(unittest.TestCase):
    def test_threshold_refractory_and_exclusions(self):
        detector = ImpactDetector()
        knock, zero = (0, 0, 13310), (0, 0, 0)
        self.assertFalse(detector.update(0, (0, 0, 13309), zero))
        self.assertFalse(detector.update(0, knock, (0, 0, 1.5)))
        for exclusion in ('held', 'falling', 'shaking', 'driving'):
            with self.subTest(exclusion=exclusion):
                self.assertFalse(detector.update(0, knock, zero, **{exclusion: True}))
        self.assertTrue(detector.update(0, knock, zero))
        self.assertFalse(detector.update(1.99, knock, zero))
        self.assertTrue(detector.update(2, (0, 0, 6310), zero))


class TapTests(unittest.TestCase):
    REST = ((-30, 230, 10360), (0.0, 0.0, 0.0))

    def feed(self, detector, samples, still=True):
        return [t for t, (accel, gyro) in samples if detector.update(t, accel, gyro, still)]

    def test_taps_at_rest_are_detected_once_each(self):
        rng = random.Random(3)
        samples = []
        for i in range(300):                                  # 10 s at 30 Hz
            t = i / 30
            accel = (-30 + rng.uniform(-20, 20), 230 + rng.uniform(-20, 20), 10360 + rng.uniform(-40, 40))
            gyro = (0.0, 0.0, 0.0)
            if 150 <= i <= 152:                               # a tap: short spin and jolt
                gyro, accel = (0.12, -0.05, 0.02), (400, 150, 9800)
            if i == 240:                                      # a tap seen only in the accelerometer
                accel = (-30, 230, 10900)
            samples.append((t, (accel, gyro)))
        self.assertEqual([round(t, 1) for t in self.feed(TapDetector(), samples)], [5.0, 8.0])

    def test_own_movements_are_ignored(self):
        detector = TapDetector()
        spin = ((-30, 230, 10360), (0.3, 0.0, 0.0))
        self.assertEqual(self.feed(detector, [(i / 30, spin) for i in range(60)], still=False), [])
        # Right after moving: settle first, then a real tap counts.
        self.assertEqual(self.feed(detector, [(2 + i / 30, self.REST) for i in range(10)]), [])
        self.assertEqual(self.feed(detector, [(2.4, spin)]), [])          # within the settle time
        self.assertEqual(self.feed(detector, [(3.0, spin)]), [3.0])


class TriggerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        assets = Path(self.tmp.name) / 'obb/assets/cozmo_resources/assets'
        (assets / 'animationGroupMaps').mkdir(parents=True)
        (assets / 'animationGroups/ReactToCliff').mkdir(parents=True)
        (assets / 'animationGroupMaps/AnimationTriggerMap.json').write_text(json.dumps({'Pairs': [
            {'CladEvent': 'ReactToPickup', 'AnimName': 'ag_pickup'},
            {'CladEvent': 'NothingToDoBoredIdle', 'AnimName': 'ag_look'}]}))
        common = {'Weight': 1.0, 'CooldownTime_Sec': 0, 'Mood': 'Default'}
        (assets / 'animationGroups/ReactToCliff/ag_pickup.json').write_text(json.dumps({'Animations': [
            {**common, 'Name': 'anim_pickup_01'},
            {**common, 'Name': 'anim_missing', 'Weight': 5.0}]}))
        (assets / 'animationGroups/ReactToCliff/ag_look.json').write_text(json.dumps({'Animations': [
            {**common, 'Name': 'anim_look_low', 'UseHeadAngle': True, 'HeadAngleMin_Deg': -25, 'HeadAngleMax_Deg': -10},
            {**common, 'Name': 'anim_look_high', 'UseHeadAngle': True, 'HeadAngleMin_Deg': 10, 'HeadAngleMax_Deg': 45}]}))
        # PyCozmo's library of the resources, in the layout of a manual catalog.
        animations = AnimationLibrary(assets.parent.parent)
        self.library = TriggerLibrary(animations, {'anim_pickup_01', 'anim_look_low', 'anim_look_high'},
                                      random.Random(0))

    def tearDown(self):
        self.tmp.cleanup()

    def test_trigger_resolves_to_an_available_clip(self):
        self.assertEqual(self.library.pick('ReactToPickup'), 'anim_pickup_01')   # missing clip ignored
        self.assertEqual(self.library.pick('NothingToDoBoredIdle', head_deg=-20), 'anim_look_low')
        self.assertEqual(self.library.pick('NothingToDoBoredIdle', head_deg=30), 'anim_look_high')
        self.assertIsNone(self.library.pick('Unknown'))

    def test_malformed_group_and_missing_library_give_no_clip(self):
        (Path(self.tmp.name) / 'obb/assets/cozmo_resources/assets/animationGroups/ReactToCliff/ag_look.json').write_text(
            json.dumps({'Animations': [{'Name': 'anim_look_low'}]}))     # no weight, cooldown or mood
        library = TriggerLibrary(AnimationLibrary(Path(self.tmp.name) / 'obb/assets'), {'anim_look_low', 'anim_pickup_01'})
        self.assertFalse(library.has('NothingToDoBoredIdle'))
        self.assertTrue(library.has('ReactToPickup'))
        self.assertFalse(TriggerLibrary(None, {'anim_pickup_01'}).has('ReactToPickup'))

    def test_choose_falls_back_to_our_expressions_and_phrases(self):
        self.assertEqual(choose('picked_up', self.library), ('anim_pickup_01', 'rea:curieux', None))
        name, fallback, phrase = choose('upside_down', self.library)
        self.assertIsNone(name)
        self.assertTrue(fallback.startswith('rea:') and phrase)
        self.assertEqual(choose('poked', None)[0], None)

    def test_every_situation_has_a_playable_fallback(self):
        from cozmonaute.sequences import ANIMATIONS
        for situation, reaction in REACTIONS.items():
            self.assertIn(reaction.fallback, ANIMATIONS, situation)


if __name__ == '__main__':
    unittest.main()


class BatteryPercentTests(unittest.TestCase):
    def test_curve_is_monotonic_and_bounded(self):
        from cozmonaute.reactions import battery_percent
        values = [battery_percent(3.3 + i / 100) for i in range(100)]
        self.assertEqual(values[0], 0)
        self.assertEqual(values[-1], 100)
        self.assertTrue(all(a <= b for a, b in zip(values, values[1:])))
        self.assertEqual(battery_percent(3.6), 10)             # the robot asks to recharge here
        self.assertEqual(battery_percent(3.95), 80)
        self.assertIsNone(battery_percent(None))
        self.assertIsNone(battery_percent(0))


class LyingHysteresisTests(unittest.TestCase):
    def test_a_lying_orientation_holds_while_its_axis_dominates(self):
        from cozmonaute.reactions import orientation
        g = 10300
        diagonal = (g * .6, g * .6, 0)        # between nose (x) and left side (y), head at 0
        self.assertEqual(orientation(diagonal, 0, None, 'on_left'), 'on_left')
        self.assertEqual(orientation(diagonal, 0, None, 'on_face'), 'on_face')
        self.assertEqual(orientation((0, 0, g), 0, None, 'on_left'), 'upright')
