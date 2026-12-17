"""The world model of the cubes: transitions, honest sentences and the memory of the places."""
import math
import time
import unittest
from types import SimpleNamespace

from cozmonaute.memory import Memoire
from cozmonaute.world_model import CubeWorld, from_relative, to_relative
from cozmonaute.robot import RobotSession
from test_robot import FakeRobot, place

CUBE = 'LIGHTCUBE1'
AHEAD = (0.0, 0.0, 0.0)


def seen(world, now=0.0, xy=(200, 0), origin=1, home=None):
    world.seen(CUBE, xy, origin, 200, now, home=home)


class CubeWorldTests(unittest.TestCase):
    def setUp(self):
        self.world = CubeWorld()

    def state(self, now):
        return self.world.state(CUBE, now)

    def test_failed_relocalisation_keeps_loss_identity_and_new_displacement_changes_it(self):
        self.world.frame_lost(10)
        loss_id = self.world.frame_loss_id
        self.world.start_relocalisation()
        self.world.relocalisation_failed()
        self.assertEqual(self.world.frame_loss_id, loss_id)
        self.assertEqual(self.world.relocalisation(20)['perdu_a'], 10)
        self.assertEqual(self.world.relocalisation(20)['etat'], 'perdu')
        self.world.frame_lost(30)
        self.assertNotEqual(self.world.frame_loss_id, loss_id)
        self.assertEqual(self.world.relocalisation(30)['perdu_a'], 10)

    def test_never_seen(self):
        answer = self.world.where(CUBE, 10)
        self.assertEqual((answer['etat'], answer['position'], answer['phrase']), ('inconnu', None, "I haven't seen it."))
        self.assertFalse(self.world.moved(CUBE, 10))
        self.assertEqual(self.state(10), 'inconnu')

    def test_observed_then_known_then_taken_out_of_view(self):
        seen(self.world)
        self.assertEqual(self.state(1), 'observe')
        self.assertIn('in front of me, 20 cm away', self.world.where(CUBE, 1)['phrase'])
        self.assertEqual(self.state(4), 'connu')
        self.assertIn('nothing suggests it has moved', self.world.where(CUBE, 4)['phrase'])
        self.assertTrue(self.world.moved(CUBE, 130))
        self.assertFalse(self.world.moved(CUBE, 131))            # taken once
        answer = self.world.where(CUBE, 130)
        self.assertEqual(answer['etat'], 'deplace')
        self.assertEqual(answer['phrase'], 'I saw it there 2 min ago; it has moved since; I need to find it.')
        seen(self.world, 140, (100, 50))
        self.assertEqual(self.state(140), 'observe')

    def test_a_cube_moving_before_its_eyes_or_moved_by_cozmo_is_not_taken(self):
        seen(self.world)
        self.assertFalse(self.world.moved(CUBE, 1))
        self.assertEqual(self.state(1), 'observe')
        self.assertFalse(self.world.moved(CUBE, 10, own=True))
        self.assertEqual(self.state(10), 'deplace')

    def test_absent_at_the_known_place(self):
        seen(self.world)
        for t in (10, 12, 14):
            self.assertEqual(self.world.looked(set(), AHEAD, 1, -5, t), [])
        self.assertEqual(self.world.looked(set(), AHEAD, 1, -5, 16), [CUBE])
        self.assertEqual(self.world.where(CUBE, 16)['phrase'], 'I saw it there 16 s ago; it is no longer there; I need to find it.')

    def look_every(self, start, end, period=1.5, sees=lambda i: False, pose=AHEAD):
        """Camera looks every `period` s as the cube watch does; `sees(i)` tells whether look i finds the marker."""
        gone, t, i = [], start, 0
        while t < end:
            if sees(i):
                seen(self.world, t)
            else:
                gone += [(t, name) for name in self.world.looked(set(), pose, 1, -5, t)]
            t, i = t + period, i + 1
        return gone

    def test_a_flickering_marker_does_not_make_the_cube_absent(self):
        # 2026-11-27: "Cube missing: I saw it there just now; it is no longer there" every 12 s or so.
        seen(self.world)
        self.assertEqual(self.look_every(1.5, 600, sees=lambda i: i % 6 == 5), [])
        self.assertNotEqual(self.state(600), 'deplace')

    def test_near_the_edge_of_the_view_or_far_away_a_miss_proves_nothing(self):
        seen(self.world, xy=(200, 85))                                   # 23° to the left: at the edge of the view
        self.assertEqual(self.look_every(1.5, 120), [])
        world = self.world = CubeWorld()
        seen(world, xy=(380, 0))                                         # in view, but far for its marker
        self.assertEqual(self.look_every(1.5, 120), [])
        self.assertEqual(world.state(CUBE, 120), 'connu')

    def test_a_cube_really_gone_is_reported_once_and_never_seen_just_now(self):
        seen(self.world)
        gone = self.look_every(1.5, 600)
        self.assertEqual(len(gone), 1)
        self.assertGreaterEqual(gone[0][0], 10)
        phrase = self.world.where(CUBE, gone[0][0])['phrase']
        self.assertNotIn('just now', phrase)
        self.assertIn('it is no longer there', phrase)

    def test_seen_again_then_absent_again_at_the_same_place_is_not_news(self):
        seen(self.world)
        self.assertEqual(len(self.look_every(1.5, 30)), 1)
        seen(self.world, 31, (205, 0))                                   # the marker shows up once more
        self.assertEqual(self.look_every(32, 120), [])
        self.assertEqual(self.state(120), 'deplace')
        # Put somewhere else, or moved for real: a new absence is told again.
        seen(self.world, 121, (220, 60))
        self.assertEqual(len(self.look_every(122, 200, pose=(0.0, 0.0, math.atan2(60, 220)))), 1)
        seen(self.world, 201, (220, 60))
        self.world.moved(CUBE, 202)
        seen(self.world, 210, (220, 60))
        self.assertEqual(len(self.look_every(211, 300, pose=(0.0, 0.0, math.atan2(60, 220)))), 1)

    def test_misses_far_apart_are_not_a_series(self):
        seen(self.world)
        for t in (20, 60, 100, 140):
            self.assertEqual(self.world.looked(set(), AHEAD, 1, -5, t), [])
        self.assertEqual(self.state(140), 'connu')

    def test_a_look_that_cannot_see_the_place_proves_nothing(self):
        seen(self.world)
        for look in ((set(), (0.0, 0.0, math.pi / 2), 1, -5),    # looking elsewhere
                     (set(), AHEAD, 2, -5),                      # another frame
                     (set(), AHEAD, 1, 30),                      # head up
                     (set(), (-400.0, 0.0, 0.0), 1, -5),         # too far
                     ({CUBE}, AHEAD, 1, -5)):                    # it is there
            self.world.looked(*look, 10)
            self.world.looked(*look, 12)
        self.assertEqual(self.state(12), 'connu')

    def test_one_miss_then_a_sighting_starts_over(self):
        seen(self.world)
        self.world.looked(set(), AHEAD, 1, -5, 10)
        seen(self.world, 11)
        self.assertEqual(self.world.looked(set(), AHEAD, 1, -5, 20), [])

    def test_lost_frame_keeps_the_memory_but_not_the_destination(self):
        seen(self.world)
        self.world.frame_lost()
        answer = self.world.where(CUBE, 1)
        self.assertEqual((answer['etat'], answer['repere_valide']), ('connu', False))
        self.assertTrue(answer['phrase'].endswith('but I have been moved since.'))

    def test_charger_revalidates_positions_in_the_new_frame(self):
        seen(self.world, xy=(300, 100), home=(100.0, 0.0, 0.0))
        self.world.frame_lost()
        self.world.charger((0.0, 0.0, math.pi / 2), 2)
        answer = self.world.where(CUBE, 5)
        self.assertTrue(answer['repere_valide'])
        self.assertAlmostEqual(answer['position'][0], -100)
        self.assertAlmostEqual(answer['position'][1], 200)

    def test_charger_known_after_the_sighting(self):
        seen(self.world)
        self.world.charger((50.0, 0.0, 0.0), 1)
        self.assertEqual(self.world.cubes[CUBE].rel, (150.0, 0.0))

    def test_relative_round_trip(self):
        home = (12.0, -7.0, 1.1)
        for a, b in zip(from_relative(to_relative((80, 40), home), home), (80, 40)):
            self.assertAlmostEqual(a, b)

    def test_restart_without_the_charger_is_a_memory_only(self):
        seen(self.world, 100, home=(0.0, 0.0, 0.0))
        fact = self.world.remembered(CUBE, 160, wall=1000.0)
        again = CubeWorld()
        self.assertTrue(again.restore(CUBE, fact, 5, wall=4600.0))
        answer = again.where(CUBE, 5)
        self.assertEqual((answer['etat'], answer['repere_valide'], answer['position']), ('connu', False, None))
        self.assertAlmostEqual(answer['depuis_s'], 3660)
        self.assertTrue(again.moved(CUBE, 6))                    # taken while it only remembered it
        again.charger((0.0, 0.0, 0.0), 7)
        self.assertEqual(again.cubes[CUBE].xy, (200.0, 0.0))

    def test_nothing_to_remember_without_the_charger_and_bad_facts_are_ignored(self):
        seen(self.world)
        self.assertIsNone(self.world.remembered(CUBE, 1, wall=0.0))
        for fact in (None, {}, {'x': 'a', 'y': 0, 'deplace': False, 'vu_a': 0},
                     {'x': float('nan'), 'y': 0, 'deplace': False, 'vu_a': 0}):
            self.assertFalse(CubeWorld().restore(CUBE, fact, 1, wall=10.0))

    def test_disconnected_cube(self):
        seen(self.world)
        self.world.connection(CUBE, True)
        self.world.connection(CUBE, False)
        self.assertEqual(self.world.where(CUBE, 10)['raison'], "I wouldn't know if it moved")
        self.assertEqual(self.state(10), 'connu')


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
        self.assertEqual(s._brain_observation(self.client, time.monotonic()).cube_taken, 1)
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


class WorldLanguageTests(unittest.TestCase):
    def test_changing_language_keeps_the_missing_cube_reason(self):
        from cozmonaute import i18n
        self.addCleanup(i18n.set_language, 'en')
        i18n.set_language('en')
        world = CubeWorld()
        seen(world)
        world.cubes[CUBE].displaced = True
        world.cubes[CUBE].reason = 'not where I saw it'
        i18n.set_language('fr')
        answer = world.where(CUBE, 130)
        self.assertEqual(answer['raison'], 'pas là où je l’avais vu')
        self.assertEqual(answer['phrase'],
                         'Je l’ai vu là il y a 2 min ; il n’y est plus ; je dois le chercher.')


if __name__ == '__main__':
    unittest.main()
