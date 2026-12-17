"""Live gaze decisions, animation ownership and protected handoffs."""
import math
import socket
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw
from pycozmo.anim import PreprocessedClip
from pycozmo.anim_controller import AnimationController
from pycozmo.protocol_encoder import DisplayImage, OutputAudio, AnimHead, AnimLift

from cozmonaute import gaze_decisions, sequences
from cozmonaute.brain import Observation
from cozmonaute.robot import RobotSession, RobotError
from cozmonaute.reactive_face import ReactiveFace
from test_robot import FakeRobot, place


class RegardSessionTests(unittest.TestCase):
    def setUp(self):
        self.s = RobotSession()
        self.s.closed.set()
        self.s.watchdog.join(1)
        self.addCleanup(self.s.close)
        self.c = FakeRobot()
        self.c.robot_status = 0x300
        place(self.c)
        self.c.head_angle = SimpleNamespace(radians=0)
        self.c.lift_position = SimpleNamespace(height=SimpleNamespace(mm=32))
        self.c.serial_number = 1234
        self.c.enable_animations = Mock()
        self.c.enable_camera = Mock()
        self.c.play_anim_ppclip = Mock()
        self.c.anim_controller = AnimationController(self.c)
        self.controller = self.c.anim_controller
        self.controller.enable_animations(True)
        self.controller.enable_procedural_face(True)
        self.controller._get_face_image = lambda: DisplayImage(image=b'background')
        self.controller._played_base = 0
        self.controller.num_audio_frames_played = self.controller.frames_sent - 2
        self.s.client, self.s.phase = self.c, 'connected'
        self.s.camera_enabled = True
        self.now = 100.0
        self.s.state_at = self.now
        self.s.brain.start(self.now)
        self.s.brain.next_idle_at = self.s.brain.next_explore_at = 1e9
        self.moods = {'confiance': 0., 'calme': 0., 'sociabilite': 0., 'envie_de_jouer': 0.}
        self.s.humeurs.values = Mock(side_effect=lambda: dict(self.moods))
        self.s.reactive_face = ReactiveFace(self.c, clock=lambda: self.now)
        self.s._turn_safe = Mock(return_value=True)
        self.s._trigger_lib = Mock(return_value=None)
        self.s._companion_react = Mock()

    def frame(self, at, x=None):
        self.now = self.s.state_at = at
        image = Image.new('RGB', (100, 100))
        if x is not None:
            ImageDraw.Draw(image).rectangle((x, 40, x + 10, 50), fill='white')
        with patch('cozmonaute.robot.time.monotonic', return_value=at):
            self.s._on_image(self.c, image)
        return image

    def faces(self, at, boxes, names=None):
        self.now = self.s.state_at = at
        self.s.vision = SimpleNamespace(closed=SimpleNamespace(set=lambda: None), submit=Mock())
        with patch('cozmonaute.robot.time.monotonic', return_value=at):
            self.s._on_detection(boxes, 100, 100, at, names[0] if names else None, names=names)

    def test_motion_drives_real_reactive_face(self):
        self.frame(100)
        self.frame(100.1, 70)
        self.frame(100.2, 75)
        self.assertEqual(self.s.regard_status['target_kind'], 'motion')
        self.assertGreater(self.s.regard_status['point'][0], .5)
        self.controller._run_frame()
        self.assertTrue(self.s.reactive_face.samples)
        self.assertTrue(any(isinstance(p, DisplayImage) for p in self.c.conn.sent))
        self.frame(100.3, 80)
        self.assertFalse(any(c[0] == 'cancel' for c in self.c.commands))

    def test_motor_discovery_keeps_gaze_motors_out_of_its_way(self):
        self.assertTrue(self.s._gaze_motor_safe(self.c, self.now))
        self.s.learning_mode = 'body'
        self.assertFalse(self.s._gaze_motor_safe(self.c, self.now))
        self.s.learning_mode = None
        self.assertTrue(self.s._gaze_motor_safe(self.c, self.now))

    def test_camera_cadence_and_heavy_diff_outside_session_lock(self):
        original = gaze_decisions.detect_motion
        ownership = []

        def detect(*args):
            ownership.append(self.s.lock._is_owned())
            return original(*args)

        with patch('cozmonaute.gaze_decisions.detect_motion', side_effect=detect) as detector:
            self.frame(100)
            self.frame(100.01, 20)
            self.frame(100.1, 30)
        self.assertEqual(detector.call_count, 2)
        self.assertEqual(ownership, [False, False])

    def test_camera_cadence_tolerates_fifteen_fps_jitter(self):
        with patch('cozmonaute.gaze_decisions.detect_motion', wraps=gaze_decisions.detect_motion) as detector:
            for at in (100, 100.064, 100.134, 100.198, 100.268):
                self.frame(at)
        self.assertEqual(detector.call_count, 5)

    def test_follower_reports_head_then_eyes_and_clears_on_stop(self):
        self.s.face_follow_until = 105
        self.faces(100, [[30, 5, 40, 40]])
        self.assertTrue(any(command[0] == 'head' for command in self.c.commands))
        self.assertEqual(self.s.status()['regard']['follower'], 'head')
        self.faces(100.6, [[30, 30, 40, 40]])
        self.assertEqual(self.s.regard_status['follower'], 'head')
        self.faces(101.1, [[30, 30, 40, 40]])
        self.assertEqual(self.s.regard_status['follower'], 'eyes')
        self.s.command('stop', {})
        self.assertIsNone(self.s.regard_status['follower'])

    def test_follower_reports_actual_body_command_and_expires_to_eyes(self):
        self.s.companion_wheels = True
        target = gaze_decisions.Target('motion:1', 'motion', (.98, .5))
        self.s._gaze_body_movement(self.c, 100, body_deg=8, target=target)
        self.assertTrue(any(command[0] == 'drive' for command in self.c.commands))
        self.assertEqual(self.s.regard_status['follower'], 'body')
        self.s.drive_deadline = 0
        self.faces(100.6, [[30, 30, 40, 40]])
        self.assertEqual(self.s.regard_status['follower'], 'body')
        self.s._gaze_maintenance(101.1)
        self.assertEqual(self.s.regard_status['follower'], 'eyes')
        self.s._clear_gaze()
        self.assertIsNone(self.s.regard_status['follower'])

    def test_blocked_motors_do_not_claim_to_follow(self):
        self.s.companion_wheels = False
        target = gaze_decisions.Target('motion:1', 'motion', (.98, .5))
        self.s._gaze_body_movement(self.c, 100, body_deg=8, target=target)
        self.assertIsNone(self.s.regard_status['follower'])
        self.s.face_follow_until = 105
        self.c.robot_status = 8
        self.faces(100, [[30, 5, 40, 40]])
        self.assertIsNone(self.s.regard_status['follower'])

    def test_simulator_rendered_camera_frames_feed_live_motion_without_udp(self):
        from cozmonaute.simulator.world import World
        from cozmonaute.simulator.render import render
        world = World()
        world.place_robot(0, 0)
        cube = world.add_cube(1, x=220, y=-30)
        for at, y in ((100, -30), (100.1, 0), (100.2, 30)):
            self.now = self.s.state_at = at
            cube.y = y
            with patch('cozmonaute.robot.time.monotonic', return_value=at):
                self.s._on_image(self.c, render(world))
        self.assertEqual(self.s.regard_status['target_kind'], 'motion')
        self.assertIsNotNone(self.s.reactive_face._pending)

    def test_self_motion_lighting_and_old_frames_do_not_create_targets(self):
        self.frame(100)
        self.c.robot_status = 0x8000
        self.frame(100.1, 70)
        self.assertIsNone(self.s.gaze_motion)
        self.assertIsNone(self.s.gaze_previous)
        self.c.robot_status = 0x300
        self.frame(100.2)
        self.frame(100.4, 40)
        self.assertIsNone(self.s.gaze_motion)
        self.frame(100.5, 50)  # First settled frame establishes a new baseline.
        self.assertIsNone(self.s.gaze_motion)
        self.frame(100.6, 60)
        self.assertIsNotNone(self.s.gaze_motion)
        with patch('cozmonaute.robot.time.monotonic', return_value=101):
            self.s._gaze_image(self.c, Image.new('RGB', (100, 100), 'white'), 100.3)
        self.assertEqual(self.s.gaze_frame_at, 100.6)
        self.frame(101, 60)
        self.assertIsNone(self.s.gaze_motion)

    def test_clip_head_and_lift_motion_reset_baseline_and_wait_for_settling(self):
        for moving_flags in (0x100, 0x200):
            with self.subTest(flags=moving_flags):
                self.s._clear_gaze()
                self.c.robot_status = 0x300
                self.frame(100)
                self.c.robot_status = moving_flags
                self.frame(100.1, 70)
                self.frame(100.3, 60)
                self.assertIsNone(self.s.gaze_previous)
                self.assertEqual(self.s.last_auto_move, 0)
                self.c.robot_status = 0x300
                for at, x in ((100.4, 40), (100.6, 30), (100.7, 20)):
                    self.frame(at, x)
                    self.assertIsNone(self.s.gaze_motion)
                self.frame(100.8, 10)
                self.assertIsNotNone(self.s.gaze_motion)

    def test_small_motion_only_moves_gaze_and_brain_motion_keeps_legacy_criterion(self):
        self.frame(100)
        self.frame(100.1, 70)
        self.assertIsNotNone(self.s.gaze_motion)
        self.assertFalse(self.s._brain_observation(self.c, 100.1).motion)
        for at, motion, flags, last_move, expected in (
                (101, .10, 0x300, 0, False),
                (102, .11, 0x100, 0, False),
                (103, .11, 0x300, 102.5, False),
                (104, .11, 0x300, 0, True)):
            self.s.vision = SimpleNamespace(closed=SimpleNamespace(set=lambda: None))
            self.c.robot_status, self.s.last_auto_move = flags, last_move
            with patch('cozmonaute.robot.time.monotonic', return_value=at):
                self.s._on_detection([], 100, 100, at, motion=motion)
            self.assertEqual(self.s._brain_observation(self.c, at).motion, expected)

    def test_slow_face_recognition_keeps_presence_greeting_and_memory_but_not_gaze(self):
        self.s.memoire.open(1234)
        self.s.vision = SimpleNamespace(closed=SimpleNamespace(set=lambda: None))
        self.s.state_at = self.now = 102
        with patch('cozmonaute.robot.time.monotonic', return_value=102):
            self.s._on_detection([[25, 25, 20, 20]], 100, 100, 100, 'Léa', names=['Léa'])
            self.assertTrue(self.s._brain_observation(self.c, 102).face)
            self.s._brain_tick(102)
        self.assertEqual(self.s.people_seen['Léa'], 102)
        self.assertFalse(self.s.gaze_faces)
        self.assertTrue(self.s._companion_react.call_args.args[0].startswith('face_known'))
        self.assertIn('Léa', self.s._labels_in_view(102))
        self.s.memoire.flush()
        self.assertEqual(self.s.memoire.events(kind='visage_vu')[0]['sujet'], 'personne:Léa')
        # The next slow result must compare capture times, not the last arrival.
        with patch('cozmonaute.robot.time.monotonic', return_value=102.2):
            self.s._on_detection([[25, 25, 20, 20]], 100, 100, 100.2, 'Léa', names=['Léa'])
        self.assertEqual(self.s.people_seen['Léa'], 102.2)

    def test_face_follow_and_gaze_handoff_share_one_wheel_arbiter(self):
        self.faces(100, [[85, 40, 10, 10]])
        self.s.face_follow_until = 105
        with patch('cozmonaute.robot.time.monotonic', return_value=100.9):
            self.faces(100.9, [[85, 40, 10, 10]])
            self.frame(100.9)
        self.assertEqual(len([c for c in self.c.commands if c[0] == 'drive']), 1)

    def test_companion_follows_large_face_vertically_even_during_greeting(self):
        self.s.face_follow_until = 105
        for at, busy in ((100, 104), (100.4, 0)):
            self.s.companion_busy_until = busy
            self.c.commands.clear()
            self.faces(at, [[30, 5, 40, 40]])  # Centre y=.25 cannot reach the handoff edge.
            heads = [command for command in self.c.commands if command[0] == 'head']
            self.assertEqual(len(heads), 1)
            self.assertGreater(heads[0][1], 0)
        self.c.commands.clear()
        self.faces(100.8, [[45, 0, 10, 10]])
        self.c.commands.clear()
        self.faces(101.2, [[45, 0, 10, 10]])  # Both paths can request the head here.
        self.assertEqual(len([c for c in self.c.commands if c[0] == 'head']), 1)

    def test_companion_vertical_follow_keeps_legacy_protections(self):
        for cause in ('flags', 'resting', 'telemetry', 'cadence', 'enrolling', 'cube_glance', 'expired'):
            with self.subTest(cause=cause):
                self.s.face_follow_until = 99 if cause == 'expired' else 105
                self.s.brain.state = 'resting' if cause == 'resting' else 'watching'
                self.s.last_auto_move = 99.8 if cause == 'cadence' else 0
                self.s.enrolling = cause == 'enrolling'
                self.s.cube_glance_until = 101 if cause == 'cube_glance' else 0
                self.c.robot_status = 8 if cause == 'flags' else 0x300
                self.s.state_at = 90 if cause == 'telemetry' else 100
                self.s.vision = SimpleNamespace(closed=SimpleNamespace(set=lambda: None), submit=Mock())
                self.c.commands.clear()
                with patch('cozmonaute.robot.time.monotonic', return_value=100):
                    self.s._on_detection([[30, 5, 40, 40]], 100, 100, 100)
                self.assertFalse(any(c[0] == 'head' for c in self.c.commands))

    def test_only_eyes_alternate_people_while_body_follows_best_known(self):
        self.s.face_follow_until = 110
        self.s.presence = {'familiar': {'Léa': {'visits': 10}, 'Tom': {'visits': 1}}}
        boxes, names = [[5, 30, 20, 40], [85, 30, 10, 40]], ['Léa', 'Tom']
        self.faces(100, boxes, names)
        self.assertEqual(self.s.gaze_state.selection.target.name, 'Léa')
        for i in range(1, 33):
            self.faces(100 + i / 10, boxes, names)
        self.s.drive_deadline = 0
        self.faces(103.3, boxes, names)
        self.assertEqual(self.s.gaze_state.selection.target.name, 'Tom')
        drives = [command for command in self.c.commands if command[0] == 'drive']
        self.assertEqual(len(drives), 2)
        self.assertTrue(all(left < 0 < right for _, left, right in drives))

    def test_face_observation_cannot_repeat_body_pulses_after_a_move(self):
        self.s.face_follow_until = 105
        self.faces(100, [[85, 30, 10, 40]])
        self.s.drive_deadline = 0  # The first wheel lease has expired.
        self.frame(100.4)
        self.frame(100.8)
        self.assertEqual(len([c for c in self.c.commands if c[0] == 'drive']), 1)
        self.faces(100.9, [[85, 30, 10, 40]])
        self.assertEqual(len([c for c in self.c.commands if c[0] == 'drive']), 2)

    def test_body_rejects_face_capture_before_head_move_or_too_old(self):
        for captured_at, head_at in ((100, 100.1), (98, 0)):
            with self.subTest(captured_at=captured_at):
                self.s.face_follow_until = 105
                self.s.last_auto_move = head_at
                self.s.face_capture_at = 0
                self.s.state_at = 100.5
                self.s.vision = SimpleNamespace(closed=SimpleNamespace(set=lambda: None), submit=Mock())
                self.c.commands.clear()
                with patch('cozmonaute.robot.time.monotonic', return_value=100.5):
                    self.s._on_detection([[85, 30, 10, 40]], 100, 100, captured_at)
                self.assertFalse(any(c[0] == 'drive' for c in self.c.commands))

    def test_requested_face_follow_cannot_move_wheels_during_gift_or_name_reply(self):
        for owner in ('gift_show', 'gift_wait', 'name_search', 'name_focus'):
            with self.subTest(owner=owner):
                self.s._clear_gaze()
                self.s.face_follow_until = 105
                self.s.gift_lights = {'until': 104, 'cubes': []} if owner == 'gift_show' else None
                self.s.brain.gift_wait_until = 104 if owner == 'gift_wait' else None
                self.s.name_look_until = 104 if owner == 'name_search' else 0
                self.s.name_focus_until = 104 if owner == 'name_focus' else 0
                self.s.companion_busy_until = 104
                self.c.commands.clear()
                self.faces(100, [[70, 40, 20, 20]])
                self.frame(100.1)
                self.assertFalse(any(c[0] == 'drive' for c in self.c.commands))

    def test_expired_name_call_is_cleared_and_a_second_call_is_answered(self):
        self.s.companion_busy_until = 120
        with patch('cozmonaute.robot.time.monotonic', return_value=100):
            self.s.command('called_by_name', {})
        self.s.state_at = 111
        with patch('cozmonaute.robot.time.monotonic', return_value=111):
            self.s._brain_tick(111)
        self.assertIsNone(self.s.name_called_at)
        with patch('cozmonaute.robot.time.monotonic', return_value=111):
            self.s.command('called_by_name', {})
        self.assertEqual(self.s.name_called_at, 111)
        self.s.companion_busy_until = 0
        self.s.state_at = 112
        with patch('cozmonaute.robot.time.monotonic', return_value=112):
            self.s._brain_tick(112)
        self.s._companion_react.assert_called_once_with('called_by_name', self.c, 112)
        self.assertIsNone(self.s.name_called_at)

    def test_name_call_refreshes_even_while_pending(self):
        self.s.companion_busy_until = 120
        for at in (100, 102):
            self.s.state_at = at
            with patch('cozmonaute.robot.time.monotonic', return_value=at):
                self.s.command('called_by_name', {})
            self.assertEqual(self.s.name_called_at, at)

    def test_name_call_wakes_on_charger_then_answers_without_leaving_or_resleeping(self):
        self.c.robot_status = 0x3300
        self.c.enable_procedural_face = Mock()
        self.s.media.lifecycle_clip = Mock(return_value=PreprocessedClip({0: []}))
        self.s.media.lifecycle_audio = Mock(return_value=[])
        self.s.lifecycle = 'asleep'
        self.s.brain.sleep_ready_at = 1
        with patch('cozmonaute.robot.threading.Thread') as worker, \
                patch('cozmonaute.robot.time.monotonic', return_value=100):
            self.s.command('called_by_name', {})
        self.assertEqual(self.s.lifecycle, 'waking')
        self.assertEqual(worker.call_args.kwargs['args'][0], 'wake')
        self.assertEqual(self.s.brain.sleep_ready_at, 100 + self.s.brain.SLEEP_AFTER)
        self.s.state_at = 101
        with patch('cozmonaute.robot.time.monotonic', return_value=101):
            self.s._run_lifecycle(*worker.call_args.kwargs['args'])
            self.assertEqual(self.s.lifecycle, 'awake')
            self.s._brain_tick(101)
        self.s.media.lifecycle_clip.assert_called_once_with('wake')
        self.c.enable_procedural_face.assert_called_with(True)
        self.s._companion_react.assert_called_once_with('called_by_name', self.c, 101)
        self.assertFalse(any(c[0] == 'drive' for c in self.c.commands))

    def test_name_search_and_face_focus_clear_each_others_deadlines(self):
        self.s._answer_name(self.c, 100)
        self.assertGreater(self.s.name_look_until, 100)
        self.faces(102, [[20, 10, 20, 20]], ['Léa'])
        self.s._answer_name(self.c, 102)
        self.assertEqual(self.s.name_look_until, 0)
        self.assertGreater(self.s.name_focus_until, 102)
        self.s.state_at = 104
        self.s._answer_name(self.c, 104)
        self.assertEqual(self.s.name_focus_until, 0)
        self.assertGreater(self.s.name_look_until, 104)

    def test_name_search_eyes_look_left_and_right_despite_empty_camera_frames(self):
        self.s._answer_name(self.c, 100)
        points = []
        for at in (100.1, 100.6):
            self.frame(at)
            pending = self.s.reactive_face._pending
            self.assertIsNotNone(pending)
            points.append(pending[2]['parameters'][0])
            self.assertEqual(pending[2]['parameters'], gaze_decisions.face_parameters(self.s.regard_status['point']))
            with patch('cozmonaute.robot.time.monotonic', return_value=at):
                self.s._gaze_maintenance(at)
        self.assertLess(points[0], 0)
        self.assertGreater(points[1], 0)
        self.assertGreater(len([c for c in self.c.commands if c[0] == 'head']), 1)
        self.assertFalse(any(c[0] == 'drive' for c in self.c.commands))

    def test_faces_rotate_with_longer_familiar_dwell_and_stable_anonymous_ids(self):
        self.s.presence = {'familiar': {'Léa': {'visits': 10}, 'Tom': {'visits': 1}}}
        boxes, names = [[10, 30, 20, 20], [70, 30, 20, 20]], ['Léa', 'Tom']
        self.faces(100, boxes, names)
        self.frame(100)
        self.assertEqual(self.s.gaze_state.selection.target.name, 'Léa')
        for i in range(1, 21):
            self.faces(100 + i / 10, boxes, names)
            self.frame(100 + i / 10)
        self.assertEqual(self.s.gaze_state.selection.target.name, 'Léa')
        for i in range(21, 34):
            self.faces(100 + i / 10, boxes, names)
            self.frame(100 + i / 10)
        self.assertEqual(self.s.gaze_state.selection.target.name, 'Tom')
        for i in range(34, 54):
            self.faces(100 + i / 10, boxes, names)
            self.frame(100 + i / 10)
        self.assertEqual(self.s.gaze_state.selection.target.name, 'Léa')
        self.faces(106, boxes)
        ids = [t.id for t, _ in self.s.gaze_faces]
        self.faces(106.1, boxes[::-1])
        self.assertEqual([t.id for t, _ in self.s.gaze_faces], ids[::-1])

    def test_sustained_motion_starts_following_and_mutes_spontaneous_actions(self):
        self.s._note_object_motion(100)
        self.s._note_object_motion(100.2)
        self.assertEqual(self.s.object_follow_until, 0.)
        self.s._note_object_motion(100.4)
        self.assertEqual(self.s.object_follow_until, 100.4 + self.s.OBJECT_FOLLOW_HOLD_S)
        self.s._companion_react = Mock()
        self.s.brain.step = Mock(return_value=[('react', 'bored'), ('react', 'picked_up')])
        self.now = 101
        self.s._brain_tick(101)
        self.assertEqual([c.args[0] for c in self.s._companion_react.call_args_list], ['picked_up'])
        self.s._companion_react.reset_mock()
        self.now = 120
        self.s._brain_tick(120)
        self.assertEqual([c.args[0] for c in self.s._companion_react.call_args_list], ['bored', 'picked_up'])
        self.s._clear_gaze()
        self.assertEqual(self.s.object_follow_until, 0.)

    def test_following_ends_after_the_longest_session_and_rests(self):
        at = 100.
        for i in range(3):
            self.s._note_object_motion(at + i / 10)
        while at < 100 + self.s.OBJECT_FOLLOW_MAX_S + 1:
            at += 1
            self.s._note_object_motion(at)
        self.assertLessEqual(self.s.object_follow_until, at)
        rest_end = self.s.object_follow_rest_until
        for i in range(3):
            self.s._note_object_motion(rest_end - 1 + i / 10)
        self.assertLessEqual(self.s.object_follow_until, rest_end)
        for i in range(3):
            self.s._note_object_motion(rest_end + i / 10)
        self.assertGreater(self.s.object_follow_until, rest_end)

    def test_pivots_the_same_way_stop_after_a_few_until_a_quiet_spell(self):
        def pivot(at, deg):
            self.now = at
            self.s.state_at = at
            self.s.drive_deadline, self.s.last_auto_move, self.s.gaze_body_at = 0, 0, None
            before = sum(c[0] == 'drive' for c in self.c.commands)
            self.s._gaze_body_movement(self.c, at, deg, gaze_decisions.Target('motion', 'motion', (.01, .5)))
            return sum(c[0] == 'drive' for c in self.c.commands) > before

        limit = self.s.GAZE_BODY_MAX_REPEATS
        self.assertEqual([pivot(100 + 2 * i, 24.) for i in range(limit + 2)], [True] * limit + [False] * 2)
        self.assertTrue(pivot(100 + 2 * (limit + 2), -24.))
        self.assertTrue(pivot(200, 24.))

    def test_low_battery_keeps_tired_eyes_even_without_a_target(self):
        from cozmonaute.sequences import face_params
        self.s.reactive_face = Mock()
        self.s._update_gaze(self.c, 100, 100)
        self.s.reactive_face.set_gaze.assert_not_called()
        for level, since in ((1, 'low_since'), (2, 'critical_since')):
            setattr(self.s.brain.memory, since, 80.)
            self.assertEqual(self.s.brain.tiredness(100), level)
            self.s._update_gaze(self.c, 100, 100)
            expected = gaze_decisions.face_parameters(self.s.TIRED_GAZE, face_params(**self.s.TIRED_FACES[level]))
            self.assertEqual(self.s.reactive_face.set_gaze.call_args.args[0], {'parameters': expected})

    def test_head_then_body_are_bounded_and_keep_wheel_lease(self):
        box = [[85, 0, 10, 10]]
        for at in (100, 100.25, 100.9):
            self.faces(at, box)
            self.frame(at)
            self.assertEqual(self.s.regard_status['follower'],
                             'eyes' if at == 100 else 'head' if at == 100.25 else 'body')
        heads = [c for c in self.c.commands if c[0] == 'head']
        drives = [c for c in self.c.commands if c[0] == 'drive']
        self.assertTrue(heads)
        self.assertTrue(drives)
        self.assertLessEqual(abs(heads[0][1]), math.radians(gaze_decisions.MAX_HEAD_DEG) + .01)
        self.assertLess(self.c.commands.index(heads[0]), self.c.commands.index(drives[0]))
        self.assertAlmostEqual(drives[0][1], -drives[0][2])
        self.assertLessEqual(self.s.drive_deadline - self.now, self.s.GAZE_BODY_LEASE_S)

    def test_handoff_respects_all_movement_owners_and_protections(self):
        cases = ('wheels', 'edge', 'pickup', 'fall', 'charger', 'stale', 'busy', 'game', 'navigation', 'sleep', 'stop')
        for case in cases:
            with self.subTest(case=case):
                self.s._clear_gaze()
                self.s.brain.enabled = True
                self.s.lifecycle = 'awake'
                self.s.companion_wheels = case != 'wheels'
                self.s._turn_safe.return_value = case != 'edge'
                self.c.robot_status = {'pickup': 8, 'fall': 0x20, 'charger': 0x1000}.get(case, 0)
                self.s.companion_busy_until = 999 if case == 'busy' else 0
                self.s.game.state = 'ready' if case == 'game' else 'idle'
                self.s.navigation.state = 'planning' if case == 'navigation' else 'idle'
                self.c.commands.clear()
                for at in (100, 100.9):
                    self.faces(at, [[85, 40, 10, 10]])
                    if case == 'stale':
                        self.s.state_at = at - 10
                    if case == 'sleep':
                        self.s.lifecycle = 'asleep'
                    if case == 'stop':
                        self.s.brain.enabled = False
                    with patch('cozmonaute.robot.time.monotonic', return_value=at):
                        self.s._gaze_image(self.c, Image.new('RGB', (100, 100)), at)
                self.assertFalse(any(c[0] == 'drive' for c in self.c.commands))
        self.s.navigation.state = 'idle'
        self.s.game.state = 'idle'

    def test_audio_is_never_cancelled_or_replaced_by_gaze(self):
        audio = OutputAudio(samples=b'\0' * 744)
        image = DisplayImage(image=b'clip')
        self.controller.queue.put_anim_frame(audio, image, None)
        self.frame(100)
        self.frame(100.1, 70)
        with patch('cozmonaute.reactive_face.procedural_image') as render:
            self.controller._run_frame()
        render.assert_not_called()
        self.assertIn(audio, self.c.conn.sent)
        self.assertIn(image, self.c.conn.sent)
        self.assertFalse(any(c[0] == 'cancel' for c in self.c.commands))

    def test_stop_loss_and_disconnect_clear_gaze_and_restore_hooks(self):
        self.frame(100)
        self.frame(100.1, 70)
        adapter = self.s.reactive_face
        self.s.command('stop', {})
        self.assertIsNone(adapter._pending)
        self.assertIsNone(self.s.regard_status['target_kind'])
        self.frame(100.2, 80)
        self.assertIsNone(adapter._pending)
        self.s._close_connection()
        self.assertFalse(hasattr(self.controller, '_reactive_face'))

    def test_called_name_looks_for_person_or_searches_without_wheels(self):
        for seen in (False, True):
            with self.subTest(seen=seen):
                self.s.brain.start(100)
                self.s.brain.next_idle_at = self.s.brain.next_explore_at = 1e9
                self.c.commands.clear()
                self.s._companion_react.reset_mock()
                if seen:
                    self.faces(100, [[20, 10, 20, 20]], ['Léa'])
                with patch('cozmonaute.robot.time.monotonic', return_value=100):
                    self.s.command('called_by_name', {})
                self.assertIn('visible face' if seen else 'I see no one', self.s.brain.reason)
                self.s._companion_react.assert_called_once_with('called_by_name', self.c, 100)
                self.assertTrue(any(c[0] == 'head' for c in self.c.commands))
                self.assertFalse(any(c[0] == 'drive' for c in self.c.commands))

    def test_repeated_real_taps_are_passed_to_the_pure_brain(self):
        self.c.robot_status = 0x300
        for at in (100, 100.2, 100.4):
            with patch('cozmonaute.robot.time.monotonic', return_value=at):
                self.s._on_poked(self.c.conn, None)
        observation = self.s._brain_observation(self.c, 100.4)
        self.assertEqual(observation.touch_count, 3)
        self.assertIn(('react', 'touch_annoyed'), self.s.brain.step(observation))

    def test_cube_image_centre_is_fresh_candidate_then_expires(self):
        detection = {'observations': [{'match': {'accepted': True, 'name': 'MARKER_LIGHTCUBE1_FRONT'},
                                       'corners_xy': [(60, 40), (80, 40), (80, 60), (60, 60)]}]}
        with patch('cozmonaute.perception.detect_markers', return_value=detection), \
                patch('cozmonaute.perception.sightings', return_value=[]), \
                patch('cozmonaute.robot.time.monotonic', return_value=100):
            self.s._watch_cubes(Image.new('RGB', (100, 100)), (0, 0, 0), 0, False,
                                observed_at=100, client=self.c, generation=self.s.connection_generation)
        self.frame(100.1)
        self.assertEqual(self.s.regard_status['target_kind'], 'cube')
        self.frame(100.7)
        self.assertIsNone(self.s.regard_status['target_kind'])

    def test_stop_during_motion_calculation_discards_the_result(self):
        self.frame(100)
        original = gaze_decisions.detect_motion

        def stop_before_result(*args):
            self.s.command('stop', {})
            return original(*args)

        with patch('cozmonaute.gaze_decisions.detect_motion', side_effect=stop_before_result):
            self.frame(100.1, 70)
        self.assertFalse(self.s.brain.enabled)
        self.assertIsNone(self.s.gaze_previous)
        self.assertIsNone(self.s.reactive_face._pending)

    def test_name_call_waits_for_reaction_and_stop_drops_pending_call(self):
        self.s.companion_busy_until = 101
        with patch('cozmonaute.robot.time.monotonic', return_value=100):
            self.s.command('called_by_name', {})
        self.s._companion_react.assert_not_called()
        self.assertEqual(self.s.name_called_at, 100)
        self.now = self.s.state_at = 101.1
        with patch('cozmonaute.robot.time.monotonic', return_value=101.1):
            self.s._brain_tick(101.1)
        self.s._companion_react.assert_called_once_with('called_by_name', self.c, 101.1)
        self.s.name_called_at = 101.2
        self.s.command('stop', {})
        self.assertIsNone(self.s.name_called_at)

    def test_gift_clip_contains_sound_lights_and_dance_but_no_treads(self):
        from pycozmo.protocol_encoder import AnimBackpackLights
        clip = sequences.animation('rea:cadeau')
        packets = [p for frame in clip.keyframes.values() for p in frame]
        for kind in (OutputAudio, AnimHead, AnimLift, AnimBackpackLights):
            self.assertTrue(any(isinstance(p, kind) for p in packets))
        self.assertFalse(any('Tread' in type(p).__name__ or 'Wheel' in type(p).__name__ for p in packets))
        reply = sequences.animation('rea:reponse')
        self.assertTrue(any(isinstance(p, OutputAudio) for frame in reply.keyframes.values() for p in frame))

    def test_gift_records_only_when_played_and_restores_cube_colour(self):
        self.s.memoire.open(1234)
        self.s.gift_person = 'Léa'
        self.s.cube_connections = {7: {'factory_id': 123, 'type': 'Block_LIGHTCUBE1', 'color': 'blue'}}
        self.moods['calme'] = .8
        self.s.media.speech_available = Mock(return_value=False)
        self.s._build_expression_clip = Mock(return_value=PreprocessedClip({0: [], 2400: []}))
        with patch('cozmonaute.robot.time.monotonic', return_value=100):
            RobotSession._play_companion_clip(self.s, 'rea:cadeau', None, self.s.brain_generation,
                                              self.c, False, 'gift_show')
        self.s.memoire.flush()
        events = self.s.memoire.events(kind='humeur')
        self.assertEqual(events[0]['sujet'], 'personne:Léa')
        self.assertEqual(events[0]['donnees']['spectacle'], 'cadeau')
        self.assertEqual(self.s.cube_connections[7]['color'], 'green')
        self.assertEqual(self.s.brain.gift_wait_until, 114.9)
        self.s._gaze_maintenance(103)
        self.assertEqual(self.s.cube_connections[7]['color'], 'blue')
        self.s.command('stop', {})
        self.c.play_anim_ppclip.reset_mock()
        with patch('cozmonaute.robot.time.monotonic', return_value=103):
            RobotSession._play_companion_clip(self.s, 'rea:cadeau', None, self.s.brain_generation - 1,
                                              self.c, False, 'gift_show')
        self.c.play_anim_ppclip.assert_not_called()

    def test_gift_prepared_before_night_low_calm_pickup_or_edge_is_discarded(self):
        self.s.memoire.open(1234)
        self.s.gift_person = 'Léa'
        self.s.media.speech_available = Mock(return_value=False)
        self.s._build_expression_clip = Mock(return_value=PreprocessedClip({0: []}))
        for cause in ('night', 'calm', 'pickup', 'edge'):
            with self.subTest(cause=cause):
                self.moods['calme'] = 0 if cause == 'calm' else .8
                self.c.robot_status = 8 if cause == 'pickup' else 0
                self.s._turn_safe.return_value = cause != 'edge'
                self.s.day_phase = SimpleNamespace(phase='nuit', quiet_reactions=True) if cause == 'night' else None
                self.s.brain.gift_wait_until = 112
                with patch('cozmonaute.robot.time.monotonic', return_value=100):
                    RobotSession._play_companion_clip(self.s, 'rea:cadeau', None, self.s.brain_generation,
                                                      self.c, False, 'gift_show')
                self.c.play_anim_ppclip.assert_not_called()
                self.assertIsNone(self.s.gift_lights)
                self.assertIsNone(self.s.brain.gift_wait_until)
        self.s.memoire.flush()
        self.assertFalse(self.s.memoire.events(kind='humeur'))

    def test_every_discarded_gift_restores_previous_cooldown_and_clears_wait(self):
        self.moods.update(calme=.8, sociabilite=.9)
        self.s.media.speech_available = Mock(return_value=False)
        changes = {
            'build': {}, 'context': {}, 'asleep': {'lifecycle': 'asleep'},
            'disabled': {}, 'generation': {}, 'client': {},
            'no_telemetry': {'state_at': None}, 'stale': {'state_at': 80},
            'program': {'program': SimpleNamespace(active=True)},
            'game': {'game': SimpleNamespace(active=True)},
            'navigation': {'navigation': SimpleNamespace(active=True)},
            'drive': {'drive_deadline': 102}, 'calm': {},
        }
        for previous in (None, -600):
            for cause, overrides in changes.items():
                with self.subTest(cause=cause, previous=previous):
                    self.s.brain.start(0)
                    self.s.brain.GIFT_CHANCE = 1
                    if previous is not None:
                        self.s.brain.memory.last['gift'] = previous
                    self.s.state_at = 100
                    offer = self.s.brain._gift(Observation(now=100, link_ok=True, people=(('Léa', 8, None),),
                                              mood=self.moods, positive_social_at=99), 100, [])
                    self.assertEqual(offer, [('gift_show', 'Léa')])
                    self.c.play_anim_ppclip.reset_mock()
                    self.moods['calme'] = 0 if cause == 'calm' else .8
                    builder = Mock(side_effect=ValueError('unavailable')) if cause == 'build' else Mock(
                        return_value=PreprocessedClip({0: []}))
                    with patch.multiple(self.s, **({'state_at': 100} | overrides)), \
                            patch.object(self.s, '_build_expression_clip', builder), \
                            patch.object(self.s.brain, 'enabled', cause != 'disabled'), \
                            patch('cozmonaute.robot.time.monotonic', return_value=100):
                        RobotSession._play_companion_clip(self.s, 'rea:cadeau', None,
                            self.s.brain_generation - (cause == 'generation'),
                            object() if cause == 'client' else self.c, False, 'gift_show',
                            game_context=(-1, 'idle') if cause == 'context' else None)
                    self.assertIsNone(self.s.brain.gift_wait_until)
                    self.assertEqual(self.s.brain.memory.last.get('gift'), previous)
                    self.c.play_anim_ppclip.assert_not_called()
                    self.moods['calme'] = .8

    def test_live_brain_gift_action_plays_authored_show_and_records_it(self):
        self.s.memoire.open(1234)
        self.moods.update(calme=.8, sociabilite=.9)
        self.s.media.speech_available = Mock(return_value=False)
        self.s._connect_available_cube = Mock()
        self.s.brain.GIFT_CHANCE = 1.
        self.faces(100, [[30, 30, 20, 20]], ['Léa'])
        self.s.positive_social['Léa'] = 100

        def run_thread(*args, **kwargs):
            return SimpleNamespace(start=lambda: kwargs['target'](*kwargs.get('args', ()), **kwargs.get('kwargs', {})))

        with patch('cozmonaute.robot.time.monotonic', return_value=100), \
                patch('cozmonaute.robot.threading.Thread', side_effect=run_thread):
            self.s._brain_tick(100)  # greet first
            self.s.companion_busy_until = 0
            self.s._companion_react = RobotSession._companion_react.__get__(self.s)
            self.s._brain_tick(100.1)
        self.c.play_anim_ppclip.assert_called_once()
        packets = [p for frame in self.c.play_anim_ppclip.call_args.args[0].keyframes.values() for p in frame]
        self.assertTrue(any(isinstance(p, OutputAudio) for p in packets))
        self.assertTrue(any(isinstance(p, AnimHead) for p in packets))
        self.assertFalse(any(c[0] == 'drive' and c[1] for c in self.c.commands))
        self.s.memoire.flush()
        self.assertTrue(any(event['donnees'].get('spectacle') == 'cadeau'
                            for event in self.s.memoire.events(kind='humeur')))


class SimulatorGazeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.bind(('127.0.0.48', 41068))
        except OSError as exc:
            raise unittest.SkipTest('UDP local indisponible : ' + str(exc))
        # bind() alone succeeds in sandboxes that forbid sending; probe a real datagram round trip.
        from cozmonaute.simulator import loopback_available
        ok, reason = loopback_available()
        if not ok:
            raise unittest.SkipTest('Local UDP unavailable: ' + str(reason))

    def test_camera_motion_reaches_reactive_face_without_driving(self):
        from cozmonaute.protocol_client import ProtocolClient
        from cozmonaute.simulator import SimulatedCozmo, make_session, connect_session, close_session, wait_until
        sim = SimulatedCozmo('127.0.0.48', port=41068, markers=False, cubes=(1,)).start()
        self.addCleanup(sim.stop)

        def factory(**kwargs):
            kwargs['robot_addr'] = (sim.host, sim.port)
            return ProtocolClient(**kwargs)

        session = make_session(client_factory=factory)
        self.addCleanup(close_session, session)
        connect_session(session, sim, wake=False, companion=False)
        sim.place_cube(1, 220, -35)
        with session.lock:
            session.brain.start(time.monotonic())
            session.brain.next_idle_at = session.brain.next_explore_at = float('inf')
            session.companion_wheels = False
            session.client.enable_camera(True)
            session.camera_enabled = True
            session._companion_react = Mock()
            session._cube_watch_tick = Mock()
            session._connect_available_cube = Mock()
            session.humeurs.values = Mock(return_value={'confiance': 0, 'calme': 0,
                                                        'sociabilite': 0, 'envie_de_jouer': 0})
        self.assertTrue(wait_until(lambda: session.raw_image is not None))
        for y in (-20, -5, 10, 25):
            sim.place_cube(1, 220, y)
            if wait_until(lambda: session.regard_status['target_kind'] == 'motion', timeout=.5):
                break
        self.assertEqual(session.regard_status['target_kind'], 'motion')
        self.assertTrue(wait_until(lambda: session.reactive_face is not None and bool(session.reactive_face.samples)))
        self.assertFalse(session.drive_deadline)


if __name__ == '__main__':
    unittest.main()
