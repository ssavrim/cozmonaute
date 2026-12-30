
import math
import random
import unittest

from cozmonaute.pycozmo_ext.table_edges import CliffRetreat, TableMemory, FRONT_MM, SENSOR_MM, SWEEP_MM, TURN_MARGIN_MM
from pycozmo.robot import RobotStatusFlag


CLIFF = int(RobotStatusFlag.CLIFF_DETECTED)
PICKED_UP = int(RobotStatusFlag.IS_PICKED_UP)
FALLING = int(RobotStatusFlag.IS_FALLING)
ON_CHARGER = int(RobotStatusFlag.IS_ON_CHARGER)


class TestTableMemory(unittest.TestCase):

    def test_backing_up_only_onto_floor_already_stood_on(self):
        t = TableMemory()
        t.note_pose(0, 0, 0, 1)
        self.assertLessEqual(t.backup_room(0, 0, 0, 1), 5.0)        # just put down: tolerance only
        for x in range(-100, 1, 10):
            t.note_pose(x, 0, 0, 1)
        self.assertAlmostEqual(t.backup_room(0, 0, 0, 1), 100.0)
        self.assertLessEqual(t.backup_room(0, 0, math.pi, 1), 5.0)   # turned around: nothing known that way
        self.assertEqual(t.backup_room(0, 0, 0, 2), 0.0)            # another origin: nothing known

    def test_a_drifting_heading_needs_a_wider_tolerance_to_back_up(self):
        """ The rear corners move sideways by a few millimeters when the heading drifts while backing up. """
        t = TableMemory()
        for x in range(0, 201, 10):
            t.note_pose(x, 0, 0, 1)
        heading, y = math.radians(6.0), 3.0                        # 6 degrees of drift and 3 mm to the side
        strict = t.backup_room(143, y, heading, 1)
        wide = t.backup_room(143, y, heading, 1, lateral_tolerance_mm=10.0)
        self.assertLess(strict, 60.0)
        self.assertGreater(wide, strict)
        self.assertGreaterEqual(wide, 60.0)                         # 65 mm: the corners are 12 mm to the side at 120 mm
        self.assertFalse(t.on_floor(0.0, 33.0))                    # 5.9 mm outside the strip
        self.assertTrue(t.on_floor(0.0, 33.0, lateral_tolerance_mm=10.0))
        self.assertFalse(t.on_floor(-70.0, 0.0, lateral_tolerance_mm=10.0))      # along the robot, nothing changes

    def test_a_new_origin_forgets_floor_and_edges(self):
        t = TableMemory()
        t.note_pose(0, 0, 0, 1)
        t.note_edge(0, 0, 0, 1, 0.0)
        t.note_pose(500, 500, 0, 2)
        self.assertEqual(len(t.poses), 1)
        self.assertEqual(t.edges_known(2, 1.0), [])

    def test_turning_needs_the_body_corners_clear_of_known_edges(self):
        t = TableMemory()
        t.note_edge(0, 0, 0, 1, 0.0)                               # drop 20 mm ahead of x = 0
        self.assertFalse(t.can_turn(0, 0, 1, 1.0))
        self.assertFalse(t.can_turn(-40, 50, 1, 1.0))              # beside, still along the same edge
        self.assertTrue(t.can_turn(-60, 0, 1, 1.0))                # backed off 6 cm
        self.assertTrue(t.can_turn(0, 0, 2, 1.0))                  # other origin
        self.assertTrue(t.can_turn(0, 0, 1, 1.0 + TableMemory.EDGE_TTL_S + 1))
        self.assertGreaterEqual(SENSOR_MM + CliffRetreat.BACKUP_MM, SWEEP_MM + TURN_MARGIN_MM)

    def test_nearby_detections_merge_and_free_distance_ahead_stops_before_an_edge(self):
        t = TableMemory()
        t.note_edge(0, 0, 0, 1, 0.0)
        t.note_edge(5, 0, 0, 1, 1.0)
        self.assertEqual(len(t.edges), 1)
        ahead = t.clear_ahead(-300, 0, 0, 1, 2.0)
        self.assertLess(ahead, 300 - FRONT_MM + SENSOR_MM)
        self.assertGreater(ahead, 150)
        self.assertEqual(t.clear_ahead(-300, 0, math.pi, 1, 2.0), 300)   # driving away

    def test_no_edge_is_infinitely_far(self):
        t = TableMemory()
        self.assertEqual(t.edge_distance(0, 0, 1, 0.0), math.inf)
        self.assertTrue(t.can_turn(0, 0, 1, 0.0))

    def test_poses_are_recorded_when_the_robot_moved_or_turned(self):
        t = TableMemory()
        t.note_pose(0, 0, 0, 1)
        t.note_pose(3, 0, 0, 1)                                    # less than 10 mm
        t.note_pose(0, 0, math.radians(5), 1)                      # less than 10 degrees
        self.assertEqual(len(t.poses), 1)
        t.note_pose(11, 0, 0, 1)
        t.note_pose(11, 0, math.radians(12), 1)
        self.assertEqual(len(t.poses), 3)

    def test_the_memories_are_bounded(self):
        t = TableMemory()
        for i in range(TableMemory.MAX_POSES + 50):
            t.note_pose(i * 20.0, 0, 0, 1)
        for i in range(TableMemory.MAX_EDGES + 5):
            t.note_edge(i * 100.0, 0, 0, 1, 0.0)
        self.assertEqual(len(t.poses), TableMemory.MAX_POSES)
        self.assertEqual(len(t.edges), TableMemory.MAX_EDGES)


class TestObserve(unittest.TestCase):

    def test_a_cliff_flag_records_an_edge_and_the_pose(self):
        t = TableMemory()
        t.observe(0, 0, 0, 1, 0, 0.0)
        t.observe(30, 0, 0, 1, CLIFF, 1.0)
        self.assertEqual(len(t.edges), 1)
        self.assertAlmostEqual(t.edges[0][0], 30 + SENSOR_MM)
        self.assertEqual(len(t.poses), 2)

    def test_a_lift_drops_the_edges_seen_just_before_and_mutes_the_sensor(self):
        t = TableMemory()
        t.observe(0, 0, 0, 1, 0, 0.0)
        t.observe(0, 0, 0, 1, CLIFF, 20.0)                         # the drop that comes before the lift is reported
        t.observe(0, 0, 0, 1, CLIFF | PICKED_UP, 21.0)
        self.assertEqual(t.edges_known(1, 21.0), [])               # seen within the lead of 2.5 s: forgotten
        t.observe(0, 0, 0, 1, CLIFF, 21.5)                         # put down: muted
        self.assertEqual(t.edges_known(1, 21.5), [])
        t.observe(0, 0, 0, 1, CLIFF, 21.0 + TableMemory.PUT_DOWN_GRACE_S + 0.1)
        self.assertEqual(len(t.edges_known(1, 30.0)), 1)

    def test_only_the_recent_edges_are_dropped_by_a_lift(self):
        t = TableMemory()
        t.observe(0, 0, 0, 1, 0, 0.0)
        t.note_edge(500, 0, 0, 1, 10.0)
        t.note_edge(0, 500, 0, 1, 19.5)
        t.observe(0, 0, 0, 1, PICKED_UP, 20.0)
        self.assertEqual([e[3] for e in t.edges_known(1, 20.0)], [10.0])

    def test_no_pose_while_picked_up_or_falling(self):
        t = TableMemory()
        t.observe(0, 0, 0, 1, 0, 0.0)
        t.observe(500, 0, 0, 1, PICKED_UP, 1.0)
        t.observe(900, 0, 0, 1, FALLING, 2.0)
        self.assertEqual(len(t.poses), 1)

    def test_the_charger_edge_is_not_a_table_edge(self):
        t = TableMemory()
        t.observe(0, 0, 0, 1, CLIFF | ON_CHARGER, 0.0)
        self.assertEqual(len(t.edges), 0)


class TestCliffRetreat(unittest.TestCase):

    def test_backs_off_then_turns_away(self):
        r = CliffRetreat(0, 0, 0, 0.0, room_mm=100, rng=random.Random(1))
        self.assertEqual(r.first(), [("stop",), ("wheels", -40.0, -40.0)])
        self.assertEqual(r.step(-30, 0, 0, False, 1.0, True), [("wheels", -40.0, -40.0)])
        out = r.step(-60, 0, 0, False, 2.4, True)
        self.assertEqual(out[:2], [("stop",), ("react", "cliff")])
        self.assertEqual(out[2][0], "wheels")
        self.assertEqual(out[2][1], -out[2][2])                      # in place
        target = r.target
        self.assertEqual(r.step(-60, 0, target, False, 4.0, True), [("stop",), ("done", "safe")])

    def test_backing_is_limited_to_known_floor_and_no_turn_without_room(self):
        r = CliffRetreat(0, 0, 0, 0.0, room_mm=0)
        self.assertEqual(r.goal_mm, CliffRetreat.MIN_BACKUP_MM)
        self.assertEqual(r.step(-16, 0, 0, False, 1.0, False),
                         [("stop",), ("react", "cliff"), ("done", "backed")])

    def test_still_over_the_drop_gives_up(self):
        r = CliffRetreat(0, 0, 0, 0.0, room_mm=100)
        self.assertEqual(r.step(0, 0, 0, True, 4.5, True), [("stop",), ("done", "stuck")])
        self.assertEqual(r.step(0, 0, 0, True, 5.0, True), [])

    def test_the_turn_ends_on_a_cliff_or_a_timeout(self):
        r = CliffRetreat(0, 0, 0, 0.0, room_mm=100, rng=random.Random(2))
        r.step(-60, 0, 0, False, 2.0, True)
        self.assertEqual(r.step(-60, 0, 0, True, 3.0, True), [("stop",), ("done", "stuck")])
        r = CliffRetreat(0, 0, 0, 0.0, room_mm=100, rng=random.Random(2))
        r.step(-60, 0, 0, False, 2.0, True)
        self.assertEqual(r.step(-60, 0, 0, False, 2.0 + CliffRetreat.TURN_TIMEOUT_S + 0.1, True),
                         [("stop",), ("done", "safe")])
        self.assertEqual(r.step(-60, 0, 0, False, 9.0, True), [])


class TestNonFiniteFailSafe(unittest.TestCase):

    NON_FINITE = (math.nan, math.inf, -math.inf)

    def test_non_finite_queries_read_as_not_clear(self):
        t = TableMemory()
        for x in range(-100, 1, 10):
            t.note_pose(x, 0, 0, 1)

        for bad in self.NON_FINITE:
            for turn_args in ((bad, 0.0, 1, 0.0), (0.0, bad, 1, 0.0), (0.0, 0.0, 1, bad)):
                self.assertEqual(t.edge_distance(*turn_args), 0.0)
                self.assertFalse(t.can_turn(*turn_args))

            for ahead_args in (
                (bad, 0.0, 0.0, 1, 0.0),
                (0.0, bad, 0.0, 1, 0.0),
                (0.0, 0.0, bad, 1, 0.0),
                (0.0, 0.0, 0.0, 1, bad),
            ):
                self.assertEqual(t.clear_ahead(*ahead_args), 0.0)
            self.assertEqual(t.clear_ahead(0.0, 0.0, 0.0, 1, 0.0, limit_mm=bad), 0.0)
            self.assertEqual(t.clear_ahead(0.0, 0.0, 0.0, 1, 0.0, step_mm=bad), 0.0)

            for backup_args in (
                (bad, 0.0, 0.0, 1),
                (0.0, bad, 0.0, 1),
                (0.0, 0.0, bad, 1),
            ):
                self.assertEqual(t.backup_room(*backup_args), 0.0)
            self.assertEqual(t.backup_room(0.0, 0.0, 0.0, 1, limit_mm=bad), 0.0)
            self.assertEqual(t.backup_room(0.0, 0.0, 0.0, 1, step_mm=bad), 0.0)
            self.assertEqual(t.backup_room(0.0, 0.0, 0.0, 1, lateral_tolerance_mm=bad), 0.0)

            self.assertFalse(t.on_floor(bad, 0.0))
            self.assertFalse(t.on_floor(0.0, bad))
            self.assertFalse(t.on_floor(0.0, 0.0, lateral_tolerance_mm=bad))

    def test_non_finite_inputs_are_never_recorded_and_do_not_corrupt_memory(self):
        t = TableMemory()
        t.note_pose(0.0, 0.0, 0.0, 1)
        t.note_edge(0.0, 0.0, 0.0, 1, 10.0)

        for bad in self.NON_FINITE:
            t.note_pose(bad, 0.0, 0.0, 1)
            t.note_pose(0.0, bad, 0.0, 1)
            t.note_pose(0.0, 0.0, bad, 1)
            t.note_pose(bad, 0.0, 0.0, 2)
            t.note_edge(bad, 0.0, 0.0, 1, 11.0)
            t.note_edge(0.0, bad, 0.0, 1, 11.0)
            t.note_edge(0.0, 0.0, bad, 1, 11.0)
            t.note_edge(0.0, 0.0, 0.0, 1, bad)
            t.note_edge(bad, 0.0, 0.0, 2, 11.0)
            t.observe(bad, 0.0, 0.0, 1, CLIFF, 11.0)
            t.observe(0.0, 0.0, 0.0, 1, CLIFF, bad)
            t.observe(0.0, 0.0, 0.0, 1, PICKED_UP, bad)
            t.forget_edges_since(bad)

        self.assertEqual(t.origin, 1)
        self.assertEqual(len(t.poses), 1)
        self.assertEqual(len(t.edges), 1)
        self.assertEqual(t.edges[0][3], 10.0)
        for bad in self.NON_FINITE:
            self.assertEqual(len(t.edges_known(1, bad)), 1)

        # A NaN/inf lift timestamp must not poison future cliff edge recording.
        t.observe(100.0, 0.0, 0.0, 1, CLIFF, 20.0)
        self.assertEqual(len(t.edges), 2)

    def test_cliff_retreat_stops_on_non_finite_init(self):
        for bad in self.NON_FINITE:
            cases = (
                (bad, 0.0, 0.0, 0.0, 100.0),
                (0.0, bad, 0.0, 0.0, 100.0),
                (0.0, 0.0, bad, 0.0, 100.0),
                (0.0, 0.0, 0.0, bad, 100.0),
                (0.0, 0.0, 0.0, 0.0, bad),
            )
            for args in cases:
                r = CliffRetreat(*args)
                self.assertEqual(r.goal_mm, 0.0)
                self.assertEqual(r.phase, "done")
                self.assertEqual(r.first(), [("stop",), ("done", "stuck")])
                self.assertEqual(r.step(0.0, 0.0, 0.0, False, 1.0, True), [])

    def test_cliff_retreat_stops_on_non_finite_step_during_backup_or_turn(self):
        for bad in self.NON_FINITE:
            for step_args in (
                (bad, 0.0, 0.0, False, 1.0, True),
                (0.0, bad, 0.0, False, 1.0, True),
                (0.0, 0.0, bad, False, 1.0, True),
                (0.0, 0.0, 0.0, False, bad, True),
            ):
                r = CliffRetreat(0.0, 0.0, 0.0, 0.0, room_mm=100.0, rng=random.Random(1))
                self.assertEqual(r.step(*step_args), [("stop",), ("done", "stuck")])
                self.assertEqual(r.step(0.0, 0.0, 0.0, False, 2.0, True), [])

            for turn_args in (
                (bad, 0.0, 0.0, False, 3.0, True),
                (0.0, bad, 0.0, False, 3.0, True),
                (0.0, 0.0, bad, False, 3.0, True),
                (-60.0, 0.0, 0.0, False, bad, True),
            ):
                r = CliffRetreat(0.0, 0.0, 0.0, 0.0, room_mm=100.0, rng=random.Random(1))
                turn_cmds = r.step(-60.0, 0.0, 0.0, False, 2.0, True)
                self.assertEqual(turn_cmds[:2], [("stop",), ("react", "cliff")])
                self.assertEqual(r.step(*turn_args), [("stop",), ("done", "stuck")])
                self.assertEqual(r.step(-60.0, 0.0, 0.0, False, 4.0, True), [])

    def test_invalid_observe_blocks_can_turn_and_recovers_on_valid_observe(self):
        for bad in self.NON_FINITE:
            t = TableMemory()
            t.observe(0.0, 0.0, 0.0, 1, 0, 0.0)
            self.assertTrue(t.can_turn(0.0, 0.0, 1, 0.0))

            for args in (
                (bad, 0.0, 0.0, 1, 0, 1.0),
                (0.0, bad, 0.0, 1, 0, 1.0),
                (0.0, 0.0, bad, 1, 0, 1.0),
                (0.0, 0.0, 0.0, 1, 0, bad),
            ):
                t.observe(*args)
                self.assertEqual(len(t.poses), 1)
                self.assertEqual(t.edge_distance(0.0, 0.0, 1, 1.0), 0.0)
                self.assertFalse(t.can_turn(0.0, 0.0, 1, 1.0))
                self.assertEqual(t.clear_ahead(0.0, 0.0, 0.0, 1, 1.0), 0.0)
                self.assertEqual(t.backup_room(0.0, 0.0, 0.0, 1), 0.0)

                # Recover with a valid stationary observation.
                t.observe(0.0, 0.0, 0.0, 1, 0, 2.0)
                self.assertTrue(t.can_turn(0.0, 0.0, 1, 2.0))
                self.assertEqual(t.clear_ahead(0.0, 0.0, 0.0, 1, 2.0), 300.0)

            # Fresh memory receiving an invalid observation must also block turning.
            fresh = TableMemory()
            fresh.observe(0.0, 0.0, bad, 2, 0, 1.0)
            self.assertIsNone(fresh.origin)
            self.assertFalse(fresh.can_turn(0.0, 0.0, 2, 1.0))

    def test_malformed_stored_edge_gives_zero_clearance(self):
        for bad in self.NON_FINITE:
            for malformed in (
                (1000.0, 0.0, 0.0, bad),
                (bad, 0.0, 0.0, 0.0),
                (1000.0, bad, 0.0, 0.0),
                (1000.0, 0.0, bad, 0.0),
            ):
                t = TableMemory()
                t.note_pose(0.0, 0.0, 0.0, 1)
                t.edges.append(malformed)
                self.assertEqual(t.edge_distance(0.0, 0.0, 1, 0.0), 0.0)
                self.assertFalse(t.can_turn(0.0, 0.0, 1, 0.0))
                self.assertEqual(t.clear_ahead(0.0, 0.0, 0.0, 1, 0.0), 0.0)

    def test_cliff_retreat_stops_on_travel_or_time_overflow(self):
        r = CliffRetreat(-1.7e308, 0.0, 0.0, 0.0, room_mm=100.0, rng=random.Random(1))
        self.assertEqual(r.step(1.7e308, 0.0, 0.0, False, 1.0, True), [("stop",), ("done", "stuck")])
        self.assertEqual(r.step(1.7e308, 0.0, 0.0, False, 2.0, True), [])

        r_time = CliffRetreat(0.0, 0.0, 0.0, -1.7e308, room_mm=100.0, rng=random.Random(1))
        self.assertEqual(r_time.step(-10.0, 0.0, 0.0, False, 1.7e308, True), [("stop",), ("done", "stuck")])
        self.assertEqual(r_time.step(-10.0, 0.0, 0.0, False, 1.7e308, True), [])


if __name__ == "__main__":
    unittest.main()
