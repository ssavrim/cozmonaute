"""Live adapter tests for the three pure games, including real UDP scenarios."""
import socket
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from pycozmo import protocol_encoder as pe



class SimulatorCubeGames(unittest.TestCase):
    """UDP uses a private loopback address and a port allocated to this worktree."""

    @classmethod
    def setUpClass(cls):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.bind(('127.0.0.76', 41001))
        except OSError as exc:
            raise unittest.SkipTest('UDP local indisponible : ' + str(exc))
        # bind() alone succeeds in sandboxes that forbid sending; probe a real datagram round trip.
        from cozmonaute.simulator import loopback_available
        ok, reason = loopback_available()
        if not ok:
            raise unittest.SkipTest('Local UDP unavailable: ' + str(reason))

    def setUp(self):
        from cozmonaute.protocol_client import ProtocolClient
        from cozmonaute.simulator import SimulatedCozmo, close_session, connect_session, make_session, wait_until
        self.wait_until = wait_until
        self.sim = SimulatedCozmo('127.0.0.76', port=41001, markers=False, cubes=(1,)).start()
        self.addCleanup(self.sim.stop)

        def factory(**kwargs):
            kwargs['robot_addr'] = (self.sim.host, self.sim.port)
            return ProtocolClient(**kwargs)

        self.s = make_session(client_factory=factory)
        self.addCleanup(close_session, self.s)
        connect_session(self.s, self.sim, wake=False, companion=False)
        self.assertTrue(wait_until(lambda: bool(self.s.objects)))
        factory_id = next(iter(self.s.objects))
        self.s.command('cube_connect', {'factory_id': factory_id})
        self.assertTrue(wait_until(lambda: bool(self.s.cube_connections)))
        self.assertTrue(wait_until(lambda: not self.s.memory_opening))
        self.ident = next(iter(self.s.cube_connections))
        self.reactions = []
        original_react = self.s._companion_react

        def react(situation, *args, **kwargs):
            self.reactions.append(situation)
            return original_react(situation, *args, **kwargs)

        self.s._companion_react = react
        self.s.media.speech_available = Mock(return_value=False)

    def finish_feedback(self):
        with self.s.lock:
            self.s.game.deadline = time.monotonic()
            self.s._game_tick(time.monotonic())

    def assert_record_and_mood(self, name, score):
        self.s.memoire.flush()
        records = self.s.memoire.events(kind='jeu_fini') + self.s.memoire.events(kind='jeu_solo')
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]['donnees']['jeu'], name)
        self.assertEqual(records[0]['donnees']['score'], score)
        self.assertIn('jeu_gagne' if score > 0 else 'jeu_perdu', [e[1] for e in self.s.humeurs.recent])

    def test_cache_cache_start_ready_radio_and_finish(self):
        self.s._marker_catalog_loaded = Mock(return_value=object())
        self.s.command('game_start', {'game': 'cache_cache', 'object_id': self.ident})
        self.assertTrue(self.s.game.active)
        with self.s.lock:
            self.s.game.count_started = time.monotonic() - 4
        self.s.command('game_ready', {})
        self.sim.move_cube(1, lifted=True)
        self.assertTrue(self.wait_until(lambda: self.s.game.moving))
        self.sim.tap_cube(1)  # unsupported input must leave the packet handler intact
        self.assertTrue(self.wait_until(lambda: self.ident in self.s.cube_tap_timestamps))
        self.sim.move_cube(1, lifted=False)
        self.assertTrue(self.wait_until(lambda: not self.s.game.moving))
        sight = SimpleNamespace(name='MARKER_LIGHTCUBE1_FRONT', normals=(0,),
                                x_mm=200, y_mm=0, distance_mm=200)
        with self.s.lock:
            self.s._marker_cube = lambda name: 'LIGHTCUBE1'
            self.s._world_look([sight], [sight], (0, 0, 0), self.s._navigation_pose().origin_id,
                              0, True, time.monotonic())
        self.assertEqual(self.s.game.score, 1)
        self.finish_feedback()
        self.assertEqual(self.s.game.state, 'finished')
        self.assert_record_and_mood('cache_cache', 1)


    def test_suite_couleurs_start_lights_tap_and_finish(self):
        self.s.command('game_start', {'game': 'suite_couleurs', 'object_id': self.ident})
        self.assertTrue(self.wait_until(lambda: bool(self.sim.commands('CubeLights'))))
        self.finish_feedback()
        self.finish_feedback()
        with self.s.lock:
            self.s.game.sequence[0] = self.s.game.color
        self.sim.tap_cube(1)
        self.assertTrue(self.wait_until(lambda: self.s.game.score == 1))
        self.assertTrue(self.s.game_had_input)
        for _ in range(8):
            if not self.s.game.active:
                break
            with self.s.lock:
                if self.s.game.state == 'input':
                    self.s.game.input_deadline = time.monotonic()
            self.finish_feedback()
        self.assertEqual(self.s.game.state, 'finished')
        self.assert_record_and_mood('suite_couleurs', 1)

    def send_shake(self):
        # First let the session subscribe, then replace the simulator's periodic
        # baseline with this complete trace so two producers cannot interleave.
        with self.s.lock:
            self.s._cube_gesture_stream_tick()
        self.assertTrue(self.wait_until(lambda: self.sim.world.cubes[1].accel_stream))
        with self.sim.lock:
            self.sim.world.cubes[1].accel_stream = False
        time.sleep(.1)
        for i in range(32):
            with self.sim.lock:
                if i in (8, 12, 16):
                    self.sim._send(pe.ObjectMoved(object_id=self.ident))
                self.sim._send(pe.ObjectAccel(object_id=self.ident, accel_x=0 if i < 8 else
                                             (14715 if i % 2 else -14715), accel_y=0, accel_z=9810))
            time.sleep(.03)

    def test_shaken_cube_startles_the_live_companion(self):
        with self.s.lock:
            self.s.brain.start(time.monotonic())
            self.s.cube_discoveries.clear()
            self.s.discovered_cubes.add('cube1')
        before = time.monotonic()
        self.send_shake()
        self.assertTrue(self.wait_until(lambda: 'cube_startle' in self.reactions))
        self.assertTrue(self.wait_until(lambda: bool(self.sim.commands('StartAnimation', since=before))))
        self.assertTrue(self.wait_until(lambda: bool(self.sim.commands('DisplayImage', since=before))))


if __name__ == '__main__':
    unittest.main()
