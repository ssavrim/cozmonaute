"""Companion decisions and SQLite outcomes with a simulated world and fake transport."""
from pathlib import Path
import random
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from cozmonaute.brain import Observation
from cozmonaute.simulateur import inject_faces
from cozmonaute.simulateur.simulateur import CLIFF_DETECTED, IS_PICKED_UP, SimulatedCozmo
from test_docking import DockingFixture


class OutcomeFixture(DockingFixture):
    def setUp(self):
        super().setUp()
        s = self.session
        self.addCleanup(s.close)
        s.memoire.open(1234)
        self.sim = SimulatedCozmo(markers=False)
        self.sim.place_robot(100, 0)
        self.client.place(100, 0, 0)
        self.client.set_lift_height = Mock()
        self.client.set_head_angle = Mock()
        s.lifecycle = 'awake'
        s.brain.rng = random.Random(1)
        s.brain.start(self.now)
        s.brain.next_idle_at = 1e9
        s._companion_react = Mock()
        s._connect_available_cube = Mock()
        s._turn_safe = Mock(return_value=True)

    def decide(self, seconds=1, link_ok=True, **fields):
        self.now += seconds
        s = self.session
        s.state_at = self.now
        s._brain_observation = Mock(return_value=Observation(self.now, link_ok, **fields))
        s._goal_tick(self.now)
        s._brain_tick(self.now)

    def outcomes(self, goal):
        m = self.session.memoire
        m.flush()
        rows = m.events(kind='objectif_termine')
        for row in rows:
            self.assertEqual(row['source'], 'robot')
            self.assertTrue(row['id'] and row['a'])
            self.assertGreaterEqual(row['donnees']['duration_s'], 0)
            self.assertNotIn('started_at', row['donnees'])
            self.assertTrue({'goal', 'context', 'predicted', 'observed', 'cause', 'status'} <= row['donnees'].keys())
        return [row['donnees'] for row in rows if row['donnees']['goal'] == goal]

    def explore(self):
        self.decide(21, can_explore=True)
        self.assertIsNotNone(self.session.explore)
        self.assertEqual(self.outcomes('explore'), [])


class OutcomeTests(OutcomeFixture, unittest.TestCase):
    def test_stop_then_cleanup(self):
        self.explore()
        self.assertIsNone(self.session.motion.active)
        self.now += 2.75
        self.session.command('stop', {})
        self.session._stop_companion('cleanup')
        self.assertTrue(self.session.motion.stop_latched)
        result, = self.outcomes('explore')
        self.assertEqual((result['status'], result['cause']), ('interrupted', 'stop'))
        self.assertEqual(result['duration_s'], 2.75)

    def test_stop_with_companion_lease(self):
        self.explore()
        s = self.session
        s.motion.wheels('compagnon', self.client, 20, 20)
        self.assertIsNotNone(s.motion.active)
        s.command('stop', {})
        s._goal_tick(self.now)
        result, = self.outcomes('explore')
        self.assertEqual((result['status'], result['cause']), ('interrupted', 'stop'))

    def test_recovery_suppresses_exploration(self):
        self.session.self_right_back = True
        self.decide(21, can_explore=True)
        self.assertIsNone(self.session.explore)
        result, = self.outcomes('explore')
        self.assertEqual((result['status'], result['cause']), ('failed', 'suppressed'))

    def test_object_follow_suppression_preserves_live_goal(self):
        self.explore()
        s = self.session
        s.object_follow_until = self.now + 10
        with patch.object(s.brain, 'step', return_value=[('explore',)]):
            self.decide()
        skipped, = self.outcomes('explore')
        self.assertEqual((skipped['status'], skipped['cause']), ('failed', 'suppressed'))
        s._stop_companion('cleanup')
        original, skipped = self.outcomes('explore')
        self.assertEqual(original['cause'], 'companion_stopped')

    def assert_explore_interrupted(self, cause):
        self.session._stop_companion('cleanup')
        result, = self.outcomes('explore')
        self.assertEqual((result['status'], result['cause']), ('interrupted', cause))

    def test_link_lost(self):
        self.explore()
        self.decide(link_ok=False)
        self.assert_explore_interrupted('link_lost')

    def test_disconnected(self):
        memory = self.session.memoire
        memory.close()
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        memory.root = Path(directory.name)
        memory.open(1234)
        self.explore()
        self.session.disconnect()
        self.session.memoire.open(1234)
        self.assert_explore_interrupted('disconnected')

    def test_controller_error_in_watchdog(self):
        self.explore()
        s = self.session
        with patch.object(s.closed, 'wait', side_effect=[False, True]), \
                patch.object(s, '_needs_tick', side_effect=RuntimeError):
            s._watchdog()
        self.assert_explore_interrupted('controller_error')

    def test_search_timeout_then_stop_search_and_cleanup(self):
        s = self.session
        s.autonomy = s.camera_enabled = True
        s.vision = Mock()
        s.face_time = self.now
        with patch.object(s.brain, 'step', return_value=[('react', 'attention'), ('search',)]):
            self.decide()
        self.assertTrue(s.searching)
        reaction, = self.outcomes('react')
        self.assertEqual((reaction['status'], reaction['observed']), ('success', 'dispatched'))
        self.assertEqual(self.outcomes('search'), [])
        self.now += s.SEARCH_LIMIT
        s.state_at = s.face_time = self.now
        s._search_tick(self.now)
        self.assertFalse(s.searching)
        s._stop_companion('cleanup')
        result, = self.outcomes('search')
        self.assertEqual((result['status'], result['cause']), ('failed', 'timeout'))
        self.assertEqual(result['duration_s'], s.SEARCH_LIMIT)

    def test_pickup_then_stop(self):
        self.explore()
        self.sim.pick_up()
        self.decide(picked_up=bool(self.sim.status_flags() & IS_PICKED_UP), exploring=True)
        self.session.command('stop', {})
        result, = self.outcomes('explore')
        self.assertEqual((result['status'], result['cause']), ('interrupted', 'picked_up'))

    def test_edge_revocation_then_stop_and_cleanup(self):
        self.explore()
        s = self.session
        s.motion.wheels('compagnon', self.client, 20, 20)
        self.assertIsNotNone(s.motion.active)
        self.sim.place_robot(self.sim.world.table.x_max - 30, 100)
        self.sim.world.drive(20, 20)
        self.sim.advance(1)
        self.client.robot_status = self.sim.status_flags()
        self.assertTrue(self.client.robot_status & CLIFF_DETECTED)
        s.motion.state_updated()
        self.assertIsNone(s.motion.active)
        s.command('stop', {})
        s._goal_tick(self.now)
        result, = self.outcomes('explore')
        self.assertEqual((result['status'], result['cause']), ('interrupted', 'cliff'))

    def test_cube_taken_then_found(self):
        cube = self.sim.place_cube(1, 200, 0)
        self.sim.move_cube(1, lifted=True)
        self.decide(cube_tapped=True, cube_taken=2, camera_ok=True, cube_seen=cube.on_table)
        s = self.session
        self.assertIsNotNone(s.cube_search)
        self.sim.move_cube(1, lifted=False)
        s.cube_seen = {'at': self.now, 'distance': cube.x}
        s._cube_search_tick(self.now)
        s._stop_cube_search()
        result, = self.outcomes('look_for_cube')
        self.assertEqual(result['context']['cube_taken'], 2)
        self.assertEqual((result['status'], result['observed']), ('success', 'cube_found'))

    def test_person_enters_and_leaves(self):
        s = self.session
        inject_faces(s, [(80, 60, 50, 50)], at=self.now)
        self.decide(face=s._face_in_view(self.now), camera_ok=True)
        inject_faces(s, [], at=self.now)
        self.decide(25, face=s._face_in_view(self.now + 25), camera_ok=True)
        call, greeting = self.outcomes('react')
        self.assertTrue(greeting['context']['face'])
        self.assertFalse(call['context']['face'])
        self.assertEqual(call['reaction'], 'attention')
        turn, = self.outcomes('turn_to_face')
        self.assertEqual((turn['status'], turn['cause']), ('failed', 'face_lost'))

    def test_charger_contact_completes_one_return(self):
        self.remember_charger()
        self.client.place(100, 0, 0)
        self.sim.place_charger(0, 0)
        self.sim.place_robot(100, 0)
        self.decide()
        self.decide(battery_voltage=3.5, charger_known=True)
        self.decide(10, battery_voltage=3.5, charger_known=True)
        self.assertIsNotNone(self.session.docking)
        self.sim.place_robot_on_charger()
        self.client.place(0, 0, 0, self.sim.status_flags())
        self.tick()
        result, = self.outcomes('recharge')
        self.assertEqual((result['status'], result['observed']), ('success', 'on_charger'))

    def test_failed_start(self):
        self.client.pose = None
        self.decide(21, can_explore=True)
        result, = self.outcomes('explore')
        self.assertEqual((result['status'], result['cause']), ('failed', 'not_started'))

    def test_erasure_discards_pending_and_completed_outcomes(self):
        self.explore()
        s = self.session
        self.decide(exploring=True, face=True)
        self.assertTrue(self.outcomes('react'))
        self.assertTrue(self.outcomes('explore'))
        s.brain.next_explore_at = self.now
        self.decide(60, can_explore=True)
        self.assertIsNotNone(s.explore)
        s.memory_erase({'portee': 'tout'})
        s._stop_companion('cleanup')
        self.assertEqual(s.memoire.events(kind='objectif_termine'), [])
