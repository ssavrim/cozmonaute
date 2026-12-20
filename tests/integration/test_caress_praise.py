"""Pure isolation and rate limiting; no sensor or motor side effects."""
import unittest
from unittest.mock import patch, PropertyMock
from support.life_session import SessionFixture
from cozmonaute.reactions import CaressPraise


class CaressWiringTests(SessionFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.born(stage='enfant')
        self.s.lifecycle = 'awake'
        self.s.client.robot_status = 0x300
        self.s.companion_busy_until = 0
        self.s._accel = lambda client: (0, 0, 9810)
        self.s._gyro = lambda client: (0, 0, 0)

    def test_isolated_gentle_contact_uses_existing_praise(self):
        self.s._note_touch(10, gentle=True)
        with patch.object(self.s, 'praise', wraps=self.s.praise) as praise:
            self.s._detect_tap(self.s.client, 12)
            praise.assert_not_called()
            self.s._detect_tap(self.s.client, 14)
            praise.assert_called_once_with()
            self.assertEqual(self.s._camera_effects_status(14)['reward']['kind'], 'hearts')
            self.s._detect_tap(self.s.client, 20)
            praise.assert_called_once_with()

    def test_another_isolated_caress_shows_hearts_during_praise_cooldown(self):
        with patch.object(self.s, 'praise') as praise:
            self.s._note_touch(10, gentle=True)
            self.s._detect_tap(self.s.client, 14)
            first = self.s._camera_effects_status(14)['reward']['id']
            self.s._note_touch(25, gentle=True)
            self.s._detect_tap(self.s.client, 29)
            reward = self.s._camera_effects_status(29)['reward']
            self.assertEqual(reward['kind'], 'hearts')
            self.assertGreater(reward['id'], first)
            praise.assert_called_once_with()

    def test_repeated_touches_keep_their_mood_effect_without_praise(self):
        with patch.object(self.s, '_mood_event') as mood, patch.object(self.s, 'praise') as praise:
            for now in (10, 11, 12):
                self.s._note_touch(now, gentle=True)
            self.s._detect_tap(self.s.client, 16)
            self.assertEqual(mood.call_count, 3)
            self.assertEqual(len(self.s.touch_times), 3)
            praise.assert_not_called()

    def test_games_programs_stop_and_shaking_cancel_pending_praise(self):
        for state in ('game', 'program', 'stop', 'shake'):
            with self.subTest(state=state), patch.object(self.s, 'praise') as praise:
                self.s.caress_praise = CaressPraise()
                self.s._note_touch(10, gentle=True)
                with patch.object(type(self.s.game), 'active', new_callable=PropertyMock, return_value=state == 'game'), \
                        patch.object(type(self.s.program), 'active', new_callable=PropertyMock, return_value=state == 'program'), \
                        patch.object(type(self.s.motion), 'stop_latched', new_callable=PropertyMock, return_value=state == 'stop'), \
                        patch.object(self.s, '_shake_priority', return_value=state == 'shake'):
                    self.s._detect_tap(self.s.client, 11)
                    self.assertIsNone(self.s.caress_praise.pending)
                self.s._detect_tap(self.s.client, 15)
                praise.assert_not_called()
                self.s.touch_times.clear()
