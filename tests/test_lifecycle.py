import threading
import time
import unittest
from collections import deque
from types import SimpleNamespace
from unittest.mock import patch
from cozmonaute.robot import RobotSession


class Connection:
    CONNECTED = 3
    state = 3


class Robot:
    def __init__(self):
        self.conn = Connection()
        self.robot_status = 0
        self.calls = []
        self.anim_controller = SimpleNamespace(queue=SimpleNamespace(lock=threading.Lock(), audio_queue=deque([None] * 4)))
    def stop_all_motors(self): self.calls.append('stop')
    def cancel_anim(self): self.calls.append('cancel')
    def enable_camera(self, value): self.camera_enabled = value
    def enable_animations(self, value): self.calls.append(('animations', value))
    def enable_procedural_face(self, value): self.calls.append(('face', value))
    def play_anim_ppclip(self, clip): self.calls.append('animation')
    def disconnect(self): self.calls.append('disconnect')
    def stop(self): self.calls.append('close')


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.session = RobotSession()
        # Isolate legacy lifecycle transitions; automatic charge cycles have their own fixture.
        self.session.companion_wanted = False
        self.robot = Robot()
        self.session.client = self.robot
        self.session.phase = 'connected'
        self.session.state_at = time.monotonic()
        self.session.media.lifecycle_clip = lambda kind: SimpleNamespace(keyframes={0: []})
        self.session.media.lifecycle_audio = lambda _kind: []

    def tearDown(self):
        self.session._disconnect_now()
        self.session.close()

    def test_disconnect_stops_first_and_finishes_after_sleep(self):
        self.session.disconnect()
        self.assertEqual(self.session.phase, 'disconnecting')
        self.assertEqual(self.robot.calls[0], 'stop')
        self.assertNotIn('disconnect', self.robot.calls)
        self.session.lifecycle_worker.join(timeout=3)
        self.assertEqual(self.session.phase, 'disconnected')
        self.assertIn('animation', self.robot.calls)
        self.assertIn('disconnect', self.robot.calls)
        self.assertLess(self.robot.calls.index('animation'), self.robot.calls.index('disconnect'))

    def test_charger_changes_are_debounced_and_wake_on_removal(self):
        self.session.charger_present = self.session.charger_candidate = False
        self.robot.robot_status = 0x1000
        self.session._on_state(self.robot)
        with patch.object(self.session, '_start_lifecycle') as start:
            self.session._charge_tick(self.session.charger_changed_at + .5)
            start.assert_not_called()
            self.session._charge_tick(self.session.charger_changed_at + 1.1)
            start.assert_called_once_with('sleep', self.robot)
            self.robot.robot_status = 0
            self.session._on_state(self.robot)
            self.session._charge_tick(self.session.charger_changed_at + 1.1)
            self.assertEqual(start.call_args.args, ('wake', self.robot))

    def test_first_charger_state_is_a_baseline(self):
        self.session.charger_present = self.session.charger_candidate = None
        self.robot.robot_status = 0x1000
        with patch.object(self.session, '_start_lifecycle') as start:
            self.session._on_state(self.robot)
            self.session._charge_tick(time.monotonic() + 1.1)
            self.assertTrue(self.session.charger_present)
            start.assert_not_called()

    def test_wakeup_waits_until_robot_is_put_down(self):
        self.session.charger_present = True
        self.session.charger_candidate = False
        self.session.charger_changed_at = time.monotonic() - 2
        self.robot.robot_status = 0x8
        with patch.object(self.session, '_start_lifecycle') as start:
            self.session._charge_tick(time.monotonic())
            self.assertTrue(self.session.pending_wake_after_put_down)
            start.assert_not_called()
            self.robot.robot_status = 0
            self.session._on_state(self.robot)
            self.assertFalse(self.session.pending_wake_after_put_down)
            start.assert_called_once_with('wake', self.robot)

    def test_sleep_waits_until_robot_is_set_on_charger(self):
        self.session.charger_present = False
        self.session.charger_candidate = True
        self.session.charger_changed_at = time.monotonic() - 2
        self.robot.robot_status = 0x1000 | 0x8
        with patch.object(self.session, '_start_lifecycle') as start:
            self.session._charge_tick(time.monotonic())
            self.assertTrue(self.session.pending_sleep_after_put_down)
            start.assert_not_called()
            self.robot.robot_status = 0x1000
            self.session._on_state(self.robot)
            self.assertFalse(self.session.pending_sleep_after_put_down)
            start.assert_called_once_with('sleep', self.robot)

    def test_stop_interrupts_wakeup(self):
        self.session.lifecycle = 'waking'
        self.session.command('stop', {})
        self.assertEqual(self.session.lifecycle, 'awake')
        self.assertIn('cancel', self.robot.calls)
        self.assertIn('stop', self.robot.calls)

    def test_stop_interrupts_the_memory_wait_without_playing_a_clip(self):
        self.session.memory_opening = True
        with self.session.lock:
            self.session._start_lifecycle('wake', self.robot)
        worker = self.session.lifecycle_worker
        self.session.command('stop', {})
        worker.join(timeout=2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(self.session.lifecycle, 'awake')
        self.assertNotIn('animation', self.robot.calls)

    def test_disconnect_during_the_memory_wait_closes_without_sleep(self):
        self.session.memory_opening = True
        with self.session.lock:
            self.session._start_lifecycle('wake', self.robot)
        worker = self.session.lifecycle_worker
        self.session.disconnect()
        worker.join(timeout=2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(self.session.phase, 'disconnected')
        self.assertNotIn('animation', self.robot.calls)
        self.assertIn('stop', self.robot.calls)
        self.assertIn('disconnect', self.robot.calls)

    def test_wakeup_waits_for_first_telemetry(self):
        self.session.state_at = None
        with self.session.lock:
            self.session._start_lifecycle('wake', self.robot)
        time.sleep(.15)
        self.assertNotIn('animation', self.robot.calls)
        self.session._on_state(self.robot)
        deadline = time.monotonic() + 2
        while 'animation' not in self.robot.calls and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertIn('animation', self.robot.calls)

    def test_stop_interrupts_sleep_during_disconnect(self):
        self.session.disconnect()
        self.assertEqual(self.session.phase, 'disconnecting')
        self.session.command('stop', {})
        deadline = time.monotonic() + 3
        while self.session.phase != 'disconnected' and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertEqual(self.session.phase, 'disconnected')
        self.assertIn('cancel', self.robot.calls)

    def test_builtin_lifecycle_clips_never_drive_the_treads(self):
        # Expressive wake/sleep may move head and lift (the robot is often on its
        # charger) and carry their own sound, but never command the treads.
        from pycozmo import protocol_encoder as p
        from cozmonaute.media import MediaLibrary
        with patch.dict('os.environ', {'COZMO_RESOURCES': ''}):
            library = MediaLibrary()
        allowed = (p.DisplayImage, p.AnimBackpackLights, p.AnimHead, p.AnimLift, p.OutputAudio)
        for kind in ('wake', 'sleep', 'birth', 'reunion'):
            clip = library.lifecycle_clip(kind)
            packets = [pkt for frame in clip.keyframes.values() for pkt in frame]
            self.assertTrue(all(isinstance(pkt, allowed) for pkt in packets))
            self.assertTrue(any(isinstance(pkt, p.AnimHead) for pkt in packets))
            self.assertTrue(any(isinstance(pkt, p.OutputAudio) for pkt in packets))
            self.assertEqual(library.lifecycle_audio(kind), [])
            self.assertTrue(all(at % 33 == 0 for at in clip.keyframes))

if __name__ == '__main__': unittest.main()
