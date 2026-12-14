from dataclasses import replace
import math
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from cozmonaute.navigation import (FloorMap, NavigationPlan, NavigationRequest, NavigationRun,
                                  PoseSample, angle, plan_navigation, segment_intersects_rectangle)


def request(goal=(200, 0, 0), obstacles=(), clearance=20):
    return NavigationRequest.parse({'origin_id': 1,
        'goal': dict(zip(('x_mm', 'y_mm', 'heading_rad'), goal)),
        'map': {'bounds_mm': [-100, -200, 350, 200], 'obstacles_mm': list(obstacles),
                'cell_mm': 20, 'clearance_mm': clearance}})


def pose(x=0, y=0, heading=0, now=0, origin=1, frame=0, left=0, right=0):
    return PoseSample(x, y, heading, origin, frame, now, left, right)


class NavigationGeometryTests(unittest.TestCase):
    def test_wire_example_keeps_origin_and_heading_at_the_observed_pc_offsets(self):
        from pycozmo import protocol_encoder as protocol
        packet = protocol.RobotState(pose_frame_id=7, pose_origin_id=9, pose_x=12.5,
                                     pose_y=-34.0, pose_angle_rad=.75, cliff_data_raw=[0] * 4)
        data = packet.to_bytes()
        self.assertEqual(len(data), 91)
        self.assertEqual(struct.unpack_from('<II', data, 4), (7, 9))
        self.assertEqual(struct.unpack_from('<ff', data, 12), (12.5, -34.0))
        self.assertEqual(struct.unpack_from('<f', data, 24)[0], .75)

    def test_segment_collision_handles_parallel_touching_and_interior_cases(self):
        rect = (10, 10, 20, 20)
        self.assertFalse(segment_intersects_rectangle((0, 0), (0, 30), rect))
        self.assertTrue(segment_intersects_rectangle((10, 0), (10, 30), rect))
        self.assertTrue(segment_intersects_rectangle((0, 0), (30, 30), rect))
        self.assertTrue(segment_intersects_rectangle((15, 15), (16, 16), rect))
        self.assertFalse(segment_intersects_rectangle((0, 0), (9, 9), rect))
        floor = FloorMap((0, 0, 100, 100), ((40, 40, 60, 60),), clearance_mm=10)
        self.assertFalse(floor.point_clear((5, 20)))
        self.assertFalse(floor.point_clear((30, 50)))
        self.assertTrue(floor.segment_clear((10, 10), (90, 10)))

    def test_astar_detour_and_simplification_preserve_continuous_clearance(self):
        req = request(obstacles=((80, -30, 120, 30),))
        plan = plan_navigation(req, pose())
        self.assertGreater(plan.length_mm, 200)
        self.assertGreater(plan.expanded_nodes, 0)
        self.assertEqual(plan.points[0], (0, 0))
        self.assertEqual(plan.points[-1], (200, 0))
        self.assertTrue(all(req.floor.segment_clear(a, b) for a, b in zip(plan.points, plan.points[1:])))

    def test_unreachable_grid_wrong_origin_and_distance_budget_fail(self):
        blocked = request(obstacles=((80, -200, 120, 200),))
        with self.assertRaisesRegex(ValueError, 'No path'):
            plan_navigation(blocked, pose())
        with self.assertRaisesRegex(ValueError, 'origin'):
            plan_navigation(request(), pose(origin=2))
        with self.assertRaisesRegex(ValueError, 'budget'):
            plan_navigation(replace(request(), timeout_s=1), pose())

    def test_validation_rejects_nonfinite_huge_boolean_unknown_and_oversize_inputs(self):
        good = {'origin_id': 1, 'goal': {'x_mm': 100, 'y_mm': 0, 'heading_rad': 0},
                'map': {'bounds_mm': [-100, -100, 300, 100], 'clearance_mm': 20}}
        for value in (True, float('nan'), float('inf'), 10**1000):
            bad = {**good, 'goal': {**good['goal'], 'x_mm': value}}
            with self.subTest(value=type(value).__name__), self.assertRaises(ValueError):
                NavigationRequest.parse(bad)
        with self.assertRaises(ValueError):
            NavigationRequest.parse({**good, 'unknown': 1})
        with self.assertRaises(ValueError):
            NavigationRequest.parse({**good, 'origin_id': -1})
        with self.assertRaisesRegex(ValueError, '16384'):
            FloorMap((-10000, -10000, 10000, 10000), cell_mm=10, clearance_mm=0)
        with self.assertRaises(ValueError):
            FloorMap((0, 0, 10, 10), clearance_mm=60)


class NavigationControllerTests(unittest.TestCase):
    def begin(self, req=None, initial=None):
        req, initial = req or request(), initial or pose()
        run = NavigationRun()
        run.prepare(req, initial, initial.received_at, 7)
        self.assertTrue(run.install(plan_navigation(req, initial), initial, initial.received_at))
        return run

    def test_differential_drive_model_reaches_detour_goal_and_final_orientation(self):
        req = request(goal=(200, 0, 1), obstacles=((80, -30, 120, 30),))
        run = self.begin(req)
        x = y = heading = left = right = now = 0.0
        for index in range(1200):
            sample = pose(x, y, heading, now, frame=index, left=left, right=right)
            command = run.step(sample, now)
            if command is not None:
                left, right = command
                self.assertLessEqual(max(abs(left), abs(right)), 50)
            previous = (x, y)
            step = .05
            velocity = (left + right) / 2
            x += velocity * math.cos(heading) * step
            y += velocity * math.sin(heading) * step
            heading = angle(heading + (right - left) / 45 * step)
            self.assertTrue(req.floor.segment_clear(previous, (x, y)))
            now += step
            if not run.active:
                break
        self.assertEqual(run.state, 'completed', run.snapshot())
        self.assertLessEqual(math.hypot(x - 200, y), run.POSITION_TOLERANCE_MM)
        self.assertLessEqual(abs(angle(heading - 1)), run.HEADING_TOLERANCE_RAD)
        self.assertGreaterEqual(run.snapshot()['observed_settle_samples'], 3)
        self.assertEqual((left, right), (0, 0))

    def simulate(self, req, *, deadband=10.0, left_gain=.9, latency_s=.25, steps=2400, start=(0.0, 0.0, 0.0)):
        """Treads ignore slow commands, one tread is weaker and commands arrive late."""
        x, y, heading = start
        now = 0.0
        run = self.begin(req, pose(x, y, heading))
        applied = (0.0, 0.0)
        pending = []
        for index in range(steps):
            sample = pose(x, y, heading, now, frame=index, left=applied[0], right=applied[1])
            command = run.step(sample, now)
            if command is not None:
                pending.append((now + latency_s, command))
            while pending and pending[0][0] <= now:
                applied = pending.pop(0)[1]
            left, right = ((0.0 if abs(v) < deadband else v) for v in applied)
            left *= left_gain
            step = .05
            velocity = (left + right) / 2
            x += velocity * math.cos(heading) * step
            y += velocity * math.sin(heading) * step
            heading = angle(heading + (right - left) / 108 * step)
            now += step
            if not run.active:
                break
        return run, x, y, heading

    def test_short_goal_completes_despite_deadband_asymmetry_and_latency(self):
        # Hardware 2026-11-12: a 30 mm goal stalled at 8 mm (8 and 4 mm/s commands).
        for goal in ((30, 0, 0), (30, 6, 0), (120, -40, -.5)):
            with self.subTest(goal=goal):
                run, x, y, heading = self.simulate(request(goal=goal))
                self.assertEqual(run.state, 'completed', run.snapshot())
                self.assertLessEqual(math.hypot(x - goal[0], y - goal[1]), run.POSITION_TOLERANCE_MM + 3)

    def test_short_goal_with_reversed_final_heading_settles_instead_of_chasing_the_point(self):
        # Hardware 2026-11-13: 18 mm from a viewpoint facing back, the robot reached
        # the point, drifted past 5 mm while turning, aimed at the point again
        # (90° away) and oscillated until the stall check fired.
        # Second case: 7 mm from a predock goal, turning first toward the point then to
        # the final heading; the second turn used to be judged against the first.
        for start, goal in (((0, 0, math.radians(67)), (18, -1, math.pi)),
                            ((0, 0, math.radians(75)), (30, 36, math.pi)),
                            ((78, 74, math.radians(167)), (73.3, 78.9, .49))):
            with self.subTest(start=start):
                run, x, y, heading = self.simulate(request(goal=goal), start=start)
                self.assertEqual(run.state, 'completed', run.snapshot())
                self.assertLessEqual(math.hypot(x - goal[0], y - goal[1]), run.GOAL_HOLD_MM)
                self.assertLessEqual(abs(angle(heading - goal[2])), run.HEADING_TOLERANCE_RAD + .05)

    def test_overshoot_close_to_target_backs_up_instead_of_turning_around(self):
        run = self.begin(request(goal=(30, 0, 0)))
        command = run.step(pose(38, 0, 0, .1), .1)
        self.assertEqual(command, (-run.MIN_DRIVE_MMPS, -run.MIN_DRIVE_MMPS))

    def test_freshness_origin_timeout_and_no_progress_stop_the_controller(self):
        for sample, now, expected in [(pose(now=0), .6, 'pose_stale'),
                                      (pose(origin=2, now=.1), .1, 'origin_changed'),
                                      (None, .1, 'pose_unavailable'),
                                      (pose(now=46), 46, 'timeout')]:
            run = self.begin()
            self.assertEqual(run.step(sample, now), (0, 0))
            self.assertEqual(run.reason, expected)
            self.assertEqual(run.state, 'failed')
            self.assertIsNone(run.step(pose(now=now), now))
        run = self.begin()
        for index in range(60):
            now = index * .1
            run.step(pose(now=now), now)
            if not run.active:
                break
        self.assertEqual(run.reason, 'no_observed_progress')

    def test_deviation_with_blocked_next_segment_fails_before_more_motion(self):
        req = request(obstacles=((80, -30, 120, 30),))
        plan = NavigationPlan(req, ((0, 0), (50, -80), (160, -80), (200, 0)), 300, 0)
        self.assertTrue(all(req.floor.segment_clear(a, b) for a, b in zip(plan.points, plan.points[1:])))
        run = NavigationRun()
        run.prepare(req, pose(), 0, 1)
        self.assertTrue(run.install(plan, pose(), 0))
        self.assertEqual(run.step(pose(100, 80, now=.1), .1), (0, 0))
        self.assertEqual(run.reason, 'segment_blocked_from_current_pose')

    def test_completion_needs_new_pose_samples_and_stationary_wheels(self):
        run = self.begin(request(goal=(0, 0, 0)))
        run.step(pose(now=0, left=10), 0)
        self.assertEqual(run.snapshot()['observed_settle_samples'], 0)
        run.step(pose(now=.2), .2)
        run.step(pose(now=.2), .4)
        self.assertEqual(run.snapshot()['observed_settle_samples'], 1)
        run.step(pose(now=.6), .6)
        run.step(pose(now=.5), .8)
        self.assertEqual(run.snapshot()['observed_settle_samples'], 2)
        run.step(pose(now=1), 1)
        self.assertEqual(run.state, 'completed')

    def test_arrival_tolerance_does_not_accept_goal_across_a_thin_obstacle(self):
        floor = FloorMap((-10, -10, 20, 10), ((1, -1, 2, 1),), cell_mm=10, clearance_mm=0)
        req = NavigationRequest(1, (3, 0, 0), floor, 40, 45)
        plan = NavigationPlan(req, ((0, 0), (0, 5), (3, 5), (3, 0)), 13, 0)
        run = NavigationRun()
        run.prepare(req, pose(), 0, 1)
        self.assertTrue(run.install(plan, pose(), 0))
        run.cursor = len(plan.points) - 1
        self.assertEqual(run.step(pose(now=.1), .1), (0, 0))
        self.assertEqual(run.reason, 'segment_blocked_from_current_pose')
        self.assertEqual(run.state, 'failed')

    def test_cancelled_planner_cannot_install_or_emit_late_commands(self):
        req, initial = request(), pose()
        run = NavigationRun()
        run.prepare(req, initial, 0, 3)
        with self.assertRaisesRegex(ValueError, 'already active'):
            run.prepare(req, initial, 0, 4)
        self.assertEqual(run.run_id, 3)
        run.finish('cancelled', 'requested_stop')
        self.assertFalse(run.install(plan_navigation(req, initial), initial, .1))
        self.assertIsNone(run.step(initial, .1))


if __name__ == '__main__':
    unittest.main()
