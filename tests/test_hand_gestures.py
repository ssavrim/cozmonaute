"""Synthetic landmark geometry; these checks do not validate camera accuracy."""

from dataclasses import dataclass
import json
import math
import unittest

import numpy as np

from cozmonaute.hand_gestures import (
    GestureClassifier, GestureTracker, HoldDebouncer, calibrated_radius,
    nearest_neighbor_radius, PROVISIONAL_GESTURE_HOLD_S,
    finger_extensions, gesture_features, normalize_hand, read_hand, static_gesture,
)


@dataclass
class Observation:
    """Stand-in for the separate detector's duck-typed observation."""

    points: object
    handedness: str
    score: float
    box: tuple
    captured_at: float


def hand(shape="open_palm", *, center=(0.5, 0.7), scale=0.1, angle=0.0,
         side="Right", noise=0.0, seed=0, at=0.0, score=0.99):
    """Generate an anatomical 21-point hand with controllable rigid transforms."""
    extended = {
        "open_palm": (True, True, True, True, True),
        "fist": (False, False, False, False, False),
        "thumb_up": (True, False, False, False, False),
        "index_up": (False, True, False, False, False),
        "v": (False, True, True, False, False),
        "unknown": (False, False, True, False, True),
    }[shape]
    p = np.zeros((21, 3))
    for i, base in enumerate((1, 5, 9, 13, 17)):
        x = (-0.65, -0.40, 0.0, 0.36, 0.66)[i]
        y = -0.4 if i == 0 else -1.0
        if extended[i]:
            if i == 0:
                coords = [(x, y), (-0.85, -0.75), (-1.05, -1.1), (-1.25, -1.45)]
            else:
                spread = (-0.16, 0.0, 0.10, 0.20)[i - 1]
                coords = [(x + spread * step, y - 0.43 * step) for step in range(4)]
        else:
            coords = [(x, y), (x, y - 0.35), (x + 0.09, y - 0.12), (x + 0.05, y + 0.10)]
        p[base:base + 4, :2] = coords
    rotation = np.array([[math.cos(angle), -math.sin(angle)], [math.sin(angle), math.cos(angle)]])
    p[:, :2] = p[:, :2] @ rotation.T
    if side.lower() in ("left", "gauche"):
        p[:, 0] *= -1
    p *= scale
    p[:, :2] += center
    p += np.random.default_rng(seed).normal(0, noise, p.shape)
    lo, hi = p[:, :2].min(axis=0) - 0.005, p[:, :2].max(axis=0) + 0.005
    return Observation(p, side, score, (*lo, *hi), at)


def demonstrations(shape, *, noise=0.0004):
    """Three independent short bursts rather than three votes per noisy frame."""
    return [[hand(shape, noise=noise, seed=10 * demo + frame, at=frame * 0.1)
             for frame in range(5)] for demo in range(3)]


class NormalizationTests(unittest.TestCase):
    def test_translation_scale_rotation_and_mirroring(self):
        reference = normalize_hand(hand())
        for angle in (-2.2, -0.6, 0, 1.7, math.pi):
            for side in ("Right", "Left", "gauche", "droite"):
                with self.subTest(angle=angle, side=side):
                    transformed = hand(center=(0.2, 0.4), scale=0.055, angle=angle, side=side)
                    np.testing.assert_allclose(normalize_hand(transformed), reference, atol=1e-12)

    def test_duck_type_tuple_copy_and_vertical_axis(self):
        data = hand(angle=0.8)
        before = data.points.copy()
        points = normalize_hand((data.points.tolist(), data.handedness, data.score, data.box, data.captured_at))
        np.testing.assert_array_equal(data.points, before)
        np.testing.assert_allclose(points[0], 0, atol=1e-12)
        np.testing.assert_allclose(points[9], (0, -1, 0), atol=1e-12)
        np.testing.assert_allclose(points, normalize_hand(data))
        detached = read_hand(data)
        detached.points[0] = 99
        np.testing.assert_array_equal(data.points, before)

    def test_invalid_observations(self):
        for points in (np.zeros((21, 3)), np.zeros((20, 3)), np.full((21, 3), np.nan)):
            with self.assertRaises(ValueError):
                normalize_hand((points, "right", 1, (0, 0, 1, 1), 0))
        for side, score, box, at in (("unknown", 1, (0, 0, 1, 1), 0),
                                      ("right", 2, (0, 0, 1, 1), 0),
                                      ("right", 1, (1, 0, 0, 1), 0),
                                      ("right", 1, (0, 0, 1, 1), math.inf)):
            with self.assertRaises(ValueError):
                read_hand((hand().points, side, score, box, at))


class BuiltinTests(unittest.TestCase):
    def test_static_shapes_and_noise_on_both_hands(self):
        for shape in ("open_palm", "fist", "thumb_up", "index_up", "v", "unknown"):
            for side in ("Left", "Right"):
                for seed in range(10):
                    with self.subTest(shape=shape, side=side, seed=seed):
                        observed = hand(shape, side=side, noise=0.0002, seed=seed)
                        self.assertEqual(static_gesture(observed), shape if shape != "unknown" else None)

    def test_finger_flags_and_downward_thumb_rejection(self):
        self.assertEqual(finger_extensions(hand()), (True,) * 5)
        self.assertEqual(finger_extensions(hand("fist")), (False,) * 5)
        self.assertIsNone(static_gesture(hand("thumb_up", angle=math.pi)))
        self.assertIsNone(static_gesture(hand("index_up", angle=math.pi)))
        self.assertIsNone(static_gesture(hand(score=0.1)))

    def test_palm_and_fist_shapes_survive_rotation(self):
        for shape in ("open_palm", "fist", "v"):
            for angle in (-1.5, 0.3, 2.3):
                self.assertEqual(static_gesture(hand(shape, angle=angle)), shape)


class TemporalTests(unittest.TestCase):
    def test_invalid_input_does_not_advance_clock_or_discard_history(self):
        for camera_moving in (False, True):
            with self.subTest(camera_moving=camera_moving):
                tracker = GestureTracker()
                tracker.update(hand(), 0)
                with self.assertRaises(ValueError):
                    tracker.update(hand(score=2), 1, camera_moving=camera_moving)
                with self.assertRaises(ValueError):
                    tracker.update(hand(), math.nan)
                self.assertIsNone(tracker.update(hand(), 0.1).event)
                self.assertTrue(tracker.update(hand(), 0.3).still)

    def test_still_open_palm_is_stop_and_fires_once(self):
        tracker = GestureTracker()
        states = [tracker.update(hand(at=i / 10), i / 10) for i in range(12)]
        self.assertEqual([state.event for state in states if state.event], ["stop"])
        self.assertTrue(states[-1].still)
        self.assertEqual(states[-1].gesture, "stop")

    def test_corroborated_growth_is_approach_but_unknown_is_stop(self):
        tracker = GestureTracker()
        self.assertEqual(tracker.update(hand(), 0).gesture, "stop")
        for i in range(1, 6):
            state = tracker.update(hand(scale=0.1 * (1 + 0.075 * i), at=i / 10), i / 10)
        self.assertTrue(state.approaching)
        self.assertEqual(state.gesture, "main_tendue")
        tracker = GestureTracker()
        for i in range(6):
            data = hand(at=i / 10)
            data.box = tuple(np.array(data.box) + np.array([-1, -1, 1, 1]) * i * 0.01)
            state = tracker.update(data, i / 10)
        self.assertFalse(state.approaching)
        self.assertEqual(state.gesture, "stop")

    def test_lateral_or_sudden_motion_is_not_an_approach(self):
        tracker = GestureTracker()
        for i in range(5):
            state = tracker.update(hand(center=(0.25 + i * 0.08, 0.7), scale=0.1 + i * 0.01), i / 10)
        self.assertFalse(state.approaching)
        self.assertEqual(state.gesture, "stop")
        state = tracker.update(hand(center=(0.9, 0.7), scale=0.16), 0.5)
        self.assertTrue(state.moving_fast)
        self.assertFalse(state.approaching)

    def test_loss_edge_departure_camera_motion_and_gaps(self):
        tracker = GestureTracker()
        tracker.update(hand(), 0)
        self.assertFalse(tracker.update(None, 0.1).leaving)
        self.assertFalse(tracker.update(None, 0.2).leaving)
        self.assertEqual(tracker.update(hand(), 0.3, camera_moving=True).gesture, None)
        self.assertFalse(tracker.update(hand(), 1.0).still)
        tracker = GestureTracker()
        for i in range(5):
            state = tracker.update(hand(center=(0.5 + i * 0.12, 0.7), scale=0.1 - i * 0.006), i / 10)
        self.assertTrue(state.leaving)
        with self.assertRaises(ValueError):
            tracker.update(hand(), 0.2)

    def test_rotating_hand_is_not_still_even_with_fixed_wrist(self):
        tracker = GestureTracker()
        for i in range(6):
            state = tracker.update(hand(angle=i * 0.4), i / 10)
        self.assertFalse(state.still)
        self.assertFalse(state.high_five_ready)
        self.assertFalse(state.approaching)
        self.assertEqual(state.gesture, "stop")

    def test_low_score_discards_approach_evidence(self):
        tracker = GestureTracker()
        tracker.update(hand(), 0)
        tracker.update(hand(scale=0.12), 0.1)
        lost = tracker.update(hand(score=0.1), 0.2)
        self.assertFalse(lost.leaving)
        self.assertTrue(lost.lost)
        state = tracker.update(hand(scale=0.16), 0.3)
        self.assertFalse(state.approaching)
        self.assertEqual(state.gesture, "stop")

    def test_high_five_offer_needs_location_stillness_and_new_hold(self):
        for shape in ("open_palm", "fist"):
            with self.subTest(shape=shape):
                tracker = GestureTracker()
                states = [tracker.update(hand(shape, center=(0.5, 0.84)), i / 10) for i in range(15)]
                self.assertFalse(states[2].high_five_ready)
                self.assertTrue(states[-1].high_five_ready)
                self.assertEqual(sum(state.high_five_event for state in states), 1)
                if shape == "open_palm":
                    self.assertEqual(states[-1].gesture, "stop")
        for shape, center in (("index_up", (0.5, 0.8)), ("fist", (0.5, 0.3)), ("fist", (0.1, 0.8))):
            tracker = GestureTracker()
            for i in range(15):
                self.assertFalse(tracker.update(hand(shape, center=center), i / 10).high_five_ready)

    def test_short_prefire_dropouts_preserve_hold_clock(self):
        hold = HoldDebouncer(hold_s=0.2, release_s=0.2)
        events = [hold.update(label, at) for label, at in (
            ("v", 0), (None, 0.10), ("v", 0.15), (None, 0.25), ("v", 0.30),
            (None, 0.40), ("v", 0.45))]
        self.assertEqual([event for event in events if event], ["v"])
        hold.update(None, 0.5)
        self.assertIsNone(hold.update("v", 0.71))
        self.assertEqual(hold.update("v", 0.91), "v")

    def test_stop_is_immediate_other_gestures_require_hold(self):
        self.assertEqual(GestureTracker().update(hand(), 0).event, "stop")
        for shape in ("fist", "v", "index_up", "thumb_up"):
            with self.subTest(shape=shape):
                tracker = GestureTracker()
                self.assertIsNone(tracker.update(hand(shape), 0).event)
                self.assertIsNone(tracker.update(hand(shape), PROVISIONAL_GESTURE_HOLD_S / 2).event)
                self.assertEqual(tracker.update(hand(shape), PROVISIONAL_GESTURE_HOLD_S).event, shape)
                self.assertIsNone(tracker.update(hand(shape), PROVISIONAL_GESTURE_HOLD_S + 0.1).event)
                self.assertEqual(tracker.update(hand(), PROVISIONAL_GESTURE_HOLD_S + 0.2).event, "stop")
        tracker = GestureTracker()
        tracker.update(hand("v"), 0)
        self.assertIsNone(tracker.update(hand("unknown"), 0.1).event)
        self.assertIsNone(tracker.update(hand("unknown"), 0.3).event)

    def test_loss_requires_outward_edge_motion_to_report_departure(self):
        for score in (None, 0.1):
            tracker = GestureTracker()
            for i in range(5):
                tracker.update(hand(center=(0.5, 0.7)), i / 10)
            state = tracker.update(None if score is None else hand(score=score), 0.5)
            self.assertTrue(state.lost)
            self.assertFalse(state.leaving)
        for outward in (True, False):
            tracker = GestureTracker()
            for i in range(5):
                x = 0.73 + (i if outward else 4 - i) * 0.05
                tracker.update(hand(center=(x, 0.7)), i / 10)
            self.assertEqual(tracker.update(None, 0.5).leaving, outward)

    def test_debounce_short_dropout_release_and_time_validation(self):
        hold = HoldDebouncer(0.2)
        self.assertIsNone(hold.update("v", 0))
        self.assertEqual(hold.update("v", 0.2), "v")
        self.assertIsNone(hold.update(None, 0.3))
        self.assertIsNone(hold.update("v", 0.4))
        hold.update(None, 0.5)
        hold.update(None, 0.71)
        self.assertIsNone(hold.update("v", 0.8))
        self.assertEqual(hold.update("v", 1.0), "v")
        for bad in (0.9, math.nan):
            with self.assertRaises(ValueError):
                hold.update("v", bad)


class FewShotTests(unittest.TestCase):
    def test_personal_static_gestures_generalize_and_reject_background(self):
        model = GestureClassifier()
        for label, shape in (("stop", "open_palm"), ("viens", "index_up"), ("tourne", "v")):
            model.enroll(label, demonstrations(shape), consent=True)
        model.enroll_background(demonstrations("fist"), consent=True)
        for label, shape in (("stop", "open_palm"), ("viens", "index_up"), ("tourne", "v")):
            found, confidence, margin = model.recognize([hand(shape, scale=0.04, angle=1.1, side="Left",
                                                               noise=0.0002, seed=84)])
            self.assertEqual(found, label)
            self.assertGreater(confidence, 0.5)
            self.assertGreater(margin, 0.15)
        for shape in ("fist", "unknown", "thumb_up"):
            self.assertIsNone(model.recognize([hand(shape)])[0])
        self.assertIsNone(model.recognize([])[0])
        self.assertIsNone(model.recognize([hand(score=0.1)])[0])

    def test_ambiguous_prototypes_reject_and_enrollment_is_atomic(self):
        model = GestureClassifier()
        model.enroll("a", demonstrations("v"), consent=True)
        model.enroll("b", demonstrations("v"), consent=True)
        self.assertIsNone(model.recognize([hand("v")])[0])
        self.assertEqual(model.recognize([hand("v")])[2], 0)
        for count in (0, 2, 6):
            with self.assertRaises(ValueError):
                model.enroll("a", demonstrations("v")[:count] if count < 3 else demonstrations("v") * 2, consent=True)
        with self.assertRaises(ValueError):
            model.enroll("a", demonstrations("fist"))
        with self.assertRaises(ValueError):
            model.enroll("a", [[], [], []], consent=True)
        self.assertEqual(set(model.to_dict()["templates"]), {"a", "b"})

    def test_nearest_neighbor_spread_and_frame_votes(self):
        tight = [np.array([0.0]), np.array([0.01]), np.array([0.02])]
        spread = [np.array([0.0]), np.array([0.04]), np.array([0.08])]
        self.assertGreater(calibrated_radius(spread), calibrated_radius(tight))
        self.assertLessEqual(calibrated_radius([np.array([0]), np.array([10]), np.array([20])]), 0.22)
        burst = demonstrations("v")[0]
        np.testing.assert_allclose(gesture_features(burst), gesture_features(burst * 5))

    def test_radius_is_explicit_nearest_neighbor_spread(self):
        samples = [np.array([0.0]), np.array([0.01]), np.array([0.02]), np.array([0.10])]
        # Held-out distances are .01, .01, .01, .08: twice the maximum is .16.
        self.assertAlmostEqual(nearest_neighbor_radius(samples), 0.16)
        self.assertEqual(calibrated_radius(samples), nearest_neighbor_radius(samples))

    def test_missing_or_invalid_template_mapping_raises_value_error(self):
        for data in (None, [], {"version": 1, "kind": "gestures"},
                     {"version": 1, "kind": "gestures", "templates": []}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                GestureClassifier.from_dict(data)

    def test_json_roundtrip_detachment_erasure_and_version_validation(self):
        model = GestureClassifier()
        model.enroll("stop", demonstrations("open_palm"), consent=True)
        data = json.loads(json.dumps(model.to_dict(), allow_nan=False))
        restored = GestureClassifier.from_dict(data)
        self.assertEqual(restored.recognize([hand()])[0], "stop")
        data["templates"]["stop"][0][0][0] = 999
        self.assertEqual(restored.recognize([hand()])[0], "stop")
        restored.forget("stop")
        self.assertIsNone(restored.recognize([hand()])[0])
        model.forget()
        self.assertEqual(model.to_dict()["templates"], {})
        for data in ({"version": 99}, {"version": 1, "kind": "gestures", "templates": {"a": [[], [], []]}}):
            with self.assertRaises(ValueError):
                GestureClassifier.from_dict(data)


if __name__ == "__main__":
    unittest.main()
