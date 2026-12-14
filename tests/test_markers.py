import base64
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

from cozmonaute.markers import MarkerCatalog, checked_quad, gray_image, square_pose_candidates


def synthetic_catalog():
    """Project-created square outlines and asymmetric interior shapes."""
    points = np.asarray([[x, y] for y in np.linspace(.04, .96, 16)
                         for x in np.linspace(.04, .96, 16)])
    patterns = []
    first = np.full((100, 100), 255, dtype=np.uint8)
    cv2.rectangle(first, (0, 0), (99, 99), 0, 12)
    cv2.rectangle(first, (25, 22), (42, 67), 0, -1)
    cv2.rectangle(first, (42, 51), (74, 67), 0, -1)
    second = np.full((100, 100), 255, dtype=np.uint8)
    cv2.rectangle(second, (0, 0), (99, 99), 0, 12)
    cv2.circle(second, (50, 43), 18, 0, -1)
    cv2.rectangle(second, (60, 63), (77, 76), 0, -1)
    document = {'format': 'cozmo-rea.marker-catalog.v1', 'points_xy': points.tolist(),
                'variants': [], 'samples': [], 'source': {'created_for_project': True}}
    for code, image in enumerate([first, second]):
        for turn in range(4):
            pattern = np.ascontiguousarray(np.rot90(image, turn))
            patterns.append(pattern)
            mapped = points.astype(np.float32) * 99
            values = cv2.remap(pattern, mapped[:, 0].reshape(1, -1), mapped[:, 1].reshape(1, -1), cv2.INTER_LINEAR)[0]
            variant = len(patterns) - 1
            document['variants'].append({'variant': variant, 'code': code, 'name': 'PROJECT_SHAPE_' + str(code)})
            document['samples'].append({'variant': variant, 'values_base64': base64.b64encode(values).decode()})
    return document, patterns


def projected_pattern(pattern, quad, size=(320, 240)):
    source = np.asarray([[0, 0], [99, 0], [99, 99], [0, 99]], dtype=np.float32)
    transform = cv2.getPerspectiveTransform(source, np.asarray(quad, dtype=np.float32))
    return cv2.warpPerspective(pattern, transform, size, borderValue=255)


class MarkerTests(unittest.TestCase):
    def setUp(self):
        self.document, self.patterns = synthetic_catalog()
        self.catalog = MarkerCatalog(self.document)
        self.quad = [[63, 35], [202, 51], [188, 202], [42, 181]]

    def test_samples_match_both_shapes_and_each_rotation(self):
        for variant, image in enumerate(self.patterns):
            result = self.catalog.observe_quad(image, [[0, 0], [99, 0], [99, 99], [0, 99]])['match']
            self.assertTrue(result['accepted'])
            self.assertEqual(result['variant'], variant)
            self.assertEqual(result['code'], variant // 4)
            self.assertFalse(result['orientation_ambiguous'])

    def test_projected_blurred_and_dimmed_quad_matches(self):
        image = projected_pattern(self.patterns[5], self.quad)
        image = cv2.GaussianBlur(image, (3, 3), .7)
        image = (image.astype(float) * .65 + 25).astype(np.uint8)
        result = self.catalog.observe_quad(image, self.quad)['match']
        self.assertTrue(result['accepted'], result)
        self.assertEqual(result['variant'], 5)

    def test_contour_entry_finds_project_created_marker(self):
        result = self.catalog.detect(projected_pattern(self.patterns[0], self.quad))
        self.assertGreater(result['candidates_examined'], 0)
        self.assertTrue(any(row['match']['code'] == 0 for row in result['observations']), result)
        self.assertFalse(result['hardware_validated'])

    def test_near_miss_corners_are_refined(self):
        quad = [[120, 80], [176, 84], [172, 138], [116, 134]]
        image = projected_pattern(self.patterns[1], quad)
        inside = [[124, 84], [172, 87], [168, 134], [120, 130]]
        rough = self.catalog.observe_quad(image, inside)
        self.assertFalse(rough['match']['accepted'], rough['match'])
        refined = self.catalog.refine_quad(image, rough, names={'PROJECT_SHAPE_0'})
        self.assertTrue(refined['match']['accepted'], refined['match'])
        self.assertEqual(refined['match']['variant'], 1)
        self.assertLess(np.abs(np.asarray(refined['corners_xy']) - quad).max(), 2.5)
        # Other names are left alone, and a far miss is not climbed.
        self.assertIs(self.catalog.refine_quad(image, rough, names={'PROJECT_SHAPE_1'}), rough)
        blank = self.catalog.observe_quad(np.full((240, 320), 128, np.uint8), inside)
        self.assertIs(self.catalog.refine_quad(image, blank), blank)

    def test_blank_and_noise_are_rejected(self):
        self.assertEqual(self.catalog.detect(np.full((100, 100), 200, dtype=np.uint8))['observations'], [])
        self.assertEqual(self.catalog.classify([130] * 256)['reason'], 'low_contrast')
        rng = np.random.default_rng(54)
        self.assertFalse(self.catalog.classify(rng.integers(0, 256, 256))['accepted'])

    def test_competing_types_and_orientations_preserve_ambiguity(self):
        same_type = copy.deepcopy(self.document)
        same_type['samples'][1]['values_base64'] = same_type['samples'][0]['values_base64']
        catalog = MarkerCatalog(same_type)
        values = base64.b64decode(self.document['samples'][0]['values_base64'])
        result = catalog.classify(list(values))
        self.assertTrue(result['accepted'])
        self.assertTrue(result['orientation_ambiguous'])
        self.assertEqual(result['possible_variants'], [0, 1])
        competing = copy.deepcopy(same_type)
        competing['variants'][1]['code'] = 99
        self.assertFalse(MarkerCatalog(competing).classify(list(values))['accepted'])

    def test_native_invalid_class_is_rejected(self):
        self.document['variants'][0]['name'] = 'MARKER_INVALID'
        values = list(base64.b64decode(self.document['samples'][0]['values_base64']))
        self.assertFalse(MarkerCatalog(self.document).classify(values)['accepted'])

    def test_flat_templates_are_rejected_without_nonfinite_scores(self):
        for sample in self.document['samples']:
            sample['values_base64'] = base64.b64encode(bytes([130] * 256)).decode()
        result = MarkerCatalog(self.document).classify(list(range(256)))
        self.assertEqual(result, {'accepted': False, 'reason': 'no_contrasting_template'})
        for kwargs in [{'max_error': 10 ** 1000}, {'min_margin': float('nan')}, {'max_error': True}]:
            with self.assertRaises(ValueError):
                self.catalog.classify(list(range(256)), **kwargs)


    def test_bad_catalogs_are_rejected(self):
        for key, value in [('points_xy', [[float('nan'), 0]] * 16), ('samples', []),
                           ('variants', [{'variant': 1, 'code': True, 'name': 'x'}])]:
            document = copy.deepcopy(self.document)
            document[key] = value
            with self.assertRaises(ValueError):
                MarkerCatalog(document)
        for value in ['!!!', 'YQ==', 18]:
            document = copy.deepcopy(self.document)
            document['samples'][0]['values_base64'] = value
            with self.assertRaises(ValueError):
                MarkerCatalog(document)

    def test_image_and_corner_inputs_are_validated(self):
        for value in [np.zeros((100, 100), dtype=float), np.zeros((1600, 1600), dtype=np.uint8),
                      np.zeros((10, 10), dtype=np.uint8), np.zeros((100, 100, 4), dtype=np.uint8)]:
            with self.assertRaises(ValueError):
                gray_image(value)
        for quad in [[[0, 0], [10, 10], [10, 0], [0, 10]],
                     [[0, 0], [0, 99], [99, 99], [99, 0]],
                     [[0, 0], [99, 0], [float('nan'), 99], [0, 99]],
                     [[0, 0], [101, 0], [99, 99], [0, 99]]]:
            with self.assertRaises(ValueError):
                checked_quad(quad, 100, 100)
        rgb = Image.fromarray(self.patterns[0]).convert('RGB')
        self.assertEqual(gray_image(rgb).shape, (100, 100))

    def test_catalog_file_bound_and_cli_image_entry(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            catalog_path = root / 'catalog.json'
            catalog_path.write_text(json.dumps(self.document))
            image_path = root / 'image.png'
            Image.fromarray(projected_pattern(self.patterns[4], self.quad)).save(image_path)
            process = subprocess.run([sys.executable, '-m', 'cozmonaute.markers', '--catalog', str(catalog_path),
                                      '--image', str(image_path)], capture_output=True, text=True, timeout=10)
            self.assertEqual(process.returncode, 0, process.stderr)
            result = json.loads(process.stdout)
            self.assertTrue(result['observations'])
            self.assertEqual(result['inputs']['image_size'], [320, 240])
            self.assertEqual(len(result['inputs']['catalog_file_sha256']), 64)
            self.assertEqual(len(result['software']['implementation_sha256']), 64)
            catalog_path.write_bytes(b' ' * 2_000_001)
            with self.assertRaises(ValueError):
                MarkerCatalog.load(catalog_path)

    def test_candidate_limit_is_reported(self):
        with self.assertRaises(ValueError):
            self.catalog.detect(self.patterns[0], max_candidates=0)
        result = self.catalog.detect(projected_pattern(self.patterns[0], self.quad), max_candidates=1)
        self.assertLessEqual(result['candidates_examined'], 1)
        self.assertTrue(result['candidate_limit_reached'])

    def test_cli_can_report_metric_candidates_with_input_identities(self):
        calibration = {'image_size': [320, 240], 'camera_matrix': [[300., 0, 160], [0, 300., 120], [0, 0, 1]],
                        'distortion': []}
        quad = [[137.5, 97.5], [182.5, 97.5], [182.5, 142.5], [137.5, 142.5]]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'catalog.json').write_text(json.dumps(self.document))
            (root / 'calibration.json').write_text(json.dumps(calibration))
            Image.fromarray(projected_pattern(self.patterns[0], quad)).save(root / 'image.png')
            command = [sys.executable, '-m', 'cozmonaute.markers', '--catalog', str(root / 'catalog.json'),
                       '--image', str(root / 'image.png'), '--calibration', str(root / 'calibration.json'),
                       '--side-mm', '30', '--quad', *[str(value) for point in quad for value in point]]
            process = subprocess.run(command, capture_output=True, text=True, timeout=10)
            self.assertEqual(process.returncode, 0, process.stderr)
            result = json.loads(process.stdout)
            self.assertEqual(len(result['inputs']['calibration_file_sha256']), 64)
            pose = result['observations'][0]['pose']
            self.assertFalse(pose['pose_selected'])
            np.testing.assert_allclose(pose['candidates'][0]['translation_mm'], [0, 0, 200], atol=1e-6)



class SquarePoseTests(unittest.TestCase):
    def setUp(self):
        self.calibration = {'image_size': [640, 480], 'camera_matrix': [[550., 0., 320.], [0., 555., 240.], [0., 0., 1.]],
                            'distortion': [.08, -.025, .001, -.002, .003]}
        self.side = 35.
        self.object_points = np.asarray([[-17.5, 17.5, 0], [17.5, 17.5, 0], [17.5, -17.5, 0], [-17.5, -17.5, 0]])
        self.rotation = np.asarray([2.82, .15, -.2])
        self.translation = np.asarray([12., -8., 210.])
        self.quad = cv2.projectPoints(self.object_points, self.rotation, self.translation,
                                      np.asarray(self.calibration['camera_matrix']), np.asarray(self.calibration['distortion']))[0][:, 0, :]

    def test_distorted_tilted_square_recovers_camera_pose(self):
        result = square_pose_candidates(self.quad, self.side, self.calibration, (640, 480),
                                        max_reprojection_rms_px=20)
        self.assertEqual(len(result['candidates']), 2)
        self.assertFalse(result['pose_selected'])
        best = result['candidates'][0]
        np.testing.assert_allclose(best['translation_mm'], self.translation, atol=1e-6)
        np.testing.assert_allclose(cv2.Rodrigues(np.asarray(best['rotation_vector_rad']))[0], cv2.Rodrigues(self.rotation)[0], atol=1e-6)
        self.assertLess(best['reprojection_rms_px'], 1e-6)
        self.assertGreater(result['candidates'][1]['reprojection_rms_px'], 0)

    def test_resolution_dimension_and_calibration_are_required(self):
        with self.assertRaises(ValueError):
            square_pose_candidates(self.quad, self.side, self.calibration, (320, 240))
        for side in [True, 0, -1, 10 ** 1000, float('nan')]:
            with self.assertRaises(ValueError):
                square_pose_candidates(self.quad, side, self.calibration, (640, 480))
        for field, value in [('distortion', [0] * 6), ('camera_matrix', [[0, 0, 0]] * 3),
                             ('image_size', [True, 480]), ('distortion', [float('inf')] * 4)]:
            calibration = dict(self.calibration, **{field: value})
            with self.assertRaises(ValueError):
                square_pose_candidates(self.quad, self.side, calibration, (640, 480))

    def test_exactly_frontal_square_has_verified_pose(self):
        matrix = np.asarray([[300., 0, 160], [0, 300., 120], [0, 0, 1]])
        rotation = np.asarray([np.pi, 0, 0])
        translation = np.asarray([0., 0., 200.])
        points = np.asarray([[-15., 15, 0], [15, 15, 0], [15, -15, 0], [-15, -15, 0]])
        quad = cv2.projectPoints(points, rotation, translation, matrix, None)[0][:, 0, :]
        calibration = {'image_size': [320, 240], 'camera_matrix': matrix.tolist(), 'distortion': []}
        result = square_pose_candidates(quad, 30, calibration, (320, 240))
        self.assertTrue(result['candidates'])
        best = result['candidates'][0]
        self.assertIn(best['solver'], ('IPPE_SQUARE', 'SQPNP'))
        self.assertLess(best['reprojection_rms_px'], 1e-6)
        np.testing.assert_allclose(best['translation_mm'], translation, atol=1e-6)

    def test_high_residual_primary_falls_back_to_sqpnp(self):
        real = cv2.solvePnPGeneric
        def solve(*args, flags):
            if flags == cv2.SOLVEPNP_IPPE_SQUARE:
                return (1, [np.asarray([[0.3], [0.], [0.]])], [np.asarray([[0.], [0.], [200.]])], None)
            return real(*args, flags=flags)
        with patch('cozmonaute.markers.cv2.solvePnPGeneric', side_effect=solve) as mocked:
            result = square_pose_candidates(self.quad, self.side, self.calibration, (640, 480))
        self.assertEqual(mocked.call_count, 2)
        self.assertTrue(result['candidates'])
        self.assertTrue(all(c['solver'] == 'SQPNP' for c in result['candidates']))

    def test_negative_depth_and_high_residual_solutions_are_excluded(self):
        bad = (2, [np.zeros((3, 1)), np.zeros((3, 1))],
               [np.asarray([[0.], [0.], [-200.]]), np.asarray([[0.], [0.], [200.]])], None)
        with patch('cozmonaute.markers.cv2.solvePnPGeneric', return_value=bad) as solve:
            result = square_pose_candidates(self.quad, self.side, self.calibration, (640, 480))
        self.assertEqual(result['candidates'], [])
        self.assertEqual(solve.call_count, 2)


if __name__ == '__main__':
    unittest.main()
