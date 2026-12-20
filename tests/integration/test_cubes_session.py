"""Cube discovery, persistent colours, gesture routing and world observations."""

from cozmonaute import i18n
import math
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
import threading
from unittest.mock import Mock, patch

from pycozmo import protocol_encoder as pe

from cozmonaute.memory import Memoire
from cozmonaute.robot import RobotError, RobotSession
from support.robot import FakeRobot, place


class CubeSessionTests(unittest.TestCase):
    def tearDown(self):
        i18n.set_language('en')

    def setUp(self):
        self.s = RobotSession()
        self.s.closed.set()
        self.s.watchdog.join(1)
        self.c = FakeRobot()
        place(self.c)
        self.c.head_angle = SimpleNamespace(radians=0)
        self.c.lift_position = SimpleNamespace(height=SimpleNamespace(mm=32))
        self.c.set_lift_height = Mock()
        self.c.enable_camera = Mock()
        self.c.serial_number = 1234
        self.s.client, self.s.phase = self.c, 'connected'
        self.s.state_at = self.now = time.monotonic()
        self.s.cliff_guard_requested_at = self.now - .1
        self.s.cliff_guard_receipt = threading.Event()
        self.s.cliff_guard_receipt.set()
        self.s.memoire.open(1234)
        self.s.brain.start(self.now)
        # start() draws the idle and exploration timers from an unseeded RNG (30-60 s / 5-15 s). A test that
        # advances the brain clock by tens of seconds would otherwise hit a random idle 'bored'/'fun' reaction
        # or stroll that occupies the companion and swallows the reaction under test. Keep them out of reach.
        self.s._play_companion_clip = Mock()
        self.s._trigger_lib = Mock(return_value=None)
        original_react = self.s._companion_react

        def react(*args, **kwargs):
            with patch('cozmonaute.robot.threading.Thread') as thread:
                def run():
                    call = thread.call_args.kwargs
                    call['target'](*call.get('args', ()))
                thread.return_value.start.side_effect = run
                return original_react(*args, **kwargs)

        self.s._companion_react = react
        self.addCleanup(self.s.close)

    def sync_engine_playback(self):
        """Engine clip playback admitted synchronously, recorded by situation."""
        played = []
        def try_play(name, phrase, generation, client, urgent, situation, **kwargs):
            played.append(situation)
            # Admission time on the test clock: the clip ends at state_at.
            self.s.companion_busy_until = self.s.state_at
            if kwargs.get('on_admitted'):
                kwargs['on_admitted']()
            return True
        self.s._try_play_companion_clip = try_play
        thread = Mock()
        thread.return_value.start.side_effect = lambda: (
            thread.call_args.kwargs['target'](*thread.call_args.kwargs.get('args', ())))
        return played, patch('cozmonaute.session.engine.threading.Thread', thread)

    def connect(self, ident=7, kind=1, factory=123, connected=True):
        self.s._on_cube_connection(self.c.conn, pe.ObjectConnectionState(
            object_id=ident, object_type=kind, factory_id=factory, connected=connected))

    def shake(self, ident=7):
        now = self.now
        for i in range(32):
            x = 0 if i < 8 else (1500 if i % 2 else -1500)
            with patch('cozmonaute.robot.time.monotonic', return_value=now + i * .03):
                self.s._on_cube_signal(self.c.conn, pe.ObjectAccel(
                    object_id=ident, accel_x=x, accel_y=0, accel_z=1000))
        return now + 31 * .03

    def test_first_discovery_is_once_per_type_and_robot_memory(self):
        self.connect()
        self.s._brain_tick(self.now)
        self.assertIn('cube_discovery', [call.args[5] for call in self.s._play_companion_clip.call_args_list])
        self.connect(connected=False)
        self.connect()
        self.connect(ident=8, kind=2, factory=456)
        self.s.memoire.flush()
        milestones = [m for m in self.s.memoire.milestones() if m['type'] == 'premier_cube']
        self.assertEqual([m['sujet'] for m in milestones], [None])
        self.assertTrue(any(f['predicat'] == 'decouvert' for f in self.s.memoire.facts('cube2')))
        self.s.discovered_cubes.clear()
        self.s.cube_discoveries.clear()
        self.connect()
        self.assertFalse(self.s.cube_discoveries)

    def test_discovery_waits_for_memory_and_never_approaches_with_wheels_disabled(self):
        self.s.memory_opening = True
        self.connect()
        self.assertFalse(self.s.discovered_cubes)
        self.s.memory_opening = False
        self.s.companion_wheels = False
        self.s._start_cube_play = Mock()
        self.s._brain_tick(self.now)
        self.s._start_cube_play.assert_not_called()
        self.assertIn('cube1', self.s.discovered_cubes)

    def test_chosen_colour_is_a_fact_and_follows_type_across_slots(self):
        self.connect()
        self.s.command('cube_color', {'object_id': 7, 'color': 'blue'})
        self.s.memoire.flush()
        fact = next(f for f in self.s.memoire.facts('cube1') if f['predicat'] == 'couleur')
        self.assertEqual((fact['valeur'], fact['source']), ('blue', 'personne'))
        self.assertIn('cube_colour', [call.args[5] for call in self.s._play_companion_clip.call_args_list])
        self.s._play_companion_clip.reset_mock()
        self.connect(connected=False)
        self.s.cube_slot_colors[8] = 'red'
        self.connect(ident=8)
        self.assertEqual(self.s.cube_connections[8]['color'], 'blue')
        self.s._play_companion_clip.assert_not_called()

    def test_colour_is_loaded_from_robot_memory_after_restart(self):
        with tempfile.TemporaryDirectory() as root:
            memory = Memoire(Path(root))
            memory.open(1234)
            memory.set_fact('cube1', 'couleur', 'green', 'observation', 'personne', 1)
            memory.close()
            self.s.memoire.close()
            self.s.memoire = Memoire(Path(root))
            self.s._read_memory(self.c, self.s.connection_generation)
            self.connect()
            self.assertEqual(self.s.cube_connections[7]['color'], 'green')

    def test_default_colour_still_follows_the_slot(self):
        self.s.cube_slot_colors[7] = 'red'
        self.connect()
        self.assertEqual(self.s.cube_connections[7]['color'], 'red')
        self.connect(connected=False)
        self.connect(kind=2, factory=456)
        self.assertEqual(self.s.cube_connections[7]['color'], 'red')

    def test_shake_startles_once_updates_mood_and_stream_alone_is_not_a_tap(self):
        self.connect()
        self.s.cube_discoveries.clear()
        end = self.shake()
        self.assertEqual(self.s.cube_signal_at, 0)
        self.s.state_at = end
        self.s._brain_tick(end)
        self.assertIn('cube_startle', [call.args[5] for call in self.s._play_companion_clip.call_args_list])
        self.assertLess(self.s.humeurs.values()['calme'], 0)
        self.s.memoire.flush()
        self.assertFalse(self.s.memoire.events(kind='touche'))
        self.assertIn('cube_manipule', [e[1] for e in self.s.humeurs.recent])
        self.assertIsNone(self.s.cube_shaken_at)

    def test_rest_and_up_face_are_facts_but_unvalidated_flip_has_no_reaction(self):
        self.connect()
        self.s.cube_discoveries.clear()
        self.s.world.seen('LIGHTCUBE1', (200, 0), 1, 200, self.now - 20)
        self.s._world_changes_tick()
        self.s.world_changes.clear()
        self.s._on_cube_radio_fact(self.c.conn, pe.ObjectStoppedMoving(object_id=7))
        self.s._on_cube_radio_fact(self.c.conn, pe.ObjectUpAxisChanged(object_id=7, axis=5))
        self.s._on_cube_radio_fact(self.c.conn, pe.ObjectUpAxisChanged(object_id=7, axis=4))
        self.s._world_changes_tick()
        self.assertTrue(self.s.world.radio('LIGHTCUBE1')['au_repos'])
        self.assertIsNotNone(self.s.world.radio('LIGHTCUBE1')['face_haut'])
        self.assertFalse(self.s.world_changes)
        self.assertEqual(self.s.cube_gestures.enabled, {'tape', 'secoue'})

    def test_world_changes_reach_brain_with_their_honest_reason_and_status(self):
        self.s.world.seen('LIGHTCUBE1', (200, 0), 1, 200, self.now - 20)
        self.s._world_changes_tick()
        self.s.world_changes.clear()
        self.s.world.seen('LIGHTCUBE1', (300, 0), 1, 300, self.now)
        self.s._brain_tick(self.now)
        self.assertEqual(self.s.brain.reason, 'Look, I can see cube 1 somewhere other than its last known place.')
        self.assertIn('notice', [call.args[5] for call in self.s._play_companion_clip.call_args_list])

    def test_a_known_cube_appearing_again_is_a_notice_without_a_new_discovery(self):
        self.connect()
        self.s.cube_discoveries.clear()
        self.s.world.seen('LIGHTCUBE1', (200, 0), 1, 200, self.now)
        self.s._brain_tick(self.now)
        self.assertEqual(self.s.brain.reason, 'Look, I can see cube 1.')
        self.assertIn('notice', [call.args[5] for call in self.s._play_companion_clip.call_args_list])

    def test_frame_loss_after_pickup_and_protected_visual_relocalisation(self):
        self.s.moteur.clock = lambda: self.s.state_at
        self.s.moteur.next_hiccup = self.s.moteur.next_freeplay = math.inf
        self.s.charger_home = (0, 0, 0, 1)
        self.s.world.seen('LIGHTCUBE1', (200, 0), 1, 200, self.now, home=(0, 0, 0))
        self.s._world_changes_tick()
        self.s.world_changes.clear()
        self.c.robot_status = 0x8
        self.s._on_state(self.c)
        self.s._brain_tick(self.now)
        self.assertFalse(self.s.world.cubes['LIGHTCUBE1'].valid)
        self.assertIsNone(self.s._valid_home())
        self.c.robot_status = 0
        # Even firmware that keeps its origin id after pickup must lose its old charger pose.
        place(self.c, origin=1)
        self.s._on_state(self.c)
        self.assertFalse(self.s.world.cubes['LIGHTCUBE1'].valid)
        self.s._marker_catalog_loaded = Mock(return_value=object())
        self.s.media.originals = Mock(return_value=object())
        self.s._turn_safe = Mock(return_value=True)
        self.s.companion_busy_until = 0
        _played, sync = self.sync_engine_playback()
        with sync:
            def tick(at):
                self.s.state_at = at
                with patch('cozmonaute.robot.time.monotonic', return_value=at):
                    self.s._brain_tick(at)

            tick(self.now + .1)
            self.assertEqual(self.s.moteur.active.kind, 'landing')
            landing_ends = self.s.moteur.active.ends
            self.s.companion_busy_until = 0
            self.s.cube_seen = None
            tick(self.now + .2)
            self.assertIsNone(self.s.charger_search)
            # The scheduler releases the landing expression at the end of its hold.
            relocalise_at = max(self.now + .3, landing_ends + .1)
            tick(relocalise_at)
            tick(relocalise_at + .1)
        self.assertTrue(self.s.charger_search['relocalise'])
        self.assertEqual(self.s.world.relocalisation(relocalise_at)['etat'], 'en cours')
        self.s.charger_search.update(phase='look', worker=None, sightings=[object()] * 3)
        with patch('cozmonaute.perception.charger_dock_pose', return_value=(100, 100, math.pi)):
            self.s._charger_search_tick(relocalise_at + .1)
        self.assertEqual(self.s.world.relocalisation(self.now)['etat'], 'retrouvé')
        self.assertTrue(self.s.world.cubes['LIGHTCUBE1'].valid)
        self.assertFalse(any(cmd[0] == 'drive' and cmd[1] == cmd[2] != 0 for cmd in self.c.commands))

    def test_running_relocalisation_stops_for_a_person_interacting(self):
        self.s._marker_catalog_loaded = Mock(return_value=object())
        self.s.media.originals = Mock(return_value=object())
        self.s._turn_safe = Mock(return_value=True)
        self.s._start_charger_search(self.c, self.now, keep_companion=True)
        self.s.charger_search['relocalise'] = True
        self.s.world.frame_lost(self.now)
        self.s.world.start_relocalisation()
        self.s.poked_at = self.now
        self.s._brain_tick(self.now)
        self.assertIsNone(self.s.charger_search)
        self.assertIn('poked', [c.args[5] for c in self.s._play_companion_clip.call_args_list])
        self.assertEqual(self.s.world.relocalisation(self.now)['etat'], 'perdu')

    def test_relocalisation_stops_when_rest_or_night_requires_calm(self):
        for context in ('night', 'tired', 'agitated', 'asleep'):
            with self.subTest(context=context):
                self.s.lifecycle = 'awake'
                self.s.besoins.values = Mock(return_value={'repos': 1.0, 'jeu': 1.0, 'entretien': 1.0})
                self.s.brain.agitated = False
                self.s.day_phase = None
                self.s.state_at = self.now
                self.s._marker_catalog_loaded = Mock(return_value=object())
                self.s.media.originals = Mock(return_value=object())
                self.s._turn_safe = Mock(return_value=True)
                self.s._start_charger_search(self.c, self.now, keep_companion=True)
                self.s.charger_search['relocalise'] = True
                self.s.world.frame_lost(self.now)
                self.s.world.start_relocalisation()
                if context == 'night':
                    self.s.day_phase = SimpleNamespace(phase='nuit', sleepy=True)
                elif context == 'tired':
                    self.s.besoins.values.return_value['repos'] = .1
                elif context == 'agitated':
                    self.s.brain.agitated = True
                else:
                    self.s.lifecycle = 'asleep'
                self.s._charger_search_tick(self.now + .1)
                self.assertIsNone(self.s.charger_search)
                self.assertEqual(self.s.world.relocalisation(self.now)['etat'], 'perdu')
                self.assertEqual(self.s.world.relocalisation(self.now)['perdu_a'], self.now)
                self.assertIn('waiting to see my charger again', self.s.charger_search_result['reason'])

    def test_relocalisation_never_starts_with_wheels_disabled(self):
        self.s.world.frame_lost(self.now)
        self.s._marker_catalog_loaded = Mock(return_value=object())
        self.s.media.originals = Mock(return_value=object())
        self.s._start_charger_search = Mock()
        self.s.companion_wheels = False
        self.s._brain_tick(self.now)
        self.s._start_charger_search.assert_not_called()

    def test_world_odometry_accumulates_driving_but_not_being_carried(self):
        self.s._on_state(self.c)
        self.s.world.seen('LIGHTCUBE1', (200, 0), 1, 200, self.now)
        initial = self.s.world.where('LIGHTCUBE1', self.now)['incertitude_mm']
        place(self.c, x=100)
        self.s._on_state(self.c)
        self.assertGreater(self.s.world.where('LIGHTCUBE1', self.now)['incertitude_mm'], initial)
        driven = self.s.world_driven
        self.c.robot_status = 0x8
        place(self.c, x=1000)
        self.s._on_state(self.c)
        self.c.robot_status = 0
        self.s._on_state(self.c)
        self.assertEqual(self.s.world_driven, driven)


    def test_taken_cube_live_world_notice_does_not_preempt_e4(self):
        self.connect()
        self.s.cube_discoveries.clear()
        self.s.vision = SimpleNamespace(closed=SimpleNamespace(set=lambda: None))
        self.s.camera_enabled = True
        self.s._marker_catalog = object()
        self.s._turn_safe = Mock(return_value=True)
        # Engine cooldowns/expiry run on the same offset clock as the ticks.
        self.s.moteur.clock = lambda: self.s.state_at
        self.s.moteur.next_hiccup = self.s.moteur.next_freeplay = math.inf
        for count, reaction in ((1, 'cube'), (2, 'cube_again')):
            with self.subTest(count=count):
                now = self.now + 20 * count
                self.s.world.seen('LIGHTCUBE1', (200, 0), 1, 200, now - 15)
                self.s._world_changes_tick()
                self.s.world_changes.clear()
                self.s.companion_busy_until = 0
                self.s.state_at = self.s.face_time = now
                with patch('cozmonaute.robot.time.monotonic', return_value=now):
                    self.s._on_cube_signal(self.c.conn, pe.ObjectMoved(object_id=7))
                    self.s._brain_tick(now)  # live packet -> world queue -> brain order
                self.assertIsNone(self.s.cube_search)
                self.assertFalse(self.s.world_changes)
                now += self.s.CUBE_SHAKE_GRACE_S + .01
                self.s.state_at = self.s.face_time = now
                played, sync = self.sync_engine_playback()
                # One engine event: it waits out any background clip already
                # admitted, then plays; the search waits for its clip.
                for step in range(10):
                    self.s.state_at = self.s.face_time = now + step
                    with sync, patch('cozmonaute.robot.time.monotonic', return_value=now + step):
                        self.s._brain_tick(now + step)
                    if reaction in played:
                        break
                self.assertIn(reaction, played)
                self.assertNotIn('notice', played)
                self.assertIsNone(self.s.cube_search)
                self.s.moteur.finish('clip_played')   # reaction clip has played whole
                self.s.companion_busy_until = 0
                now += step + .1
                self.s.state_at = now
                with sync, patch('cozmonaute.robot.time.monotonic', return_value=now):
                    self.s._brain_tick(now)
                self.assertTrue(self.s._episode_live('reacquire_cube'))
                self.s._episode_cancel('test')
                self.s.memoire.flush()

    def test_object_moved_then_accel_shake_wins_over_move_and_search(self):
        self.connect()
        self.s.cube_discoveries.clear()
        self.s.world.seen('LIGHTCUBE1', (200, 0), 1, 200, self.now - 20)
        self.s._world_changes_tick()
        self.s.world_changes.clear()
        self.s._turn_safe = Mock(return_value=True)
        for i in range(32):
            now = self.now + i * .03
            self.s.state_at = now
            with patch('cozmonaute.robot.time.monotonic', return_value=now):
                if i in (8, 12, 16):
                    self.s._on_cube_signal(self.c.conn, pe.ObjectMoved(object_id=7))
                self.s._on_cube_signal(self.c.conn, pe.ObjectAccel(
                    object_id=7, accel_x=0 if i < 8 else (1500 if i % 2 else -1500),
                    accel_y=0, accel_z=1000))
                self.s._brain_tick(now)
        reactions = [c.args[5] for c in self.s._play_companion_clip.call_args_list]
        self.assertIn('cube_startle', reactions)
        self.assertNotIn('cube', reactions)
        self.assertNotIn('notice', reactions)
        self.assertIsNone(self.s.cube_search)
        self.assertFalse(self.s.cube_pending_moves)

    def test_shake_stops_an_ordinary_cube_search_and_still_startles(self):
        self.connect()
        self.s.cube_discoveries.clear()
        self.s.cube_search = {'game': False}
        end = self.shake()
        self.assertIsNone(self.s.cube_search)
        self.s.state_at = end
        self.s._brain_tick(end)
        self.assertIn('cube_startle', [c.args[5] for c in self.s._play_companion_clip.call_args_list])

    def test_companion_off_or_sleep_disables_stream(self):
        self.s.brain.stop()
        self.connect()
        self.assertFalse(self.s.cube_accel_streams)
        self.s.brain.start(self.now)
        self.s._game_tick(self.now)
        self.assertEqual(self.s.cube_accel_streams, {7})
        self.s.lifecycle = 'asleep'
        self.s._game_tick(self.now)
        self.assertFalse(self.s.cube_accel_streams)

    def test_validated_gesture_sentence_uses_cube_type_and_french_label(self):
        i18n.set_language('fr')
        self.connect(ident=7, kind=3)
        self.s.cube_gestures.feed = Mock(return_value=[{'cube': 7, 'geste': 'souleve'}])
        self.s._on_cube_signal(self.c.conn, pe.ObjectAccel(object_id=7))
        self.assertEqual(self.s.world_changes[-1], 'Le cube 3 a été soulevé de 5 cm puis reposé.')

    def test_closed_memory_defers_discovery_until_open(self):
        self.s.memoire.close()
        self.connect()
        self.assertFalse(self.s.discovered_cubes)
        self.assertFalse(self.s.cube_discoveries)
        self.s.memoire.open(1234)
        self.s._brain_tick(self.now)
        self.s.memoire.flush()
        self.assertIn('cube1', self.s.discovered_cubes)
        self.assertEqual(len(self.s.memoire.milestones()), 1)

    def test_shake_preserves_a_recent_genuine_tap(self):
        self.connect()
        self.s._on_cube_signal(self.c.conn, pe.ObjectTapped(object_id=7))
        tap_at = self.s.cube_signal_at
        self.shake()
        self.assertEqual(self.s.cube_signal_at, tap_at)
        self.s.cube_discoveries.clear()
        self.s.state_at = self.now + .93
        self.s._brain_tick(self.now + .93)
        self.assertEqual(self.s.cube_signal_at, tap_at)

    def test_bad_threshold_path_or_report_falls_back_to_defaults(self):
        with tempfile.TemporaryDirectory() as root:
            bad = Path(root) / 'bad.json'
            bad.write_text('{', encoding='utf-8')
            for path in (str(bad), str(Path(root) / 'missing.json')):
                with self.subTest(path=path), patch.dict('os.environ', {'COZMONAUTE_CUBE_THRESHOLDS': path}):
                    session = RobotSession()
                    try:
                        self.assertEqual(session.cube_gestures.enabled, {'tape', 'secoue'})
                        self.assertIn('fichier', session.cube_gestures.validation)
                        self.assertIn('Cube thresholds unreadable', str(session.events))
                    finally:
                        session.close()

    def test_changes_during_sleep_or_companion_off_are_consumed(self):
        for state in ('asleep', 'sleeping', 'off'):
            with self.subTest(state=state):
                self.s._reset_world()
                self.s.lifecycle = 'awake' if state == 'off' else state
                if state == 'off':
                    self.s.brain.stop()
                self.s.world.seen('LIGHTCUBE1', (200, 0), 1, 200, self.now)
                self.s._game_tick(self.now)
                self.s.lifecycle = 'awake'
                self.s.brain.start(self.now)
                self.s._brain_tick(self.now)
                self.assertFalse(self.s.world_changes)
                self.assertNotIn('notice', [c.args[5] for c in self.s._play_companion_clip.call_args_list])

    def test_backlog_keeps_only_latest_per_cube_and_discards_old_changes(self):
        self.s.world.seen('LIGHTCUBE2', (200, 0), 1, 200,
                          self.now - self.s.WORLD_NOTICE_MAX_AGE - 1)
        self.s.world.seen('LIGHTCUBE1', (200, 0), 1, 200, self.now - 10)
        self.s.world.seen('LIGHTCUBE1', (400, 0), 1, 400, self.now)
        self.s._world_changes_tick()
        self.assertEqual(len(self.s.world_changes), 1)
        self.assertIn('somewhere other than', self.s.world_changes[0])
        self.s._brain_tick(self.now)
        self.s.companion_busy_until = 0
        self.s._brain_tick(self.now + .1)
        self.assertEqual([c.args[5] for c in self.s._play_companion_clip.call_args_list].count('notice'), 1)

    def test_colour_change_asleep_persists_without_a_happy_clip(self):
        self.connect()
        self.s.lifecycle = 'asleep'
        self.s.command('cube_color', {'object_id': 7, 'color': 'blue'})
        self.assertEqual(self.s.cube_colors['LIGHTCUBE1'], 'blue')
        self.s._play_companion_clip.assert_not_called()


class CubesDiagnosticTests(unittest.TestCase):
    setUp = CubeSessionTests.setUp
    connect = CubeSessionTests.connect

    def detected_three(self):
        self.s.objects = {factory: {'type_value': number, 'seen_at': self.now, 'rssi': -40, 'type': 'Block_LIGHTCUBE' + str(number)}
                          for number, factory in ((1, 101), (2, 202), (3, 303))}

    def requests(self):
        return [p.factory_id for p in self.c.conn.sent if isinstance(p, pe.ObjectConnect) and p.factory_id]

    def tick(self, now=None):
        self.s.state_at = now = self.now if now is None else now
        self.s._cubes_diagnostic_tick(now)

    def test_sequential_explicit_diagnostic_confirms_three_physical_identities(self):
        self.detected_three()
        self.s.command('cubes_diagnostic', {})
        self.assertEqual(self.requests(), [101])
        self.assertFalse(self.s.brain.enabled)
        for slot, kind, factory in ((0, 1, 101), (1, 2, 202), (2, 3, 303)):
            self.assertFalse(self.s.cubes_multi_confirmed)
            self.connect(ident=slot, kind=kind, factory=factory)
            self.tick()
        status = self.s.status()['cubes_multi']
        self.assertTrue(status['confirmed'])
        self.assertFalse(status['diagnostic_running'])
        self.assertEqual(self.requests(), [101, 202, 303])
        self.assertEqual(status['connected_count'], 3)
        self.assertEqual([c['object_id'] for c in status['cubes']], [0, 1, 2])
        self.assertEqual([p.slot for p in self.c.conn.sent if isinstance(p, pe.ObjectConnect)], [0, 1, 2])
        self.assertTrue(all(c['connected'] for c in status['cubes']))
        self.assertEqual([r['factory_id'] for r in status['reports']], [101, 202, 303])

    def test_fast_three_cube_discovery_does_not_duplicate_a_pending_milestone(self):
        # Reads may precede the asynchronous writer committing the first discovery.
        with patch.object(self.s.memoire, 'milestones', return_value=[]), \
                patch.object(self.s.memoire, 'add_milestone') as milestone:
            for ident, kind, factory in ((7, 1, 101), (8, 2, 202), (9, 3, 303)):
                self.connect(ident=ident, kind=kind, factory=factory)
            milestone.assert_called_once_with('premier_cube', 'Discovered cube 1')

    def test_one_slot_replacements_are_recorded_and_never_confirmed(self):
        self.detected_three()
        self.s.command('cubes_diagnostic', {})
        for kind, factory in ((1, 101), (2, 202), (3, 303)):
            if kind > 1:
                self.connect(ident=1, kind=kind - 1, factory=(kind - 1) * 101, connected=False)
            self.connect(ident=1, kind=kind, factory=factory)
            self.tick()
        status = self.s.status()['cubes_multi']
        self.assertFalse(status['confirmed'])
        self.assertFalse(status['diagnostic_running'])
        self.assertEqual(status['connected_count'], 1)
        self.assertIn('Missing cubes: 1, 2', status['last_result'])
        replaced = [r for r in status['reports'] if r['replacement']]
        self.assertEqual([r['previous_factory_id'] for r in replaced], [101, 202])
        self.assertTrue(any('object_id=1, factory_id=303' in e['message']
                            and 'previous factory_id=202' in e['message'] for e in self.s.events))
        self.s._connect_available_cube(self.c, self.now + 40)
        self.assertEqual(self.requests(), [101, 202, 303])

    def test_companion_keeps_single_cube_precaution_and_never_starts_diagnostic(self):
        self.detected_three()
        self.connect(ident=7, kind=1, factory=101)
        self.s._connect_available_cube(self.c, self.now)
        self.assertEqual(self.requests(), [])
        self.assertIsNone(self.s.cubes_multi_diagnostic)
        with self.assertRaisesRegex(Exception, 'explicitly'):
            self.s.command('cubes_diagnostic', {}, _user=False)
        self.assertIsNone(self.s.cubes_multi_diagnostic)

    def test_manual_single_cube_switch_waits_for_matching_free_report(self):
        self.detected_three()
        self.connect(ident=1, kind=1, factory=101)
        self.s.command('cube_connect', {'factory_id': 202})
        packets = [p for p in self.c.conn.sent if isinstance(p, pe.ObjectConnect)]
        self.assertEqual([(p.factory_id, p.slot) for p in packets], [(0, 1)])
        self.assertEqual(self.s.cube_slots.connected, {1: 101})
        # A stale report cannot permit reuse of the occupied slot.
        self.connect(ident=1, kind=1, factory=999, connected=False)
        self.assertEqual(self.requests(), [])
        self.connect(ident=1, kind=1, factory=101, connected=False)
        packets = [p for p in self.c.conn.sent if isinstance(p, pe.ObjectConnect)]
        self.assertEqual([(p.factory_id, p.slot) for p in packets], [(0, 1), (202, 1)])
        self.connect(ident=1, kind=2, factory=202)
        self.assertEqual(len(self.s.cube_connections), 1)

    def test_stop_cancels_pending_manual_cube_switch(self):
        self.detected_three()
        self.connect(ident=1, kind=1, factory=101)
        self.s.command('cube_connect', {'factory_id': 202})
        self.s.command('stop', {})
        self.connect(ident=1, kind=1, factory=101, connected=False)
        self.assertEqual(self.requests(), [])

    def test_disconnect_cancels_pending_manual_cube_switch(self):
        self.detected_three()
        self.connect(ident=1, kind=1, factory=101)
        self.s.command('cube_connect', {'factory_id': 202})
        with patch.object(self.s, '_disconnect_now'):
            self.s._request_disconnection()
        self.connect(ident=1, kind=1, factory=101, connected=False)
        self.assertEqual(self.requests(), [])

    def test_unanswered_manual_reservations_expire_without_companion_and_stop_cancels(self):
        self.detected_three()
        self.s.brain.enabled = False
        with patch('cozmonaute.robot.time.monotonic', return_value=self.now) as clock:
            self.s.command('cube_connect', {'factory_id': 101})
            clock.return_value += self.s.CUBE_CONNECT_TIMEOUT_S + .1
            self.s.state_at = clock.return_value
            self.s.command('cube_connect', {'factory_id': 202})
            packets = [p for p in self.c.conn.sent if isinstance(p, pe.ObjectConnect)]
            self.assertEqual([(p.factory_id, p.slot) for p in packets], [(101, 1), (0, 1), (202, 1)])
            clock.return_value += self.s.CUBE_CONNECT_TIMEOUT_S + .1
            self.s.state_at = clock.return_value
            self.s._game_tick(clock.return_value)
            self.assertEqual(self.s.cube_slots.reserved, {})
            self.s.command('cube_connect', {'factory_id': 101})
            self.s.command('stop', {})
            self.assertEqual(self.s.cube_slots.reserved, {})
            self.s.command('cube_connect', {'factory_id': 101})
            self.s.command('resume', {})
            # A diagnostic cancels even a fresh request before selecting another identity of its type.
            self.s.objects[100] = dict(self.s.objects[101])
            self.s.command('cubes_diagnostic', {})
            packets = [p for p in self.c.conn.sent if isinstance(p, pe.ObjectConnect)]
            self.assertEqual([(p.factory_id, p.slot) for p in packets[-6:]],
                             [(0, 1), (101, 1), (0, 1), (101, 1), (0, 1), (100, 0)])

    def test_manual_switch_deadline_and_callback_failures_are_reported(self):
        self.detected_three()
        self.connect(ident=1, kind=1, factory=101)
        with patch('cozmonaute.robot.time.monotonic', return_value=self.now) as clock:
            self.s.command('cube_connect', {'factory_id': 202})
            clock.return_value += self.s.CUBE_CONNECT_TIMEOUT_S + .1
            self.s.state_at = clock.return_value
            self.s._game_tick(clock.return_value)
            self.assertIsNone(self.s.cube_connect_pending)
            self.assertTrue(any('Cube change cancelled: disconnection not confirmed.' == e['message']
                                for e in self.s.events))
            self.connect(ident=1, kind=1, factory=101, connected=False)
            self.assertEqual(self.requests(), [])
            for target, attribute, failure in ((self.s.cube_slots, 'allocate', ValueError('No free cube slot')),
                                               (self.c.conn, 'send', OSError('send failed'))):
                with self.subTest(attribute=attribute):
                    self.connect(ident=1, kind=1, factory=101)
                    self.s.command('cube_connect', {'factory_id': 202})
                    with patch.object(target, attribute, side_effect=failure):
                        self.connect(ident=1, kind=1, factory=101, connected=False)
                    self.assertIsNone(self.s.cube_connect_pending)
                    self.assertEqual(self.s.cube_slots.reserved, {})
                    self.assertEqual(self.s.events[-1]['message'],
                                     'Cannot change cube: connection request not sent.')

    def test_diagnostic_and_automatic_timeout_free_abandoned_slots(self):
        self.detected_three()
        self.s.command('cubes_diagnostic', {})
        self.tick(self.now + self.s.CUBE_CONNECT_TIMEOUT_S + .1)
        packets = [p for p in self.c.conn.sent if isinstance(p, pe.ObjectConnect)]
        self.assertEqual([(p.factory_id, p.slot) for p in packets], [(101, 0), (0, 0), (202, 0)])
        self.s.command('stop', {})
        packets = [p for p in self.c.conn.sent if isinstance(p, pe.ObjectConnect)]
        self.assertEqual((packets[-1].factory_id, packets[-1].slot), (0, 0))
        self.s.cube_attempts.clear()
        self.s._connect_available_cube(self.c, self.now)
        self.s._connect_available_cube(self.c, self.now + self.s.CUBE_CONNECT_TIMEOUT_S + .1)
        packets = [p for p in self.c.conn.sent if isinstance(p, pe.ObjectConnect)]
        self.assertEqual([(p.factory_id, p.slot) for p in packets[-2:]], [(101, 0), (0, 0)])
        self.assertEqual(self.s.cube_slots.reserved, {})

    def test_manual_slot_allocation_errors_are_actionable_robot_errors(self):
        self.detected_three()
        for slot, kind, factory in ((0, 1, 101), (1, 2, 202), (2, 3, 303)):
            self.connect(ident=slot, kind=kind, factory=factory)
        self.s.cubes_multi_confirmed = True
        self.s.objects[404] = dict(self.s.objects[101])
        with self.assertRaisesRegex(RobotError, 'No cube slot available, or a cube of this type is already reserved'):
            self.s.command('cube_connect', {'factory_id': 404})

    def test_manual_request_cannot_add_a_second_pending_cube(self):
        self.detected_three()
        self.s._connect_available_cube(self.c, self.now)
        self.assertEqual(self.requests(), [101])
        with self.assertRaisesRegex(Exception, 'already in progress'):
            self.s.command('cube_connect', {'factory_id': 202})
        self.assertEqual(self.requests(), [101])

    def test_timeout_is_bounded_to_three_requests_and_stop_prevents_followups(self):
        self.detected_three()
        self.s.command('cubes_diagnostic', {})
        for step in (1, 2, 3, 4, 5):
            self.tick(self.now + 4.1 * step)
        self.assertEqual(self.requests(), [101, 202, 303])
        self.assertIsNone(self.s.cubes_multi_diagnostic)
        self.assertFalse(self.s.cubes_multi_confirmed)
        self.detected_three()
        self.s.state_at = time.monotonic()
        self.s.command('cubes_diagnostic', {})
        count = len(self.requests())
        self.s.command('stop', {})
        self.tick(self.now + 80)
        self.assertEqual(len(self.requests()), count)
        self.assertIn('stopped', self.s.status()['cubes_multi']['last_result'])

    def test_status_distinguishes_detection_connection_and_missing_cube(self):
        self.s.objects = {101: {'type_value': 1, 'seen_at': self.now, 'rssi': -40, 'type': 'Block_LIGHTCUBE1'}}
        self.connect(ident=7, kind=2, factory=202)
        cubes = self.s.status()['cubes_multi']['cubes']
        self.assertEqual([c['state'] for c in cubes], ['detected', 'connected', 'unavailable'])
        self.assertEqual([c['available'] for c in cubes], [True, True, False])
        self.s.command('cubes_diagnostic', {})
        self.tick(self.now + 4.1)
        self.assertIsNone(self.s.cubes_multi_diagnostic)
        self.assertIn('cubes: 1, 3', self.s.status()['cubes_multi']['last_result'])

    def test_duplicate_factory_ids_or_cube_types_never_confirm(self):
        for duplicate_kind in (False, True):
            self.s.cube_connections.clear()
            self.connect(ident=7, kind=1, factory=101)
            self.connect(ident=8, kind=1 if duplicate_kind else 2, factory=202 if duplicate_kind else 101)
            self.connect(ident=9, kind=3, factory=303)
            self.s.command('cubes_diagnostic', {})
            self.assertFalse(self.s.cubes_multi_confirmed)
            self.assertIsNone(self.s.cubes_multi_diagnostic)

    def test_telemetry_loss_aborts_diagnostic_without_another_request(self):
        self.detected_three()
        self.s.command('cubes_diagnostic', {})
        self.s._cubes_diagnostic_tick(self.now + self.s.TELEMETRY_TIMEOUT + 1)
        self.assertEqual(self.requests(), [101])
        self.assertIsNone(self.s.cubes_multi_diagnostic)
        self.assertIn('telemetry lost', self.s.status()['cubes_multi']['last_result'])


if __name__ == '__main__':
    unittest.main()
