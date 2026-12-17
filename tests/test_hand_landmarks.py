from dataclasses import FrozenInstanceError, replace
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from cozmonaute.hand_landmarks import (
    MODEL_CATALOGUE, PROVISIONAL_PALM_RECHECK_FRAMES,
    HandCrop, HandDetector, HandObservation, ModelSpec,
    back_project, crop_from_palm, crop_from_points, decode_palms,
    generate_anchors, hand_rotation, model_directory, suppress_palms, verify_model,
)
from scripts.hand_models import download_model


def observation(captured_at=1.):
    points = [(0.5, 0.6, 0.)] * 21
    points[0] = (0.5, 0.8, 0.)
    for index in (5, 9, 13):
        points[index] = (0.5, 0.5, 0.)
    return HandObservation(tuple(points), 'left', .9, (.3, .2, .7, .8), captured_at)


class GeometryTests(unittest.TestCase):
    def test_anchor_count_and_row_major_layout(self):
        anchors = generate_anchors()
        self.assertEqual(anchors.shape, (2016, 2))
        np.testing.assert_allclose(anchors[:2], [[.5 / 24, .5 / 24]] * 2)
        np.testing.assert_allclose(anchors[2], [1.5 / 24, .5 / 24])
        np.testing.assert_allclose(anchors[48], [.5 / 24, 1.5 / 24])
        np.testing.assert_allclose(anchors[1150:1152], [[23.5 / 24, 23.5 / 24]] * 2)
        np.testing.assert_allclose(anchors[1152:1158], [[.5 / 12, .5 / 12]] * 6)
        np.testing.assert_allclose(anchors[1158], [1.5 / 12, .5 / 12])
        np.testing.assert_allclose(anchors[-6:], [[11.5 / 12, 11.5 / 12]] * 6)

    def test_decode_box_keypoints_and_sigmoid(self):
        regression = np.zeros((1, 2, 18), np.float32)
        regression[0, 0, :4] = [8, -4, 40, 20]
        regression[0, 0, 4:] = np.tile([2, -3], 7)
        decoded = decode_palms(regression, [[[2.], [-10.]]], [[.5, .25], [.25, .5]])
        self.assertEqual(decoded.shape, (1, 19))
        np.testing.assert_allclose(decoded[0, :4], [84, 34, 124, 54])
        np.testing.assert_allclose(decoded[0, 4:18].reshape(7, 2), [[98, 45]] * 7)
        self.assertAlmostEqual(decoded[0, -1], 1 / (1 + np.exp(-2)))

    def test_decode_rejects_invalid_and_empty_outputs(self):
        regression = np.zeros((2016, 18), np.float32)
        self.assertEqual(decode_palms(regression, np.full(2016, -1000.)).shape, (0, 19))
        regression[:, 2:4] = 10
        regression[0, 4] = np.nan
        decoded = decode_palms(regression, np.r_[1000., np.full(2015, -1000.)])
        self.assertEqual(decoded.shape, (0, 19))
        with self.assertRaises(ValueError):
            decode_palms(regression[:1], [0.])

    def test_nms_uses_xyxy_iou_and_weighted_keypoints(self):
        palms = np.zeros((3, 19))
        palms[:, :4] = [[0, 0, 10, 10], [2, 0, 12, 10], [30, 30, 40, 40]]
        palms[:, 4:18] = np.array([1, 3, 8])[:, None]
        palms[:, -1] = [.9, .6, .8]
        standard = suppress_palms(palms, weighted=False)
        np.testing.assert_allclose(standard, palms[[0, 2]])
        weighted = suppress_palms(palms)
        np.testing.assert_allclose(weighted[0, :4], [.8, 0, 10.8, 10])
        np.testing.assert_allclose(weighted[0, 4:18], 1.8)
        self.assertAlmostEqual(weighted[0, -1], .9)
        self.assertEqual(len(suppress_palms(palms, max_hands=1)), 1)
        self.assertEqual(suppress_palms([]).shape, (0, 19))

    def test_rotation_upright_and_sideways(self):
        self.assertAlmostEqual(hand_rotation([50, 70], [50, 40]), 0.)
        self.assertAlmostEqual(hand_rotation([50, 70], [80, 70]), np.pi / 2)
        palm = np.zeros(19)
        palm[:4] = [40, 40, 60, 70]
        palm[4:6], palm[8:10] = [50, 70], [50, 40]
        crop = crop_from_palm(palm)
        np.testing.assert_allclose(crop.center, [50, 40])
        self.assertAlmostEqual(crop.side, 78.)

    def test_affine_crop_round_trip_with_rotation_and_padding(self):
        crop = HandCrop((10., 5.), 80., np.pi / 3)
        matrix = crop.matrix()
        xy = np.array([[10., 5.], [-20., -10.], [100., 80.]])
        tensor_xy = xy @ matrix[:, :2].T + matrix[:, 2]
        restored = cv2.transform(tensor_xy[None], cv2.invertAffineTransform(matrix))[0]
        np.testing.assert_allclose(restored, xy, atol=1e-10)
        np.testing.assert_allclose(tensor_xy[0], [112., 112.])
        image = np.full((30, 40, 3), 255, np.uint8)
        cropped = cv2.warpAffine(image, matrix, (224, 224), borderMode=cv2.BORDER_CONSTANT)
        self.assertTrue((cropped == 0).any())
        self.assertTrue((cropped == 255).any())

    def test_landmark_back_projection_and_metric_rotation(self):
        landmarks = np.tile([112., 112., 22.4], (21, 1))
        landmarks[1, :2] = [224., 112.]
        world = np.tile([1., 0., .25], (21, 1))
        points, metric = back_project(landmarks, HandCrop((160., 120.), 100., np.pi / 2),
                                      (240, 320), world)
        np.testing.assert_allclose(points[0], [.5, .5, 10 / 320])
        np.testing.assert_allclose(points[1], [.5, 170 / 240, 10 / 320])
        np.testing.assert_allclose(metric[0], [0., 1., .25], atol=1e-10)
        self.assertIsInstance(points, tuple)
        self.assertIsInstance(points[0], tuple)
        self.assertIsNone(back_project(landmarks, HandCrop((0, 0), 100, 0), (240, 320))[1])

    def test_tracking_crop_contains_previous_points(self):
        points = observation().points
        crop = crop_from_points(points, (240, 320))
        xy = np.asarray(points)[:, :2] * (320, 240)
        matrix = crop.matrix()
        projected = xy @ matrix[:, :2].T + matrix[:, 2]
        self.assertTrue(((projected >= 0) & (projected <= 224)).all())
        self.assertAlmostEqual(crop.rotation, 0.)

    def test_observation_is_frozen(self):
        with self.assertRaises(FrozenInstanceError):
            observation().score = 1.


class ModelTests(unittest.TestCase):
    def test_directory_environment_and_default(self):
        with patch.dict(os.environ, {'COZMONAUTE_MODELS': '/some/local/models'}):
            self.assertEqual(model_directory(), Path('/some/local/models/mains'))
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, {}, clear=True), \
                patch('pathlib.Path.home', return_value=Path(home)):
            self.assertEqual(model_directory(), Path(home) / '.local/share/cozmonaute/modeles/mains')

    def test_missing_models_are_unavailable_without_network_or_directory_creation(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / 'absent'
            with patch('urllib.request.urlopen', side_effect=AssertionError('No network')):
                detector = HandDetector(directory)
                self.assertFalse(detector.available)
                self.assertEqual(detector.status, 'unavailable')
                self.assertIn('unavailable', detector.reason)
                self.assertIn('hand_models.py', detector.reason)
                self.assertEqual(detector.detect(np.zeros((240, 320), np.uint8), 1.), ())
            self.assertFalse(directory.exists())

    def test_atomic_download_and_existing_file_are_verified_offline(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / 'source.onnx'
            content = b'local test model'
            source.write_bytes(content)
            spec = ModelSpec('test.onnx', source.as_uri(), hashlib.sha256(content).hexdigest(),
                             len(content), 'Apache-2.0', 'https://example.invalid/LICENSE')
            target = download_model(spec, root / 'models')
            self.assertEqual(target.read_bytes(), content)
            verify_model(target, spec)
            with patch('urllib.request.urlopen', side_effect=AssertionError('Already installed')):
                self.assertEqual(download_model(spec, root / 'models'), target)
            self.assertEqual(list(target.parent.iterdir()), [target])

    def test_hash_mismatch_refused_and_temporary_file_removed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / 'wrong.onnx'
            source.write_bytes(b'bad')
            spec = ModelSpec('test.onnx', source.as_uri(), hashlib.sha256(b'yes').hexdigest(),
                             3, 'Apache-2.0', '')
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                download_model(spec, root / 'models')
            self.assertEqual(list((root / 'models').iterdir()), [])
            with self.assertRaisesRegex(ValueError, 'Incorrect size'):
                download_model(replace(spec, size=2), root / 'models')
            self.assertEqual(list((root / 'models').iterdir()), [])

    def test_existing_wrong_hash_is_refused_without_overwrite(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / 'test.onnx'
            target.write_bytes(b'bad')
            spec = ModelSpec('test.onnx', 'file:///unused', hashlib.sha256(b'yes').hexdigest(),
                             3, 'Apache-2.0', '')
            with patch('urllib.request.urlopen', side_effect=AssertionError('No network')):
                with self.assertRaises(ValueError):
                    download_model(spec, root)
            self.assertEqual(target.read_bytes(), b'bad')


class TrackingTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.detector = HandDetector(self.temporary.name, min_interval=0.)
        self.detector.available = True
        self.detector.cv2 = cv2
        self.image = np.zeros((240, 320), np.uint8)
        self.detector._palms = Mock(return_value=[HandCrop((160, 120), 100, 0)])
        self.detector._hand = Mock(side_effect=lambda image, crop, at: observation(at))

    def test_tracking_reuses_points_and_reacquires_after_loss(self):
        detector = self.detector
        self.assertEqual(len(detector.detect(self.image, 1.)), 1)
        self.assertEqual(len(detector.detect(self.image, 1.1)), 1)
        self.assertEqual(detector._palms.call_count, 1)
        detector._hand.side_effect = [None, observation(1.2)]
        result = detector.detect(self.image, 1.2)
        self.assertEqual(detector._palms.call_count, 2)
        self.assertEqual(result[0].captured_at, 1.2)
        np.testing.assert_equal(detector._hand.call_args.args[0].shape, (240, 320, 3))

    def test_tracking_expires_after_gap_or_image_size_change(self):
        detector = self.detector
        detector.detect(self.image, 1.)
        detector.detect(self.image, 10.)
        detector.detect(np.zeros((120, 160), np.uint8), 10.1)
        self.assertEqual(detector._palms.call_count, 3)

    def test_second_hand_enters_while_first_track_persists(self):
        detector = self.detector
        first = observation()
        second = replace(first, box=(.8, .1, .95, .4),
                         points=tuple((x + .4, y - .3, z) for x, y, z in first.points))
        self.assertEqual(len(detector.detect(self.image, 1.)), 1)
        detector._palms.return_value *= 2
        for frame in range(1, PROVISIONAL_PALM_RECHECK_FRAMES):
            self.assertEqual(len(detector.detect(self.image, 1. + frame * .1)), 1)
            # Old and busy frames must not advance the recheck cadence.
            self.assertEqual(detector.detect(self.image, 1.), ())
            with detector._busy:
                self.assertEqual(detector.detect(self.image, 1. + frame * .1 + .01), ())
            self.assertEqual(detector._palms.call_count, 1)
        at = 1. + PROVISIONAL_PALM_RECHECK_FRAMES * .1
        # Track the first hand, reject its duplicate palm, then find the second.
        detector._hand.side_effect = [replace(first, captured_at=at),
                                      replace(first, captured_at=at),
                                      replace(second, captured_at=at)]
        hands = detector.detect(self.image, at)
        self.assertEqual(detector._palms.call_count, 2)
        self.assertEqual(len(hands), 2)
        self.assertEqual(hands[1].box, second.box)
        detector._hand.side_effect = lambda image, crop, at: replace(
            first if crop.center[0] < 220 else second, captured_at=at)
        for frame in range(1, PROVISIONAL_PALM_RECHECK_FRAMES + 1):
            self.assertEqual(len(detector.detect(self.image, at + frame * .1)), 2)
        self.assertEqual(detector._palms.call_count, 2)

    def test_converging_tracks_are_deduplicated(self):
        detector = self.detector
        detector._previous = (observation(), replace(observation(), box=(.8, .1, .9, .2)))
        detector._shape = (240, 320, 3)
        hands = detector.detect(self.image, 1.)
        self.assertEqual(len(hands), 1)
        self.assertEqual(len(detector._previous), 1)
        self.assertEqual(detector._palms.call_count, 1)

    def test_rate_limit_and_old_frames_never_return_stale_observations(self):
        detector = self.detector
        detector.min_interval = .5
        with patch('cozmonaute.hand_landmarks.time.monotonic', return_value=100.):
            self.assertEqual(len(detector.detect(self.image, 1.)), 1)
            self.assertEqual(detector.detect(self.image, 1.1), ())
            self.assertTrue(detector.skipped)
        with patch('cozmonaute.hand_landmarks.time.monotonic', return_value=101.):
            self.assertEqual(detector.detect(self.image, 1.), ())
            self.assertEqual(detector.detect(self.image, .5), ())
            self.assertEqual(detector.detect(self.image, 1.2)[0].captured_at, 1.2)
        self.assertEqual(detector._hand.call_count, 2)

    def test_busy_frame_is_dropped(self):
        detector = self.detector
        with detector._busy:
            self.assertEqual(detector.detect(self.image, 1.), ())
        detector._hand.assert_not_called()

    def test_at_most_two_hands_and_no_duplicate_track_on_reacquisition(self):
        detector = self.detector
        detector._palms.return_value *= 3
        # Identical candidate boxes are suppressed even across track/detection.
        self.assertEqual(len(detector.detect(self.image, 1.)), 1)
        right = replace(observation(), box=(.8, .1, .9, .2))
        detector.reset_tracking()
        detector._hand.side_effect = [observation(), right, observation()]
        self.assertEqual(len(detector.detect(self.image, 1.1)), 2)
        detector._hand.side_effect = [observation(1.2), None, observation(1.2), right]
        self.assertEqual(len(detector.detect(self.image, 1.2)), 2)

    def test_no_tracking_runs_palm_model_every_time(self):
        detector = self.detector
        detector.tracking = False
        detector.detect(self.image, 1.)
        detector.detect(self.image, 1.1)
        self.assertEqual(detector._palms.call_count, 2)

    def test_inference_or_output_failure_discards_frame_and_recovers(self):
        for error in (cv2.error('synthetic inference error'), ValueError('bad output shape'),
                      IndexError('empty confidence')):
            with self.subTest(error=type(error).__name__):
                detector = self.detector
                detector.reset_tracking()
                detector._captured_at = None
                detector._hand.side_effect = error
                self.assertEqual(detector.detect(self.image, 1.), ())
                self.assertTrue(detector.available)
                self.assertTrue(detector.skipped)
                self.assertEqual(detector._previous, ())
                self.assertIn('skipped', detector.reason)
                self.assertFalse(detector._busy.locked())
                detector._hand.side_effect = lambda image, crop, at: observation(at)
                self.assertEqual(len(detector.detect(self.image, 1.1)), 1)
                self.assertFalse(detector.skipped)
                self.assertIsNone(detector.reason)

    def test_malformed_palm_output_does_not_escape_detect(self):
        detector = self.detector
        detector._palms = HandDetector._palms.__get__(detector)
        detector._palm = Mock()
        detector._palm.forward.return_value = (np.zeros((1, 18)), np.zeros(1))
        self.assertEqual(detector.detect(self.image, 1.), ())
        self.assertTrue(detector.available)
        self.assertIn('dimensions', detector.reason)

    def test_malformed_landmark_output_does_not_escape_detect(self):
        detector = self.detector
        detector._hand = HandDetector._hand.__get__(detector)
        detector._landmark = Mock()
        for confidence, landmarks in ((np.array([]), np.zeros((1, 63))),
                                      (np.array([[.9]]), np.zeros((1, 60)))):
            with self.subTest(shape=landmarks.shape, confidence=confidence.shape):
                detector._landmark.forward.return_value = (
                    landmarks, confidence, np.array([[.8]]), np.zeros((1, 63)))
                self.assertEqual(detector.detect(self.image, (detector._captured_at or 0.) + .1), ())
                self.assertTrue(detector.available)
                self.assertIn('skipped', detector.reason)

    def test_invalid_frames_rejected(self):
        for image in (np.zeros((0, 20), np.uint8), np.zeros((10, 10, 4), np.uint8),
                      np.zeros((10, 10), np.float32)):
            with self.subTest(shape=image.shape), self.assertRaises(ValueError):
                self.detector.detect(image, 1.)
        with self.assertRaises(ValueError):
            self.detector.detect(self.image, float('nan'))

    def test_palm_tensor_rgb_nhwc_letterbox_and_back_projection(self):
        detector = self.detector
        image = np.full((240, 320, 3), (10, 40, 200), np.uint8)
        regression = np.zeros((1, 2016, 18), np.float32)
        logits = np.full((1, 2016, 1), -100., np.float32)
        # Anchor 1152 is at (8,8). Place an upright palm at (96,96).
        regression[0, 1152, :4] = [88, 88, 40, 60]
        regression[0, 1152, 4:] = np.tile([88, 88], 7)
        regression[0, 1152, 4:6] = [88, 118]
        regression[0, 1152, 8:10] = [88, 58]
        logits[0, 1152] = 10
        detector._palm = Mock()
        detector._palm.forward.return_value = (regression, logits)
        crops = HandDetector._palms(detector, image)
        tensor = detector._palm.setInput.call_args.args[0]
        self.assertEqual(tensor.shape, (1, 192, 192, 3))
        self.assertEqual(tensor.dtype, np.float32)
        np.testing.assert_allclose(tensor[0, 96, 96], np.array([200, 40, 10]) / 255)
        self.assertEqual(float(tensor[0, :24].max()), 0.)
        self.assertEqual(float(tensor[0, 168:].max()), 0.)
        self.assertEqual(len(crops), 1)
        np.testing.assert_allclose(crops[0].center, [160, 70])
        self.assertAlmostEqual(crops[0].side, 260.)

    def test_landmark_tensor_and_output_contract(self):
        detector = self.detector
        detector._landmark = Mock()
        detector._landmark.forward.return_value = (
            np.tile([112., 112., 0.], (1, 21)), np.array([[.9]]),
            np.array([[.8]]), np.zeros((1, 63)))
        image = np.full((240, 320, 3), (10, 40, 200), np.uint8)
        hand = HandDetector._hand(detector, image, HandCrop((160, 120), 100, 0), 1.)
        tensor = detector._landmark.setInput.call_args.args[0]
        self.assertEqual(tensor.shape, (1, 224, 224, 3))
        self.assertEqual(tensor.dtype, np.float32)
        np.testing.assert_allclose(tensor[0, 112, 112], np.array([200, 40, 10]) / 255)
        self.assertEqual(hand.handedness, 'right')
        np.testing.assert_allclose(hand.points[0], [.5, .5, 0.])


class RealModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = os.environ.get('COZMONAUTE_MODELS')
        if not root:
            raise unittest.SkipTest('COZMONAUTE_MODELS non défini : modèles et photos locaux facultatifs.')
        root = Path(root)
        cls.directory = root / 'mains'
        if not all((cls.directory / spec.filename).is_file() for spec in MODEL_CATALOGUE):
            raise unittest.SkipTest('Modèles de mains locaux absents.')
        # The specified sibling of modeles takes priority over the legacy path.
        cls.images = next((p for p in (root.parent / 'images', root / 'images')
                           if all((p / name).is_file() for name in ('woman_hands.jpg', 'thumbs_up.jpg'))), None)
        if cls.images is None:
            raise unittest.SkipTest('Photos locales woman_hands.jpg et thumbs_up.jpg absentes.')
        cls.old_threads = cv2.getNumThreads()
        cv2.setNumThreads(1)
        cls.addClassCleanup(cv2.setNumThreads, cls.old_threads)

    def test_colour_photos_at_robot_resolution_and_tracking(self):
        detector = HandDetector(self.directory, min_interval=0.)
        self.assertTrue(detector.available, detector.reason)
        captured_at = 1.
        for name in ('woman_hands.jpg', 'thumbs_up.jpg'):
            with self.subTest(photo=name):
                image = cv2.imread(str(self.images / name))
                self.assertIsNotNone(image)
                image = cv2.resize(image, (320, 240))
                detector.reset_tracking()
                hands = detector.detect(image, captured_at)
                self.assertGreaterEqual(len(hands), 1)
                self.assertLessEqual(len(hands), 2)
                for hand in hands:
                    self.assertEqual(len(hand.points), 21)
                    self.assertEqual(len(hand.world_points), 21)
                    self.assertTrue(np.isfinite(hand.points).all())
                    self.assertIn(hand.handedness, ('left', 'right'))
                    self.assertGreaterEqual(hand.score, .5)
                    self.assertEqual(hand.captured_at, captured_at)
                if name == 'thumbs_up.jpg':
                    # On this upright reference, the thumb tip is above the wrist.
                    # This checks image-axis orientation beyond mere detection.
                    self.assertTrue(any(hand.points[4][1] < hand.points[0][1]
                                        for hand in hands))
                tracked = detector.detect(image, captured_at + .1)
                self.assertGreaterEqual(len(tracked), 1)
                self.assertNotIn('palm_inference', detector.last_timings)
                # Gray is supported, but its recall is deliberately not promised.
                detector.reset_tracking()
                detector.detect(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), captured_at + .2)
                self.assertTrue(detector.available, detector.reason)
                captured_at += 1.


if __name__ == '__main__':
    unittest.main()
