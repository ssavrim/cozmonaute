import json
import os
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np

from cozmonaute.markers import MarkerCatalog, square_pose_candidates
from cozmonaute.robot import RobotSession
from support.markers import synthetic_catalog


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


def project_library():
    """A PyCozmo marker library of two project-made symbols, plus the invalid one, laid out like the prepared file."""
    from cozmonaute.pycozmo_ext.markers import MarkerLibrary, MarkerType
    grid, low, high = 32, .21817017, .78182983
    ix, iy = np.meshgrid(np.arange(grid), np.arange(grid), indexing='ij')
    step = (high - low) / (grid - 1)
    first = np.full((grid, grid), 255, dtype=np.uint8)
    first[4:28, 4:10] = 0
    first[20:28, 4:26] = 0
    second = np.full((grid, grid), 255, dtype=np.uint8)
    second[3:12, 3:29] = 0
    second[18:24, 18:29] = 0
    orders = [[0, 1, 2, 3], [1, 3, 0, 2], [3, 2, 1, 0], [2, 0, 3, 1]]
    rows, types, angles, corner_orders = [], [], [], []
    for kind, symbol in ((MarkerType.CHARGER, first), (MarkerType.LIGHTCUBEI_FRONT, second)):
        for turn in range(4):
            rows.append(np.rot90(symbol, -turn).T.reshape(-1))      # x changes slowest
            types.append(int(kind))
            angles.append(90.0 * turn)
            corner_orders.append(orders[turn])
    rows.append(np.full(grid * grid, 128, dtype=np.uint8))
    types.append(int(MarkerType.INVALID))
    angles.append(0.0)
    corner_orders.append([0, 0, 0, 0])
    library = MarkerLibrary(
        probes=np.asarray(rows, dtype=np.uint8), labels=np.arange(len(rows), dtype=np.int16),
        types=np.asarray(types, dtype=np.int32), orientations=np.asarray(angles, dtype=np.float32),
        corner_orders=np.asarray(corner_orders, dtype=np.int32),
        centers_x=(low + ix * step).reshape(-1).astype(np.float32),
        centers_y=(low + iy * step).reshape(-1).astype(np.float32),
        offsets_x=np.zeros(1, dtype=np.float32), offsets_y=np.zeros(1, dtype=np.float32))
    return library, {'MARKER_CHARGER': first, 'MARKER_LIGHTCUBEI_FRONT': second}


def printed_marker(symbol, size=200):
    """The whole marker: dark frame, white gap, symbol in the middle."""
    image = np.full((size, size), 255, dtype=np.uint8)
    cv2.rectangle(image, (0, 0), (size - 1, size - 1), 0, size // 10)
    low, high = round(.209 * size), round(.791 * size)
    image[low:high, low:high] = cv2.resize(symbol, (high - low, high - low), interpolation=cv2.INTER_NEAREST)
    return image


class LibraryCatalogTests(unittest.TestCase):
    """The catalog built from the marker library that PyCozmo prepares."""

    def setUp(self):
        self.library, self.symbols = project_library()
        self.catalog = MarkerCatalog.from_library(self.library)

    def test_names_codes_and_orientations(self):
        for label in range(8):
            variant = self.catalog.variants[label]
            self.assertEqual(variant['code'], int(self.library.types[label]))
            self.assertEqual(variant['native_orientation_degrees'], label % 4 * 90)
        self.assertEqual(self.catalog.variants[8]['name'], 'MARKER_INVALID')
        self.assertNotIn('canonical_corner_order', self.catalog.variants[8])

    def test_each_printed_marker_is_found_in_each_rotation(self):
        for name, symbol in self.symbols.items():
            for turn in range(4):
                with self.subTest(name=name, turn=turn):
                    image = np.full((300, 300), 235, dtype=np.uint8)
                    image[50:250, 50:250] = np.rot90(printed_marker(symbol), -turn)
                    found = self.catalog.detect(image, refine=True)['observations']
                    # The frame has an outer and an inner outline.
                    self.assertEqual({o['match']['name'] for o in found}, {name})
                    self.assertEqual({o['match']['native_orientation_degrees'] for o in found}, {turn * 90})

    def test_corners_agree_with_pycozmo(self):
        from cozmonaute.pycozmo_ext.markers import MarkerDetector
        detector = MarkerDetector(self.library)
        for turn in range(4):
            with self.subTest(turn=turn):
                image = np.full((300, 300), 235, dtype=np.uint8)
                image[50:250, 50:250] = np.rot90(printed_marker(self.symbols['MARKER_CHARGER']), -turn)
                expected = detector.detect(image)[0].corners[[0, 2, 3, 1]]      # clockwise from the marker's top left
                found = max(self.catalog.detect(image)['observations'], key=lambda o: np.ptp(o['corners_xy']))
                order = self.catalog.variants[found['match']['variant']]['canonical_corner_order']
                np.testing.assert_allclose(np.asarray(found['corners_xy'])[list(order)], expected, atol=2)


class SessionCatalogTests(unittest.TestCase):
    """Where the session takes its marker catalog from."""

    def session(self, root, library):
        session = RobotSession.__new__(RobotSession)
        session._marker_catalog = None
        session.media = SimpleNamespace(originals=lambda: root and SimpleNamespace(root=root),
                                        marker_library=lambda: library)
        return session

    def test_library_is_used_without_a_json_catalog(self):
        catalog = self.session(None, project_library()[0])._marker_catalog_loaded()
        self.assertEqual(catalog.variants[0]['name'], 'MARKER_CHARGER')

    def test_a_json_catalog_is_no_longer_read(self):
        # PyCozmo's library holds the same symbols as the former marker-catalog-local.json.
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'marker-catalog-local.json'
            path.write_text(json.dumps(synthetic_catalog()[0]), encoding='utf-8')
            self.assertIsNone(self.session(Path(folder), None)._marker_catalog_loaded())
            catalog = self.session(Path(folder), project_library()[0])._marker_catalog_loaded()
        self.assertEqual(catalog.variants[0]['name'], 'MARKER_CHARGER')

    def test_nothing_available(self):
        self.assertIsNone(self.session(None, None)._marker_catalog_loaded())



class MediaMarkerLibraryTests(unittest.TestCase):
    """Where the marker library is found: the resources in use, then PyCozmo's resource directory."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, PYCOZMO_DIR=str(self.home / 'pycozmo'), COZMO_RESOURCES=''))
        self.library = project_library()[0]

    def save(self, root):
        from cozmonaute.pycozmo_ext import markers
        path = root / markers.LIBRARY_FILENAME
        path.parent.mkdir(parents=True, exist_ok=True)
        self.library.save(str(path))
        return path

    def test_library_of_the_resources_in_use_in_either_layout(self):
        from cozmonaute.media import MediaLibrary
        manual = self.home / 'manual'
        path = self.save(manual / 'obb/assets')         # obb/assets/cozmo_resources/config/engine/vision
        media = MediaLibrary(manual, self.home / 'creations')
        self.assertEqual(media.marker_library_path(), path)
        self.assertEqual(MarkerCatalog.from_library(media.marker_library()).variants[0]['name'], 'MARKER_CHARGER')
        prepared = self.home / 'prepared'
        path = self.save(prepared)
        self.assertEqual(MediaLibrary(prepared, self.home / 'creations').marker_library_path(), path)

    def test_pycozmo_directory_is_the_fallback_and_nothing_is_none(self):
        from cozmonaute.pycozmo_ext import resources
        from cozmonaute.media import MediaLibrary
        media = MediaLibrary(self.home / 'manual', self.home / 'creations')
        self.assertIsNone(media.marker_library_path())
        self.assertIsNone(media.marker_library())
        with self.assertRaisesRegex(ValueError, 'marker catalog is missing'):
            media.cube_symbol(1)
        path = self.save(resources.resource_root())
        self.assertEqual(media.marker_library_path(), path)
        self.assertIsNotNone(media.marker_library())

    def test_unreadable_library_is_none(self):
        from cozmonaute.media import MediaLibrary
        root = self.home / 'prepared'
        self.save(root).write_bytes(b'not a library')
        self.assertIsNone(MediaLibrary(root, self.home / 'creations').marker_library())


if __name__ == '__main__':
    unittest.main()
