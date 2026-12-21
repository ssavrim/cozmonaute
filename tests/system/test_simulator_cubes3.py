"""Wire-level three-slot Memory scenarios, with an isolated UDP endpoint."""
import socket
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from pycozmo import protocol_encoder as pe
from pycozmo.frame import Frame
from pycozmo.protocol_ast import FrameType

from cozmonaute.protocol_client import ProtocolClient
from cozmonaute.cube_slots import connect_cube, free_slot
from cozmonaute.simulator.transport import SlotFrame
from cozmonaute.robot import RobotError
from cozmonaute.simulator import (SimulatedCozmo, close_session, connect_session,
                                   make_session, wait_until)
from integration import test_cubes_session as cube_tests


class SimulateurSlotPacketsTests(unittest.TestCase):
    """The actual frame decoder and simulator command dispatch, without sockets."""

    def setUp(self):
        self.sim = SimulatedCozmo(port=41002, markers=False)
        self.sim._send = Mock()

    def send(self, packet):
        raw = Frame(FrameType.ENGINE, 1, 1, 0, [packet]).to_bytes()
        for decoded in SlotFrame.from_bytes(raw).pkts:
            self.sim._on_packet(decoded)

    def test_three_slots_freeing_and_replacement_of_only_one_slot(self):
        client = SimpleNamespace(conn=SimpleNamespace(send=self.send))
        for slot, number in enumerate((1, 2, 3)):
            connect_cube(client, self.sim.world.cubes[number].factory_id, slot)
        self.assertEqual(self.sim.connected_cubes, {0: 1, 1: 2, 2: 3})
        reports = [call.args[0] for call in self.sim._send.call_args_list
                   if isinstance(call.args[0], pe.ObjectConnectionState)]
        self.assertEqual([(p.object_id, p.connected) for p in reports], [(0, True), (1, True), (2, True)])
        free_slot(client, 1)
        self.assertEqual(self.sim.connected_cubes, {0: 1, 2: 3})
        self.assertFalse(self.sim._send.call_args.args[0].connected)
        free_slot(client, 1)
        connect_cube(client, self.sim.world.cubes[2].factory_id, 0)
        self.assertEqual(self.sim.connected_cubes, {0: 2, 2: 3})

    def test_old_boolean_packets_always_address_slot_one_or_zero(self):
        for number in (1, 2, 3):
            # The old connect=True sent byte 1, now PyCozmo's object_id.
            self.send(pe.ObjectConnect(factory_id=self.sim.world.cubes[number].factory_id, object_id=1))
            self.assertEqual(self.sim.connected_cubes, {1: number})
        self.send(pe.ObjectConnect(factory_id=self.sim.world.cubes[1].factory_id))
        self.assertEqual(self.sim.connected_cubes, {0: 1, 1: 3})


class SimulateurMemoryPacketLoopTests(unittest.TestCase):
    """Exercise the complete cube session when the sandbox forbids UDP sockets."""

    setUp = cube_tests.CubeSessionTests.setUp

    def test_one_play_command_connects_three_slots_blinks_and_starts_memory(self):
        from unittest.mock import patch
        sim = SimulatedCozmo(port=41002, markers=False)
        original_send = self.c.conn.send

        def send(packet):
            original_send(packet)
            raw = Frame(FrameType.ENGINE, 1, 1, 0, [packet]).to_bytes()
            for decoded in SlotFrame.from_bytes(raw).pkts:
                sim._on_packet(decoded)

        def receive(packet):
            if isinstance(packet, pe.ObjectConnectionState):
                self.s._on_cube_connection(self.c.conn, packet)

        self.c.conn.send = send
        sim._send = receive
        self.s.brain.stop()
        self.s.objects = {cube.factory_id: {'type_value': n, 'seen_at': self.now, 'rssi': -40,
                                           'type': 'Block_LIGHTCUBE' + str(n)}
                          for n, cube in sim.world.cubes.items()}
        with patch('cozmonaute.robot.time.monotonic', return_value=self.now):
            self.s.command('game_play', {'name': 'memoire_cubes'})
            for _ in range(4):
                self.s._game_tick(self.now)
        self.assertEqual(sim.connected_cubes, {0: 1, 1: 2, 2: 3})
        self.assertEqual(set(self.s.cube_blinks), {0, 1, 2})
        self.assertFalse(self.s.game.active)
        self.s.state_at = self.now + 2.1
        with patch('cozmonaute.robot.time.monotonic', return_value=self.now + 2.1):
            self.s._game_tick(self.now + 2.1)
        self.assertTrue(self.s.game.active)
        self.assertEqual(self.s.game_name, 'memoire_cubes')
        self.assertEqual(self.s.status()['game']['preparation']['state'], 'ready')

    def test_diagnostic_enables_memory_and_freeing_a_slot_interrupts_it(self):
        sim = SimulatedCozmo(port=41002, markers=False)
        original_send = self.c.conn.send

        def send(packet):
            original_send(packet)
            raw = Frame(FrameType.ENGINE, 1, 1, 0, [packet]).to_bytes()
            for decoded in SlotFrame.from_bytes(raw).pkts:
                sim._on_packet(decoded)

        def receive(packet):
            if isinstance(packet, pe.ObjectConnectionState):
                self.s._on_cube_connection(self.c.conn, packet)

        self.c.conn.send = send
        sim._send = receive
        self.s.objects = {cube.factory_id: {'type_value': number, 'seen_at': self.now, 'rssi': -40,
                                           'type': 'Block_LIGHTCUBE' + str(number)}
                          for number, cube in sim.world.cubes.items()}
        self.s._connect_available_cube(self.c, self.now)
        self.assertEqual(len(sim.connected_cubes), 1)
        self.assertFalse(self.s.cubes_multi_confirmed)
        self.s.command('cubes_diagnostic', {})
        for _ in range(3):
            self.s._cubes_diagnostic_tick(self.now)
        self.assertEqual(set(sim.connected_cubes), {0, 1, 2})
        self.assertTrue(self.s.cubes_multi_confirmed)
        self.assertFalse(any(r['replacement'] for r in self.s.cubes_multi_reports))
        self.s.command('game_start', {'game': 'memoire_cubes'})
        self.assertTrue(self.s.game.active)
        free_slot(self.c, 0)
        self.assertEqual(self.s.game.state, 'cancelled')
        self.assertEqual(set(sim.connected_cubes), {1, 2})
        self.assertFalse(self.s.cubes_multi_confirmed)


class SimulateurCubes3Tests(unittest.TestCase):
    HOST = '127.0.0.78'
    PORT = 41002

    @classmethod
    def setUpClass(cls):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.bind((cls.HOST, cls.PORT))
        except OSError as exc:
            raise unittest.SkipTest('Local UDP unavailable: ' + str(exc))
        # bind() alone succeeds in sandboxes that forbid sending; probe a real datagram round trip.
        from cozmonaute.simulator import loopback_available
        ok, reason = loopback_available()
        if not ok:
            raise unittest.SkipTest('Local UDP unavailable: ' + str(reason))

    def connect(self, slots=3):
        self.sim = SimulatedCozmo(self.HOST, port=self.PORT, markers=False,
                                 cube_slots=slots, cubes=(1, 2, 3)).start()
        self.addCleanup(self.sim.stop)

        def factory(**kwargs):
            kwargs['robot_addr'] = (self.sim.host, self.sim.port)
            return ProtocolClient(**kwargs)

        self.s = make_session(client_factory=factory)
        self.addCleanup(close_session, self.s)
        connect_session(self.s, self.sim, wake=False, companion=False)
        self.assertTrue(wait_until(lambda: len(self.s.objects) == 3 and not self.s.memory_opening))
        # Reactions keep their normal dispatch, but do not require local audio assets.
        self.s.media.speech_available = Mock(return_value=False)
        self.s.command('cubes_diagnostic', {})
        self.assertTrue(wait_until(lambda: self.s.cubes_multi_diagnostic is None, 15))
        return self.s.status()['cubes_multi']

    def start_memory(self):
        status = self.connect()
        self.assertTrue(status['confirmed'], status)
        self.assertEqual(len({c['object_id'] for c in status['cubes']}), 3)
        self.assertEqual({c['object_id'] for c in status['cubes']}, {0, 1, 2})
        self.assertEqual(len({c['factory_id'] for c in status['cubes']}), 3)
        self.s.command('game_start', {'game': 'memoire_cubes'})

    def input_phase(self):
        # Accelerate only the cue clock; all actions still cross the UDP transport.
        for _ in range(20):
            with self.s.lock:
                if self.s.game.state == 'input':
                    return
                self.assertIn(self.s.game.state, ('showing', 'gap'))
                self.s.game.deadline = time.monotonic()
                self.s._game_tick(time.monotonic())
        self.fail('The sequence never reaches the input phase.')

    def number_for_factory(self, factory):
        return next(n for n, cube in self.sim.world.cubes.items() if cube.factory_id == factory)

    def feedback_tick(self):
        with self.s.lock:
            self.s.game.deadline = time.monotonic()
            self.s._game_tick(time.monotonic())

    def test_connect_three_play_growing_sequence_and_wrong_cube_ends_round(self):
        self.start_memory()
        self.assertTrue(wait_until(lambda: len(self.sim.commands('CubeLights')) >= 7))
        self.input_phase()
        self.assertTrue(self.sim.tap_cube(self.number_for_factory(self.s.game.sequence[0])))
        self.assertTrue(wait_until(lambda: self.s.game.score == 1))
        self.assertTrue(self.s.game_had_input)
        self.feedback_tick()
        self.assertEqual(len(self.s.game.sequence), 2)
        self.input_phase()
        for index, factory in enumerate(list(self.s.game.sequence), 1):
            self.assertTrue(self.sim.tap_cube(self.number_for_factory(factory)))
            self.assertTrue(wait_until(lambda: self.s.game.input_index == index))
            time.sleep(.02)  # Distinct robot timestamps for successive taps on the same cube.
        self.assertEqual(self.s.game.score, 2)
        self.feedback_tick()
        self.input_phase()
        expected = self.s.game.sequence[0]
        wrong = next(n for n, cube in self.sim.world.cubes.items() if cube.factory_id != expected)
        self.assertTrue(self.sim.tap_cube(wrong))
        self.assertTrue(wait_until(lambda: self.s.game.state == 'feedback'))
        self.assertEqual(self.s.game.results[-1]['outcome'], 'wrong')
        self.assertEqual(self.s.game.score, 2)
        self.feedback_tick()
        self.assertEqual(self.s.game.state, 'finished')
        self.s.memoire.flush()
        results = self.s.memoire.events(kind='jeu_solo') + self.s.memoire.events(kind='jeu_fini')
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]['donnees']['jeu'], 'memoire_cubes')

    def test_disconnection_of_any_cube_interrupts_and_restores_survivors(self):
        self.start_memory()
        self.input_phase()
        self.sim.set_cube_available(2, False)
        self.assertTrue(wait_until(lambda: self.s.game.state == 'cancelled'))
        self.assertIn('disconnected', self.s.game.phrase)
        status = self.s.status()['cubes_multi']
        self.assertFalse(status['confirmed'])
        self.assertEqual(status['connected_count'], 2)
        self.assertFalse(status['cubes'][1]['connected'])
        self.assertTrue(all(cube['color'] == 'off' for cube in self.s.cube_connections.values()))
        with self.assertRaisesRegex(RobotError, 'Missing cubes: 2'):
            self.s.command('game_start', {'game': 'memoire_cubes'})

    def test_reduced_capacity_does_not_remap_slots_and_refuses_memory(self):
        status = self.connect(slots=1)
        self.assertFalse(status['confirmed'])
        self.assertEqual(status['connected_count'], 1)
        self.assertFalse(any(r['replacement'] for r in status['reports']))
        self.assertIn('not confirmed', status['last_result'])
        with self.assertRaisesRegex(RobotError, 'Missing cubes'):
            self.s.command('game_start', {'game': 'memoire_cubes'})

    def test_free_slot_interrupts_memory_and_preserves_other_slots(self):
        self.start_memory()
        before = dict(self.sim.connected_cubes)
        free_slot(self.s.client, 0)
        self.assertTrue(wait_until(lambda: 0 not in self.s.cube_connections))
        self.assertEqual(self.sim.connected_cubes, {s: n for s, n in before.items() if s != 0})
        self.assertEqual(self.s.game.state, 'cancelled')
        self.assertFalse(self.s.cubes_multi_confirmed)
        factory = self.sim.world.cubes[before[0]].factory_id
        connect_cube(self.s.client, factory, 0)
        self.assertTrue(wait_until(lambda: len(self.s.cube_connections) == 3))
        self.assertFalse(self.s.cubes_multi_confirmed)

    def test_legacy_boolean_byte_targets_slot_one_or_zero(self):
        from pycozmo import protocol_encoder as pe
        self.connect()
        for slot in (0, 1, 2):
            free_slot(self.s.client, slot)
        self.assertTrue(wait_until(lambda: not self.s.cube_connections))
        for number in (1, 2, 3):
            factory = self.sim.world.cubes[number].factory_id
            # Reproduce the old connect=True request on the wire: byte 1 always targets slot 1.
            self.s.client.conn.send(pe.ObjectConnect(factory_id=factory, object_id=1))
            self.assertTrue(wait_until(lambda: self.sim.connected_cubes == {1: number}))
        # Byte zero with a nonzero factory connects into slot zero; it does not free.
        factory = self.sim.world.cubes[1].factory_id
        self.s.client.conn.send(pe.ObjectConnect(factory_id=factory))
        self.assertTrue(wait_until(lambda: self.sim.connected_cubes == {0: 1, 1: 3}))


if __name__ == '__main__':
    unittest.main()
