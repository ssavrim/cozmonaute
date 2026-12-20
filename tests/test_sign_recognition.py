"""Synthetic learned-sign tests; no image, model, robot or language corpus."""

from dataclasses import replace
import json
import math
import unittest

import numpy as np

from cozmonaute.sign_recognition import (
    FRAME_FEATURE_SIZE, SignClassifier, SignFrame, SigningSegmenter,
    addressed_to_cozmo, dtw_distance, frame_features,
)
from test_hand_gestures import demonstrations, hand


def sign(direction="right", *, count=12, noise=0.0, seed=0, offset=0.0,
         shape="index_up", two_hands=False, easing=1.0, image_scale=1.0):
    """Create an addressed burst with body-relative handshape and trajectory."""
    frames = []
    for i in range(count):
        t = (i / (count - 1)) ** easing
        dx, dy = {"right": (0.18 * t, 0), "up": (0, -0.18 * t),
                  "down": (0, 0.18 * t), "still": (0, 0)}[direction]
        center = (0.43 + dx, 0.65 + dy + offset)
        center = tuple((np.array(center) - (0.5, 0.2)) * image_scale + (0.5, 0.2))
        at = i * (1.0 / max(10, count - 1))
        right = hand(shape, center=center, scale=0.055 * image_scale,
                     noise=noise, seed=seed + i, at=at)
        hands = [right]
        if two_hands:
            left_center = (0.65 - dx, 0.64 + dy)
            hands.append(hand("open_palm", side="Left", center=left_center,
                              scale=0.05, noise=noise, seed=seed + i + 100, at=at))
            if i % 2:
                hands.reverse()
        face = tuple((np.array([0.4, 0.12, 0.6, 0.32]) - [0.5, 0.2, 0.5, 0.2])
                     * image_scale + [0.5, 0.2, 0.5, 0.2])
        frames.append(SignFrame(tuple(hands), face, True, at))
    return frames


def sign_demos(direction="right", **kwargs):
    """Three independent landmark bursts with small deterministic noise."""
    return [sign(direction, noise=0.0002, seed=100 * demo, **kwargs) for demo in range(3)]


class AddressingTests(unittest.TestCase):
    def test_one_frontal_signer_and_forward_hands_required(self):
        frame = sign()[0]
        self.assertTrue(addressed_to_cozmo(frame))
        for changed in (replace(frame, frontal=False), replace(frame, face_box=None),
                        replace(frame, people_count=2), replace(frame, hands_in_front=False),
                        replace(frame, hands=()), replace(frame, face_box=(0.6, 0.1, 0.4, 0.3)),
                        replace(frame, face_box=(0, 0, math.nan, 1)),
                        replace(frame, hands=(hand(center=(0.99, 0.7)),)),
                        replace(frame, hands=(hand(score=0.1),)),
                        replace(frame, hands=(hand(), hand()))):
            with self.subTest(frame=changed):
                self.assertFalse(addressed_to_cozmo(changed))

    def test_caller_addressing_flags_reject_multiple_people_and_profiles(self):
        model = SignClassifier()
        model.enroll("JOUER", sign_demos(), consent=True)
        for frames in ([replace(frame, people_count=2) for frame in sign()],
                       [replace(frame, frontal=False) for frame in sign()],
                       [replace(frame, hands_in_front=False) for frame in sign()]):
            result = model.recognize(frames)
            self.assertEqual(result.status, "rejected")
            self.assertFalse(result.actionable)
            self.assertIsNone(result.confirmation)
        frames = sign()
        frames[4] = replace(frames[4], people_count=2)
        self.assertEqual(model.recognize(frames).status, "rejected")

    def test_extra_hand_cluster_rejected_without_people_count_override(self):
        model = SignClassifier()
        model.enroll("JOUER", sign_demos(), consent=True)
        frames = [replace(frame, hands=frame.hands + (
            hand("v", side="Left", center=(0.8, 0.6), scale=0.04),)) for frame in sign()]
        self.assertTrue(all(frame.people_count == 1 and frame.frontal for frame in frames))
        self.assertTrue(all(not addressed_to_cozmo(frame) for frame in frames))
        self.assertEqual(model.recognize(frames).status, "rejected")

    def test_one_person_two_hands_accepted_and_distant_pairs_rejected(self):
        self.assertTrue(all(addressed_to_cozmo(frame) for frame in sign(two_hands=True)))
        model = SignClassifier()
        model.enroll("JOUER", sign_demos(two_hands=True), consent=True)
        self.assertEqual(model.recognize(sign(two_hands=True)).status, "accepted")
        for centers in (((0.18, 0.65), (0.82, 0.65)),
                        ((0.76, 0.65), (0.86, 0.65))):
            with self.subTest(centers=centers):
                frame = replace(sign()[0], hands=(
                    hand("v", side="Right", center=centers[0], scale=0.04),
                    hand("v", side="Left", center=centers[1], scale=0.04)))
                self.assertFalse(addressed_to_cozmo(frame))


class FeatureTests(unittest.TestCase):
    def test_both_hands_have_stable_slots_and_absence_is_distinct(self):
        frame = sign(two_hands=True)[0]
        features = frame_features(frame)
        self.assertEqual(features.shape, (FRAME_FEATURE_SIZE,))
        np.testing.assert_array_equal(features, frame_features(replace(frame, hands=frame.hands[::-1])))
        one_hand = frame_features(replace(frame, hands=tuple(h for h in frame.hands if h.handedness == "Right")))
        self.assertFalse(np.array_equal(features, one_hand))
        self.assertEqual(np.count_nonzero(one_hand[:70]), 0)

    def test_face_and_body_reference_remove_person_distance_and_translation(self):
        reference = sign()[0]
        distant = sign(image_scale=0.6)[0]
        np.testing.assert_allclose(frame_features(reference), frame_features(distant), atol=1e-12)
        face = reference.face_box
        ref = ((face[0] + face[2]) / 2, (face[1] + face[3]) / 2, face[2] - face[0])
        np.testing.assert_allclose(frame_features(reference), frame_features(replace(reference, body_reference=ref)))
        np.testing.assert_allclose(frame_features(reference), frame_features(replace(reference, body_reference=ref,
                                                                                     face_box=None)))
        for body in ((0, 0, 0), (0, math.nan, 1), (1, 1)):
            with self.assertRaises(ValueError):
                frame_features(replace(reference, body_reference=body))

    def test_trajectory_orientation_and_handshape_all_remain_visible(self):
        frame = sign()[0]
        feature = frame_features(frame)
        self.assertGreater(np.linalg.norm(feature - frame_features(sign()[-1])), 0.1)
        rotated = hand("index_up", center=(0.43, 0.65), scale=0.055, angle=math.pi / 2)
        self.assertGreater(np.linalg.norm(feature - frame_features(replace(frame, hands=(rotated,)))), 0.1)
        self.assertGreater(np.linalg.norm(feature - frame_features(sign(shape="v")[0])), 0.1)


class DtwTests(unittest.TestCase):
    def test_identical_distance_speed_variation_and_direction_rejection(self):
        reference = np.array([frame_features(frame) for frame in sign()])
        slow = np.array([frame_features(frame) for frame in sign(count=26, easing=1.5)])
        upward = np.array([frame_features(frame) for frame in sign("up")])
        self.assertEqual(dtw_distance(reference, reference), 0)
        self.assertLess(dtw_distance(reference, slow), 0.04)
        self.assertGreater(dtw_distance(reference, upward), 0.08)
        self.assertAlmostEqual(dtw_distance(reference, upward), dtw_distance(upward, reference))

    def test_sakoe_chiba_band_and_bounded_sequence_cost(self):
        reference = np.array([frame_features(frame) for frame in sign()])
        warped = np.array([frame_features(frame) for frame in sign(easing=2.0)])
        self.assertGreater(dtw_distance(reference, warped, band=0), dtw_distance(reference, warped, band=0.5))
        repeated = np.repeat(reference, 100, axis=0)
        self.assertLess(dtw_distance(reference, repeated), 0.02)
        for bad in (-0.1, 2, math.nan):
            with self.assertRaises(ValueError):
                dtw_distance(reference, reference, band=bad)
        for bad in ([], [[0]], np.zeros((3, FRAME_FEATURE_SIZE - 1)), np.full((3, FRAME_FEATURE_SIZE), np.nan)):
            with self.assertRaises(ValueError):
                dtw_distance(reference, bad)


class SignLearningTests(unittest.TestCase):
    def test_enrollment_self_check_noise_speed_variations_and_unknown_sign(self):
        model = SignClassifier()
        model.enroll("JOUER", sign_demos(), consent=True)
        model.enroll("ENCORE", sign_demos("up"), consent=True)
        for count in (6, 12, 26, 70):
            result = model.recognize(sign(count=count, easing=1.5, noise=0.0003, seed=909))
            self.assertEqual(result.label, "JOUER")
            self.assertTrue(result.actionable)
            self.assertIsNone(result.confirmation)
        self.assertTrue(model.recognize_once("ENCORE", sign("up", count=18)))
        self.assertFalse(model.recognize_once("JOUER", sign("up")))
        for frames in (sign("down"), sign(offset=0.22), sign(shape="unknown"), []):
            result = model.recognize(frames)
            self.assertEqual(result.status, "rejected")
            self.assertIsNone(result.label)
            self.assertFalse(result.actionable)

    def test_isolated_score_dropout_is_skipped_but_addressing_is_never_relaxed(self):
        model = SignClassifier()
        model.enroll("JOUER", sign_demos(), consent=True)
        frames = sign()
        frames[5] = replace(frames[5], hands=(replace(frames[5].hands[0], score=0.1),))
        self.assertFalse(addressed_to_cozmo(frames[5]))
        self.assertEqual(model.recognize(frames).label, "JOUER")
        model.enroll("JOUER", [frames] * 3, consent=True)
        self.assertEqual(model.recognize(sign()).label, "JOUER")
        for change in ({"frontal": False}, {"people_count": 2}, {"hands_in_front": False}):
            bad = frames.copy()
            bad[5] = replace(bad[5], **change)
            self.assertEqual(model.recognize(bad).status, "rejected")
        for i in (0, 6, len(frames) - 1):
            bad = frames.copy()
            bad[i] = replace(bad[i], hands=(replace(bad[i].hands[0], score=0.1),))
            self.assertEqual(model.recognize(bad).status, "rejected")

    def test_missing_serialization_fields_raise_value_error(self):
        for model, kind, key in ((SignClassifier, "signs", "templates"),):
            for data in (None, [], {"version": 1, "kind": kind},
                         {"version": 1, "kind": kind, key: []}):
                with self.subTest(kind=kind, data=data), self.assertRaises(ValueError):
                    model.from_dict(data)

    def test_uncertain_band_requests_confirmation_and_is_never_actionable(self):
        model = SignClassifier()
        model.enroll("JOUER", sign_demos(), consent=True)
        result = model.recognize(sign(offset=0.04))
        self.assertEqual(result.status, "uncertain")
        self.assertEqual(result.candidate, "JOUER")
        self.assertIsNone(result.label)
        self.assertFalse(result.actionable)
        self.assertEqual(result.confirmation, 'Did you sign JOUER?')
        self.assertFalse(model.recognize_once("JOUER", sign(offset=0.04)))
        model.enroll("STOP", sign_demos(), consent=True)
        result = model.recognize(sign())
        self.assertEqual(result.status, "uncertain")
        self.assertFalse(result.actionable)
        self.assertAlmostEqual(result.margin, 0)

    def test_two_hand_sequences_and_missing_hand_unknown(self):
        model = SignClassifier()
        model.enroll("BRAVO", sign_demos(two_hands=True), consent=True)
        self.assertEqual(model.recognize(sign(two_hands=True, count=18)).label, "BRAVO")
        self.assertIsNone(model.recognize(sign()).label)

    def test_consent_demo_counts_time_errors_and_atomic_reenrollment(self):
        model = SignClassifier()
        for demos, consent in ((sign_demos(), False), (sign_demos()[:2], True),
                               (sign_demos() * 2, True), ([[], [], []], True)):
            with self.assertRaises(ValueError):
                model.enroll("JOUER", demos, consent=consent)
        model.enroll("JOUER", sign_demos(), consent=True)
        invalid = sign()
        invalid[5] = replace(invalid[5], frontal=False)
        with self.assertRaises(ValueError):
            model.enroll("JOUER", [invalid] * 3, consent=True)
        self.assertTrue(model.recognize_once("JOUER", sign()))
        for invalid in (sign()[::-1], sign()[:2],
                        [replace(frame, captured_at=0) for frame in sign()],
                        [replace(frame, captured_at=frame.captured_at * 10) for frame in sign()]):
            self.assertEqual(model.recognize(invalid).status, "rejected")

    def test_json_roundtrip_versions_mutation_and_erasure(self):
        model = SignClassifier()
        model.enroll("JOUER", sign_demos(), consent=True)
        exported = json.loads(json.dumps(model.to_dict(), allow_nan=False))
        self.assertEqual(set(exported), {"version", "kind", "templates"})
        self.assertNotIn("face_box", json.dumps(exported))
        restored = SignClassifier.from_dict(exported)
        self.assertTrue(restored.recognize_once("JOUER", sign()))
        exported["templates"]["JOUER"][0][0][0] = 999
        self.assertTrue(restored.recognize_once("JOUER", sign()))
        restored.forget("JOUER")
        self.assertEqual(restored.recognize(sign()).status, "rejected")
        model.forget()
        self.assertEqual(model.to_dict()["templates"], {})
        for data in ({"version": 99}, {"version": 1, "kind": "signs", "templates": {"a": [[], [], []]}}):
            with self.assertRaises(ValueError):
                SignClassifier.from_dict(data)


class SegmentationTests(unittest.TestCase):
    def test_entry_movement_rest_one_burst_per_hold_then_reentry(self):
        segmenter = SigningSegmenter()
        frames = sign(count=8)
        emitted = []
        for frame in frames:
            self.assertIsNone(segmenter.update(frame))
        last = frames[-1]
        for i in range(1, 12):
            burst = segmenter.update(replace(last, captured_at=last.captured_at + i * 0.1))
            if burst:
                emitted.append(burst)
        self.assertEqual(len(emitted), 1)
        self.assertGreaterEqual(len(emitted[0]), 3)
        self.assertEqual(emitted[0][0].captured_at, 0)
        now = last.captured_at + 1.2
        self.assertIsNone(segmenter.update(replace(last, hands=(), captured_at=now)))
        for i in range(1, 8):
            burst = segmenter.update(replace(last, captured_at=now + i * 0.1))
            if burst:
                emitted.append(burst)
        self.assertEqual(len(emitted), 2)

    def test_single_low_score_frame_does_not_discard_segment(self):
        segmenter = SigningSegmenter()
        frames = sign()
        frames[5] = replace(frames[5], hands=(replace(frames[5].hands[0], score=0.1),))
        for frame in frames:
            self.assertIsNone(segmenter.update(frame))
        burst = segmenter.update(replace(frames[-1], hands=(), captured_at=1.2))
        self.assertEqual(len(burst), len(frames) - 1)
        model = SignClassifier()
        model.enroll("JOUER", sign_demos(), consent=True)
        self.assertEqual(model.recognize(burst).label, "JOUER")

    def test_static_sign_entry_and_exit_complete_a_burst(self):
        segmenter = SigningSegmenter()
        frames = sign("still", count=10)
        bursts = [burst for frame in frames if (burst := segmenter.update(frame)) is not None]
        self.assertEqual(len(bursts), 1)
        segmenter = SigningSegmenter()
        frames = sign()[:5]
        for frame in frames:
            segmenter.update(frame)
        burst = segmenter.update(replace(frames[-1], hands=(), captured_at=0.5))
        self.assertIsNotNone(burst)
        self.assertEqual(len(burst), 5)

    def test_gate_failure_gap_camera_motion_and_short_burst_discard(self):
        for reason in ("profile", "people", "gap", "camera", "face"):
            segmenter = SigningSegmenter()
            frames = sign()[:5]
            for frame in frames:
                segmenter.update(frame)
            changed = {"profile": {"frontal": False}, "people": {"people_count": 2},
                       "gap": {"captured_at": 1.0}, "camera": {}, "face": {"face_box": None}}[reason]
            frame = replace(frames[-1], captured_at=0.5)
            frame = replace(frame, **changed)
            self.assertIsNone(segmenter.update(frame, camera_moving=reason == "camera"))
            self.assertIsNone(segmenter.update(replace(frame, hands=(), captured_at=frame.captured_at + 0.1)))
        segmenter = SigningSegmenter()
        segmenter.update(sign()[0])
        self.assertIsNone(segmenter.update(replace(sign()[0], hands=(), captured_at=0.1)))
        with self.assertRaises(ValueError):
            segmenter.update(sign()[0])

    def test_detector_arrays_are_detached_from_segment_buffer(self):
        segmenter = SigningSegmenter()
        frames = sign()[:5]
        first_points = frames[0].hands[0].points.copy()
        for frame in frames:
            segmenter.update(frame)
        frames[0].hands[0].points[:] = 999
        burst = segmenter.update(replace(frames[-1], hands=(), captured_at=0.5))
        np.testing.assert_array_equal(burst[0].hands[0].points, first_points)

    def test_overlong_movement_is_discarded_including_its_tail(self):
        segmenter = SigningSegmenter()
        base = sign()[0]
        for i in range(60):
            observed = hand("index_up", center=(0.4 if i % 2 else 0.6, 0.65), scale=0.055)
            frame = replace(base, hands=(observed,), captured_at=i / 10)
            self.assertIsNone(segmenter.update(frame))
        for i in range(60, 70):
            self.assertIsNone(segmenter.update(replace(frame, captured_at=i / 10)))
        segmenter.update(replace(frame, hands=(), captured_at=7.0))
        bursts = []
        for i in range(71, 80):
            burst = segmenter.update(replace(frame, captured_at=i / 10))
            if burst:
                bursts.append(burst)
        self.assertEqual(len(bursts), 1)


if __name__ == "__main__":
    unittest.main()
