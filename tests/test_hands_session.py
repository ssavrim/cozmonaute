"""Live hand pipeline with synthetic landmarks, without installed models."""
import socket
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image

from cozmonaute.brain import CompanionBrain, Observation
from cozmonaute.hand_landmarks import HandObservation
from cozmonaute.robot import (RobotSession, RobotError, PROVISIONAL_HAND_MOVE_MMPS,
                              PROVISIONAL_HAND_MOVE_S)
from cozmonaute import hand_gestures, sign_recognition, colors
from test_hand_gestures import hand as geometry_hand
from test_robot import FakeRobot, place


def hand(shape='fist', at=100., **kwargs):
    value = geometry_hand(shape, at=at, **kwargs)
    return HandObservation(tuple(tuple(p) for p in value.points), value.handedness.lower(),
                           value.score, value.box, at)


class HandSessionTests(unittest.TestCase):
    def setUp(self):
        self.s = RobotSession()
        self.s.closed.set()
        self.s.watchdog.join(1)
        self.addCleanup(self.s.close)
        self.c = FakeRobot()
        place(self.c)
        self.c.robot_status = 0x300
        self.c.head_angle = SimpleNamespace(radians=0.)
        self.c.enable_camera = Mock()
        self.c.set_lift_height = Mock()
        self.c.move_lift = Mock()
        self.c.accel = SimpleNamespace(x=0., y=0., z=9810.)
        self.c.gyro = SimpleNamespace(x=0., y=0., z=0.)
        self.s.client, self.s.phase = self.c, 'connected'
        self.now = self.s.state_at = 100.
        self.s.motion.clock = lambda: self.now
        self.s.camera_enabled = True
        self.s.brain.start(self.now)
        self.s.brain.next_idle_at = self.s.brain.next_explore_at = 1e9
        self.s.memoire.open(1234)
        self.s.faces, self.s.face_count = [[40, 10, 20, 20]], 1
        self.s.face_width, self.s.hand_image_height = 100, 100
        self.s.face_name = 'Alice'
        self.s.last_face_seen_at = self.s.face_time = self.now
        self.s.hand_detector = SimpleNamespace(available=True, reason=None, skipped=False, detect=Mock())
        self.s.mains_status['disponible'] = True
        self.s._companion_react = Mock()
        self.s._turn_safe = Mock(return_value=True)
        self.s.humeurs.values = Mock(return_value={'confiance': .5, 'calme': .5, 'sociabilite': 0., 'envie_de_jouer': 0.})

    def inject(self, hands, at=None, rgb=None):
        if at is not None:
            self.now = at
        self.s.state_at = self.s.last_face_seen_at = self.s.face_time = self.now
        with patch('cozmonaute.robot.time.monotonic', return_value=self.now):
            self.s._process_hand_frame(self.c, hands, self.now, self.s._hand_token(), rgb)

    def tick(self):
        with patch('cozmonaute.robot.time.monotonic', return_value=self.now):
            self.s._brain_tick(self.now)

    def command(self, command_name, **data):
        with patch('cozmonaute.robot.time.monotonic', return_value=self.now):
            return self.s.command(command_name, data)

    def enroll_gesture(self, label='ici', action='viens', shape='v'):
        model = hand_gestures.GestureClassifier()
        model.enroll(label, [[hand(shape, at=100 + i * .01)] for i in range(3)], consent=True)
        self.s.hand_templates[('personne:Alice', 'gesture', label)] = dict(
            owner='personne:Alice', kind='gesture', label=label, action=action, landmarks=model.to_dict())

    def test_status_preserves_template_kind_and_colour_owner_confidence(self):
        for owner in ('personne:Alice', 'personne:Léa'):
            for kind in ('gesture', 'sign'):
                self.s.hand_templates[(owner, kind, 'A')] = dict(
                    owner=owner, kind=kind, label='A', action='recognize')
            book = colors.ColourVocabulary()
            sample = colors.sample_region(np.full((32, 32, 3), (220, 30, 30), dtype=np.uint8))
            book.learn('rouge', [sample] * (1 if owner == 'personne:Alice' else 3))
            self.s.colour_books[owner] = book
        status = self.s._hands_status(self.now)
        rows = status['gestes'] + status['signes']
        self.assertEqual({(r['personne'], r['type'], r['nom']) for r in rows},
                         set(self.s.hand_templates))
        self.assertEqual(status['couleurs'], [
            {'personne': owner, 'nom': 'rouge', 'confiance': book.confidence('rouge')}
            for owner, book in sorted(self.s.colour_books.items())])
        self.assertGreater(status['couleurs'][1]['confiance'], status['couleurs'][0]['confiance'])
        self.command('colour_delete', person='Léa', label='rouge')
        self.assertEqual(self.s.colour_books['personne:Alice'].names, ('rouge',))
        self.assertEqual(len(self.s._hands_status(self.now)['couleurs']), 1)

    def test_worker_is_single_bounded_and_off_robot_lock(self):
        entered, release = threading.Event(), threading.Event()
        ownership = []

        def detect(image, at):
            ownership.append(self.s.lock._is_owned())
            self.assertEqual(image.shape, (100, 100, 3))
            entered.set()
            release.wait(2)
            return (hand('fist', at=at),)

        self.s.hand_detector.detect.side_effect = detect
        with patch('cozmonaute.robot.time.monotonic', return_value=100.):
            self.s._hands_image(self.c, Image.new('RGB', (100, 100)), 100.)
            self.assertTrue(entered.wait(1))
            worker = self.s.hand_worker
            self.s._hands_image(self.c, Image.new('RGB', (100, 100)), 100.4)
            self.assertIs(self.s.hand_worker, worker)
            release.set()
            worker.join(2)
            self.s._hands_image(self.c, Image.new('RGB', (100, 100)), 100.01)
        self.assertEqual(ownership, [False])
        self.assertEqual(self.s.mains_status['mains_vues'], 1)
        self.c.enable_camera.assert_called_once_with(True, color=True)

    def test_no_hand_work_without_presence_or_during_docking_sleep_or_camera_off(self):
        self.s.last_face_seen_at = 0
        with patch('cozmonaute.robot.time.monotonic', return_value=100.):
            self.s._hands_image(self.c, Image.new('RGB', (100, 100)), 100.)
        self.assertIsNone(self.s.hand_worker)
        self.s.last_face_seen_at = 100.
        for attr, value in (('docking', {}), ('fw_dock', {}), ('lifecycle', 'asleep'), ('camera_enabled', False)):
            original = getattr(self.s, attr)
            setattr(self.s, attr, value)
            self.s._hands_image(self.c, Image.new('RGB', (100, 100)), 100.)
            self.assertIsNone(self.s.hand_worker)
            setattr(self.s, attr, original)

    def test_unavailable_detector_is_honest_and_has_no_actions(self):
        self.s.hand_detector = None
        self.s.hand_detector_factory = lambda: SimpleNamespace(available=False, reason='Modèles absents')
        with patch('cozmonaute.robot.time.monotonic', return_value=100.):
            self.s._hands_image(self.c, Image.new('RGB', (100, 100)), 100.)
            self.s.hand_worker.join(2)
        self.assertFalse(self.s.mains_status['disponible'])
        self.assertEqual(self.s.mains_status['raison'], 'Modèles absents')
        self.assertEqual(self.s._hand_brain_inputs(100), {})
        self.assertFalse(self.s._hand_move(self.c, 100., 'viens'))

    def test_late_result_after_stop_is_discarded(self):
        token = self.s._hand_token()
        self.command('stop')
        with patch('cozmonaute.robot.time.monotonic', return_value=100.):
            self.s._process_hand_frame(self.c, (hand(),), 100., token)
        self.assertFalse(self.s.brain.enabled)
        self.assertFalse(self.s.companion_wanted)
        self.assertEqual(self.s.hand_seen, ())
        self.command('sign_confirm', yes=True)
        self.assertFalse(self.s.brain.enabled)

    def test_builtin_raised_palm_and_learned_stop_use_stop_button(self):
        self.s.stop_callback = Mock()
        self.s.drive_deadline = 102.
        for at in (100., 100.34, 100.68, 101.02):
            self.inject((hand('open_palm', at=at, center=(.5, .35), scale=.05),), at)
            if at < 101.:
                self.assertTrue(self.s.brain.enabled)
        self.assertFalse(self.s.brain.enabled)
        self.assertIn(('stop',), self.c.commands)
        self.s.planner_stop_thread.join(1.)
        self.assertFalse(self.s.planner_stop_thread.is_alive())
        self.s.stop_callback.assert_called_once_with()
        self.s.brain.start(101.02)
        self.enroll_gesture('assez', 'stop')
        self.inject((hand('v', at=101.1),), 101.1)
        self.assertFalse(self.s.brain.enabled)
        self.assertFalse(self.s.companion_wanted)
        self.s.planner_stop_thread.join(1.)
        self.assertFalse(self.s.planner_stop_thread.is_alive())
        self.assertEqual(self.s.stop_callback.call_count, 2)

    def test_secondary_hand_stop_wins_over_primary_approach(self):
        self.enroll_gesture()
        for at in (100., 100.34, 100.68, 101.02):
            self.inject((hand('v', at=at, score=.99),
                         hand('open_palm', at=at, center=(.5, .3), scale=.05,
                              side='Left', score=.8)), at)
        self.assertFalse(self.s.brain.enabled)
        self.assertIn(('stop',), self.c.commands)

    def test_single_palm_and_moving_open_hand_sign_never_stop(self):
        for at, x in ((100., .35), (100.34, .40), (100.68, .45), (101.02, .50), (101.36, .55)):
            self.inject((hand('open_palm', at=at, center=(x, .35), scale=.05),), at)
            self.assertTrue(self.s.brain.enabled)
        self.assertNotIn(('stop',), self.c.commands)

    def test_raised_palm_during_enrollment_is_not_builtin_stop(self):
        for command in ('gesture_enroll_start', 'sign_enroll_start'):
            self.command(command, name='salut', consent=True)
            for offset in (0., .34, .68, 1.02):
                at = self.now + .34
                self.inject((hand('open_palm', at=at, center=(.5, .35), scale=.05),), at)
                self.assertTrue(self.s.brain.enabled)
                self.assertIsNotNone(self.s.hand_enrollment)
        self.assertNotIn(('stop',), self.c.commands)

    def test_learned_approach_small_and_disappearance_stops_it(self):
        self.enroll_gesture()
        self.inject((hand('v'),))
        self.inject((hand('v', at=100.34),), 100.34)
        self.tick()
        self.assertIn(('drive', 20., 20.), self.c.commands)
        self.assertLessEqual(self.s.drive_deadline - self.now, PROVISIONAL_HAND_MOVE_S + 1e-9)
        self.assertLessEqual(PROVISIONAL_HAND_MOVE_MMPS * PROVISIONAL_HAND_MOVE_S, 30.)
        self.inject((), 100.5)
        self.assertEqual(self.s.drive_deadline, 0)
        self.assertEqual(self.c.commands[-1], ('drive', 0, 0))

    def test_motion_guards_and_turn_bounds(self):
        self.inject((hand(),))
        for flags in (0x8, 0x20, 0x40, 0x1000, 0x2000, 0x4000):
            self.c.robot_status = flags
            self.assertFalse(self.s._hand_move(self.c, 100., 'viens'))
        self.c.robot_status = 0x300
        self.s.companion_wheels = False
        self.assertFalse(self.s._hand_move(self.c, 100., 'tourne'))
        self.s.companion_wheels = True
        self.s._turn_safe.return_value = False
        self.assertFalse(self.s._hand_move(self.c, 100., 'tourne'))
        self.s._turn_safe.return_value = True
        self.assertTrue(self.s._hand_move(self.c, 100., 'tourne'))
        self.assertIn(('drive', -20., 20.), self.c.commands)
        self.assertAlmostEqual(self.s.drive_deadline, 100.3)
        self.s._hands_maintenance(101.)
        self.assertEqual(self.s.drive_deadline, 0)

    def test_curious_offer_habituation_and_wary_retreat(self):
        for at, scale in ((100., .05), (100.34, .065)):
            self.inject((hand('open_palm', at=at, center=(.5, .8), scale=scale),), at)
        self.assertEqual(self.s.hand_events.get('hand_approach'), 'curious')
        self.tick()
        self.assertIn(('drive', 20., 20.), self.c.commands)
        self.c.set_lift_height.assert_called_with(60., max_speed=.5)
        self.s.memoire.flush()
        self.assertEqual(self.s.memoire.facts('personne:Alice')[0]['valeur'], 1)
        self.s._backup_room = Mock(return_value=12.)
        self.s._hand_offer(self.c, 100.34, 'wary')
        self.assertIn(('drive', -20., -20.), self.c.commands)
        self.inject((), 100.5)
        self.c.move_lift.assert_called_with(0.)

    def test_high_five_offer_contact_and_timeout(self):
        for at in (100., 100.34, 100.68, 101.02):
            self.inject((hand(at=at, center=(.5, .84)),), at)
        self.assertTrue(self.s.hand_events.get('high_five_ready'))
        self.tick()
        self.assertIsNotNone(self.s.high_five)
        self.s.state_at = 102.
        self.c.accel.z = 11000.
        self.c.gyro.x = .12
        with patch('cozmonaute.robot.time.monotonic', return_value=102.):
            self.assertTrue(self.s._high_five_contact(self.c, 102., 0x300, 0.))
        self.assertIsNone(self.s.high_five)
        self.s._companion_react.assert_called_with('high_five_happy', self.c, 102.)
        self.s.hand_seen_at = 102.
        self.s._start_high_five(self.c, 102.)
        self.s.state_at = 107.
        self.s._hands_maintenance(107.)
        self.assertIsNone(self.s.high_five)
        self.s._companion_react.assert_called_with('high_five_timeout', self.c, 107.)

    def test_signing_interrupts_busy_wheels_and_frames_head(self):
        self.s.companion_busy_until = 110.
        for at, x in ((100., .35), (100.34, .45), (100.68, .55), (101.02, .45)):
            self.inject((hand('index_up', at=at, center=(x, .45)),), at)
        self.assertTrue(self.s.hand_events.get('signing_noticed'))
        self.s.drive_deadline = 102.
        self.c.robot_status |= 0x40
        self.tick()
        self.assertEqual(self.s.drive_deadline, 0)
        self.assertTrue(self.s.mains_status['attention'])
        self.assertTrue(any(command[0] == 'head' for command in self.c.commands))

    def test_addressed_candidate_pauses_already_moving_wheels_before_sign_confirmation(self):
        place(self.c, left=20., right=20.)
        self.c.robot_status |= 0x8000
        self.s.drive_deadline = 102.
        self.c.drive_wheels(20., 20.)
        self.inject((hand('index_up', center=(.35, .45)),))
        self.assertTrue(self.s.hand_events.get('signing_candidate'))
        self.tick()
        self.assertEqual(self.c.commands[-1], ('drive', 0, 0))
        self.assertEqual(self.s.drive_deadline, 0.)
        self.assertFalse(self.s.mains_status['attention'])
        self.assertFalse(any(command[0] == 'head' for command in self.c.commands))
        self.assertFalse(self.s._gaze_motor_safe(self.c, 100.))
        place(self.c)
        self.c.robot_status &= ~0x8000
        for at, x in ((100.34, .35), (100.68, .45), (101.02, .55), (101.36, .45)):
            self.inject((hand('index_up', at=at, center=(x, .45)),), at)
            self.tick()
        self.assertTrue(self.s.mains_status['attention'])
        self.assertTrue(any(command[0] == 'head' for command in self.c.commands))
        self.assertFalse(any(cmd[0] == 'drive' and cmd[1:] != (0, 0) for cmd in self.c.commands[1:]))

    def test_unconfirmed_candidate_pause_expires_and_stop_clears_it(self):
        self.s._sign_pause(self.c, 100.)
        self.assertGreater(self.s.sign_pause_until, 100.)
        self.s.state_at = 102.
        self.s._hands_maintenance(102.)
        self.assertEqual(self.s.sign_pause_until, 0.)
        self.now = self.s.state_at = 103.
        self.s._sign_pause(self.c, 103.)
        self.command('stop')
        self.assertEqual(self.s.sign_pause_until, 0.)
        self.assertFalse(self.s.brain.enabled)

    def test_hand_moves_and_lift_are_refused_during_an_active_game(self):
        self.inject((hand(),))
        self.s.game.start(7, 100.)
        for action in ('viens', 'tourne'):
            self.assertFalse(self.s._hand_move(self.c, 100., action))
        self.s._hand_offer(self.c, 100., 'curious')
        self.s._start_high_five(self.c, 100.)
        self.s._sign_action(self.c, 100., 'VIENS')
        self.assertTrue(self.s.game.active)
        self.assertIsNone(self.s.high_five)
        self.c.set_lift_height.assert_not_called()
        self.assertFalse(any(cmd[0] in ('head', 'drive') for cmd in self.c.commands))

    def test_hand_owners_exclude_gaze_face_follow_and_cube_glances(self):
        self.assertTrue(self.s._gaze_motor_safe(self.c, 100.))
        owners = (('hand_enrollment', {'kind': 'gesture'}), ('colour_pending', {'name': 'rouge'}),
                  ('high_five', {'until': 104.}), ('hand_move_until', 101.), ('hand_lift_until', 101.))
        for attr, owner in owners:
            with self.subTest(owner=attr):
                original = getattr(self.s, attr)
                setattr(self.s, attr, owner)
                self.s.face_follow_until = 110.
                self.s.face_capture_at = 100.
                self.s.faces = [[70, 0, 20, 20]]
                self.s.cube_glance_next = 0.
                self.c.head_angle.radians = .4
                self.s.raw_image = Image.new('L', (100, 100))
                self.c.commands.clear()
                with patch('cozmonaute.robot.time.monotonic', return_value=100.):
                    self.assertFalse(self.s._gaze_motor_safe(self.c, 100.))
                    self.s._gaze_body_movement(self.c, 100.)
                    self.s._follow_face_with_body(self.c, .3, 100.)
                    self.s._on_detection([[70, 0, 20, 20]], 100, 100, 100., 'Alice')
                    self.s._cube_watch_tick(100.)
                self.assertFalse(any(cmd[0] in ('head', 'drive') for cmd in self.c.commands))
                setattr(self.s, attr, original)

    def test_signs_with_no_action_only_log_and_preserve_game_and_motion(self):
        self.s.game.start(7, 100.)
        self.s.drive_deadline = 101.
        generation = self.s.brain_generation
        with patch.object(self.s, '_event') as event:
            for action in ('recognize', 'OUI', 'NON', 'ENCORE'):
                self.s._sign_action(self.c, 100., action)
            self.assertEqual(event.call_count, 4)
        self.assertTrue(self.s.game.active)
        self.assertEqual(self.s.drive_deadline, 101.)
        self.assertEqual(self.s.brain_generation, generation)
        self.assertEqual(self.c.commands, [])
        self.s._companion_react.assert_not_called()

    def test_low_hand_offers_do_not_request_sign_attention(self):
        for shape in ('open_palm', 'fist'):
            start = 100. if shape == 'open_palm' else 102.
            for offset, x in ((0., .35), (.34, .45), (.68, .55), (1.02, .45)):
                at = start + offset
                self.inject((hand(shape, at=at, center=(x, .84), scale=.05),), at)
                self.assertNotIn('signing_noticed', self.s.hand_events)
            self.assertTrue(self.s.sign_segmenter.signing_active)

    def test_moving_robot_does_not_pause_for_a_low_offer_or_unaddressed_hand(self):
        self.s.drive_deadline = 102.
        self.c.robot_status |= 0x8000
        for shape in ('open_palm', 'fist'):
            self.inject((hand(shape, at=self.now + .34, center=(.5, .84), scale=.05),), self.now + .34)
            self.assertNotIn('signing_candidate', self.s.hand_events)
        self.s.faces = []
        self.s.face_count = 0
        self.inject((hand('index_up', at=self.now + .34, center=(.5, .4)),), self.now + .34)
        self.assertNotIn('signing_candidate', self.s.hand_events)
        self.assertEqual(self.s.drive_deadline, 102.)
        self.assertEqual(self.c.commands, [])

    def test_first_frame_and_motionless_hand_do_not_imply_signing(self):
        for at in (100., 100.34, 100.68, 101.02, 101.36):
            self.inject((hand('index_up', at=at),), at)
            self.assertNotIn('signing_noticed', self.s.hand_events)
            self.tick()
            self.assertFalse(self.s.mains_status['attention'])

    def test_motion_while_camera_moves_or_not_addressed_is_not_signing(self):
        for moving in (True, False):
            self.s.drive_deadline = 105. if moving else 0.
            self.s.face_count = 1 if moving else 2
            for offset, x in ((0., .35), (.34, .45), (.68, .55), (1.02, .45)):
                at = (100. if moving else 102.) + offset
                self.inject((hand('index_up', at=at, center=(x, .45)),), at)
                self.assertNotIn('signing_noticed', self.s.hand_events)

    def test_uncertain_sign_requires_confirmation_and_stop_never_restarts(self):
        rows = [dict(kind='sign', label='jeu', action='JOUER')]
        self.s._receive_sign(sign_recognition.SignResult(None, 'jeu', 'uncertain', .6, .1), rows, 100.)
        self.assertEqual(self.s.mains_status['confirmation'], 'Did you sign JEU?')
        self.s._companion_react.assert_not_called()
        self.command('sign_confirm', yes=False)
        self.s._companion_react.assert_not_called()
        self.s._receive_sign(sign_recognition.SignResult(None, 'jeu', 'uncertain', .6, .1), rows, 100.)
        self.command('sign_confirm', yes=True)
        self.s._companion_react.assert_called_with('sign_play', self.c, 100.)
        self.s._receive_sign(sign_recognition.SignResult('fini', 'fini', 'accepted', 1., 1.),
                            [dict(kind='sign', label='fini', action='FINI')], 100.)
        self.assertFalse(self.s.brain.enabled)
        self.s.sign_pending = dict(label='jeu', action='JOUER', until=110.)
        self.command('sign_confirm', yes=True)
        self.assertFalse(self.s.brain.enabled)

    def test_learned_sign_runs_from_live_landmarks_and_rejects_other_owner(self):
        demo = [sign_recognition.SignFrame((hand('v', at=i * .34),), (.4, .1, .6, .3), True, i * .34)
                for i in range(3)]
        model = sign_recognition.SignClassifier()
        model.enroll('salut', [demo, demo, demo], consent=True)
        self.s.hand_templates[('personne:Alice', 'sign', 'salut')] = dict(
            owner='personne:Alice', kind='sign', label='salut', action='BONJOUR', landmarks=model.to_dict())
        for at in (100., 100.34, 100.68):
            self.inject((hand('v', at=at),), at)
        self.assertEqual(self.s.mains_status['dernier_signe'], 'salut')
        self.assertEqual(self.s.hand_events.get('sign'), 'BONJOUR')
        self.tick()
        self.s._companion_react.assert_called_with('sign_greet', self.c, 100.68)
        self.s.hand_events.clear()
        self.s.face_name = 'Bob'
        self.s._companion_react.reset_mock()
        for at in (102., 102.34, 102.68):
            self.inject((hand('v', at=at),), at)
        self.assertNotIn('sign', self.s.hand_events)

    def test_sign_sleep_uses_existing_lifecycle_and_answers_pending_question(self):
        self.s._sign_action(self.c, 100., 'JOUER')
        self.assertEqual(self.s.sign_question, 'jouer')
        self.s._sign_action(self.c, 100., 'OUI')
        self.assertIsNone(self.s.sign_question)
        self.s._companion_react.assert_called_with('sign_yes', self.c, 100.)
        with patch.object(self.s, '_start_lifecycle') as lifecycle:
            self.s._sign_action(self.c, 100., 'DORMIR')
            lifecycle.assert_called_once_with('sleep', self.c)

    def test_enrollment_consent_demonstrations_and_deletion(self):
        for action in ('gesture_enroll_start', 'gesture_enroll_sample', 'gesture_enroll_finish', 'sign_enroll_start', 'colour_learn'):
            with self.assertRaisesRegex(ValueError, 'consent'):
                self.command(action, name='ici')
        self.command('gesture_enroll_start', name='ici', action='viens', consent=True)
        for demo in range(3):
            self.inject((hand('v', at=100 + demo * .34),), 100 + demo * .34)
            self.command('gesture_enroll_sample', name='ici', consent=True)
        self.command('gesture_enroll_finish', name='ici', consent=True)
        self.assertIn(('personne:Alice', 'gesture', 'ici'), self.s.hand_templates)
        self.s.memoire.flush()
        self.assertEqual(len(self.s.memoire.hand_templates()), 1)
        self.command('gesture_delete', name='ici')
        self.s.memoire.flush()
        self.assertEqual(self.s.memoire.hand_templates(), [])

    def test_sign_enrollment_requires_fresh_self_check(self):
        self.command('sign_enroll_start', name='bonjour', action='BONJOUR', consent=True)
        at = 100.
        for demo in range(3):
            for i in range(3):
                self.inject((hand('v', at=at),), at)
                at += .34
            self.command('sign_enroll_sample', name='bonjour', consent=True)
        with self.assertRaisesRegex(ValueError, 'self-check'):
            self.command('sign_enroll_finish', name='bonjour', consent=True)
        for i in range(3):
            self.inject((hand('v', at=at),), at)
            at += .34
        self.command('sign_enroll_sample', name='bonjour', self_check=True, consent=True)
        self.command('sign_enroll_finish', name='bonjour', consent=True)
        self.assertIn(('personne:Alice', 'sign', 'bonjour'), self.s.hand_templates)

    def test_fingerspelling_and_letter_templates_are_gone(self):
        with self.assertRaises((ValueError, RobotError)):
            self.command('fingerspell', enabled=True)
        with self.assertRaises(ValueError):
            self.s.memoire.save_hand_template('letter', 'V', 'personne:Alice', 'recognize',
                                              {'version': 1, 'kind': 'letters', 'classifier': {}}, consent=True)

    def test_colour_teaching_and_recognition_cooldown(self):
        red = np.full((100, 100, 3), (210, 30, 30), dtype=np.uint8)
        self.command('colour_learn', name='rouge', consent=True)
        self.inject((hand(),), rgb=red)
        self.assertIn('rouge', self.s.colour_books['personne:Alice'].names)
        self.s.memoire.flush()
        self.assertEqual(len(self.s.memoire.colour_vocabularies()), 1)
        white = np.full((100, 100, 3), 220, dtype=np.uint8)
        self.inject((hand(at=110.),), 110., rgb=white)
        self.s.face_name = None  # A colour vocabulary is useful to everyone, without biometric recognition.
        self.inject((hand(at=131.),), 131., rgb=red)
        self.assertEqual(self.s.hand_events.get('colour_found'), 'rouge')
        self.s.hand_events.clear()
        self.inject((hand(at=134.),), 134., rgb=red)
        self.assertNotIn('colour_found', self.s.hand_events)
        self.command('colour_delete', name='rouge', person='Alice')
        self.assertEqual(self.s.colour_books['personne:Alice'].names, ())

    def test_colour_names_are_validated_synchronously_and_normalised_for_deletion(self):
        for action in ('colour_learn', 'colour_delete'):
            with self.subTest(action=action), self.assertRaisesRegex(ValueError, 'Invalid color name'):
                self.command(action, name='rouge123!', consent=True)
            self.assertIsNone(self.s.colour_pending)
            self.assertTrue(self.s.mains_status['disponible'])
        for taught, deleted, rgb, canonical in (
                ('Rouge', ' ROUGE ', (210, 30, 30), 'rouge'),
                ('noire', 'Noire', (5, 5, 5), 'noir')):
            with self.subTest(name=taught):
                self.command('colour_learn', name=taught, consent=True)
                self.assertEqual(self.s.colour_pending['name'], canonical)
                self.inject((), rgb=np.full((100, 100, 3), rgb, dtype=np.uint8))
                self.assertIn(canonical, self.s.colour_books['personne:Alice'].names)
                self.command('colour_delete', name=deleted)
                self.assertEqual(self.s.colour_books['personne:Alice'].names, ())
                self.s.memoire.flush()
                self.assertEqual(self.s.memoire.colour_vocabularies(), [])

    def test_new_reactions_have_journal_labels(self):
        from cozmonaute.reactions import REACTIONS
        from cozmonaute.robot import SITUATION_LABELS
        for name in REACTIONS:
            if name.startswith(('hand_', 'high_five_', 'sign_')) or name == 'colour_found':
                with self.subTest(reaction=name):
                    self.assertIn(name, SITUATION_LABELS)
                    self.assertNotIn('_', SITUATION_LABELS[name])

    def test_colour_camera_rate_is_exposed_and_slow_mode_falls_back(self):
        self.s.camera_colour, self.s.camera_colour_since = True, 90.
        self.s.camera_frames.extend((95., 96., 97., 98., 99.))
        self.s._hands_image(self.c, Image.new('RGB', (100, 100)), 100.)
        self.assertTrue(self.s.camera_colour_failed)
        self.assertFalse(self.s.camera_colour)
        self.assertFalse(self.s.mains_status['disponible'])
        self.c.enable_camera.assert_called_with(True)

    def test_stop_callback_is_registered_by_transport_without_opening_socket(self):
        from cozmonaute.__main__ import make_handler
        planner = SimpleNamespace(cancel=Mock())
        make_handler(self.s, planner=planner, settings=Mock())
        self.command('stop')
        planner.cancel.assert_called_once_with()
        self.assertFalse(self.s.brain.enabled)

    def test_hand_stop_does_not_deadlock_with_planner_entering_session(self):
        planner_lock = threading.Lock()
        entered, proceed = threading.Event(), threading.Event()

        def late_plan():
            with planner_lock:
                entered.set()
                proceed.wait(2.)
                with self.s.lock:
                    self.c.drive_wheels(20., 20.)

        def cancel():
            with planner_lock:
                pass

        self.s.stop_callback = cancel
        plan = threading.Thread(target=late_plan)
        plan.start()
        self.assertTrue(entered.wait(1.))
        with self.s.lock:
            self.command('stop')
            self.assertIn(('stop',), self.c.commands)
            self.assertFalse(self.s.brain.enabled)
            proceed.set()
        plan.join(1.)
        self.s.planner_stop_thread.join(1.)
        self.assertFalse(plan.is_alive())
        self.assertFalse(self.s.planner_stop_thread.is_alive())
        self.assertEqual(self.c.commands[-1], ('stop',))

    def test_accepted_sign_stop_wins_during_owned_lift_lease(self):
        self.inject((hand(),))
        self.s.hand_lift_until = 101.5
        self.s.hand_templates[('personne:Alice', 'sign', 'fini')] = dict(
            owner='personne:Alice', kind='sign', label='fini', action='FINI', landmarks={'templates': {}})
        result = sign_recognition.SignResult('fini', 'fini', 'accepted', 1., 1.)
        with patch.object(self.s.sign_segmenter, 'update', return_value=(Mock(),)), \
                patch.object(sign_recognition.SignClassifier, 'from_dict', return_value=SimpleNamespace(recognize=lambda burst: result)):
            self.inject((hand(at=100.34),), 100.34)
        self.assertFalse(self.s.brain.enabled)
        self.assertFalse(self.s.companion_wanted)
        self.assertEqual(self.s.hand_lift_until, 0.)
        self.assertIn(('stop',), self.c.commands)

    def test_one_frame_cannot_queue_competing_actions_on_later_ticks(self):
        self.inject((hand(),))
        state = hand_gestures.GestureState(approaching=True, high_five_event=True)
        with patch.object(self.s.hand_tracker, 'update', return_value=state):
            self.inject((hand(at=100.34),), 100.34)
        self.assertEqual(self.s.hand_events, {'high_five_ready': True})
        self.tick()
        self.assertIsNotNone(self.s.high_five)
        self.assertEqual(self.s.hand_events, {})
        self.s.hand_events['signing_noticed'] = True
        for at in (100.44, 100.54, 100.64):
            self.now = at
            self.tick()
        self.assertFalse(self.s.mains_status['attention'])
        with patch.object(self.s.hand_tracker, 'update', return_value=state):
            self.inject((hand(at=100.68),), 100.68)
        self.assertEqual(self.s.hand_events, {})
        self.s._finish_high_five(self.c, self.now, happy=False)
        self.tick()
        self.assertFalse(self.s.mains_status['attention'])
        self.assertFalse(any(cmd[0] == 'drive' and cmd[1:] != (0, 0) for cmd in self.c.commands))

    def test_fast_hand_cancels_owned_move_and_lift(self):
        self.inject((hand(),))
        self.s._hand_offer(self.c, 100., 'curious')
        self.assertGreater(self.s.hand_move_until, 100.)
        self.inject((hand(at=100.1, center=(.9, .7)),), 100.1)
        self.assertEqual(self.s.hand_move_until, 0.)
        self.assertEqual(self.s.hand_lift_until, 0.)
        self.c.move_lift.assert_called_with(0.)
        self.c.set_lift_height.assert_called_with(32., max_speed=.5)
        self.assertEqual(self.s.hand_events, {})

    def test_lift_returns_to_rest_after_offer_expiration_or_hand_loss(self):
        for start, ending in ((100., 'expiry'), (103., 'loss')):
            with self.subTest(ending=ending):
                self.s.last_auto_move = 0.
                self.inject((hand(at=start),), start)
                self.s._hand_offer(self.c, start, 'curious')
                self.c.set_lift_height.reset_mock()
                if ending == 'expiry':
                    self.s.state_at = self.s.hand_seen_at = start + 1.5
                    with patch('cozmonaute.robot.time.monotonic', return_value=start + 1.5):
                        self.s._hands_maintenance(start + 1.5)
                else:
                    self.inject((), start + .34)
                self.c.set_lift_height.assert_called_once_with(32., max_speed=.5)
                self.assertFalse(self.s.hand_rest_pending)

    def test_abandoned_high_five_lowers_lift_and_retries_after_unsafe_posture(self):
        for ending in ('clear', 'unsafe'):
            with self.subTest(ending=ending):
                self.s.last_auto_move = 0.
                self.inject((hand(),), 100.)
                self.s._start_high_five(self.c, 100.)
                self.c.set_lift_height.reset_mock()
                if ending == 'clear':
                    # Losing the detector must still allow safe actuator cleanup.
                    self.s.mains_status['disponible'] = False
                    with patch('cozmonaute.robot.time.monotonic', return_value=100.):
                        self.s._clear_hand_activity()
                    self.s.mains_status['disponible'] = True
                else:
                    self.c.robot_status |= 0x8
                    self.s._hands_maintenance(100.1)
                    self.c.set_lift_height.assert_not_called()
                    self.assertTrue(self.s.hand_rest_pending)
                    self.c.robot_status &= ~0x8
                    self.s.state_at = 100.2
                    self.s._hands_maintenance(100.2)
                self.c.set_lift_height.assert_called_once_with(32., max_speed=.5)
                self.assertIsNone(self.s.high_five)
                self.assertFalse(self.s.hand_rest_pending)

    def test_stop_never_lowers_lift_or_leaves_a_deferred_return(self):
        for activity in ('offer', 'high_five', 'deferred'):
            with self.subTest(activity=activity):
                self.s.brain.start(100.)
                self.s.last_auto_move = 0.
                self.inject((hand(),), 100.)
                if activity == 'offer':
                    self.s._hand_offer(self.c, 100., 'curious')
                else:
                    self.s._start_high_five(self.c, 100.)
                    if activity == 'deferred':
                        self.c.robot_status |= 0x8
                        self.s._hands_maintenance(100.)
                        self.c.robot_status &= ~0x8
                self.c.set_lift_height.reset_mock()
                self.command('stop')
                self.s.state_at = 100.2
                self.s._hands_maintenance(100.2)
                self.c.set_lift_height.assert_not_called()
                self.assertFalse(self.s.hand_rest_pending)
                self.assertIn(('stop',), self.c.commands)

    def test_own_reaction_animation_keeps_hand_move_and_lift_lease(self):
        self.inject((hand(),))
        self.s._hand_offer(self.c, 100., 'curious')
        deadline, lift_deadline = self.s.hand_move_until, self.s.hand_lift_until
        self.assertGreater(deadline, 100.)
        self.s._companion_react.assert_called_with('hand_curious', self.c, 100.)
        self.c.robot_status |= 0x40
        self.s.state_at = 100.1
        self.s._hands_maintenance(100.1)
        self.assertEqual(self.s.hand_move_until, deadline)
        self.assertEqual(self.s.hand_lift_until, lift_deadline)
        for at in (100.1, 100.2, 100.3):
            self.now = at
            self.s.hand_events.update(signing_noticed=True, hand_approach='wary')
            self.tick()
            self.assertEqual(self.s.drive_deadline, deadline)
            self.assertEqual(self.s.hand_events, {})
        self.inject((hand(at=100.34),), 100.34)
        self.assertEqual(self.s.hand_events, {})
        self.c.robot_status |= 0x8
        self.s._hands_maintenance(100.34)
        self.assertEqual(self.s.hand_move_until, 0.)
        self.assertEqual(self.s.hand_lift_until, 0.)

    def test_sign_reaction_cancels_existing_animation_before_reacting(self):
        self.inject((hand(),))
        self.c.robot_status |= 0x40
        self.s._sign_action(self.c, 100., 'BONJOUR')
        self.assertIn(('cancel',), self.c.commands)
        self.s._companion_react.assert_called_with('sign_greet', self.c, 100.)
        self.s._sign_action(self.c, 100., 'VIENS')
        self.assertIn(('drive', 20., 20.), self.c.commands)

    def test_disallowed_move_is_consumed_without_starving_other_decisions(self):
        self.inject((hand(),))
        self.s.companion_wheels = False
        self.s.hand_events['gesture'] = 'viens'
        self.tick()
        self.assertEqual(self.s.hand_events, {})
        self.tick()
        self.assertFalse(any(cmd[:3] == ('drive', 20., 20.) for cmd in self.c.commands))

    def test_camera_explore_then_hand_worker_returns_to_colour_and_stop_to_gray(self):
        self.s.vision = SimpleNamespace(queue=None, inference_lock=None, closed=threading.Event())
        self.s.hand_detector.detect.return_value = ()
        with patch('cozmonaute.robot.time.monotonic', return_value=100.):
            self.s._set_camera(self.c, True, color=True)
            self.s._start_explore(self.c, 100.)
            self.assertFalse(self.s.camera_colour)
            self.c.enable_camera.assert_called_with(True)
            self.s._hands_image(self.c, Image.new('L', (100, 100)), 100.)
            self.s.hand_worker.join(2.)
            self.assertTrue(self.s.camera_colour)
            self.c.enable_camera.assert_called_with(True, color=True)
            self.command('stop')
        self.assertFalse(self.s.camera_colour)
        self.c.enable_camera.assert_called_with(True)

    def test_camera_stays_in_colour_while_someone_watches_the_image(self):
        self.s.lifecycle = 'awake'
        self.s._set_camera(self.c, True, color=True)
        self.s.hand_active_until = 0.
        self.s.camera_viewed_at = 100.
        self.s._hands_image(self.c, Image.new('RGB', (100, 100)), 101.)
        self.assertTrue(self.s.camera_colour, 'watched: no flip to grey when nothing moves')
        self.s._hands_image(self.c, Image.new('RGB', (100, 100)), 120.)
        self.assertFalse(self.s.camera_colour, 'nobody watching: back to the cheap grey stream')
        self.s.camera_viewed_at = 121.
        self.s._hands_image(self.c, Image.new('L', (100, 100)), 121.5)
        self.assertTrue(self.s.camera_colour)

    def test_colour_camera_gap_restarts_rate_measurement(self):
        self.s.camera_colour, self.s.camera_colour_since = True, 90.
        self.s.camera_frames.extend((90., 90.1, 90.2))
        self.s.hand_next_at = 1000.
        self.s._hands_image(self.c, Image.new('RGB', (100, 100)), 100.)
        self.assertFalse(self.s.camera_colour_failed)
        self.assertTrue(self.s.camera_colour)
        self.assertEqual(list(self.s.camera_frames), [100.])
        for at in (100.2, 100.4, 100.6, 100.8, 101., 101.2):
            self.s.state_at = self.s.last_face_seen_at = at
            self.s._hands_image(self.c, Image.new('RGB', (100, 100)), at)
        self.assertFalse(self.s.camera_colour_failed)

    def test_bad_enrollment_sample_is_dropped_and_can_be_retried(self):
        self.command('sign_enroll_start', name='bonjour', consent=True)
        enrollment = self.s.hand_enrollment
        enrollment['buffer'] = [sign_recognition.SignFrame((hand('v', at=t),), (.4, .1, .6, .3), True, t)
                                for t in (90., 91., 95.)]
        with self.assertRaisesRegex(ValueError, 'Demonstration unusable'):
            self.command('sign_enroll_sample', name='bonjour', consent=True)
        self.assertEqual(enrollment['samples'], [])
        self.assertEqual(enrollment['buffer'], [])
        for at in (100., 100.34, 100.68):
            self.inject((hand('v', at=at),), at)
        self.command('sign_enroll_sample', name='bonjour', consent=True)
        self.assertEqual(len(enrollment['samples']), 1)
        self.command('gesture_enroll_start', name='ici', consent=True)
        enrollment = self.s.hand_enrollment
        enrollment['buffer'] = [hand('v', score=.1)]
        with self.assertRaisesRegex(ValueError, 'Demonstration unusable'):
            self.command('gesture_enroll_sample', name='ici', consent=True)
        self.assertEqual(enrollment['samples'], [])

    def test_enrollment_buffer_keeps_latest_continuous_burst_after_ui_delay(self):
        self.command('sign_enroll_start', name='salut', consent=True)
        for i in range(30):
            at = 100. + i * .34
            self.inject((hand('v', at=at),), at)
        frames = self.s.hand_enrollment['buffer']
        self.assertLessEqual(frames[-1].captured_at - frames[0].captured_at, 4.)
        self.assertAlmostEqual(frames[-1].captured_at, self.now)
        self.command('sign_enroll_sample', name='salut', consent=True)
        self.assertEqual(len(self.s.hand_enrollment['samples']), 1)

    def test_delete_refuses_closed_memory_or_unknown_entry(self):
        for action in ('gesture_delete', 'sign_delete', 'colour_delete'):
            with self.assertRaisesRegex(ValueError, 'No matching'):
                self.command(action, name='absent')
        self.enroll_gesture()
        self.s.memoire.close()
        for action in ('gesture_delete', 'sign_delete', 'colour_delete'):
            with self.assertRaisesRegex(ValueError, 'memory'):
                self.command(action, name='ici')
        self.assertIn(('personne:Alice', 'gesture', 'ici'), self.s.hand_templates)

    def test_colour_samples_beside_hand_and_uses_centre_without_hand(self):
        rgb = np.full((100, 100, 3), (30, 30, 220), dtype=np.uint8)
        rgb[60:90, 55:77] = (220, 30, 30)
        self.command('colour_learn', name='rouge', consent=True)
        with patch('cozmonaute.robot.colors.sample_region', wraps=colors.sample_region) as sample:
            self.inject((hand(center=(.8, .8), scale=.05),), rgb=rgb)
            region = sample.call_args.args[1]
            self.assertIsNotNone(region)
            self.assertGreaterEqual(region[0], 55)
            self.assertLessEqual(region[2], 77)
        book = self.s.colour_books['personne:Alice']
        self.assertTrue(book.recognize(colors.sample_region(
            np.full((100, 100, 3), (220, 30, 30), dtype=np.uint8))).accepted)
        self.command('colour_learn', name='bleu', consent=True)
        with patch('cozmonaute.robot.colors.sample_region', wraps=colors.sample_region) as sample:
            self.inject((), 100.34, rgb=rgb)
            self.assertIsNone(sample.call_args.args[1])


class HandBrainTests(unittest.TestCase):
    def decide(self, **kwargs):
        brain = CompanionBrain()
        brain.start(100.)
        return brain, brain.step(Observation(100., True, **kwargs))

    def test_stop_wins_over_all_other_hand_inputs_and_busy(self):
        brain, actions = self.decide(gesture='stop', sign='JOUER', signing_noticed=True, busy=True, docking=True)
        self.assertEqual(actions, [('hand_stop',)])
        self.assertFalse(brain.enabled)
        self.assertEqual(brain.step(Observation(101., True, gesture='viens')), [])

    def test_neutral_inputs_preserve_decisions(self):
        import random
        a, b = CompanionBrain(random.Random(42)), CompanionBrain(random.Random(42))
        a.start(100.)
        b.start(100.)
        b._hand_interactions = lambda obs: None
        for at, fields in ((100., {}), (101., {'busy': True}),
                           (121., {'face': True}), (145., {'battery_voltage': 3.0}),
                           (155., {'battery_voltage': 3.0}), (185., {'battery_voltage': 3.0})):
            self.assertEqual(a.step(Observation(at, True, **fields)), b.step(Observation(at, True, **fields)))

    def test_hand_decisions_are_pure_and_guard_wheels(self):
        for fields, expected in (({'sign': 'BONJOUR'}, ('sign_action', 'BONJOUR')),
                                 ({'gesture': 'viens'}, ('hand_move', 'viens')),
                                 ({'high_five_ready': True}, ('high_five',)),
                                 ({'hand_approach': 'wary'}, ('hand_offer', 'wary')),
                                 ({'signing_noticed': True, 'busy': True}, ('sign_attention',)),
                                 ({'signing_candidate': True, 'busy': True, 'exploring': True}, ('sign_pause',)),
                                 ({'colour_found': 'rouge'}, ('react', 'colour_found', {'couleur': 'rouge'}))):
            brain, actions = self.decide(**fields)
            self.assertEqual(actions, [expected])
            self.assertTrue(brain.reason)
        self.assertEqual(self.decide(gesture='viens', wheels_allowed=False)[1], [])

    def test_critical_battery_precedes_movement_gestures_and_signs(self):
        for fields in ({'gesture': 'viens'}, {'gesture': 'tourne'}, {'sign': 'VIENS'},
                       {'hand_approach': 'curious'}, {'high_five_ready': True}):
            brain = CompanionBrain()
            brain.start(100.)
            brain.step(Observation(100., True, battery_voltage=3.0, **fields))
            actions = brain.step(Observation(111., True, battery_voltage=3.0, **fields))
            self.assertFalse(any(action[0] in ('hand_move', 'hand_offer', 'sign_action', 'high_five') for action in actions))
            self.assertIn('Very low battery', brain.reason)

    def test_disallowed_gesture_falls_through_like_neutral_input(self):
        import random
        for fields in ({'wheels_allowed': False}, {'on_charger': True}):
            a, b = CompanionBrain(random.Random(42)), CompanionBrain(random.Random(42))
            a.start(100.)
            b.start(100.)
            self.assertIsNone(a._hand_interactions(Observation(100., True, gesture='viens', **fields)))
            self.assertEqual(a.step(Observation(100., True, gesture='viens', **fields)),
                             b.step(Observation(100., True, **fields)))


class HandSimulatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.bind(('127.0.0.68', 41068))
        except OSError as exc:
            raise unittest.SkipTest('Local UDP unavailable: ' + str(exc))
        # bind() alone succeeds in sandboxes that forbid sending; probe a real datagram round trip.
        from cozmonaute.simulator import loopback_available
        ok, reason = loopback_available()
        if not ok:
            raise unittest.SkipTest('Local UDP unavailable: ' + str(reason))

    def test_camera_worker_stop_reaches_wire_and_never_restarts(self):
        from cozmonaute.protocol_client import ProtocolClient
        from cozmonaute.simulator import SimulatedCozmo, close_session, connect_session, make_session, wait_until
        sim = SimulatedCozmo('127.0.0.68', port=41068, markers=False, cubes=()).start()
        self.addCleanup(sim.stop)
        # Under load the simulator's colour frame rate can fall below the fallback
        # threshold; the gray fallback is tested elsewhere and must not race the Stop.
        rate = patch('cozmonaute.session.hands.PROVISIONAL_COLOUR_MIN_CAMERA_FPS', 0.)
        rate.start()
        self.addCleanup(rate.stop)

        def factory(**kwargs):
            kwargs['robot_addr'] = (sim.host, sim.port)
            return ProtocolClient(**kwargs)

        session = make_session(client_factory=factory)
        self.addCleanup(close_session, session)
        connect_session(session, sim, wake=False, companion=False)
        self.assertTrue(wait_until(lambda: not session.memory_opening))
        detector = SimpleNamespace(available=True, reason=None, skipped=False,
            detect=lambda image, at: (hand('open_palm', at=at, center=(.5, .35), scale=.05),))
        with session.lock:
            now = time.monotonic()
            session.hand_detector = detector
            session.mains_status['disponible'] = True
            session.newborn = False
            session.brain.start(now)
            session.brain.next_idle_at = session.brain.next_explore_at = now + 3600
            session.companion_wanted = True
            session.camera_enabled = True
            session.last_face_seen_at = now
            session.client.enable_camera(True, color=True)
            session.client.drive_wheels(20., 20.)
            session.drive_deadline = now + .6
        self.assertTrue(wait_until(lambda: not session.brain.enabled, timeout=4.))
        self.assertFalse(session.companion_wanted)
        self.assertTrue(wait_until(lambda: abs(session.client.left_wheel_speed.mmps) < 1.))
        session.command('sign_confirm', {'yes': True})
        self.assertFalse(session.brain.enabled)
