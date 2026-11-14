import base64
import copy
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

from cozmonaute.localization import (articulated_camera_transform, checked_transform, inverse_transform,
                                    native_marker_models, object_pose_hypotheses, pose_transform, validate_models)
from cozmonaute.markers import MarkerCatalog, rectangle_pose_candidates


def make_catalog(name, code=2):
    values = base64.b64encode(bytes([0, 255] * 8)).decode()
    document = {'format': 'cozmo-rea.marker-catalog.v1',
                'points_xy': [[x, y] for x in (.2, .4, .6, .8) for y in (.2, .4, .6, .8)],
                'variants': [], 'samples': []}
    orders = [[0, 1, 2, 3], [1, 3, 0, 2], [3, 2, 1, 0], [2, 0, 3, 1]]
    for turn, order in enumerate(orders):
        document['variants'].append({'variant': turn, 'code': code, 'name': name,
                                      'native_corner_permutation': order})
        document['samples'].append({'variant': turn, 'values_base64': values})
    return document


class GeometryTests(unittest.TestCase):
    def test_native_faces_are_centered_and_normal_points_outward(self):
        models = validate_models(native_marker_models())
        self.assertEqual(len(models), 19)
        for name, model in models.items():
            transform = checked_transform(model['object_from_marker'])
            if name == 'MARKER_CHARGER':
                self.assertEqual(model['marker_size_mm'], [27, 20])
                np.testing.assert_allclose(transform[:3, 3], [86, 0, 22])
                self.assertEqual(model['object_bounds_mm'], [0, -40, 0, 96, 40, 31])
            else:
                self.assertEqual(model['marker_size_mm'], [25, 25])
                np.testing.assert_allclose(transform[:3, 2], transform[:3, 3] / 22, atol=1e-14)
                self.assertAlmostEqual(np.linalg.norm(transform[:3, 3]), 22)

    def test_transform_inverse_and_input_copy(self):
        transform = pose_transform([.2, -.4, .8], [25, -40, 12])
        np.testing.assert_allclose(inverse_transform(transform) @ transform, np.eye(4), atol=1e-14)
        copied = checked_transform(transform)
        copied[0, 3] = 900
        self.assertEqual(transform[0, 3], 25)

    def test_negative_y_head_rotation_uses_explicit_pivot(self):
        pivot = pose_transform([0, 0, 0], [1, 2, 3])
        camera_zero = pose_transform([0, 0, 0], [10, 0, 0])
        transform = articulated_camera_transform(pivot, camera_zero, math.pi / 2)
        np.testing.assert_allclose(transform[:3, 3], [1, 2, 13], atol=1e-14)
        np.testing.assert_allclose(articulated_camera_transform(pivot, camera_zero, 0), pivot @ camera_zero)
        for bad in [True, float('nan'), 10 ** 1000]:
            with self.assertRaises(ValueError):
                articulated_camera_transform(pivot, camera_zero, bad)

    def test_improper_nonfinite_and_nonrigid_matrices_are_rejected(self):
        for transform in [np.diag([-1., 1, 1, 1]), np.diag([2., 1, 1, 1]), np.zeros((4, 4)),
                          np.full((4, 4), float('nan')), np.full((4, 4), 1e300)]:
            with self.assertRaises(ValueError):
                checked_transform(transform)
        transform = np.eye(4)
        transform[0, 3] = 1_000_001
        with self.assertRaises(ValueError):
            checked_transform(transform)

    def test_model_input_validation(self):
        for field, value in [('marker_size_mm', [True, 20]), ('marker_size_mm', [27]),
                             ('object_type', ''), ('object_bounds_mm', [1, 0, 0, 0, 1, 1]),
                             ('object_from_marker', np.zeros((4, 4)).tolist()), ('unknown', 1)]:
            models = native_marker_models()
            models['markers']['MARKER_CHARGER'][field] = value
            with self.assertRaises(ValueError):
                validate_models(models)



class ObjectLocalizationTests(unittest.TestCase):
    def setUp(self):
        self.calibration = {'image_size': [640, 480], 'camera_matrix': [[550., 0, 320], [0, 555., 240], [0, 0, 1]],
                            'distortion': [.03, -.01, .001, -.002, .003]}
        self.camera_from_marker = pose_transform([2.94, .04, -.1], [8, -4, 220])
        self.world_from_camera = pose_transform([.1, -.4, 1.2], [150, -50, 65])
        self.models = native_marker_models()
        self.catalog_document = make_catalog('MARKER_CHARGER')
        self.catalog = MarkerCatalog(self.catalog_document)
        self.quad = self.project(27, 20)

    def project(self, width, height):
        points = np.asarray([[-width / 2, height / 2, 0], [width / 2, height / 2, 0],
                             [width / 2, -height / 2, 0], [-width / 2, -height / 2, 0]])
        rotation = cv2.Rodrigues(self.camera_from_marker[:3, :3])[0]
        return cv2.projectPoints(points, rotation, self.camera_from_marker[:3, 3],
                                 np.asarray(self.calibration['camera_matrix']), np.asarray(self.calibration['distortion']))[0][:, 0, :]

    def observation(self, turn=0, name='MARKER_CHARGER', code=2):
        order = self.catalog.variants[turn]['canonical_corner_order']
        raw = np.empty((4, 2))
        raw[list(order)] = self.quad
        return {'corners_xy': raw.tolist(), 'match': {'accepted': True, 'name': name, 'code': code,
                                                    'possible_variants': [turn]}}

    def test_rectangle_reconstruction_uses_both_dimensions(self):
        result = rectangle_pose_candidates(self.quad, 27, 20, self.calibration, (640, 480))
        self.assertEqual(result['marker_size_mm'], [27, 20])
        self.assertEqual(result['candidates'][0]['solver'], 'IPPE')
        np.testing.assert_allclose(result['candidates'][0]['translation_mm'], [8, -4, 220], atol=1e-7)
        self.assertLess(result['candidates'][0]['reprojection_rms_px'], 1e-7)
        for size in [(0, 20), (27, True), (27, float('nan'))]:
            with self.assertRaises(ValueError):
                rectangle_pose_candidates(self.quad, *size, self.calibration, (640, 480))

    def test_each_orientation_recovers_same_charger_origin_in_world(self):
        model = self.models['markers']['MARKER_CHARGER']
        expected = self.camera_from_marker @ inverse_transform(model['object_from_marker'])
        for turn in range(4):
            result = object_pose_hypotheses(self.observation(turn), self.catalog, self.models,
                                            self.calibration, (640, 480), self.world_from_camera)
            best = result['candidates'][0]
            np.testing.assert_allclose(best['camera_from_object'], expected, atol=1e-7)
            np.testing.assert_allclose(best['world_from_object'], self.world_from_camera @ expected, atol=1e-7)
            bounds = best['world_bounds_mm']
            self.assertTrue(all(bounds[i] < bounds[i + 3] for i in range(3)))
            self.assertFalse(result['pose_selected'])
            self.assertFalse(result['radio_associated'])
            self.assertEqual(result['capture_synchronization'], 'unverified')

    def test_all_cube_faces_recover_object_pose_from_same_canonical_frame(self):
        self.quad = self.project(25, 25)
        for name, model in self.models['markers'].items():
            if name == 'MARKER_CHARGER':
                continue
            catalog = MarkerCatalog(make_catalog(name, code=6))
            observation = self.observation(name=name, code=6)
            result = object_pose_hypotheses(observation, catalog, self.models, self.calibration, (640, 480))
            expected = self.camera_from_marker @ inverse_transform(model['object_from_marker'])
            np.testing.assert_allclose(result['candidates'][0]['camera_from_object'], expected, atol=1e-7)

    def test_same_type_orientation_hypotheses_are_preserved(self):
        self.quad = self.project(25, 25)
        name = 'MARKER_LIGHTCUBEI_FRONT'
        catalog = MarkerCatalog(make_catalog(name, code=6))
        observation = self.observation(name=name, code=6)
        observation['match']['possible_variants'] = [0, 1, 2, 3]
        result = object_pose_hypotheses(observation, catalog, self.models, self.calibration, (640, 480))
        self.assertEqual({row['variant'] for row in result['candidates']}, {0, 1, 2, 3})
        self.assertFalse(result['pose_selected'])

    def test_rectangle_geometry_filters_incompatible_quarter_turns(self):
        observation = self.observation()
        observation['match']['possible_variants'] = [0, 1, 2, 3]
        result = object_pose_hypotheses(observation, self.catalog, self.models, self.calibration, (640, 480))
        self.assertEqual({row['variant'] for row in result['candidates']}, {0, 2})

    def test_no_identity_or_orientation_is_invented(self):
        observation = self.observation()
        observation['match']['accepted'] = False
        result = object_pose_hypotheses(observation, self.catalog, self.models, self.calibration, (640, 480))
        self.assertEqual(result['reason'], 'marker_not_accepted')
        observation['match'].update(accepted=True, name='OWN_UNKNOWN_OBJECT')
        result = object_pose_hypotheses(observation, self.catalog, self.models, self.calibration, (640, 480))
        self.assertEqual(result['reason'], 'object_geometry_unavailable')
        observation = self.observation()
        document = copy.deepcopy(self.catalog_document)
        for variant in document['variants']:
            variant.pop('native_corner_permutation')
        result = object_pose_hypotheses(observation, MarkerCatalog(document), self.models, self.calibration, (640, 480))
        self.assertEqual(result['reason'], 'orientation_unavailable')
        self.assertEqual(result['candidates'], [])

    def test_native_and_canonical_corner_orders_are_checked(self):
        self.assertEqual(self.catalog.variants[1]['canonical_corner_order'], (3, 0, 1, 2))
        for field, value in [('native_corner_permutation', [0, 0, 2, 3]),
                             ('canonical_corner_order', [0, 1, 3, 2]), ('canonical_corner_order', [True, 1, 2, 3])]:
            document = copy.deepcopy(self.catalog_document)
            document['variants'][0][field] = value
            with self.assertRaises(ValueError):
                MarkerCatalog(document)

    def test_observation_identity_must_match_referenced_variant(self):
        for variants in [[False], [999], [0, 0]]:
            observation = self.observation()
            observation['match']['possible_variants'] = variants
            with self.assertRaises(ValueError):
                object_pose_hypotheses(observation, self.catalog, self.models, self.calibration, (640, 480))
        observation = self.observation(code=8)
        with self.assertRaises(ValueError):
            object_pose_hypotheses(observation, self.catalog, self.models, self.calibration, (640, 480))

    def test_cli_binds_catalog_image_and_world_context(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            catalog = root / 'catalog.json'
            catalog.write_text(json.dumps(self.catalog_document))
            document = {'format': 'cozmo-rea.marker-observations.v1', 'observations': [self.observation()],
                        'inputs': {'catalog_file_sha256': hashlib.sha256(catalog.read_bytes()).hexdigest(),
                                   'image_rgb_sha256': 'a' * 64, 'image_size': [640, 480]}}
            (root / 'observations.json').write_text(json.dumps(document))
            (root / 'calibration.json').write_text(json.dumps(self.calibration))
            context = {'format': 'cozmo-rea.camera-world-context.v1', 'image_rgb_sha256': 'a' * 64,
                       'origin_id': 7, 'session_reference': 'b' * 32, 'capture_id': 'synthetic-frame-1',
                       'world_from_camera': self.world_from_camera.tolist()}
            (root / 'world.json').write_text(json.dumps(context))
            command = [sys.executable, '-m', 'cozmonaute.localization', '--catalog', str(catalog),
                       '--observations', str(root / 'observations.json'), '--calibration', str(root / 'calibration.json'),
                       '--native-models', '--world-context', str(root / 'world.json')]
            process = subprocess.run(command, capture_output=True, text=True, timeout=10)
            self.assertEqual(process.returncode, 0, process.stderr)
            result = json.loads(process.stdout)
            self.assertTrue(result['observations'][0]['candidates'])
            self.assertEqual(result['world_context']['origin_id'], 7)
            context['image_rgb_sha256'] = 'c' * 64
            (root / 'world.json').write_text(json.dumps(context))
            self.assertNotEqual(subprocess.run(command, capture_output=True, timeout=10).returncode, 0)


    def test_rectangle_cli_entry_preserves_measured_width_and_height(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'catalog.json').write_text(json.dumps(self.catalog_document))
            (root / 'calibration.json').write_text(json.dumps(self.calibration))
            Image.new('RGB', (640, 480), 'white').save(root / 'image.png')
            command = [sys.executable, '-m', 'cozmonaute.markers', '--catalog', str(root / 'catalog.json'),
                       '--calibration', str(root / 'calibration.json'), '--size-mm', '27', '20',
                       '--image', str(root / 'image.png'), '--quad', *[str(n) for point in self.quad for n in point]]
            process = subprocess.run(command, capture_output=True, text=True, timeout=10)
            self.assertEqual(process.returncode, 0, process.stderr)
            pose = json.loads(process.stdout)['observations'][0]['pose']
            self.assertEqual(pose['marker_size_mm'], [27., 20.])
            self.assertEqual(pose['candidates'][0]['solver'], 'IPPE')
