import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cozmonaute.cube_game import CubeReactionGame
from cozmonaute.robot import RobotError, RobotSession


class GameClient:
    def __init__(self):
        self.sent = []
        self.calls = []
        self.conn = SimpleNamespace(CONNECTED=3, state=3, send=self.sent.append)
        self.robot_status = 0
        self.cliff_raw = 920
        self.battery_voltage = 4.0
    def set_cube_lights(self, object_id, states, **kwargs):
        from pycozmo.protocol_encoder import CubeId, CubeLights
        self.conn.send(CubeId(object_id=object_id))
        self.conn.send(CubeLights(states=states))
    def cancel_anim(self): self.calls.append('cancel')
    def stop_all_motors(self): self.calls.append('stop')
    def disconnect(self): self.calls.append('disconnect')
    def stop(self): self.calls.append('close')


class GameSessionTests(unittest.TestCase):
    def setUp(self):
        self.session = RobotSession()
        # Drive the same tick used by the watchdog deterministically.
        self.session.closed.set()
        self.session.watchdog.join(timeout=1)
        self.client = GameClient()
        self.session.client = self.client
        self.session.phase = 'connected'
        self.now = time.monotonic()
        self.session.state_at = self.now
        self.session.cube_connections[7] = {'factory_id': 123, 'type': 'Block_LIGHTCUBE2'}
        self.session.game = CubeReactionGame(SimpleNamespace(uniform=lambda low, high: 2.0))

    def tearDown(self):
        self.session.close()

    def start(self):
        self.session.command('game_start', {'object_id': 7})

    def test_complete_games_record_once_adapt_next_game_and_cancel_does_not_count(self):
        for _ in range(2):
            self.session.state_at = time.monotonic()
            self.start()
            for _ in range(6):
                now = self.session.game.deadline
                self.session.state_at = now
                self.session._game_tick(now)
                self.session.game.tap(7, now + .2)
                now = self.session.game.deadline
                self.session.state_at = now
                self.session._game_tick(now)
            self.session._game_tick(now + .1)
        self.assertEqual(self.session.progress.snapshot()['played'], 2)
        self.assertEqual(self.session.progress.snapshot()['level'], 1)
        self.session.state_at = time.monotonic()
        self.start()
        self.assertEqual(self.session.game.level, 1)
        self.session.command('game_stop', {})
        self.assertEqual(self.session.progress.snapshot()['played'], 2)

    def test_manual_level_does_not_use_automatic_level_and_bad_selection_has_no_io(self):
        self.session.command('game_start', {'object_id': 7, 'level': 3})
        self.assertEqual(self.session.game.level, 3)
        self.assertFalse(self.session.game.automatic)
        self.session.command('game_stop', {})
        self.client.calls.clear(); self.client.sent.clear()
        for level in (True, -1, 4, '3', None):
            with self.assertRaises(ValueError):
                self.session.command('game_start', {'object_id': 7, 'level': level})
        self.assertFalse(self.client.calls)
        self.assertFalse(self.client.sent)

    def ready(self):
        self.session.game.deadline = self.now
        self.session._game_tick(self.now)

    def tap(self, timestamp=1, object_id=7, source=None):
        from pycozmo.protocol_encoder import ObjectTapped
        with patch('cozmonaute.robot.time.monotonic', return_value=self.now + .1):
            self.session._on_cube_signal(source or self.client.conn,
                                         ObjectTapped(object_id=object_id, timestamp=timestamp))

    def test_start_stops_other_modes_and_sends_only_cube_packets(self):
        from pycozmo.protocol_encoder import CubeId, CubeLights
        self.session.brain.start(self.now)
        self.session.autonomy = True
        self.start()
        self.assertFalse(self.session.brain.enabled)
        self.assertFalse(self.session.autonomy)
        self.assertEqual(self.client.calls, ['cancel', 'stop'])
        self.assertIsInstance(self.client.sent[0], CubeId)
        self.assertIsInstance(self.client.sent[1], CubeLights)
        self.assertEqual(self.client.sent[0].object_id, 7)

    def test_movement_does_not_count_as_tap_and_other_sources_are_ignored(self):
        from pycozmo.protocol_encoder import ObjectMoved
        self.start()
        self.ready()
        self.session._on_cube_signal(self.client.conn, ObjectMoved(object_id=7))
        self.tap(source=GameClient())
        self.tap(object_id=8)
        self.assertFalse(self.session.game.results)
        self.tap()
        self.assertEqual(self.session.game.results[0]['outcome'], 'hit')
        self.assertEqual(self.session.game.results[0]['elapsed_ms'], 100)

    def finish_tap_preparation(self):
        self.now = self.session.state_at = self.session.game_preparation['blink_until']
        with patch('cozmonaute.robot.time.monotonic', return_value=self.now):
            self.session._game_preparation_tick(self.now)
        self.assertTrue(self.session.game.active)
        self.assertFalse(self.session.game.results)

    def test_duplicate_old_and_half_range_timestamps_do_not_start_new_rounds(self):
        self.session.brain.start(self.now)
        self.session.game_invitation = ('feu_vert', self.now + 30)
        self.tap(timestamp=100)
        self.finish_tap_preparation()
        for timestamp in (100, 99, 100 + 2**31):
            self.tap(timestamp=timestamp)
        self.assertEqual(self.session.game.state, 'waiting')
        self.tap(timestamp=101)
        self.assertEqual(self.session.game.results[0]['outcome'], 'early')

    def test_uint32_counter_wrap_is_accepted(self):
        self.session.brain.start(self.now)
        self.session.game_invitation = ('feu_vert', self.now + 30)
        self.tap(timestamp=2**32 - 1)
        self.finish_tap_preparation()
        self.tap(timestamp=0)
        self.assertEqual(self.session.game.results[0]['outcome'], 'early')

    def test_stop_is_idempotent_and_turns_cube_off(self):
        from pycozmo import lights
        self.start()
        self.session.command('game_stop', {})
        self.assertEqual(self.session.game.state, 'cancelled')
        self.assertTrue(all(state.on_color == lights.off_light.on_color for state in self.client.sent[-1].states))
        count = len(self.client.sent)
        self.session.command('game_stop', {})
        self.assertEqual(count, len(self.client.sent))

    def test_stop_button_cancels_game(self):
        self.start()
        self.session.command('stop', {})
        self.assertEqual(self.session.game.state, 'cancelled')
        self.assertEqual(self.client.calls[-1], 'stop')

    def test_manual_and_autonomous_commands_do_not_conflict_with_game(self):
        self.start()
        for action, data in [('drive', {'left': 10, 'right': 10}), ('cube_lights', {'object_id': 7, 'color': 'red'}),
                             ('search', {'enabled': True}), ('companion', {'enabled': True}), ('game_start', {'object_id': 7})]:
            with self.assertRaises(RobotError):
                self.session.command(action, data)
        self.assertEqual(self.session.game.state, 'waiting')
        self.assertEqual(self.client.calls, ['cancel', 'stop'])

    def test_game_runs_on_the_charger(self):
        # Hardware 2026-11-12: Feu vert only drives cube lights; the desk robot
        # stays on its (charging) dock while the player taps the cube.
        for flags in (0x1000, 0x3000):
            self.client.robot_status = flags
            self.start()
            self.assertTrue(self.session.game.active)
            self.session.command('game_stop', {})

    def test_holding_or_moving_cozmo_does_not_stop_a_game(self):
        # User feedback of 5 December 2026: playing with Cozmo in the hand is normal.
        for flags in (0x8, 0x4000, 0x4008):
            self.client.robot_status = flags
            self.start()
            self.session._on_state(self.client)
            self.assertTrue(self.session.game.active)
            self.session.command('game_stop', {})

    def test_only_a_lasting_fall_stops_a_game(self):
        self.start()
        self.client.robot_status = 0x20
        self.session._game_tick(self.now, advance=False)
        self.assertTrue(self.session.game.active)
        self.session.game_falling_since -= 1
        self.session._game_tick(self.now, advance=False)
        self.assertEqual(self.session.game.state, 'cancelled')

    def test_prerequisites_reject_without_starting(self):
        for flags in (0x20,):
            self.client.robot_status = flags
            with self.assertRaises(RobotError): self.start()
        self.client.robot_status = 0
        self.client.battery_voltage = 3.3
        with self.assertRaises(RobotError): self.start()
        self.client.battery_voltage = 4
        for ident in (True, None, '7', 99):
            with self.assertRaises((ValueError, RobotError)):
                self.session.command('game_start', {'object_id': ident})
        self.assertEqual(self.session.game.state, 'idle')
        self.assertFalse(self.client.calls)

    def test_fresh_state_safety_interrupts_before_next_tick(self):
        self.start()
        self.session.game_falling_since = -1e9
        self.client.robot_status = 0x20
        self.session._on_state(self.client)
        self.assertEqual(self.session.game.state, 'cancelled')

    def test_loss_or_stale_telemetry_cancels_before_scoring(self):
        self.start()
        self.ready()
        self.session.state_at = self.now - 4
        self.tap()
        self.assertEqual(self.session.game.state, 'cancelled')
        self.assertFalse(self.session.game.results)

    def test_light_failure_cancels_start(self):
        def fail(_packet): raise OSError('transport failed')
        self.client.conn.send = fail
        with self.assertRaises(RobotError): self.start()
        self.assertEqual(self.session.game.state, 'cancelled')
        self.assertIsNotNone(self.session.game_light_error)

    def test_final_light_failure_does_not_report_cleanup_success(self):
        self.start()
        self.session.game.round = self.session.game.ROUNDS
        self.session.game.state = 'feedback'
        self.session.game.results = [{'round': 6, 'outcome': 'hit', 'elapsed_ms': 100}]
        self.session.game.deadline = self.now
        def fail(_packet): raise OSError('transport failed')
        self.client.conn.send = fail
        self.session._game_tick(self.now)
        self.assertEqual(self.session.game.state, 'finished')
        self.assertIsNotNone(self.session.game_light_error)
        self.assertIn('not sent', self.session.game.reason)

    def test_finished_game_is_announced_aloud(self):
        for outcome, expected in (('hit', 'game_finish_win'), ('miss', 'game_finish_lose')):
            with self.subTest(outcome=outcome):
                self.start()
                game = self.session.game
                game.round, game.state, game.deadline = game.ROUNDS, 'feedback', self.now
                game.results = [{'round': i + 1, 'outcome': outcome, 'elapsed_ms': 100 if outcome == 'hit' else None} for i in range(game.ROUNDS)]
                with patch.object(self.session, '_companion_react') as react:
                    self.session._game_tick(self.now)
                self.assertEqual(game.state, 'finished')
                self.assertEqual(react.call_args.args[0], expected)
                self.session.game.cancel('end of test')

    def test_cube_replaced_and_old_disconnect_cannot_remove_new_cube(self):
        from pycozmo.protocol_encoder import ObjectConnectionState
        self.start()
        self.session._on_cube_connection(self.client.conn, ObjectConnectionState(object_id=7, factory_id=456, object_type=1, connected=True))
        self.assertEqual(self.session.game.state, 'cancelled')
        self.session._on_cube_connection(self.client.conn, ObjectConnectionState(object_id=7, factory_id=123, object_type=1, connected=False))
        self.assertEqual(self.session.cube_connections[7]['factory_id'], 456)

    def test_disconnect_cancels_and_clears_tap_cursors(self):
        self.start()
        self.tap()
        self.session.disconnect()
        self.assertEqual(self.session.game.state, 'cancelled')
        self.assertFalse(self.session.cube_tap_timestamps)
