"""Camera scheduling with a fake wire and monotonic timestamps."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from cozmonaute.robot import RobotSession
from support.robot import FakeRobot


class CameraDutyTests(unittest.TestCase):
    def setUp(self):
        self.s = s = RobotSession()
        s.closed.set()
        s.watchdog.join(1)
        self.addCleanup(s.close)
        self.c = s.client = FakeRobot()
        self.c.enable_camera = Mock()
        s.phase = 'connected'
        s.camera_enabled = True
        s.brain.start(100)
        self.tick(100)

    def tick(self, now):
        self.s.state_at = now
        self.s._camera_duty_tick(now)

    def pause(self):
        self.tick(104)
        self.assertFalse(self.s.camera_enabled)

    def test_cycle(self):
        self.tick(103.99)
        self.c.enable_camera.assert_not_called()
        self.pause()
        self.tick(115.99)
        self.c.enable_camera.assert_called_once_with(False)
        self.tick(116)
        self.assertTrue(self.s.camera_enabled)
        self.tick(120)
        self.assertFalse(self.s.camera_enabled)

    def test_viewer(self):
        self.s.image = b'old'
        self.pause()
        self.assertIsNone(self.s.image)
        with patch.object(self.s, 'state_at', None):
            status = self.s.status()
        self.assertTrue(status['camera'])
        self.assertTrue(status['camera_paused'])
        self.s.camera_viewed_at = 105
        self.tick(105)
        self.assertTrue(self.s.camera_enabled)
        self.tick(108.99)
        self.tick(109)
        self.tick(112.99)
        self.assertTrue(self.s.camera_enabled)
        self.tick(113)
        self.assertFalse(self.s.camera_enabled)

    def test_needs_interrupt_pause_and_prevent_sleep(self):
        s = self.s
        for field, value in [('game', SimpleNamespace(active=True)), ('program', SimpleNamespace(active=True)),
                             ('navigation', SimpleNamespace(active=True)), ('explore', {}), ('cube_search', {}),
                             ('fw_dock', {}), ('docking', {}), ('searching', True), ('enrolling', True),
                             ('hand_active_until', 200), ('hand_enrollment', True),
                             ('last_face_seen_at', 105), ('object_follow_until', 200), ('motion_at', 105)]:
            with self.subTest(field=field):
                self.tick(100)
                self.pause()
                with patch.object(s, field, value):
                    self.tick(105)
                    self.assertTrue(s.camera_enabled)
                    self.assertFalse(s._camera_can_rest(105))

    def test_media_and_explicit_enable(self):
        self.c.anim_controller = SimpleNamespace(playing_animation=True)
        self.tick(110)
        self.assertTrue(self.s.camera_enabled)
        self.c.anim_controller = None
        with patch('cozmonaute.robot.time.monotonic', return_value=110):
            self.s.command('camera', {'enabled': True})
        self.tick(120)
        self.tick(140)
        self.assertTrue(self.s.camera_enabled)

    def test_touch_and_user_command(self):
        self.pause()
        self.s._note_touch(105)
        self.assertTrue(self.s.camera_enabled)
        self.tick(106)
        self.tick(110)
        self.assertFalse(self.s.camera_enabled)
        self.s.command('voice_settings', {'vocalisations': False})
        self.assertTrue(self.s.camera_enabled)

    def test_colour_and_gaze_keep_streaming(self):
        self.s.camera_colour = True
        self.tick(106)
        self.s.camera_colour = False
        self.s._note_gaze_follower('head', 107)
        self.tick(107)
        self.assertIsNone(self.s.camera_idle_since)
        self.c.enable_camera.assert_not_called()

    def test_cube_tap(self):
        from pycozmo.protocol_encoder import ObjectTapped
        self.pause()
        self.s.cube_connections[7] = {'type': 1}
        self.s._on_cube_signal(self.c.conn, ObjectTapped(object_id=7, timestamp=1))
        self.assertTrue(self.s.camera_enabled)

    def test_original_freeplay_keeps_camera_for_unseen_cube(self):
        s = self.s
        s.moteur = SimpleNamespace(active=None, pending=[])
        s._moteur_build = s._moteur_cube = None
        s.cube_connections[7] = {'type': 1}
        self.tick(110)
        self.assertTrue(s.camera_enabled)
        self.assertIsNone(s.camera_idle_since)
        s.cube_seen = {'at': 109.0}
        self.tick(121)
        self.assertTrue(s.camera_enabled)
        s.cube_connections.clear()
        self.tick(121)
        self.tick(125)
        self.assertFalse(s.camera_enabled)
        s.moteur = None

    def test_voice_call(self):
        self.pause()
        with patch('cozmonaute.robot.time.monotonic', return_value=104), patch.object(self.s, '_brain_tick'):
            self.s.command('called_by_name', {})
        self.assertTrue(self.s.camera_enabled)

    def test_pickup_and_put_down(self):
        self.pause()
        self.c.robot_status = 0x8
        self.s._on_state(self.c)
        self.assertTrue(self.s.camera_enabled)
        self.tick(110)
        self.assertIsNone(self.s.camera_idle_since)
        self.c.robot_status = 0
        self.s._on_state(self.c)
        self.assertTrue(self.s.camera_enabled)

    def test_sleep_preserves_pause_until_asleep(self):
        self.pause()
        with patch('cozmonaute.session.lifecycle.threading.Thread'):
            self.s._start_lifecycle('sleep', self.c)
            self.c.enable_camera.assert_called_once_with(False)
            self.assertFalse(self.s.camera_enabled)
            self.s._enter_sleep(self.c)
            self.assertFalse(self.s.camera_enabled)
            self.s._start_lifecycle('wake', self.c)
            self.assertTrue(self.s.camera_enabled)

    def test_entering_sleep_clears_cached_frames(self):
        self.s.image = self.s.raw_image = self.s.gaze_previous = object()
        self.s._enter_sleep(self.c)
        self.assertIsNone(self.s.image)
        self.assertIsNone(self.s.raw_image)
        self.assertIsNone(self.s.gaze_previous)

    def test_failed_pause_keeps_camera_on(self):
        self.c.enable_camera.side_effect = OSError()
        self.tick(104)
        self.tick(105)
        self.c.enable_camera.assert_called_once_with(False)
        self.assertTrue(self.s.camera_enabled)

    def test_inhibitors(self):
        self.pause()
        self.s.camera_viewed_at = 120
        for field, value in [('companion_disabled_controls', {'camera'}), ('lifecycle', 'asleep')]:
            with patch.object(self.s, field, value):
                self.s._camera_activity()
                self.tick(120)
                self.assertFalse(self.s.camera_enabled)

    def assert_streaming(self):
        self.tick(105)
        self.c.enable_camera.assert_called_with(True)
        with patch.object(self.s, 'state_at', None):
            status = self.s.status()
        self.assertTrue(status['camera'])
        self.assertFalse(status['camera_paused'])

    def test_stop_with_viewer_while_paused(self):
        self.pause()
        self.s.command('stop', {})
        self.s.camera_viewed_at = 105
        self.assert_streaming()
        self.assertTrue(self.s.motion.stop_latched)

    def test_companion_error_while_paused(self):
        self.pause()
        self.s._stop_companion('error')
        self.assert_streaming()

    def test_companion_no_longer_wanted_while_paused(self):
        self.pause()
        self.s.companion_wanted = False
        self.assert_streaming()
        self.tick(110)
        self.assertTrue(self.s.camera_enabled)

    def test_failed_restore_reports_camera_off(self):
        self.pause()
        self.c.enable_camera.side_effect = OSError()
        self.s.companion_wanted = False
        self.tick(105)
        with patch.object(self.s, 'state_at', None):
            status = self.s.status()
        self.assertFalse(status['camera'])
        self.assertFalse(status['camera_paused'])
