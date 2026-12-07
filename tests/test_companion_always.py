"""Automatic companion pauses and charger readiness, without sockets or a robot."""
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from cozmonaute.protocol_client import AcknowledgedWindow
from cozmonaute.robot import RobotError, RobotSession
from pycozmo.window import SendWindow
from test_docking import DockRobot
from test_programs import document


class CompanionAlwaysTests(unittest.TestCase):
    def setUp(self):
        self.s = RobotSession()
        self.s.closed.set()
        self.s.watchdog.join(1)
        self.addCleanup(self.s.close)
        self.c = DockRobot()
        self.c.robot_status = 0
        self.s.client, self.s.phase, self.s.lifecycle = self.c, 'connected', 'awake'
        self.now = time.monotonic()
        self.s.state_at = self.now
        self.s.cliff_guard_requested_at = self.now - .1
        self.s.cliff_guard_receipt = threading.Event()
        self.s.cliff_guard_receipt.set()
        self.s.motion.clock = lambda: self.now
        self.clock = patch('cozmonaute.robot.time.monotonic', side_effect=lambda: self.now)
        self.clock.start()
        self.addCleanup(self.clock.stop)

    def prepare_live_companion(self):
        self.c.enable_camera = Mock()
        self.c.enable_animations = Mock()
        self.c.enable_procedural_face = Mock()
        self.c.set_all_backpack_lights = Mock()
        self.c.set_head_angle = Mock()
        self.c.set_lift_height = Mock()
        self.c.anim_controller = SimpleNamespace(play_audio=Mock())
        self.s.vision = SimpleNamespace(closed=threading.Event(), registry=Mock())
        self.s._companion_react = Mock()
        self.s._connect_available_cube = Mock()
        # Replace physical animation playback only; use the real brain and watchdog.
        self.transitions = []

        def transition(kind, client, disconnect_after=False):
            self.transitions.append(kind)
            self.s.lifecycle = 'asleep' if kind == 'sleep' else 'awake'
            if kind == 'sleep':
                self.s._set_camera(client, False)
            else:
                self.s._wake_camera(client)

        self.s._start_lifecycle = transition

    def watchdog_tick(self, dt=.1, *, check_errors=True):
        self.now += dt
        self.s._on_state(self.c)
        with patch.object(self.s.closed, 'wait', side_effect=[False, True]):
            self.s._watchdog()
        if check_errors:
            self.assertEqual(self.s.companion_errors, 0,
                             [event['message'] for event in self.s.event_journal.records()[-8:]])

    def assert_resumes_sleeps_and_leaves(self):
        self.watchdog_tick(2.1)
        self.assertTrue(self.s.brain.enabled)
        self.assertTrue(self.s.camera_enabled)
        self.assertEqual(self.s.lifecycle, 'awake')
        self.watchdog_tick(self.s.brain.SLEEP_AFTER + .1)
        self.assertEqual(self.s.lifecycle, 'asleep')
        self.assertFalse(self.s.camera_enabled)
        self.c.robot_status = 0x1000
        self.watchdog_tick()
        self.watchdog_tick(self.s.brain.MIN_CHARGE + .1)
        self.assertEqual(self.s.lifecycle, 'awake')
        self.assertTrue(self.s.camera_enabled)
        self.assertIsNotNone(self.s.charger_exit)
        self.assertEqual(self.s.charger_exit['motion_origin'], 'compagnon')

    def test_moon_return_keeps_companion_then_rests_and_resumes_after_arrival(self):
        self.prepare_live_companion()
        self.watchdog_tick()
        self.s.charger_home = (0, 0, 0, 1)
        self.s.charger_home_source = 'odometry'
        self.c.place(100, 0, 0)
        self.s.command('return_to_charger', {'purpose': 'rest'})
        self.assertTrue(self.s.brain.enabled)
        self.assertEqual(self.s.home_purpose, 'rest')
        self.c.robot_status = 0x3000
        self.watchdog_tick()
        self.assertIsNone(self.s.docking)
        self.assertTrue(self.s.brain.enabled)
        self.assert_resumes_sleeps_and_leaves()

    def test_manual_drive_onto_charger_debounces_during_pause_then_wakes_and_leaves(self):
        self.prepare_live_companion()
        self.watchdog_tick()
        self.s.command('drive', {'left':-15, 'right':-15})
        self.c.robot_status = 0x3000
        self.watchdog_tick(.1)
        self.s.command('drive', {'left':0, 'right':0})
        self.watchdog_tick(1.05)
        self.assertTrue(self.s.charger_present)
        self.assertFalse(self.s.brain.enabled)
        self.assertEqual(self.s.lifecycle, 'awake')
        self.assertNotIn('sleep', self.transitions)
        self.assert_resumes_sleeps_and_leaves()

    def test_manual_visual_return_finishes_before_charge_tick_then_resumes_and_leaves(self):
        self.prepare_live_companion()
        self.watchdog_tick()
        self.s._marker_catalog = object()
        self.s.command('find_charger', {'visual':True})
        self.assertFalse(self.s.brain.enabled)
        # Camera localisation hands over to the real contact/seat controller.
        self.s.charger_search.update(phase='backup')
        self.c.robot_status = 0x3000
        self.watchdog_tick()
        self.assertEqual(self.s.charger_search['phase'], 'seat')
        self.watchdog_tick(self.s.MOUNT_SEAT_S + .01)
        self.assertEqual(self.s.charger_search['phase'], 'seated')
        self.watchdog_tick(self.s.MOUNT_SEATED_S + .01)
        self.assertIsNone(self.s.charger_search)
        self.assertEqual(self.s.charger_search_result['state'], 'completed')
        self.assertTrue(self.s.charger_present)
        self.assertFalse(self.s.brain.enabled)
        self.assertEqual(self.s.lifecycle, 'awake')
        self.assert_resumes_sleeps_and_leaves()

    def test_connect_on_charger_activity_resume_exit_and_automatic_low_battery_return(self):
        from pycozmo import event
        self.prepare_live_companion()
        self.c.robot_status = 0x3000
        self.s.phase = 'connecting'
        handlers, receipt = {}, threading.Event()
        self.c.add_handler = lambda kind, callback: handlers.setdefault(kind, []).append(callback)
        self.c.start = Mock()
        self.c.connect = lambda: [callback(self.c) for callback in handlers[event.EvtRobotReady]]
        self.c.request_cliff_protection = Mock(return_value=receipt)
        self.c.set_volume = Mock()

        def telemetry(_seconds):
            self.now += .02
            receipt.set()
            self.s._on_state(self.c)

        with patch.object(self.s, 'client_factory', return_value=self.c), \
                patch.object(self.s, '_read_saved_cubes'), patch.object(self.s, '_open_memory'), \
                patch('cozmonaute.robot.time.sleep', side_effect=telemetry):
            self.s._connect('127.0.0.1', self.s.connection_generation)
        self.assertEqual(self.s.phase, 'connected', self.s.error)
        self.s.memory_opening = False
        self.watchdog_tick()
        self.assertTrue(self.s.brain.enabled)
        self.s.command('program_start', {'program':document([{'op':'wait', 'ms':1500}])})
        self.assertFalse(self.s.brain.enabled)
        self.watchdog_tick(.5)
        self.assertTrue(self.s.program.active)
        self.assertFalse(self.s.brain.enabled)
        self.assert_resumes_sleeps_and_leaves()
        self.assertEqual(self.s.program.state, 'finished')
        self.c.place(20, 0, 0)
        self.watchdog_tick()
        self.c.place(85, 0, 0)
        self.watchdog_tick()
        self.assertEqual(self.s.charger_exit_result['state'], 'completed')
        self.assertIsNone(self.s.charger_exit)
        self.watchdog_tick()
        self.assertTrue(self.s.brain.enabled)
        self.s.brain.next_idle_at = self.s.brain.next_explore_at = float('inf')
        self.watchdog_tick(self.s.brain.SETTLE_AFTER_LEAVE + .1)
        self.c.battery_voltage = 3.55
        for _ in range(25):
            self.watchdog_tick(.5)
            if self.s.docking is not None:
                break
        self.assertIsNotNone(self.s.docking)
        self.assertEqual(self.s.docking['motion_origin'], 'compagnon')
        self.watchdog_tick()
        self.assertTrue(any(command[0] == 'drive' and command[1] < 0 and command[2] < 0
                            for command in self.c.commands))
        self.c.place(0, 0, 0, 0x3000)
        self.watchdog_tick()
        self.assertEqual(self.s.docking_result['state'], 'completed')
        self.assertTrue(self.s.companion_wanted)
        self.assertFalse(self.s.motion.stop_latched)

    def test_skipping_simulator_wake_keeps_automatic_companionship(self):
        from cozmonaute.simulateur.scenario import _skip_wake
        _skip_wake(self.s)
        self.s._start_lifecycle('wake', self.c)
        self.assertTrue(self.s.companion_wanted)
        self.assertEqual(self.s.lifecycle, 'awake')

    def test_explicit_off_survives_resume_ticks_until_each_control_is_enabled(self):
        self.prepare_live_companion()
        for control in ('camera', 'vision', 'autonomy', 'search'):
            with self.subTest(control=control):
                self.s._companion_resume_tick(self.now)
                self.assertTrue(self.s.brain.enabled)
                self.s.command(control, {'enabled':False})
                self.now += .2
                self.s.state_at = self.now
                self.s._companion_resume_tick(self.now)
                self.assertFalse(self.s.brain.enabled)
                self.assertIn(control, self.s.companion_disabled_controls)
                self.assertIsNotNone(self.s.status()['companion']['pause_reason'])
                if control == 'camera':
                    self.s._wake_camera(self.c)
                    self.assertFalse(self.s.camera_enabled)
                if control in ('camera', 'vision'):
                    self.assertIsNone(self.s.vision)
                if control == 'autonomy':
                    self.assertFalse(self.s.autonomy)
                vision = SimpleNamespace(closed=threading.Event(), registry=Mock())
                with patch('cozmonaute.vision.FaceVision', return_value=vision):
                    self.s.face_time = self.now
                    self.s.command(control, {'enabled':True})
                    self.s._stop_search('Fin de la recherche explicite')
                    self.s._companion_resume_tick(self.now)
                self.assertTrue(self.s.brain.enabled)
                self.assertNotIn(control, self.s.companion_disabled_controls)
                self.assertTrue(self.s.camera_enabled)

    def test_off_choices_are_independent_and_survive_link_recovery_and_resume(self):
        self.prepare_live_companion()
        self.s._companion_resume_tick(self.now)
        self.s.command('vision', {'enabled':False})
        self.s.command('camera', {'enabled':False})
        self.s.command('camera', {'enabled':True})
        self.s.phase = 'lost'
        self.s._companion_resume_tick(self.now)
        self.s.phase = 'connected'
        self.s.command('stop', {})
        self.s.command('resume', {})
        self.s._companion_resume_tick(self.now)
        self.assertFalse(self.s.brain.enabled)
        self.assertEqual(self.s.companion_disabled_controls, {'vision'})
        self.s.phase, self.s.client = 'disconnected', None
        with patch('cozmonaute.robot.threading.Thread'):
            self.s.connect('127.0.0.1')
        self.assertEqual(self.s.companion_disabled_controls, set())

    def test_enabling_vision_does_not_override_an_explicit_camera_off_choice(self):
        self.prepare_live_companion()
        self.s._companion_resume_tick(self.now)
        self.s.command('camera', {'enabled':False})
        with patch('cozmonaute.vision.FaceVision', return_value=SimpleNamespace(closed=threading.Event())):
            self.s.command('vision', {'enabled':True})
        self.s._companion_resume_tick(self.now)
        self.assertFalse(self.s.camera_enabled)
        self.assertFalse(self.s.brain.enabled)

    def test_stop_allows_off_commands_deletions_lights_and_speech_without_motion(self):
        import numpy as np
        from cozmonaute.couleurs import ColourVocabulary, sample_region
        self.prepare_live_companion()
        self.s.memoire.open(1234)
        self.s._companion_resume_tick(self.now)
        self.s.command('stop', {})
        self.s.lifecycle = 'asleep'
        self.c.commands.clear()
        for kind in ('gesture', 'sign'):
            self.s.hand_templates[('personne:Alice', kind, 'A')] = {'label':'A'}
        book = ColourVocabulary()
        book.learn('rouge', [sample_region(np.full((32, 32, 3), (220, 30, 30), dtype=np.uint8))])
        self.s.colour_books['personne:Alice'] = book
        for action, data in [
                ('gesture_delete', {'person':'Alice', 'label':'A'}),
                ('sign_delete', {'person':'Alice', 'label':'A'}),
                ('colour_delete', {'person':'Alice', 'label':'rouge'}),
                ('clear_faces', {}),
                *((control, {'enabled':False}) for control in ('camera', 'vision', 'autonomy', 'search'))]:
            with self.subTest(action=action):
                self.s.command(action, data)
                self.s._companion_resume_tick(self.now)
                self.assertTrue(self.s.motion.stop_latched)
                self.assertFalse(self.s.brain.enabled)
        self.assertFalse(self.s.hand_templates)
        self.assertFalse(book.names)
        self.assertFalse(self.s.camera_enabled)
        # Erasure remains possible after camera off, without recreating a detector.
        with patch('cozmonaute.face_registry.FaceRegistry') as registry:
            self.s.command('clear_faces', {})
            registry.return_value.clear.assert_called_once()
        self.s.cube_connections[7] = {'type':'Block_LIGHTCUBE2', 'factory_id':123}
        self.c.set_cube_lights = Mock()
        self.s.command('cube_color', {'object_id':7, 'color':'red'})
        self.c.set_cube_lights.assert_called_once()
        with patch.object(self.s.media, 'synthesize', return_value=[b'audio']):
            self.s.command('speech', {'text':'Bonjour'})
        self.c.anim_controller.play_audio.assert_called_once_with([b'audio'])
        self.assertTrue(self.s.motion.stop_latched)
        self.assertFalse(self.s.companion_wanted)
        self.assertFalse(self.c.commands)
        self.assertEqual(self.s.lifecycle, 'asleep')
        self.assertNotIn('wake', self.transitions)

    def test_watchdog_errors_back_off_and_reset_only_after_sustained_health(self):
        self.prepare_live_companion()
        fail = True

        def brain_tick(_now):
            if fail:
                raise RuntimeError('persistent brain fault')

        with patch.object(self.s, '_brain_tick', side_effect=brain_tick), \
                patch.object(self.s.brain, 'start', wraps=self.s.brain.start) as start:
            self.watchdog_tick(check_errors=False)
            self.assertEqual(self.s.companion_errors, 1)
            self.assertAlmostEqual(self.s.companion_resume_after, self.now + 2)
            self.assertIn('error', self.s.status()['companion']['pause_reason'])
            events = len(self.s.event_journal.records())
            for _ in range(10):
                self.watchdog_tick(check_errors=False)
            self.assertEqual(start.call_count, 1)
            self.assertEqual(len(self.s.event_journal.records()), events)
            self.watchdog_tick(1.1, check_errors=False)
            self.assertEqual(start.call_count, 2)
            self.assertEqual(self.s.companion_errors, 2)
            self.assertAlmostEqual(self.s.companion_resume_after, self.now + 4)
            for expected_delay in (8, 16, 32, 60, 60):
                self.watchdog_tick(self.s.companion_resume_after - self.now + .01, check_errors=False)
                self.assertAlmostEqual(self.s.companion_resume_after, self.now + expected_delay)
            fail = False
            self.watchdog_tick(60.1, check_errors=False)
            self.assertTrue(self.s.brain.enabled)
            self.watchdog_tick(29, check_errors=False)
            self.assertGreater(self.s.companion_errors, 0)
            self.watchdog_tick(1.1)
            self.assertEqual(self.s.companion_errors, 0)

    def test_default_and_activity_pause_resume_without_user_activation(self):
        self.assertTrue(self.s.companion_wanted)
        self.s.brain.start(self.now)
        self.s._stop_companion('Activité')
        self.assertFalse(self.s.brain.enabled)
        self.assertTrue(self.s.companion_wanted)
        with patch.object(self.s, '_enable_companion') as enable:
            self.s._companion_resume_tick(self.now)
        enable.assert_called_once_with(self.c, resumed=True)

    def test_every_activity_blocks_resume_until_it_finishes(self):
        blockers = [('program', SimpleNamespace(active=True)), ('game', SimpleNamespace(active=True)),
                    ('navigation', SimpleNamespace(active=True)), ('learning_mode', 'body'),
                    ('enrolling', True), ('hand_enrollment', {}), ('colour_pending', {'label':'bleu'}),
                    ('cubes_multi_diagnostic', {'state':'connecting'}), ('charger_exit', {}),
                    ('charger_search', {}), ('docking', {}), ('fw_dock', {}), ('put_down_run', {})]
        for name, value in blockers:
            # Hand enrolment is a nonempty record in a real session.
            if name == 'hand_enrollment':
                value = {'kind':'gesture'}
            with self.subTest(activity=name), patch.object(self.s, name, value), \
                    patch.object(self.s, '_enable_companion') as enable:
                self.s._companion_resume_tick(self.now)
                enable.assert_not_called()
        self.s.game_preparation = {'state':'blinking'}
        with patch.object(self.s, '_enable_companion') as enable:
            self.s._companion_resume_tick(self.now)
            enable.assert_not_called()

    def test_manual_driving_resumes_only_after_quiet_delay(self):
        self.s.command('drive', {'left':20, 'right':20})
        self.now += .1
        self.s.state_at = self.now
        self.s.command('drive', {'left':0, 'right':0})
        self.assertTrue(self.s.companion_wanted)
        self.assertFalse(self.s.motion.stop_latched)
        self.s._drive_deadline_tick(self.now + .7)
        with patch.object(self.s, '_enable_companion') as enable:
            self.s._companion_resume_tick(self.now + 1)
            enable.assert_not_called()
            self.now += 2.1
            self.s.state_at = self.now
            self.s._companion_resume_tick(self.now)
            enable.assert_called_once()

    def test_connection_waits_for_protection_before_companion_and_manual_drive(self):
        from pycozmo import event

        self.s.phase = 'connecting'
        self.s.cliff_guard_receipt = None
        receipt, handlers = threading.Event(), {}
        self.c.add_handler = lambda kind, callback: handlers.setdefault(kind, []).append(callback)
        self.c.start = Mock()
        self.c.connect = lambda: [callback(self.c) for callback in handlers[event.EvtRobotReady]]
        self.c.request_cliff_protection = Mock(return_value=receipt)
        self.c.set_volume = Mock()
        waits = []

        def receive(_seconds):
            self.assertFalse(self.s.lock._is_owned())
            self.assertEqual(self.s.phase, 'connecting')
            self.assertFalse(self.s.brain.enabled)
            self.assertFalse(self.s._cliff_protection_ready())
            waits.append(self.now)
            # Telemetry alone is insufficient; the next wait confirms that.
            if len(waits) == 2:
                receipt.set()
            self.now += .02
            self.s._on_state(self.c)

        with patch.object(self.s, 'client_factory', return_value=self.c), \
                patch.object(self.s, '_read_saved_cubes'), patch.object(self.s, '_open_memory'), \
                patch.object(self.s, '_start_lifecycle') as wake, \
                patch('cozmonaute.robot.time.sleep', side_effect=receive):
            self.s._connect('127.0.0.1', self.s.connection_generation)
        self.assertEqual(len(waits), 2)
        self.assertEqual(self.s.phase, 'connected', self.s.error)
        wake.assert_called_once_with('wake', self.c)
        self.assertTrue(self.s._cliff_protection_ready())
        self.c.enable_camera = Mock()
        self.s.vision = SimpleNamespace(closed=threading.Event())
        self.s._companion_resume_tick(self.now)
        self.assertTrue(self.s.brain.enabled)
        self.s.command('drive', {'left':20, 'right':20})
        self.assertIn(('drive', 20, 20), self.c.commands)
        self.assertIs(self.s.cliff_guard_receipt, receipt)
        self.assertTrue(self.s._cliff_protection_ready())
        self.assertFalse(self.s.motion.stop_latched)

    def test_repeated_manual_activity_and_automatic_resume_never_latch_stop(self):
        self.c.enable_camera = Mock()
        self.s.vision = SimpleNamespace(closed=threading.Event())
        for _ in range(3):
            self.s._companion_resume_tick(self.now)
            self.assertTrue(self.s.brain.enabled)
            self.s.command('drive', {'left':10, 'right':10})
            self.assertFalse(self.s.brain.enabled)
            self.s.command('drive', {'left':0, 'right':0})
            self.now += 2.1
            self.s.state_at = self.now
            self.s._drive_deadline_tick(self.now)
            self.assertFalse(self.s.motion.stop_latched)
            self.assertTrue(self.s.companion_wanted)
        self.s.command('stop', {})
        self.s._companion_resume_tick(self.now)
        # The drive refusal comes from protection.py, whose messages are translated separately.
        with self.assertRaisesRegex(RobotError, 'Stop requested|Arrêt demandé'):
            self.s.command('drive', {'left':10, 'right':10})
        self.assertTrue(self.s.motion.stop_latched)
        self.s.command('resume', {})
        self.s.command('drive', {'left':10, 'right':10})
        self.assertFalse(self.s.motion.stop_latched)

    def test_stop_survives_commands_and_reconnected_telemetry_until_resume(self):
        self.s.command('stop', {})
        for action, data in [('drive', {'left':20, 'right':20}), ('head', {'degrees':10}),
                             ('companion', {'enabled':True}), ('game_play', {'name':'feu_vert'}),
                             ('autonomy', {'enabled':True}), ('search', {'enabled':True}),
                             ('enroll_face', {'name':'Alice'}), ('cubes_diagnostic', {}),
                             ('gesture_enroll_start', {'person':'Alice', 'name':'ici', 'consent':True}),
                             ('find_charger', {'visual':True}),
                             ('program_start', {'program':document([{'op':'wait', 'ms':100}])})]:
            with self.subTest(action=action), self.assertRaises(RobotError):
                self.s.command(action, data)
            self.assertTrue(self.s.motion.stop_latched)
        with patch.object(self.s, '_enable_companion') as enable:
            self.s.phase = 'lost'
            self.s._companion_resume_tick(self.now)
            self.s.phase, self.s.state_at = 'connected', self.now
            self.s._companion_resume_tick(self.now)
            enable.assert_not_called()
            self.s.command('resume', {})
            self.s._companion_resume_tick(self.now)
            enable.assert_called_once()
        self.assertFalse(self.s.motion.stop_latched)

    def test_legacy_movement_values_are_ignored_and_game_is_retired(self):
        self.s.command('companion_settings', {'wheels':False, 'explore':False})
        self.assertTrue(self.s.companion_wheels)
        self.assertTrue(self.s.companion_explore)
        for action, data in [('game_play', {'name':'reveille_moi'}),
                             ('game_start', {'game':'reveille_moi', 'object_id':7}),
                             ('reveille_moi_start', {'object_id':7})]:
            with self.subTest(action=action), self.assertRaises(ValueError):
                self.s.command(action, data)
        self.assertNotIn('reveille_moi', self.s.PLAYABLE_GAMES)

    def test_charger_exit_and_return_require_fresh_protected_upright_state(self):
        for method in ('_start_charger_exit', '_start_docking', '_start_charger_search'):
            for cause in ('stale', 'no_receipt', 'unacknowledged', 'before_protection', 'pickup', 'falling', 'lying', 'stop'):
                with self.subTest(method=method, cause=cause):
                    self.c.robot_status = 0x1000 if method == '_start_charger_exit' else 0
                    self.s.state_at = self.now
                    self.s.cliff_guard_receipt = threading.Event()
                    self.s.cliff_guard_receipt.set()
                    self.s.cliff_guard_requested_at = self.now - .1
                    self.s.companion_orientation = 'upright'
                    self.s.motion.resume(user=True)
                    if cause == 'stale': self.s.state_at -= 1
                    elif cause == 'no_receipt': self.s.cliff_guard_receipt = None
                    elif cause == 'unacknowledged': self.s.cliff_guard_receipt.clear()
                    elif cause == 'before_protection': self.s.cliff_guard_requested_at = self.now
                    elif cause == 'pickup': self.c.robot_status |= 0x8
                    elif cause == 'falling': self.c.robot_status |= 0x20
                    elif cause == 'lying': self.s.companion_orientation = 'left'
                    else: self.s.motion.stop(self.c)
                    self.c.commands.clear()
                    with self.assertRaises(RobotError):
                        getattr(self.s, method)(self.c, self.now)
                    self.assertFalse(any(c[0] == 'drive' and any(c[1:]) for c in self.c.commands))

    def test_common_motion_boundary_blocks_wheels_before_protection_acknowledgement(self):
        self.s.cliff_guard_receipt.clear()
        for origin in ('interface', 'compagnon', 'sequence', 'apprentissage'):
            with self.subTest(origin=origin):
                result = self.s.motion.wheels(origin, self.c, 20, 20)
                self.assertEqual(result.code, 'cliff_unconfirmed')
        self.assertFalse(any(c[0] == 'drive' for c in self.c.commands))

    def test_camera_is_off_during_sleep_and_wake_keeps_stop_latched(self):
        self.c.enable_camera = Mock()
        self.s.lifecycle = 'asleep'
        self.s._set_camera(self.c, True)
        self.c.enable_camera.assert_called_with(False)
        self.assertFalse(self.s.camera_enabled)
        self.s.lifecycle = 'awake'
        self.s._set_camera(self.c, True)
        self.c.enable_camera.assert_called_with(True)
        self.s.command('stop', {})
        with patch('cozmonaute.robot.threading.Thread') as thread:
            self.s._start_lifecycle('wake', self.c)
            self.s._start_lifecycle('sleep', self.c)
        thread.assert_not_called()
        self.s.disconnect()
        self.assertEqual(self.s.phase, 'disconnected')
        self.assertTrue(self.s.motion.stop_latched)

    def test_wake_animation_failure_still_restores_the_awake_camera(self):
        self.c.enable_camera = Mock()
        self.c.enable_procedural_face = Mock()
        with patch.object(self.s.media, 'lifecycle_clip', side_effect=RuntimeError('clip unavailable')):
            self.s._start_lifecycle('wake', self.c)
            self.s.lifecycle_worker.join(2)
        self.assertEqual(self.s.lifecycle, 'awake')
        self.assertTrue(self.s.camera_enabled)

    def test_stop_during_exit_reenables_cliff_guard_and_never_resumes(self):
        self.c.robot_status = 0x1000
        self.s._start_charger_exit(self.c, self.now, origin='compagnon')
        self.s.command('stop', {})
        self.assertIsNone(self.s.charger_exit)
        self.assertTrue(self.s.motion.stop_latched)
        self.assertTrue(self.c.conn.sent[-1].enable)
        with patch.object(self.s, '_enable_companion') as enable:
            self.s._companion_resume_tick(self.now)
            enable.assert_not_called()

    def test_manual_charger_exit_success_and_failure_resume_after_protection_receipt(self):
        self.prepare_live_companion()
        for state in ('completed', 'failed'):
            with self.subTest(state=state):
                self.c.robot_status = 0x1000
                self.s.state_at = self.now
                self.s.cliff_guard_requested_at = self.now - .1
                self.s._companion_resume_tick(self.now)
                self.s.companion_busy_until = self.now + 600  # an interrupted reaction
                self.c.anim_controller.playing_animation = True

                def cancel():
                    self.c.commands.append(('cancel',))
                    self.c.anim_controller.playing_animation = False

                self.c.cancel_anim = cancel
                self.s.command('drive_off_charger', {})
                self.assertFalse(self.s.brain.enabled)
                self.s._finish_charger_exit(state, 'Fin de l’essai')
                self.s._companion_resume_tick(self.now)
                self.assertFalse(self.s.brain.enabled)  # needs a post-protection state
                self.now += .03
                self.s._on_state(self.c)
                self.s._companion_resume_tick(self.now)
                self.assertTrue(self.s.brain.enabled)
                self.assertFalse(self.s.motion.stop_latched)

    def test_manual_return_success_failure_and_stop_release_activity(self):
        self.prepare_live_companion()
        for outcome in ('completed', 'failed', 'stop'):
            with self.subTest(outcome=outcome):
                self.s.command('resume', {})
                self.s._companion_resume_tick(self.now)
                self.s.charger_home = (0, 0, 0, 1)
                self.s.charger_home_source = 'odometry'
                self.c.place(100, 0, 0)
                self.s.command('return_to_charger', {})
                self.assertFalse(self.s.brain.enabled)
                self.assertIsNotNone(self.s.docking)
                self.s._companion_resume_tick(self.now)
                self.assertFalse(self.s.brain.enabled)
                if outcome == 'stop':
                    self.s.command('stop', {})
                else:
                    self.s._finish_docking(outcome, 'Fin de l’essai')
                self.s._companion_resume_tick(self.now)
                self.assertEqual(self.s.brain.enabled, outcome != 'stop')


class ProtectionReceiptTests(unittest.TestCase):
    def test_only_acknowledgement_of_the_protection_packet_sets_receipt(self):
        window = AcknowledgedWindow(SendWindow(16, size=62, max_seq=65534))
        packet, other, receipt = object(), object(), threading.Event()
        first = window.put(other)
        window.receipts[id(packet)] = receipt
        protection = window.put(packet)
        window.acknowledge(first)
        self.assertFalse(receipt.is_set())
        window.acknowledge(protection)
        self.assertTrue(receipt.is_set())

    def test_reset_never_confirms_an_unacknowledged_command(self):
        window = AcknowledgedWindow(SendWindow(16, size=62, max_seq=65534))
        packet, receipt = object(), threading.Event()
        window.receipts[id(packet)] = receipt
        seq = window.put(packet)
        window.reset()
        window.acknowledge(seq)
        self.assertFalse(receipt.is_set())
