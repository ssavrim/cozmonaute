"""Exercise the real PyCozmo scheduler with a clock and a socket-free client."""
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch

from pycozmo.anim import PreprocessedClip
from cozmonaute.pycozmo_ext.anim_controller import AnimationController
from cozmonaute.protocol_client import ProtocolClient as Client
from pycozmo.protocol_encoder import (
    AnimationState, DisplayImage, EndAnimation, OutputAudio, OutputSilence,
    StartAnimation,
)

from cozmonaute.sequences import procedural_image
from cozmonaute.reactive_face import (
    CAMERA_FPS, GAZE_STALE_SECONDS, IDLE_LEAD_FRAMES, ReactiveFace, TRACE_SIZE,
)


class FakeClock:
    now = 100.0

    def __call__(self):
        return self.now


class FakeConnection:
    def __init__(self):
        self.sent = []
        self.events = []

    def send(self, pkt):
        self.sent.append(pkt)

    def post_event(self, *args):
        self.events.append(args)


class FakeClient:
    cancel_anim = Client.cancel_anim
    play_anim_ppclip = Client.play_anim_ppclip

    def __init__(self):
        self.conn = FakeConnection()
        self.anim_controller = AnimationController(self)
        self._next_anim_id = 1
        self._current_anim_id = None


class ReactiveFaceTests(unittest.TestCase):
    def setUp(self):
        self.client = FakeClient()
        self.c = self.client.anim_controller
        self.c.enable_animations(True)
        self.c.enable_procedural_face(True)
        self.c._get_face_image = lambda: DisplayImage(image=b'background')
        self.clock = FakeClock()
        self.face = ReactiveFace(self.client, clock=self.clock)
        self.addCleanup(self.face.close)
        self.set_lead(IDLE_LEAD_FRAMES)

    def set_lead(self, lead):
        self.c._played_base = 0
        self.c.num_audio_frames_played = self.c.frames_sent - lead

    def tick(self, elapsed=0):
        self.clock.now += elapsed
        before = len(self.client.conn.sent)
        self.c._run_frame()
        return self.client.conn.sent[before:]

    def image(self, packets):
        return next(pkt for pkt in packets if isinstance(pkt, DisplayImage))

    def report_all_played(self):
        self.c._on_animation_state(self.client, AnimationState(
            num_audio_frames_played=self.c.frames_sent,
            num_anim_bytes_played=self.c.bytes_sent))

    def test_idle_frame_is_sent_within_one_tick_and_measured_at_send(self):
        command = self.face.set_gaze({'shift_x': 10}, self.clock.now - .01)
        self.assertEqual(self.client.conn.sent, [])
        with patch('cozmonaute.reactive_face.procedural_image', wraps=procedural_image) as render:
            packets = self.tick()
        self.assertEqual(render.call_count, 1)
        self.assertIsInstance(packets[0], OutputSilence)
        self.assertNotEqual(self.image(packets).image, b'background')
        self.assertEqual(len(self.c.queue.image_queue), 0)
        sample, = self.face.samples
        self.assertEqual(sample.command_id, command)
        self.assertAlmostEqual(sample.sent_at - sample.requested_at, .01)
        self.assertEqual(sample.sent_at, self.clock.now)
        self.assertEqual(sample.selected_at, self.clock.now)
        self.assertEqual(sample.frame_number, 0)
        self.assertEqual(sample.frames_ahead, IDLE_LEAD_FRAMES)

    def test_idle_lead_drains_existing_lookahead_without_changing_audio_defaults(self):
        self.face.set_gaze({}, self.clock.now)
        self.set_lead(7)
        self.tick()
        self.assertEqual(self.c.frame_sleeps(), 2)
        self.set_lead(IDLE_LEAD_FRAMES)
        self.assertEqual(self.c.frame_sleeps(), 1)
        self.set_lead(0)
        self.assertEqual(self.c.frame_sleeps(), 0)
        self.assertEqual(self.c.LEAD_FRAMES, 7)
        self.assertEqual(self.c.LEAD_SLACK, 3)

    def test_rate_limit_renders_latest_only_and_repeats_at_transport_rate(self):
        self.face.set_gaze({'shift_x': -10}, self.clock.now)
        first = self.image(self.tick())
        self.clock.now += .01
        self.face.set_gaze({'shift_x': 5}, self.clock.now)
        self.clock.now += .01
        latest = self.face.set_gaze({'shift_x': 10}, self.clock.now)
        with patch('cozmonaute.reactive_face.procedural_image', wraps=procedural_image) as render:
            self.assertIs(self.image(self.tick(.01)), first)
            self.assertEqual(render.call_count, 0)
            new = self.image(self.tick(1 / CAMERA_FPS))
            self.assertEqual(render.call_count, 1)
        self.assertNotEqual(new.image, first.image)
        self.assertEqual([s.command_id for s in self.face.samples], [1, latest])
        for _ in range(4):
            self.assertIs(self.image(self.tick(.01)), new)
        self.assertEqual(len(self.face.samples), 2)

    def test_many_stale_commands_never_enter_media_queue(self):
        params = {'left': {'look': -.5}}
        for _ in range(1000):
            latest = self.face.set_gaze(params, self.clock.now)
        params['left']['look'] = .5
        with patch('cozmonaute.reactive_face.procedural_image', wraps=procedural_image) as render:
            self.tick()
        render.assert_called_once_with(left={'look': -.5})
        self.assertEqual(self.face.samples[0].command_id, latest)
        self.assertTrue(self.c.queue.is_empty())

    def test_audio_clip_refills_normal_lead_before_start_and_keeps_every_packet(self):
        self.face.set_gaze({}, self.clock.now)
        self.tick()
        self.c.frame_sleeps()
        self.set_lead(2)
        audio = [OutputAudio(samples=bytes([i]) * 744) for i in (1, 2, 3)]
        clip_images = [DisplayImage(image=bytes([i])) for i in (1, 2, 3)]
        self.client.play_anim_ppclip(PreprocessedClip({
            i * 33: [sound, image] for i, (sound, image) in enumerate(zip(audio, clip_images))}))
        # play_anim_ppclip's own cancellation must clear the old gaze, too.
        self.clock.now += .001
        command = self.face.set_gaze({'shift_x': 12}, self.clock.now)
        queue_before = (list(self.c.queue.audio_queue), list(self.c.queue.image_queue),
                        list(self.c.queue.pkt_queue))
        for _ in range(5):
            packets = self.tick(.001)
            self.assertFalse(any(isinstance(p, (OutputAudio, StartAnimation)) for p in packets))
            self.assertEqual((list(self.c.queue.audio_queue), list(self.c.queue.image_queue),
                              list(self.c.queue.pkt_queue)), queue_before)
        self.assertEqual(self.c.lead(), self.c.LEAD_FRAMES)
        self.assertEqual(self.c.frame_sleeps(), 1)
        start = self.tick()
        self.assertTrue(any(isinstance(p, StartAnimation) for p in start))
        sent = []
        for _ in range(4):
            sent.extend(self.tick(.034))
            self.assertNotEqual(self.face.samples[-1].command_id, command)
        self.assertEqual([p for p in sent if isinstance(p, OutputAudio)], audio)
        self.assertEqual([p for p in sent if isinstance(p, DisplayImage)][:3], clip_images)
        self.assertIsNotNone(self.c._end_frame)
        self.assertFalse(any(isinstance(p, EndAnimation) for p in start))
        # Completion on the robot, not merely empty PC queues, releases gaze.
        self.report_all_played()
        self.tick(.1)
        self.assertEqual(self.face.samples[-1].command_id, command)

    def test_standalone_audio_and_robot_tail_have_priority(self):
        sounds = [OutputAudio(samples=bytes(744)) for _ in range(3)]
        self.c.play_audio(sounds)
        command = self.face.set_gaze({'shift_x': 8}, self.clock.now)
        for sound in sounds:
            packets = self.tick(.034)
            self.assertIs(packets[0], sound)
            self.assertEqual(self.face.samples, ())
        self.tick(.034)
        self.assertFalse(self.c.playing_audio)
        self.assertTrue(self.c.queue.is_empty())
        self.tick(.034)
        self.assertEqual(self.face.samples, ())
        self.report_all_played()
        self.tick(.034)
        self.assertEqual(self.face.samples[-1].command_id, command)

    def test_silent_clip_and_explicit_image_also_keep_ownership(self):
        self.client.play_anim_ppclip(PreprocessedClip({0: [DisplayImage(image=b'clip')]}))
        self.face.set_gaze({'shift_x': 9}, self.clock.now)
        self.tick()
        self.assertEqual(self.image(self.tick()).image, b'clip')
        self.tick()
        self.assertEqual(self.face.samples, ())
        self.report_all_played()
        explicit = DisplayImage(image=b'explicit')
        self.c.display_image(explicit)
        self.assertIs(self.image(self.tick()), explicit)
        self.tick(.1)
        self.assertEqual(self.face.samples, ())

    def test_unknown_robot_lead_keeps_original_cadence(self):
        self.c._played_base = None
        self.c.num_audio_frames_played = None
        self.face.set_gaze({}, self.clock.now)
        self.tick()
        self.assertEqual(self.c.frame_sleeps(), 1)
        self.assertIsNone(self.face.samples[0].frames_ahead)

    def test_disabled_animation_or_procedural_face_does_not_send_gaze(self):
        self.face.set_gaze({}, self.clock.now)
        self.c.enable_animations(False)
        self.assertEqual(self.tick(), [])
        self.c.enable_animations(True)
        self.c.enable_procedural_face(False)
        self.tick()
        self.assertEqual(self.face.samples, ())
        self.c.enable_procedural_face(True)
        self.tick()
        self.assertEqual(len(self.face.samples), 1)

    def test_clear_and_queue_cancellation_cannot_replay_old_gaze(self):
        self.face.set_gaze({}, self.clock.now)
        self.face.clear()
        self.assertEqual(self.image(self.tick()).image, b'background')
        self.clock.now += .001
        self.face.set_gaze({}, self.clock.now)
        self.tick()
        self.face.set_gaze({'shift_x': 7}, self.clock.now)
        self.client.cancel_anim()
        self.assertEqual(self.image(self.tick(.1)).image, b'background')
        self.assertEqual(len(self.face.samples), 1)

    def test_clear_and_cancel_reject_late_results_including_equal_timestamp(self):
        for clear in (self.face.clear, self.client.cancel_anim):
            with self.subTest(clear=clear):
                self.clock.now += .1
                requested_at = self.clock.now
                self.face.set_gaze({}, requested_at)
                self.clock.now += .01
                clear()
                with patch('cozmonaute.reactive_face.procedural_image') as render:
                    for stamp in (requested_at - .01, requested_at, self.clock.now):
                        self.assertIsNone(self.face.set_gaze({'shift_x': 8}, stamp))
                    self.assertEqual(self.image(self.tick()).image, b'background')
                    render.assert_not_called()
                self.assertEqual(self.face.samples, ())

    def test_clear_before_first_request_rejects_pre_clear_capture(self):
        self.face.clear()
        self.assertIsNone(self.face.set_gaze({}, self.clock.now - .01))
        self.assertEqual(self.image(self.tick()).image, b'background')

    def test_gaze_expires_and_background_resumes_without_clear(self):
        self.face.set_gaze({}, self.clock.now)
        self.tick()
        self.assertEqual(self.image(self.tick(GAZE_STALE_SECONDS)).image, b'background')
        self.set_lead(4)
        self.assertEqual(self.c.frame_sleeps(), 0)  # Normal target is seven again.
        self.assertEqual(len(self.face.samples), 1)

    def test_pending_gaze_expires_while_audio_has_priority(self):
        sound = OutputAudio(samples=bytes(744))
        self.c.play_audio([sound])
        self.face.set_gaze({}, self.clock.now)
        self.assertIs(self.tick()[0], sound)
        self.report_all_played()
        with patch('cozmonaute.reactive_face.procedural_image') as render:
            self.assertEqual(self.image(self.tick(GAZE_STALE_SECONDS)).image, b'background')
            render.assert_not_called()
        self.assertEqual(self.face.samples, ())

    def test_render_releases_locks_and_rechecks_clear_new_gaze_and_audio(self):
        for change in ('clear', 'gaze', 'audio'):
            with self.subTest(change=change):
                self.clock.now += .1
                self.face.set_gaze({'shift_x': 8}, self.clock.now)
                entered, release = Event(), Event()
                sound = OutputAudio(samples=bytes(744))

                def render(**params):
                    entered.set()
                    if not release.wait(3):
                        raise RuntimeError('Test did not release rendering.')
                    return procedural_image(**params)

                def update():
                    if change == 'clear':
                        self.face.clear()
                    elif change == 'gaze':
                        self.face.set_gaze({'shift_x': -8}, self.clock.now)
                    else:
                        self.c.play_audio([sound])

                with ThreadPoolExecutor(max_workers=2) as pool:
                    with patch('cozmonaute.reactive_face.procedural_image', side_effect=render):
                        tick = pool.submit(self.tick)
                        try:
                            self.assertTrue(entered.wait(1))
                            pool.submit(update).result(timeout=1)
                        finally:
                            release.set()
                        packets = tick.result(timeout=2)
                self.assertEqual(self.image(packets).image, b'background')
                self.assertEqual(self.face.samples, ())
                if change == 'audio':
                    self.assertIs(packets[0], sound)
                    self.assertIsNotNone(self.face._pending)
                self.face.clear()

    def test_close_restores_methods_and_does_not_touch_audio(self):
        sound = OutputAudio(samples=bytes(744))
        self.c.play_audio([sound])
        originals = (self.face._original_get, self.face._original_clear,
                     self.face._original_sleeps, self.face._original_send,
                     self.face._original_run)
        self.face.close()
        self.face.close()
        self.assertEqual((self.c.queue.get, self.c.queue.clear,
                          self.c.frame_sleeps, self.c._send_frame_packet,
                          self.c._run_frame), originals)
        self.assertIs(self.tick()[0], sound)
        with self.assertRaises(RuntimeError):
            self.face.set_gaze({}, self.clock.now)

    def test_bad_render_does_not_kill_audio_thread(self):
        self.face.set_gaze({}, self.clock.now)
        previous = self.image(self.tick())
        self.face.set_gaze({'invalid': 1}, self.clock.now)
        with self.assertLogs('cozmonaute.reactive_face', level='ERROR'):
            self.assertIs(self.image(self.tick(.1)), previous)
        sound = OutputAudio(samples=bytes(744))
        self.c.play_audio([sound])
        self.assertIs(self.tick()[0], sound)

    def test_late_camera_results_are_ignored_and_clock_must_be_finite(self):
        command = self.face.set_gaze({'shift_x': 7}, self.clock.now)
        self.assertIsNone(self.face.set_gaze({'shift_x': -7}, self.clock.now - 1))
        self.tick()
        self.assertEqual(self.face.samples[0].command_id, command)
        with self.assertRaises(ValueError):
            self.face.set_gaze({}, float('nan'))
        with self.assertRaises(ValueError):
            ReactiveFace(FakeClient(), camera_fps=30)
        with self.assertRaises(ValueError):
            ReactiveFace(self.client)

    def test_measurement_history_is_bounded(self):
        for _ in range(TRACE_SIZE + 3):
            self.clock.now += .1
            self.face.set_gaze({}, self.clock.now)
            self.tick()
        self.assertEqual(len(self.face.samples), TRACE_SIZE)
        self.assertEqual(self.face.samples[0].command_id, 4)


if __name__ == '__main__':
    unittest.main()
