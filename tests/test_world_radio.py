"""Radio facts of the cubes in the world model: at rest, face up, turned over."""
import time
import unittest

from pycozmo import protocol_encoder as pe

from cozmonaute.robot import RobotSession
from support.robot import FakeRobot


class WorldRadioFactsTests(unittest.TestCase):
    def setUp(self):
        self.session = RobotSession()
        self.addCleanup(self.session.close)
        self.client = FakeRobot()
        self.session.client, self.session.phase = self.client, 'connected'
        self.session.cube_connections = {1: {'type': 'Block_LIGHTCUBE1', 'factory_id': 1}}

    def radio(self):
        return self.session.world.radio('LIGHTCUBE1')

    def test_rest_and_face_up_are_kept_without_any_reaction(self):
        s = self.session
        self.assertEqual(self.radio(), {'au_repos': None, 'face_haut': None, 'retourne': False})
        s._on_cube_signal(self.client.conn, pe.ObjectMoved(object_id=1))
        self.assertFalse(self.radio()['au_repos'])
        events = len(s.event_journal.records())
        s._on_cube_radio_fact(self.client.conn, pe.ObjectStoppedMoving(object_id=1))
        s._on_cube_radio_fact(self.client.conn, pe.ObjectUpAxisChanged(object_id=1, axis=5))
        self.assertEqual(self.radio(), {'au_repos': True, 'face_haut': 'ZPositive', 'retourne': False})
        self.assertEqual(len(s.event_journal.records()), events)
        self.assertEqual(s.status()['world']['cube1']['face_haut'], 'ZPositive')

    def test_turned_over_only_after_being_seen_and_from_a_known_face(self):
        s, world = self.session, self.session.world
        s._on_cube_radio_fact(self.client.conn, pe.ObjectUpAxisChanged(object_id=1, axis=5))
        s._on_cube_radio_fact(self.client.conn, pe.ObjectUpAxisChanged(object_id=1, axis=4))
        self.assertFalse(self.radio()['retourne'])                  # never seen
        world.seen('LIGHTCUBE1', (200, 0), 1, 200, time.monotonic())
        s._on_cube_radio_fact(self.client.conn, pe.ObjectUpAxisChanged(object_id=1, axis=7))   # unknown axis
        self.assertFalse(self.radio()['retourne'])
        s._on_cube_radio_fact(self.client.conn, pe.ObjectUpAxisChanged(object_id=1, axis=1))
        self.assertEqual(self.radio(), {'au_repos': None, 'face_haut': 'XPositive', 'retourne': True})
        world.seen('LIGHTCUBE1', (200, 0), 1, 200, time.monotonic())
        self.assertFalse(self.radio()['retourne'])

    def test_unknown_cube_or_other_connection_is_ignored(self):
        s = self.session
        s._on_cube_radio_fact(self.client.conn, pe.ObjectStoppedMoving(object_id=5))
        s._on_cube_radio_fact(object(), pe.ObjectStoppedMoving(object_id=1))
        self.assertIsNone(self.radio()['au_repos'])


if __name__ == '__main__':
    unittest.main()
