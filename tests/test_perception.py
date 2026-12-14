"""Charger pose from marker sightings: best pose candidate, calibration constants."""
import math
import unittest
from unittest.mock import Mock

import cv2
import numpy as np

from cozmonaute.markers import rectangle_pose_candidates
from cozmonaute.perception import (CHARGER_MARKER_MM, DEFAULT_CALIBRATION, MARKER_TO_DOCK_MM, Sighting,
                                  charger_dock_pose, detect_markers)


class CloseCubeDetectionTests(unittest.TestCase):
    def test_default_search_keeps_distant_markers_even_when_a_near_cube_is_visible(self):
        from PIL import Image
        native = {'match': {'accepted': True, 'name': 'MARKER_LIGHTCUBEI_FRONT'},
                  'corners_xy': [(40, 40), (80, 40), (80, 80), (40, 80)]}
        distant = {'match': {'accepted': True, 'name': 'MARKER_LIGHTCUBEJ_FRONT'},
                   'corners_xy': [(160, 80), (200, 80), (200, 120), (160, 120)]}
        catalog = Mock()
        catalog.detect.side_effect = [{'observations': [native]}, {'observations': [distant]}]
        result = detect_markers(catalog, Image.new('L', (320, 240)))
        self.assertEqual({row['match']['name'] for row in result['observations']},
                         {'MARKER_LIGHTCUBEI_FRONT', 'MARKER_LIGHTCUBEJ_FRONT'})


def sighting(normals, x=-24.2, y=0.0):
    return Sighting('charger', 'MARKER_CHARGER', x, y, tuple(normals), 150.0, 0.0, 0.0)


class ChargerDockPoseTests(unittest.TestCase):
    def test_best_candidate_wins_over_its_mirror(self):
        # Robot 20° off the axis: the mirror candidate sits at 40°. Mixing both used to
        # drag the estimate toward the mirror; the best candidates must decide.
        found = [sighting((math.radians(1), math.radians(40))), sighting((math.radians(-2), math.radians(39))),
                 sighting((math.radians(0), math.radians(41)))]
        x, y, heading = charger_dock_pose(found)
        self.assertAlmostEqual(heading, 0.0, delta=math.radians(1))
        self.assertAlmostEqual(x, -24.2 + MARKER_TO_DOCK_MM, delta=.5)

    def test_needs_enough_sightings(self):
        self.assertIsNone(charger_dock_pose([sighting((0.0,))] * 2))
        self.assertIsNotNone(charger_dock_pose([sighting((0.0,))] * 2, minimum=2))

    def test_lowest_reprojection_candidate_is_usually_the_true_one(self):
        """Simulated 25° yaw at 150 mm, 0.4 px corner noise: candidates[0] is right most of the time."""
        rng = np.random.default_rng(3)
        matrix = np.array(DEFAULT_CALIBRATION['camera_matrix'], float)
        w, h = CHARGER_MARKER_MM
        corners = np.array([[-w / 2, -h / 2, 0], [w / 2, -h / 2, 0], [w / 2, h / 2, 0], [-w / 2, h / 2, 0]], float)
        right = 0
        for _ in range(60):
            yaw = math.radians(25) * rng.choice([-1, 1])
            rotation = cv2.Rodrigues(np.array([0, yaw, 0.0]))[0]
            translation = np.array([rng.uniform(-15, 15), 5.0, 150.0])
            pts = cv2.projectPoints(corners, cv2.Rodrigues(rotation)[0], translation, matrix, None)[0][:, 0, :]
            pts += rng.normal(0, .4, pts.shape)
            found = rectangle_pose_candidates(pts.tolist(), w, h, DEFAULT_CALIBRATION, (320, 240))['candidates']

            def line_yaw(rotation_vector):
                n = cv2.Rodrigues(np.array(rotation_vector))[0][:, 2]
                return math.atan(n[0] / n[2])
            truth = math.atan(rotation[0, 2] / rotation[2, 2])
            errors = [abs(line_yaw(c['rotation_vector_rad']) - truth) for c in found[:2]]
            right += len(errors) == 1 or errors[0] < errors[1]
        self.assertGreaterEqual(right, 50)


if __name__ == '__main__':
    unittest.main()
