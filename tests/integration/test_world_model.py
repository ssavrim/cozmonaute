"""The world model of the cubes: transitions, honest sentences and the memory of the places."""
import math
import time
import unittest
from types import SimpleNamespace

from cozmonaute.robot import RobotSession
from support.robot import FakeRobot, place
from support.world_model import CUBE

class SessionWorldTests(unittest.TestCase):
    def setUp(self):
        self.session = RobotSession()
        self.client = FakeRobot()
        self.client.serial_number = 0x1234
        self.session.client, self.session.phase = self.client, 'connected'
        self.session.state_at = time.monotonic()
        self.session.memoire.open(0x1234)
        place(self.client)
        self.session.cube_connections = {1: {'type': 'Block_LIGHTCUBE1', 'factory_id': 1}}
        self.addCleanup(self.session.close)

    def move(self):
        from pycozmo.protocol_encoder import ObjectMoved
        with self.session.lock:
            self.session.cube_signal_at = 0
            self.session._on_cube_signal(self.client, ObjectMoved(object_id=1))
        self.session.memoire.flush()

    def see(self, ago=10.0):
        self.session.world.seen(CUBE, (200, 0), 1, 200, time.monotonic() - ago, home=(0.0, 0.0, 0.0))

    def test_taken_cubes_are_counted_and_watched_closer(self):
        s = self.session
        self.see()
        self.move()
        self.assertEqual((s.world_taken['count'], s.cube_tight_until), (1, 0.0))
        self.see()
        self.move()
        self.assertEqual(s.world_taken['count'], 2)
        self.assertGreater(s.cube_tight_until, time.monotonic())
        self.assertEqual(s.memoire.count('objet_deplace_hors_vue', subject='cube1'), 2)
        self.assertEqual(s.world.where(CUBE, time.monotonic())['etat'], 'deplace')

    def test_moving_signals_of_a_cube_never_seen_are_not_remembered(self):
        self.move()
        self.assertIsNone(self.session.world_taken)
        self.assertEqual(self.session.memoire.count('objet_deplace_hors_vue'), 0)

    def test_the_place_is_remembered_and_restored(self):
        s = self.session
        self.see()
        s._save_world(force=True)
        s.memoire.flush()
        fact = s.memoire.facts('cube1')[0]
        self.assertEqual((fact['predicat'], fact['nature'], fact['valeur']['x']), ('dernier_endroit', 'observation', 200))
        s._reset_world()
        s._restore_world({CUBE: fact['valeur']})
        self.assertEqual(s.world.state(CUBE, time.monotonic()), 'connu')
        self.assertFalse(s.world.cubes[CUBE].valid)

    def test_search_turns_toward_the_last_place_first(self):
        s = self.session
        self.client.set_head_angle = lambda rad: None
        s.brain.start(time.monotonic())
        place(self.client, heading=math.pi / 2)                 # the cube is on the right
        s.world.seen(CUBE, (200, 0), 1, 200, time.monotonic() - 10)
        self.move()
        with s.lock:
            now = time.monotonic()
            s._start_cube_search(self.client, now)
            self.assertEqual(s.cube_search['phase'], 'aim')
            s._cube_search_tick(now + .1)
            self.assertEqual(self.client.commands[-1], ('drive', 22.0, -22.0))
            place(self.client, heading=.1)
            s._cube_search_tick(now + .2)
            self.assertEqual(self.client.commands[-1], ('drive', 0, 0))
            self.assertEqual(s.cube_search['phase'], 'settle')

    def test_a_look_updates_the_model(self):
        s = self.session
        self.see()
        with s.lock:
            for _ in range(6):
                s._world_look([], [], (0.0, 0.0, 0.0), 1, -5.0, True, time.monotonic())
        self.assertEqual(s.world.state(CUBE, time.monotonic()), 'deplace')
        absent = [r['message'] for r in s.event_journal.records() if r['message'].startswith('Cube missing')]
        self.assertEqual(len(absent), 1)                        # told once, not at each look
        self.assertRegex(absent[0], '^Cube missing: I saw it there 1\\d s ago; it is no longer there;')
        side = SimpleNamespace(name='MARKER_LIGHTCUBEI_FRONT', x_mm=172.0, y_mm=0.0, normals=(math.pi,),
                               distance_mm=172.0)
        with s.lock:
            s._world_look([side], [side], (0.0, 0.0, 0.0), 1, -5.0, True, time.monotonic())
        self.assertEqual(s.world.state(CUBE, time.monotonic()), 'observe')
        self.assertAlmostEqual(s.world.cubes[CUBE].xy[0], 194.0)


if __name__ == '__main__':
    unittest.main()
