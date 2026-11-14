"""Error signal for the robot's docking controller, from a projected cube marker."""
import math
import unittest

import cv2
import numpy as np

from cozmonaute.firmware_dock import DISTANCE_SCALE, error_signal
from cozmonaute.perception import CUBE_MARKER_MM, DEFAULT_CALIBRATION


def project(forward, left, yaw_deg, head_deg=0.0, height=0.0):
    """Corners of a vertical cube marker at (forward, left) mm, turned by yaw (0 = facing the robot)."""
    w = CUBE_MARKER_MM / 2
    yaw = math.radians(yaw_deg)
    # Marker corners in the robot frame (x forward, y left, z up), face toward -x when yaw is 0.
    pts = []
    for dy, dz in ((w, w), (-w, w), (-w, -w), (w, -w)):
        x = forward - dy * math.sin(yaw)
        y = left + dy * math.cos(yaw)
        pts.append((x, y, height + dz))
    h = math.radians(head_deg)
    cam = []
    for x, y, z in pts:
        # Robot -> camera optical (X right, Y down, Z forward), head tilted up by h.
        X, Y0, Z0 = -y, -z, x
        Z = Z0 * math.cos(h) - Y0 * math.sin(h)
        Y = Z0 * math.sin(h) + Y0 * math.cos(h)
        cam.append((X, Y, Z))
    matrix = np.array(DEFAULT_CALIBRATION['camera_matrix'], float)
    image = cv2.projectPoints(np.array(cam, float), np.zeros(3), np.zeros(3), matrix, None)[0][:, 0, :]
    return image.tolist()


class ErrorSignalTests(unittest.TestCase):
    def test_square_marker_ahead(self):
        s = error_signal(project(150, 10, 0), 0.0)
        self.assertAlmostEqual(s.x_mm, 150 * DISTANCE_SCALE, delta=2)
        self.assertAlmostEqual(s.y_mm, 10 * DISTANCE_SCALE, delta=2)
        self.assertLess(abs(s.angle_rad), math.radians(4))

    def test_head_tilt_is_compensated(self):
        s = error_signal(project(150, 0, 0, head_deg=-15, height=-40), math.radians(-15))
        self.assertAlmostEqual(s.x_mm, 150 * DISTANCE_SCALE, delta=3)

    def test_turned_marker_gives_an_angle_with_its_sign(self):
        left = error_signal(project(120, 0, 25), 0.0)
        right = error_signal(project(120, 0, -25), 0.0)
        self.assertGreater(abs(left.angle_rad), math.radians(15))
        self.assertLess(left.angle_rad * right.angle_rad, 0)


if __name__ == '__main__':
    unittest.main()


class TrackingHelpersTests(unittest.TestCase):
    def test_predicted_corners_grow_and_slide(self):
        from cozmonaute.firmware_dock import predict_corners
        corners = [[150, 100], [170, 100], [170, 120], [150, 120]]
        closer = predict_corners(corners, 200, 50, 0.0)
        self.assertAlmostEqual(closer[1][0] - closer[0][0], 20 * 200 / 150, delta=.01)
        turned = predict_corners(corners, 200, 0, .05)
        self.assertGreater(turned[0][0], 150)

    def test_angle_follows_the_previous_choice(self):
        corners = project(120, 0, 2)
        a = error_signal(corners, 0.0, previous_angle=math.radians(-20))
        b = error_signal(corners, 0.0, previous_angle=math.radians(20))
        self.assertLessEqual(abs(a.angle_rad - math.radians(-20)), abs(b.angle_rad - math.radians(-20)) + 1e-9)
