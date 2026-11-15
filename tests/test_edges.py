import math
import random
import unittest
from cozmonaute.edges import CliffRetreat, TableMemory, FRONT_MM, SENSOR_MM, SWEEP_MM, TURN_MARGIN_MM


class TableMemoryTests(unittest.TestCase):
    def test_backing_up_only_onto_floor_already_stood_on(self):
        t = TableMemory()
        t.note_pose(0, 0, 0, 1)
        self.assertLessEqual(t.backup_room(0, 0, 0, 1), 5.0)        # just put down: tolerance only
        for x in range(-100, 1, 10):
            t.note_pose(x, 0, 0, 1)
        self.assertAlmostEqual(t.backup_room(0, 0, 0, 1), 100.0)
        self.assertLessEqual(t.backup_room(0, 0, math.pi, 1), 5.0)   # turned around: nothing known that way
        self.assertEqual(t.backup_room(0, 0, 0, 2), 0.0)            # another origin: nothing known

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


class CliffRetreatTests(unittest.TestCase):
    def test_backs_off_then_turns_away(self):
        r = CliffRetreat(0, 0, 0, 0.0, room_mm=100, rng=random.Random(1))
        self.assertEqual(r.first(), [('stop',), ('wheels', -40.0, -40.0)])
        self.assertEqual(r.step(-30, 0, 0, False, 1.0, True), [('wheels', -40.0, -40.0)])
        out = r.step(-60, 0, 0, False, 2.4, True)
        self.assertEqual(out[:2], [('stop',), ('react', 'cliff')])
        self.assertEqual(out[2][0], 'wheels')
        self.assertEqual(out[2][1], -out[2][2])                      # in place
        target = r.target
        self.assertEqual(r.step(-60, 0, target, False, 4.0, True), [('stop',), ('done', 'safe')])

    def test_backing_is_limited_to_known_floor_and_no_turn_without_room(self):
        r = CliffRetreat(0, 0, 0, 0.0, room_mm=0)
        self.assertEqual(r.goal_mm, CliffRetreat.MIN_BACKUP_MM)
        self.assertEqual(r.step(-16, 0, 0, False, 1.0, False),
                         [('stop',), ('react', 'cliff'), ('done', 'backed')])

    def test_still_over_the_drop_gives_up(self):
        r = CliffRetreat(0, 0, 0, 0.0, room_mm=100)
        self.assertEqual(r.step(0, 0, 0, True, 4.5, True), [('stop',), ('done', 'stuck')])
        self.assertEqual(r.step(0, 0, 0, True, 5.0, True), [])


if __name__ == '__main__':
    unittest.main()
