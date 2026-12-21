import math
import unittest

import numpy as np

from cozmonaute.localization import articulated_camera_transform, checked_transform, inverse_transform, native_marker_models, pose_transform, validate_models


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



