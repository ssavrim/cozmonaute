import math
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from support.programs import document
from cozmonaute.robot import RobotError, RobotSession
from support.program_session import ProgramClient


class ProgramSessionTests(unittest.TestCase):
    def setUp(self):
        self.session = RobotSession(); self.session.closed.set(); self.session.watchdog.join(timeout=1)
        self.client = ProgramClient()
        self.session.client = self.client; self.session.phase = 'connected'; self.session.state_at = 1000
        self.session.cube_connections[7] = {'factory_id': 123, 'type': 'Cube'}

    def tearDown(self): self.session.close()

    def start(self, steps, cube=None):
        with patch('cozmonaute.robot.time.monotonic', return_value=1000):
            self.session.command('program_start', {'program': document(steps), 'object_id': cube})

    def tick(self, now, fresh=True):
        if fresh: self.session.state_at = now
        self.session._program_tick(now)

    def test_drive_is_stopped_before_wait_and_finishes_with_cleanup(self):
        self.start([{'op': 'drive', 'left': 20, 'right': -20, 'ms': 300}, {'op': 'wait', 'ms': 100}])
        self.assertIn(('drive', 20, -20), self.client.calls)
        self.assertEqual(self.session.drive_deadline, 1000.3)
        self.tick(1000.3)
        self.assertEqual(self.client.calls[-1], ('drive', 0, 0))
        self.tick(1000.4); self.tick(1000.5)
        self.assertEqual(self.session.program.state, 'finished')
        self.assertEqual([r['evidence'] for r in self.session.program.results], ['elapsed', 'elapsed'])
        self.assertEqual(self.session.program.cleanup_errors, [])

    def test_position_requires_new_telemetry_and_reaching_target(self):
        self.start([{'op': 'head', 'degrees': 20}, {'op': 'lift', 'mm': 70}])
        self.tick(1000.1, fresh=False)
        self.assertFalse(self.session.program.results)
        self.client.head_angle.radians = math.radians(20); self.tick(1000.2)
        self.tick(1000.3)
        self.assertIn(('lift', 70), self.client.calls)
        self.client.lift_position.height.mm = 70; self.tick(1000.4)
        self.assertEqual(self.session.program.state, 'finished')
        self.assertTrue(all(r['evidence'] == 'position_observed' for r in self.session.program.results))

    def test_missing_position_feedback_fails_and_does_not_dispatch_next_action(self):
        self.start([{'op': 'head', 'degrees': 20}, {'op': 'drive', 'left': 20, 'right': 20, 'ms': 300}])
        self.tick(1003)
        self.assertEqual(self.session.program.state, 'failed')
        self.assertFalse(any(isinstance(call, tuple) and call[0] == 'drive' for call in self.client.calls))

    def test_wait_tap_is_bound_to_cube_ignores_motion_and_is_terminal_after_stop(self):
        from pycozmo.protocol_encoder import ObjectMoved, ObjectTapped
        self.start([{'op': 'wait_tap', 'ms': 1000}, {'op': 'wait', 'ms': 100}], 7)
        self.session._on_cube_signal(self.client.conn, ObjectMoved(object_id=7))
        self.assertFalse(self.session.program.results)
        with patch('cozmonaute.robot.time.monotonic', return_value=1000.1):
            self.session._on_cube_signal(self.client.conn, ObjectTapped(object_id=7, timestamp=1))
        self.assertEqual(self.session.program.results[0]['evidence'], 'tap_received')
        self.session.command('program_stop', {})
        self.tick(1000.2)
        with patch('cozmonaute.robot.time.monotonic', return_value=1000.3):
            self.session._on_cube_signal(self.client.conn, ObjectTapped(object_id=7, timestamp=2))
        self.assertEqual(len(self.session.program.results), 1)
        self.assertEqual(self.session.program.state, 'cancelled')

    def test_tap_at_deadline_is_failure_not_success(self):
        from pycozmo.protocol_encoder import ObjectTapped
        self.start([{'op': 'wait_tap', 'ms': 1000}], 7)
        with patch('cozmonaute.robot.time.monotonic', return_value=1001):
            self.session._on_cube_signal(self.client.conn, ObjectTapped(object_id=7, timestamp=1))
        self.assertEqual(self.session.program.state, 'failed')
        self.assertEqual(self.session.program.results, [])

    def test_wait_face_requires_fresh_image_then_fresh_face(self):
        with self.assertRaises(RobotError): self.start([{'op': 'wait_face', 'ms': 1000}])
        self.session.vision = SimpleNamespace(closed=SimpleNamespace(set=lambda: None))
        self.session.camera_enabled = True; self.session.face_time = 999.9; self.session.faces = [[1, 1, 10, 10]]
        self.start([{'op': 'wait_face', 'ms': 1000}]); self.tick(1000.1)
        self.assertTrue(self.session.program.active)
        self.session.face_time = 1000.2; self.tick(1000.3)
        self.assertEqual(self.session.program.state, 'finished')

    def test_cube_binding_change_or_loss_cancels_entire_program(self):
        from pycozmo.protocol_encoder import ObjectConnectionState
        self.start([{'op': 'cube', 'color': 'blue'}, {'op': 'wait', 'ms': 1000}], 7)
        self.session._on_cube_connection(self.client.conn, ObjectConnectionState(object_id=7, factory_id=456, object_type=1, connected=True))
        self.assertEqual(self.session.program.state, 'cancelled')

    def test_safety_staleness_and_global_duration_cancel_before_further_commands(self):
        steps = [{'op': 'wait', 'ms': 1000}, {'op': 'drive', 'left': 20, 'right': 20, 'ms': 100}]
        self.start(steps); self.client.robot_status = 0x8; self.tick(1000.1)
        self.assertEqual(self.session.program.state, 'cancelled')
        self.client.robot_status = 0; self.start(steps); self.tick(1004, fresh=False)
        self.assertEqual(self.session.program.state, 'cancelled')
        self.start(steps); self.tick(1060)
        self.assertEqual(self.session.program.state, 'failed')

    def test_charger_blocks_only_programs_with_wheel_steps(self):
        # Hardware 2026-11-12: the desk robot lives on its charger; a lights-only
        # example was refused there. Wheels still require leaving the charger.
        for status in (0x1000, 0x3000):
            self.client.robot_status = status
            self.start([{'op': 'backpack', 'color': 'blue'}, {'op': 'head', 'degrees': 10}])
            self.assertTrue(self.session.program.active)
            self.session.command('program_stop', {})
            with self.assertRaisesRegex(RobotError, 'Put Cozmo on the floor'):
                self.start([{'op': 'head', 'degrees': 10}, {'op': 'drive', 'left': 20, 'right': 20, 'ms': 100}])
        self.client.robot_status = 0x1000 | 0x8
        with self.assertRaisesRegex(RobotError, 'Put Cozmo down'):
            self.start([{'op': 'backpack', 'color': 'blue'}])

    def test_mutual_exclusion_with_game_and_manual_commands(self):
        self.start([{'op': 'wait', 'ms': 1000}])
        for action, data in [('drive', {'left': 20, 'right': 20}), ('game_start', {'object_id': 7}),
                             ('companion', {'enabled': True}), ('program_start', {'program': document([{'op': 'wait', 'ms': 100}])})]:
            with self.assertRaises(RobotError): self.session.command(action, data)
        self.session.command('stop', {})
        self.assertEqual(self.session.program.state, 'cancelled')
        self.session.command('program_stop', {})

    def test_cleanup_attempts_every_channel_despite_transport_error(self):
        self.start([{'op': 'wait', 'ms': 1000}])
        def fail(): raise OSError('motor stop failed')
        self.client.stop_all_motors = fail
        self.session.command('program_stop', {})
        self.assertTrue(self.session.program.cleanup_errors)
        self.assertIn(('face_enabled', True), self.client.calls)
        self.assertEqual(self.client.calls[-1][0], 'backpack')

    def test_own_faces_sounds_and_lights_work_without_original_files(self):
        self.start([{'op': 'face', 'name': 'rea:bonjour'}, {'op': 'sound', 'name': 'rea:bonjour'}, {'op': 'backpack', 'color': 'blue'}])
        self.tick(1002.5); self.tick(1002.6); self.tick(1003.6); self.tick(1003.7)
        self.assertEqual(self.session.program.state, 'finished')
        self.assertTrue(any(isinstance(c, tuple) and c[0] == 'clip' for c in self.client.calls))
        self.assertTrue(any(isinstance(c, tuple) and c[0] == 'audio' for c in self.client.calls))


    def test_search_face_activates_camera_stops_wheels_on_detection_and_continues(self):
        detector = SimpleNamespace(closed=threading.Event())
        with patch('cozmonaute.vision.FaceVision', return_value=detector):
            self.start([{'op': 'search_face', 'ms': 3000}, {'op': 'backpack', 'color': 'blue'}])
        self.assertIn(('camera', True), self.client.calls)
        self.tick(1000.1)
        self.assertIn(('drive', -20, 20), self.client.calls)
        self.assertAlmostEqual(self.session.drive_deadline, 1000.45)
        self.session.face_time = 1000.2; self.session.faces = [[1, 1, 10, 10]]
        self.tick(1000.2)
        self.assertEqual(self.client.calls[-1], ('drive', 0, 0))
        self.assertEqual(self.session.drive_deadline, 0)
        self.tick(1000.3)
        self.assertEqual(self.session.program.state, 'finished')
        self.assertEqual(self.session.program.results[0]['evidence'], 'face_observed')

    def test_search_face_near_a_known_edge_moves_the_head_only(self):
        detector = SimpleNamespace(closed=threading.Event())
        with patch('cozmonaute.vision.FaceVision', return_value=detector):
            self.start([{'op': 'search_face', 'ms': 3000}])
        with patch.object(self.session, '_turn_safe', return_value=False):
            self.tick(1000.1)
        self.assertFalse([call for call in self.client.calls if call[0] == 'drive' and call[1] != 0])
        self.assertTrue([call for call in self.client.calls if call[0] == 'head'])

    def test_search_timeout_or_missing_frames_prevents_following_action(self):
        self.session.vision = SimpleNamespace(closed=threading.Event())
        self.session.camera_enabled = True
        self.start([{'op': 'search_face', 'ms': 1000}, {'op': 'backpack', 'color': 'blue'}])
        self.session.face_time = 1000.9
        self.tick(1001)
        self.assertEqual(self.session.program.state, 'failed')
        self.assertIn('stop', self.client.calls)
        self.assertEqual(self.session.program.results, [])
        self.start([{'op': 'search_face', 'ms': 5000}])
        self.tick(1003)
        self.assertFalse(self.session.program.active)
        self.assertIn('recent image', self.session.program.reason)

    def test_speech_synthesis_is_outside_lock_and_late_audio_is_discarded_after_stop(self):
        started, release = threading.Event(), threading.Event()
        worker = []
        def synthesize(*_args):
            worker.append(threading.current_thread())
            started.set(); release.wait(3)
            return [None] * 30
        with patch.object(self.session.media, 'speech_available', return_value=True), \
                patch.object(self.session.media, 'synthesize', side_effect=synthesize):
            self.start([{'op': 'speech', 'text': 'Coucou'}])
            self.assertTrue(started.wait(2))
            self.session.command('stop', {})
            self.assertEqual(self.session.program.state, 'cancelled')
            release.set(); worker[0].join(3)
        self.assertNotIn(('audio', 30), self.client.calls)

    def speak(self, sound_pending=None):
        if sound_pending is not None:
            self.client.anim_controller.sound_pending = sound_pending
        with patch.object(self.session.media, 'speech_available', return_value=True), \
                patch('cozmonaute.robot.threading.Thread'):
            self.start([{'op': 'speech', 'text': 'Coucou'}, {'op': 'backpack', 'color': 'blue'}])
        step = self.session.program.current
        with patch.object(self.session.media, 'synthesize', return_value=[None] * 30), \
                patch('cozmonaute.robot.time.monotonic', return_value=1000.2):
            self.session._program_speech(step, 'fr')
        self.assertIn(('audio', 30), self.client.calls)
        self.client.calls.clear()

    def test_speech_step_ends_when_the_robot_has_played_the_sentence(self):
        # The robot plays with a lead and a start latency: 1 s of speech is still playing 1.1 s after it was queued.
        playing = [True]
        self.speak(lambda: playing[0])
        for now in (1001.2, 1001.31, 1002.5, 1003.0):
            with patch('cozmonaute.protection.time.monotonic', return_value=now):
                self.tick(now)
        self.assertEqual(self.session.program.results, [])
        self.assertNotIn('cancel', self.client.calls)
        playing[0] = False
        for now in (1003.1, 1003.6, 1003.7):          # the reports, then a short tail (SPEECH_TAIL_S)
            with patch('cozmonaute.protection.time.monotonic', return_value=now):
                self.tick(now)
        self.assertEqual(self.session.program.state, 'finished')
        self.assertEqual(self.session.program.results[0]['evidence'], 'audio_played')

    def test_speech_step_without_robot_reports_waits_for_the_sentence_and_its_latency(self):
        self.speak()
        with patch('cozmonaute.protection.time.monotonic', return_value=1001.4):
            self.tick(1001.4)
        self.assertEqual(self.session.program.results, [])
        with patch('cozmonaute.protection.time.monotonic', return_value=1002.3):
            self.tick(1002.3); self.tick(1002.4)
        self.assertEqual(self.session.program.state, 'finished')
        self.assertEqual(self.session.program.results[0]['evidence'], 'elapsed')

    def test_normal_end_does_not_cut_a_sentence_still_playing_but_stop_does(self):
        playing = [True]
        self.speak(lambda: playing[0])
        with patch('cozmonaute.protection.time.monotonic', return_value=1001.4):
            self.session.program.pending.clear()
            self.session._complete_program_step('elapsed')
        self.assertEqual(self.session.program.state, 'finished')
        self.assertNotIn('cancel', self.client.calls)

        self.speak(lambda: playing[0])
        self.session.command('stop', {})
        self.assertIn('cancel', self.client.calls)

    def test_speech_requires_espeak_before_any_robot_action(self):
        self.client.calls.clear()
        with patch.object(self.session.media, 'speech_available', return_value=False):
            with self.assertRaisesRegex(RobotError, 'eSpeak'):
                self.start([{'op': 'drive', 'left': 20, 'right': 20, 'ms': 100},
                            {'op': 'speech', 'text': 'Bonjour'}])
        self.assertEqual(self.client.calls, [])
