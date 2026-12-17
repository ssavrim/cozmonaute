"""Live adapter tests for the three pure games, including real UDP scenarios."""
import socket
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from pycozmo import protocol_encoder as pe

from cozmonaute.robot import RobotError
import test_cubes_session as cube_tests
from cozmonaute import life


class JeuxSessionTests(unittest.TestCase):
    setUp = cube_tests.CubeSessionTests.setUp
    connect = cube_tests.CubeSessionTests.connect
    shake = cube_tests.CubeSessionTests.shake

    def start(self, name):
        self.s.command('resume', {})
        self.connect()
        self.s._marker_catalog_loaded = Mock(return_value=object())
        self.s.command('game_start', {'game': name, 'object_id': 7})
        self.assertFalse(self.s.brain.enabled)
        self.assertEqual(self.s.game_name, name)

    def tick(self, now=None):
        now = self.s.game.deadline if now is None else now
        self.s.state_at = now
        with patch('cozmonaute.robot.time.monotonic', return_value=now):
            self.s._game_tick(now)
        return now

    def results(self):
        self.s.memoire.flush()
        return self.s.memoire.events(kind='jeu_fini') + self.s.memoire.events(kind='jeu_solo')

    def test_running_game_and_its_cube_colour_cannot_be_replaced(self):
        self.start('suite_couleurs')
        current = self.s.game
        for name in ('feu_vert', 'suite_couleurs', 'cache_cache'):
            with self.assertRaisesRegex(RobotError, 'already running'):
                self.s.command('game_start', {'game': name, 'object_id': 7})
            self.assertIs(self.s.game, current)
        with self.assertRaisesRegex(RobotError, 'cube is used'):
            self.s.command('cube_color', {'object_id': 7, 'color': 'red'})
        snapshot = self.s.status()['game']
        self.assertEqual(snapshot['max_length'], snapshot['total_rounds'])
        self.assertEqual(snapshot['max_length'], 3)

    def test_game_started_during_gift_restores_original_colour_without_saved_preference(self):
        self.connect()
        self.assertFalse(self.s.cube_colors)
        self.s._cube_light(7, 'blue', temporary=True)
        self.s.gift_lights = {'cubes': [(7, 123, 'blue')], 'until': self.now + 5}
        self.s._cube_light(7, 'green', temporary=True)
        self.s.command('game_start', {'game': 'suite_couleurs', 'object_id': 7})
        self.assertIsNone(self.s.gift_lights)
        self.assertEqual(self.s.game_saved_light, (7, 'blue'))
        self.s.command('game_stop', {})
        self.assertEqual(self.s.cube_connections[7]['color'], 'blue')

    def test_cache_cache_requires_ready_and_a_new_sighting_of_the_selected_cube(self):
        self.start('cache_cache')
        now = self.tick()
        self.assertEqual(self.s.game.state, 'waiting_ready')
        with patch('cozmonaute.robot.time.monotonic', return_value=now):
            self.s.command('game_ready', {})
        self.assertEqual(self.s.game.state, 'searching')
        self.s._on_cube_signal(self.c.conn, pe.ObjectMoved(object_id=7))
        self.s._on_cube_radio_fact(self.c.conn, pe.ObjectStoppedMoving(object_id=7))
        self.assertEqual(self.s.game.state, 'searching')
        sight = SimpleNamespace(name='MARKER_LIGHTCUBE1_FRONT', normals=(0,),
                                x_mm=200, y_mm=0, distance_mm=200)
        # The actual marker family is looked up by the perception adapter.
        self.s._marker_cube = lambda name: 'LIGHTCUBE1'
        self.s._world_look([sight], [sight], (0, 0, 0), 1, 0, True, now + .1,
                          observed_at=self.s.game.search_started - .1)
        self.assertEqual(self.s.game.state, 'searching')
        self.s._world_look([sight], [sight], (0, 0, 0), 1, 0, True, now + .2)
        self.assertEqual(self.s.game.state, 'celebrating')
        self.assertIsNone(self.s.cube_search)
        self.tick()
        self.assertEqual(self.results()[0]['donnees']['score'], 1)
        self.assertEqual(self.results()[0]['donnees']['jeu'], 'cache_cache')

    def test_cache_cache_search_turns_only_in_place_with_safety_checks(self):
        self.s.stage_behavior = life.get_stage_behavior('enfant')
        self.s._turn_safe = Mock(return_value=True)
        self.start('cache_cache')
        now = self.tick()
        with patch('cozmonaute.robot.time.monotonic', return_value=now):
            self.s.command('game_ready', {})
        self.s.state_at = now + 2
        self.s._cube_search_tick(now + 2)
        self.s.cube_looks += 1
        self.s._cube_search_tick(now + 2.1)
        self.assertEqual(self.s.game.steps, 1)
        self.s._cube_search_tick(now + 2.2)
        drives = [c for c in self.c.commands if c[0] == 'drive' and c[1]]
        self.assertTrue(drives)
        self.assertTrue(all(c[1] == -c[2] for c in drives))
        self.s._turn_safe.return_value = False
        self.s._cube_search_tick(now + 2.3)
        self.assertTrue(self.s.cube_search['look_only'])
        self.assertIn('without turning', self.s.game.phrase)

    def test_cache_cache_taps_on_selected_and_other_cube_are_safe(self):
        self.start('cache_cache')
        self.connect(ident=8, kind=2, factory=456)
        for ident in (7, 8):
            with self.subTest(cube=ident):
                self.s._on_cube_signal(self.c.conn, pe.ObjectTapped(object_id=ident, timestamp=1))
                self.assertEqual(self.s.cube_tap_timestamps[ident], 1)
                self.assertEqual(self.s.game.state, 'counting')
        self.assertFalse(self.s.game_had_input)

    def test_input_callback_error_cancels_in_french_without_escaping_handler(self):
        self.start('suite_couleurs')
        self.s.game.tap = Mock(side_effect=ValueError('boom'))
        self.s._on_cube_signal(self.c.conn, pe.ObjectTapped(object_id=7, timestamp=1))
        self.assertEqual(self.s.game.state, 'cancelled')
        self.assertIn('Error receiving', self.s.game.phrase)
        self.assertEqual(self.s.cube_tap_timestamps[7], 1)

    def test_other_cube_never_calls_game_callback(self):
        self.start('suite_couleurs')
        self.connect(ident=8, kind=2, factory=456)
        self.s.game.tap = Mock(side_effect=AssertionError('wrong cube'))
        self.s._on_cube_signal(self.c.conn, pe.ObjectTapped(object_id=8, timestamp=1))
        self.s.game.tap.assert_not_called()
        self.assertTrue(self.s.game.active)

    def test_cache_cache_baby_and_wheels_disabled_search_by_looking(self):
        self.s.companion_wheels = False
        self.start('cache_cache')
        now = self.tick()
        with patch('cozmonaute.robot.time.monotonic', return_value=now):
            self.s.command('game_ready', {})
        self.assertTrue(self.s.cube_search['look_only'])
        self.assertFalse(any(c[0] == 'drive' and c[1] for c in self.c.commands))


    def test_suite_couleurs_sends_cues_routes_taps_and_records_only_once(self):
        self.start('suite_couleurs')
        from cozmonaute.cube_lights import cube_light_state
        self.assertEqual(self.c.conn.sent[-1].states[0].on_color,
                         cube_light_state(self.s.game.color).on_color)
        self.tick()
        now = self.tick()
        self.assertEqual(self.s.game.state, 'input')
        with patch('cozmonaute.robot.time.monotonic', return_value=now + .1):
            self.s.command('game_color', {'color': self.s.game.sequence[0]})
        self.assertEqual(self.s.game.score, 1)
        self.tick()
        self.tick()
        self.tick()
        self.tick()
        now = self.tick()
        self.assertEqual(self.s.game.state, 'input')
        self.s.game.sequence[0] = self.s.game.color
        with patch('cozmonaute.robot.time.monotonic', return_value=now + .1):
            self.s._on_cube_signal(self.c.conn, pe.ObjectTapped(object_id=7, timestamp=2))
        self.assertEqual(self.s.game.input_index, 1)
        self.tick(self.s.game.input_deadline)
        now = self.tick()
        self.s._game_tick(now)
        self.assertEqual(len(self.results()), 1)
        self.assertEqual(self.results()[0]['donnees']['score'], 1)

    def test_shared_result_updates_needs_and_keeps_person_subject(self):
        self.s._people_present = Mock(return_value={'personne:Alice'})
        self.start('suite_couleurs')
        self.tick()
        self.tick()
        self.s.command('game_color', {'color': 'off'})  # real input, unsuccessful
        self.tick()
        result = self.results()[0]
        self.assertEqual(result['type'], 'jeu_fini')
        self.assertEqual(result['sujet'], 'personne:Alice')
        self.assertEqual(result['donnees']['personnes_reconnues'], 1)
        self.assertTrue(any(event[1] == 'jeu_perdu' for event in self.s.humeurs.recent))

    def test_all_stops_disconnect_pickup_stale_telemetry_and_low_battery_cancel_without_result(self):
        for name in ('cache_cache', 'suite_couleurs'):
            for cause in ('stop', 'game_stop', 'disconnect', 'pickup', 'cliff', 'falling', 'link', 'stale', 'battery'):
                if name != 'cache_cache' and cause in ('pickup', 'cliff'):
                    continue    # no wheels: handling Cozmo is part of playing
                with self.subTest(game=name, cause=cause):
                    self.c.robot_status, self.c.battery_voltage = 0, 4.0
                    self.s.state_at = time.monotonic()
                    self.start(name)
                    if cause in ('stop', 'game_stop'):
                        self.s.command(cause, {})
                    elif cause == 'disconnect':
                        self.connect(connected=False)
                    else:
                        if cause == 'pickup':
                            self.c.robot_status = 0x8
                        elif cause == 'cliff':
                            self.c.robot_status = 0x4000
                        elif cause == 'falling':
                            self.s.game_falling_since = -1e9
                            self.c.robot_status = 0x20
                        elif cause == 'link':
                            self.c.conn.state = 0
                        elif cause == 'stale':
                            self.s.state_at -= 4
                        else:
                            self.c.battery_voltage = 3.3
                        self.s._game_tick(time.monotonic())
                    self.assertEqual(self.s.game.state, 'cancelled')
                    self.assertFalse(self.results())
                    self.assertIsNone(self.s.cube_search)
                    self.assertEqual(self.s.drive_deadline, 0)
                    self.c.conn.state = self.c.conn.CONNECTED

    def test_explicit_start_ignores_stage_unlocks_and_switches_back_to_feu_vert(self):
        self.s.stage_behavior = life.get_stage_behavior('bebe')
        self.start('suite_couleurs')
        self.s.command('game_stop', {})
        self.s.command('game_start', {'object_id': 7})
        self.assertEqual(self.s.game_name, 'feu_vert')

    def test_other_cube_is_not_consumed_and_conflicting_commands_are_rejected(self):
        self.start('suite_couleurs')
        self.connect(ident=8, kind=2, factory=456)
        self.s._on_cube_signal(self.c.conn, pe.ObjectTapped(object_id=8, timestamp=1))
        self.assertTrue(self.s.cube_signal_at)
        for action, data in (('drive', {'left': 10, 'right': 10}),
                             ('cube_color', {'object_id': 7, 'color': 'red'}),
                             ('game_start', {'game': 'memoire_cubes', 'object_id': 7})):
            with self.assertRaises(RobotError):
                self.s.command(action, data)



    def test_cache_cache_taps_on_selected_and_other_cube_never_raise(self):
        self.start('cache_cache')
        self.connect(ident=8, kind=2, factory=456)
        for ident in (7, 8):
            self.s._on_cube_signal(self.c.conn, pe.ObjectTapped(object_id=ident, timestamp=1))
        self.assertEqual(self.s.game.state, 'counting')
        self.assertFalse(self.s.game_had_input)
        self.assertEqual(self.s.cube_tap_timestamps, {7: 1, 8: 1})

    def test_other_cube_does_not_reach_the_game_and_callback_errors_cancel_it(self):
        self.start('suite_couleurs')
        self.connect(ident=8, kind=2, factory=456)
        self.s.game.tap = Mock(side_effect=RuntimeError('broken callback'))
        self.s._on_cube_signal(self.c.conn, pe.ObjectTapped(object_id=8, timestamp=1))
        self.s.game.tap.assert_not_called()
        self.s._on_cube_signal(self.c.conn, pe.ObjectTapped(object_id=7, timestamp=2))
        self.assertEqual(self.s.game.state, 'cancelled')
        self.assertIn('Error receiving', self.s.game.phrase)
        self.assertEqual(self.s.cube_tap_timestamps[7], 2)

    def test_cancel_never_starts_a_reaction_and_resets_eyes_silently(self):
        for name in ('cache_cache', 'suite_couleurs'):
            for cause in ('stop', 'disconnect', 'lifecycle'):
                with self.subTest(game=name, cause=cause):
                    self.s.lifecycle = 'awake'
                    self.s.state_at = time.monotonic()
                    self.start(name)
                    self.s._play_companion_clip.reset_mock()
                    with patch('cozmonaute.robot.threading.Thread') as worker:
                        if cause == 'stop':
                            self.s.command('stop', {})
                        elif cause == 'disconnect':
                            self.connect(connected=False)
                        else:
                            self.s._stop_game('Wake or sleep transition.')
                        worker.assert_not_called()
                    self.s._play_companion_clip.assert_not_called()
                    self.assertFalse(self.s.game.active)
                    if name in ('cache_cache'):
                        self.assertTrue(any(isinstance(p, pe.DisplayImage) for p in self.c.conn.sent))

    def test_game_lights_restore_chosen_or_slot_colour_without_persisting_off(self):
        for chosen in (False, True):
            for name in ('cache_cache', 'suite_couleurs', 'feu_vert'):
                for finish in (False, True):
                    with self.subTest(chosen=chosen, game=name, finish=finish):
                        self.s.state_at = time.monotonic()
                        self.connect()
                        self.s._cube_light(7, 'red')
                        if chosen:
                            self.s.command('cube_color', {'object_id': 7, 'color': 'blue'})
                        expected = 'blue' if chosen else 'red'
                        self.s._marker_catalog_loaded = Mock(return_value=object())
                        self.s.command('game_start', {'game': name, 'object_id': 7})
                        self.s._cube_light(7, 'off', temporary=True)
                        if finish:
                            self.s.game.state = 'finished'
                            self.s._record_game(time.monotonic())
                        else:
                            self.s.command('game_stop', {})
                        self.assertEqual(self.s.cube_connections[7]['color'], expected)
                        self.assertEqual(self.s.cube_slot_colors[7], expected)
                        self.s.cube_colors.clear()

    def test_only_presence_plus_game_input_records_shared_game(self):
        for presence, input_received in ((False, False), (False, True), (True, False), (True, True)):
            with self.subTest(presence=presence, input=input_received):
                self.s.state_at = time.monotonic()
                self.s._people_present = Mock(return_value={'personne:Alice'} if presence else set())
                self.start('suite_couleurs')
                self.tick()
                now = self.tick()
                if input_received:
                    # Route an actual wrong answer so the round finishes deterministically.
                    self.s.game.sequence[0] = 'blue' if self.s.game.color != 'blue' else 'red'
                    with patch('cozmonaute.robot.time.monotonic', return_value=now + .01):
                        self.s._on_cube_signal(self.c.conn, pe.ObjectTapped(object_id=7, timestamp=10))
                if self.s.game.state == 'input':
                    self.tick(self.s.game.input_deadline)
                self.tick()
                expected = 'jeu_fini' if presence and input_received else 'jeu_solo'
                self.assertEqual(self.results()[0]['type'], expected)
                self.s.memoire.close()
                self.s.memoire.open(1234)
                self.s.cube_tap_timestamps.clear()

    def test_search_near_edge_looks_only_and_reports_the_limitation(self):
        self.s.stage_behavior = life.get_stage_behavior('enfant')
        self.s._turn_safe = Mock(return_value=False)
        self.start('cache_cache')
        now = self.tick()
        with patch('cozmonaute.robot.time.monotonic', return_value=now):
            self.s.command('game_ready', {})
        self.assertTrue(self.s.cube_search['look_only'])
        self.assertIn('without turning', self.s.game.phrase)
        self.assertFalse(any(c[0] == 'drive' and c[1] for c in self.c.commands))


class MemoireSessionTests(unittest.TestCase):
    setUp = cube_tests.CubeSessionTests.setUp
    connect = cube_tests.CubeSessionTests.connect
    tick = JeuxSessionTests.tick
    results = JeuxSessionTests.results

    def connect_three(self):
        # Radio slots deliberately differ from both cube numbers and factory ids.
        for ident, kind, factory in ((2, 3, 303), (0, 1, 101), (1, 2, 202)):
            self.connect(ident=ident, kind=kind, factory=factory)
        self.s.command('cubes_diagnostic', {})
        self.assertTrue(self.s.status()['cubes_multi']['confirmed'])

    def start_memory(self):
        self.connect_three()
        for ident, color in ((0, 'red'), (1, 'blue'), (2, 'green')):
            self.s.command('cube_color', {'object_id': ident, 'color': color})
        self.s.command('game_start', {'game': 'memoire_cubes'})

    def input_phase(self):
        while self.s.game.state in ('showing', 'gap'):
            now = self.tick()
        self.assertEqual(self.s.game.state, 'input')
        return now

    def tap_factory(self, factory, now, timestamp=1):
        ident = next(slot for slot, cube in self.s.cube_connections.items() if cube['factory_id'] == factory)
        with patch('cozmonaute.robot.time.monotonic', return_value=now):
            self.s._on_cube_signal(self.c.conn, pe.ObjectTapped(object_id=ident, timestamp=timestamp))

    def test_refusal_lists_missing_cubes_and_requires_explicit_confirmation(self):
        with self.assertRaisesRegex(RobotError, 'Missing cubes: 1, 2, 3'):
            self.s.command('game_start', {'game': 'memoire_cubes'})
        self.connect(ident=0, kind=1, factory=101)
        with self.assertRaisesRegex(RobotError, 'Missing cubes: 2, 3'):
            self.s.command('game_start', {'game': 'memoire_cubes'})
        self.connect(ident=1, kind=2, factory=202)
        self.connect(ident=2, kind=3, factory=303)
        with self.assertRaisesRegex(RobotError, 'three-cube check'):
            self.s.command('game_start', {'game': 'memoire_cubes'})
        self.assertTrue(self.s.brain.enabled)
        self.assertFalse(self.s.game.active)

    def test_factory_routing_input_deduplication_and_result_once(self):
        self.start_memory()
        now = self.input_phase()
        factory = self.s.game.sequence[0]
        self.tap_factory(factory, now + .1)
        self.assertEqual(self.s.game.score, 1)
        self.tick()
        # Repeated cube requires two distinct serial timestamps, never a retransmission.
        self.s.game.sequence = [factory, factory]
        now = self.input_phase()
        self.tap_factory(factory, now + .1, 2)
        self.tap_factory(factory, now + .2, 2)
        self.assertEqual(self.s.game.input_index, 1)
        self.tap_factory(factory, now + .3, 3)
        self.assertEqual(self.s.game.score, 2)
        self.tick()
        now = self.input_phase()
        wrong = next(f for f in (101, 202, 303) if f != self.s.game.sequence[0])
        self.tap_factory(wrong, now + .1)
        self.assertEqual(self.s.game.results[-1]['outcome'], 'wrong')
        self.assertEqual(self.s.cube_signal_at, 0)
        self.assertTrue(self.s.game_had_input)
        now = self.tick()
        self.s._game_tick(now)
        self.assertEqual(len(self.results()), 1)
        self.assertEqual(self.results()[0]['donnees']['jeu'], 'memoire_cubes')
        self.assertEqual(self.results()[0]['donnees']['score'], 2)
        self.assertEqual([self.s.cube_connections[n]['color'] for n in (0, 1, 2)], ['red', 'blue', 'green'])

    def test_all_cubes_are_reserved_and_stop_restores_all_colors(self):
        self.start_memory()
        for ident in (0, 1, 2):
            for action in ('cube_color', 'cube_lights', 'cube_blink'):
                with self.assertRaisesRegex(RobotError, 'cube is used'):
                    self.s.command(action, {'object_id': ident, 'color': 'white'})
        self.s.command('stop', {})
        self.assertEqual(self.s.game.state, 'cancelled')
        self.assertEqual([self.s.cube_connections[n]['color'] for n in (0, 1, 2)], ['red', 'blue', 'green'])
        self.assertFalse(self.results())
        self.assertEqual(self.s.game.drain_actions(), [])

    def test_any_disconnection_or_replacement_interrupts_and_revokes_confirmation(self):
        for ident, kind, factory in ((0, 1, 101), (1, 2, 202), (2, 3, 303)):
            for replacement in (False, True):
                self.start_memory()
                self.connect(ident=ident, kind=kind, factory=factory + 1 if replacement else factory,
                             connected=replacement)
                self.assertEqual(self.s.game.state, 'cancelled')
                self.assertFalse(self.s.status()['cubes_multi']['confirmed'])
                self.assertEqual([cube['number'] for cube in self.s.status()['game']['cubes']], [1, 2, 3])
                self.assertFalse(self.results())
                for slot, color in ((0, 'red'), (1, 'blue'), (2, 'green')):
                    if slot != ident:
                        self.assertEqual(self.s.cube_connections[slot]['color'], color)

    def test_stale_disconnect_and_foreign_session_cannot_cancel_game(self):
        self.start_memory()
        self.connect(ident=0, kind=1, factory=999, connected=False)
        self.s._on_cube_connection(object(), pe.ObjectConnectionState(
            object_id=1, object_type=2, factory_id=202, connected=False))
        self.assertTrue(self.s.game.active)
        self.assertTrue(self.s.status()['cubes_multi']['confirmed'])

    def test_light_failure_cancels_and_restores_other_cubes(self):
        self.start_memory()
        original = self.s._cube_light

        def fail(ident, color, **kwargs):
            if ident == 1:
                raise OSError('radio')
            return original(ident, color, **kwargs)

        self.s._cube_light = fail
        self.s.game._emit('light', cube_id=202, color='white')
        self.s._dispatch_game_actions(self.now)
        self.assertEqual(self.s.game.state, 'cancelled')
        self.assertEqual(self.s.cube_connections[0]['color'], 'red')
        self.assertEqual(self.s.cube_connections[2]['color'], 'green')

    def test_snapshot_links_each_factory_to_its_radio_slot_and_number(self):
        self.start_memory()
        game = self.s.status()['game']
        self.assertEqual([(c['factory_id'], c['object_id'], c['number']) for c in game['cubes']],
                         [(101, 0, 1), (202, 1, 2), (303, 2, 3)])
        self.assertEqual(game['sequence_length'], 1)
        game['cubes'][0]['color'] = 'bad'
        self.assertNotEqual(self.s.status()['game']['cubes'][0]['color'], 'bad')

    def test_repeated_connection_reports_preserve_the_single_lit_cube(self):
        self.start_memory()
        for phase in ('showing', 'input'):
            if phase == 'input':
                self.input_phase()
            before = {slot: cube['color'] for slot, cube in self.s.cube_connections.items()}
            for ident, kind, factory in ((0, 1, 101), (1, 2, 202), (2, 3, 303)):
                self.connect(ident=ident, kind=kind, factory=factory)
            self.assertEqual({slot: cube['color'] for slot, cube in self.s.cube_connections.items()}, before)
            self.assertTrue(self.s.game.active)
            self.assertTrue(self.s.status()['cubes_multi']['confirmed'])


class GamePreparationTests(unittest.TestCase):
    setUp = cube_tests.CubeSessionTests.setUp
    connect = cube_tests.CubeSessionTests.connect

    def tick(self, elapsed=0):
        now = self.now + elapsed
        self.s.state_at = now
        with patch('cozmonaute.robot.time.monotonic', return_value=now):
            self.s._game_tick(now)

    def play(self, name='feu_vert'):
        self.s.command('resume', {})
        with patch('cozmonaute.robot.time.monotonic', return_value=self.now):
            self.s.command('game_play', {'name': name})

    def detected(self, numbers=(1, 2, 3)):
        self.s.objects = {n * 101: {'type_value': n, 'seen_at': self.now, 'type': 'Block_LIGHTCUBE' + str(n), 'rssi': -40} for n in numbers}

    def requests(self):
        return [(p.factory_id, p.slot) for p in self.c.conn.sent if isinstance(p, pe.ObjectConnect)]

    def test_connected_cube_blinks_before_start_and_restores_color_with_companion_on_or_off(self):
        for companion in (True, False):
            with self.subTest(companion=companion):
                self.s.brain.enabled = companion
                self.connect(ident=0, factory=101)
                self.s._cube_light(0, 'blue')
                self.play()
                self.assertEqual(self.s.status()['game']['preparation']['state'], 'blinking')
                self.assertFalse(self.s.game.active)
                self.assertEqual(self.s.cube_blinks[0], self.now + 2)
                self.tick(1.9)
                self.assertFalse(self.s.game.active)
                self.tick(2.01)
                self.assertTrue(self.s.game.active)
                self.assertEqual(self.s.game.object_id, 0)
                self.assertEqual(self.s.cube_connections[0]['color'], 'blue')
                self.assertNotIn(0, self.s.cube_blinks)
                self.s.command('game_stop', {})

    def test_auto_connection_without_companion_and_no_manual_cube_choice(self):
        self.s.brain.stop()
        self.detected((2,))
        self.play('feu_vert')
        self.assertEqual(self.requests(), [(202, 0)])
        self.connect(ident=0, kind=2, factory=202)
        self.tick(.1)
        self.assertFalse(self.s.game.active)
        self.tick(2.11)
        self.assertTrue(self.s.game.active)
        self.assertEqual(self.s.game_name, 'feu_vert')
        self.assertEqual(self.s.status()['game']['preparation']['state'], 'ready')

    def test_memory_connects_three_slots_and_blinks_every_cube_without_diagnostic(self):
        self.detected()
        self.play('memoire_cubes')
        for number in (1, 2, 3):
            self.assertEqual(self.requests()[-1], (number * 101, number - 1))
            self.connect(ident=number - 1, kind=number, factory=number * 101)
            self.tick(number * .1)
        self.assertTrue(self.s.cubes_multi_confirmed)
        self.assertEqual(set(self.s.cube_blinks), {0, 1, 2})
        self.assertFalse(self.s.game.active)
        self.tick(2.31)
        self.assertTrue(self.s.game.active)
        self.assertEqual(set(self.s.game_cubes.values()), {101, 202, 303})
        self.assertIsNone(self.s.cubes_multi_diagnostic)

    def test_missing_cube_message_retries_advertisement_and_times_out(self):
        self.connect(ident=0, factory=101)
        self.connect(ident=2, kind=3, factory=303)
        self.play('memoire_cubes')
        self.assertEqual(self.s.status()['game']['preparation']['message'], 'Shake cube 2 to wake it up.')
        self.detected((2,))
        self.tick(1)
        self.assertEqual(self.requests(), [(202, 1)])
        self.tick(5.1)
        self.assertEqual(self.requests(), [(202, 1), (0, 1), (202, 1)])
        self.tick(20.1)
        preparation = self.s.status()['game']['preparation']
        self.assertEqual(preparation['state'], 'failed')
        self.assertEqual(preparation['message'], 'Cube 2 is asleep. Shake it, then touch Try again.')
        self.assertFalse(self.s.cube_slots.reserved.get(1))
        count = len(self.requests())
        self.tick(40)
        self.assertEqual(len(self.requests()), count)

    def test_unresponsive_cube_does_not_prevent_trying_another_available_cube(self):
        self.detected((1, 2))
        self.play()
        self.tick(4.1)
        self.assertEqual(self.requests(), [(101, 0), (0, 0), (202, 0)])
        self.connect(ident=0, kind=2, factory=202)
        self.tick(4.2)
        self.tick(6.3)
        self.assertTrue(self.s.game.active)
        self.assertEqual(self.s.game.object_id, 0)

    def test_disconnect_request_cancels_preparation_and_frees_pending_slots(self):
        self.detected()
        self.play()
        with patch.object(self.s, '_disconnect_now'):
            self.s._request_disconnection()
        self.assertEqual(self.requests(), [(101, 0), (0, 0)])
        self.assertFalse(self.s._preparing_game())
        self.assertIsNone(self.s.status()['game']['preparation'])
        self.assertFalse(self.s.cube_slots.reserved)

    def test_light_failure_aborts_preparation_and_restores_surviving_lights(self):
        for number in (1, 2, 3):
            self.connect(ident=number - 1, kind=number, factory=number * 101)
            self.s._cube_light(number - 1, 'blue')
        original = self.s._cube_blink

        def fail(slot, now):
            if slot == 1:
                raise OSError('radio')
            original(slot, now)

        with patch.object(self.s, '_cube_blink', side_effect=fail):
            self.play('memoire_cubes')
        self.assertEqual(self.s.status()['game']['preparation']['state'], 'failed')
        self.assertFalse(self.s.game.active)
        self.assertFalse(self.s.cube_blinks)
        self.assertTrue(all(cube['color'] == 'blue' for cube in self.s.cube_connections.values()))

    def test_stop_clears_preparation_in_every_phase(self):
        for phase in ('searching', 'connecting', 'blinking'):
            with self.subTest(phase=phase):
                self.play()
                self.s.game_preparation['state'] = phase
                self.s.command('stop', {})
                self.assertIsNone(self.s.status()['game']['preparation'])
                self.tick(30)
                self.assertFalse(self.s.game.active)

    def test_stop_pending_connection_frees_slot_and_late_report_never_starts(self):
        self.detected()
        self.play()
        self.s.command('stop', {})
        self.assertEqual(self.requests(), [(101, 0), (0, 0)])
        self.assertFalse(self.s.cube_slots.reserved)
        self.connect(ident=0, factory=101)
        self.tick(3)
        self.assertFalse(self.s.game.active)
        self.assertIsNone(self.s.status()['game']['preparation'])
        self.assertTrue(self.s.motion.stop_latched)

    def test_stop_blink_restores_light_and_never_starts(self):
        self.connect(ident=0, factory=101)
        self.s._cube_light(0, 'red')
        self.play()
        self.s.command('game_stop', {})
        self.assertFalse(self.s.cube_blinks)
        self.assertEqual(self.s.cube_connections[0]['color'], 'red')
        self.tick(3)
        self.assertFalse(self.s.game.active)

    def test_disconnected_blink_retries_and_never_restores_color_to_replacement(self):
        self.connect(ident=0, factory=101)
        self.s._cube_light(0, 'red')
        self.play()
        self.connect(ident=0, factory=101, connected=False)
        self.tick(.1)
        self.assertEqual(self.s.status()['game']['preparation']['state'], 'searching')
        self.assertFalse(self.s.game.active)
        self.connect(ident=0, kind=2, factory=202)
        self.tick(.2)
        self.assertEqual(self.s.status()['game']['preparation']['state'], 'blinking')
        self.assertEqual(self.s.game_preparation['cubes'], {0: 202})
        self.s.phase = 'disconnected'
        self.tick(.3)
        self.assertIsNone(self.s.status()['game']['preparation'])
        self.assertFalse(self.s.cube_blinks)

    def test_repeat_connection_preserves_blink_and_restore_precedes_game_actions(self):
        self.connect(ident=0, factory=101)
        self.s._cube_light(0, 'blue')
        with patch.object(self.s, '_cube_light', wraps=self.s._cube_light) as light:
            self.play('feu_vert')
            self.connect(ident=0, factory=101)
            self.assertIn(0, self.s.cube_blinks)
            light.assert_not_called()
            self.tick(2.1)
            self.assertEqual(light.call_args_list[0].args, (0, 'blue'))
            self.assertEqual(light.call_args_list[1].args, (0, self.s.game.color))

    def test_removed_games_are_rejected_by_play_without_preparation(self):
        for name in ('cache_cache', 'suite_couleurs'):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'Unknown game'):
                self.play(name)
            self.assertIsNone(self.s.game_preparation)

    def test_cache_cache_legacy_start_and_ready_remain_available(self):
        self.connect(ident=0, factory=101)
        self.s._marker_catalog_loaded = Mock(return_value=object())
        with patch('cozmonaute.robot.time.monotonic', return_value=self.now):
            self.s.command('game_start', {'game': 'cache_cache', 'object_id': 0})
        self.tick(2.1)
        self.tick(5.2)
        self.assertEqual(self.s.game.state, 'waiting_ready')
        with patch('cozmonaute.robot.time.monotonic', return_value=self.now + 5.3):
            self.s.command('game_ready', {})
        self.assertEqual(self.s.game.state, 'searching')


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
