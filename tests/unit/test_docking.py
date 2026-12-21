"""Return to charger by odometry: charger memory, approach, reverse."""
import math
import unittest

from cozmonaute.navigation import angle, charger_frame, dock_reverse_command, PoseSample, predock_goal

def simulate_reverse(x, y, heading, home, steps=400, dt=.05, track=108.0, deadband=10.0):
    for _ in range(steps):
        left, right = dock_reverse_command(PoseSample(x, y, heading, 1, 1, 0.0), home)
        left, right = (0.0 if abs(v) < deadband else v for v in (left, right))
        v = (left + right) / 2
        x += v * math.cos(heading) * dt
        y += v * math.sin(heading) * dt
        heading = angle(heading + (right - left) / track * dt)
        if charger_frame((x, y), home)[0] <= 0:
            break
    return charger_frame((x, y), home), heading


class ReverseControlTests(unittest.TestCase):
    def test_frame_and_predock_geometry(self):
        home = (10.0, 20.0, math.pi / 2)
        self.assertEqual(tuple(round(v, 6) for v in predock_goal(home)), (10.0, 120.0, round(math.pi / 2, 6)))
        along, lateral = charger_frame((0.0, 120.0), home)
        self.assertAlmostEqual(along, 100.0)
        self.assertAlmostEqual(lateral, 10.0)

    def test_reverse_converges_onto_axis_from_offset_and_angle(self):
        for home in ((0.0, 0.0, 0.0), (50.0, -30.0, 2.5)):
            # Envelope handed over by the approach (5 mm / 0.06 rad tolerances, plus margin).
            for lateral, dh in ((8.0, 0.0), (-8.0, .1), (5.0, -.1), (0.0, .1)):
                h = home[2]
                start_x = home[0] + 100 * math.cos(h) - lateral * math.sin(h)
                start_y = home[1] + 100 * math.sin(h) + lateral * math.cos(h)
                with self.subTest(home=home, lateral=lateral, dh=dh):
                    (along, lat), heading = simulate_reverse(start_x, start_y, h + dh, home)
                    self.assertLessEqual(along, 0.5)
                    self.assertLess(abs(lat), 5.0)
                    self.assertLess(abs(angle(heading - h)), .12)

    def test_commands_always_back_up_above_deadband(self):
        for lateral in (-60, -5, 0, 5, 60):
            left, right = dock_reverse_command(PoseSample(100, lateral, 0.0, 1, 1, 0.0), (0, 0, 0))
            self.assertLess(left, -10)
            self.assertLess(right, -10)


if __name__ == '__main__':
    unittest.main()


