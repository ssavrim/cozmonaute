"""Speech is not cut before the robot has played it: a real session and PyCozmo animation controller, with a robot
that plays frames with a lead and reports late, as measured (docs/specs/motion-protection.md, "Held speech")."""
import threading
import time
import types
import unittest
from unittest.mock import Mock, patch

from cozmonaute.pycozmo_ext import anim_controller
from pycozmo.anim import PreprocessedClip
from cozmonaute.pycozmo_ext.motion import MotionMixin
from pycozmo.protocol_encoder import AnimationState, DisplayImage, EndAnimation, OutputAudio

from cozmonaute.robot import RobotSession
from support.docking import DockRobot
from support.programs import document


class Clock:
    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now

    perf_counter = monotonic


class SpeechNotCutTests(unittest.TestCase):
    #: The robot plays a frame LATENCY frames after it is sent, on top of the lead that the controller keeps, and
    #: reports REPORT_DELAY frames late. PyCozmo takes its first report as a base, so its count of frames played runs
    #: ahead of the robot by about LATENCY + REPORT_DELAY (start latency measured at 0.4 to 0.6 s on 2026-12-22,
    #: including the lead).
    LATENCY, REPORT_DELAY = 12, 3

    def setUp(self):
        self.clock = Clock()
        for target in ('cozmonaute.robot.time', 'cozmonaute.protection.time'):
            started = patch(target + '.monotonic', side_effect=self.clock.monotonic)
            started.start()
            self.addCleanup(started.stop)
        started = patch.object(anim_controller, 'time', self.clock)
        started.start()
        self.addCleanup(started.stop)
        self.s = RobotSession()
        self.s.closed.set()
        self.s.watchdog.join(1)
        self.addCleanup(self.s.close)
        self.c = c = DockRobot()
        c.robot_status = 0
        c.conn.post_event = Mock()
        controller = c.anim_controller = anim_controller.AnimationController(c)
        controller.enable_animations(True)
        c.cancel_anim = Mock(wraps=controller.cancel_anim)
        c.enable_animations = controller.enable_animations
        c.enable_procedural_face = controller.enable_procedural_face
        c.clear_screen = controller.clear_screen
        c.set_all_backpack_lights = Mock()
        c._next_anim_id, c._current_anim_id = 1, 0
        c.play_anim_ppclip = types.MethodType(MotionMixin.play_anim_ppclip, c)
        self.s.client, self.s.phase, self.s.lifecycle = c, 'connected', 'awake'
        self.s.state_at = self.clock.now
        self.s.cliff_guard_requested_at = self.clock.now - .1
        self.s.cliff_guard_receipt = threading.Event()
        self.s.cliff_guard_receipt.set()
        self.s.motion.clock = self.clock.monotonic
        self.played = 0
        self.sent_at = []
        self.reports = []
        self.sentence = [OutputAudio(samples=bytes([n % 250 + 1]) * 744) for n in range(30)]

    def frame(self):
        """One 1/30 s: the controller sends what it sends, the robot plays one frame and reports late."""
        controller = self.c.anim_controller
        before = controller.frames_sent
        controller._run_frame()
        self.sent_at += [self.clock.now] * (controller.frames_sent - before)
        self.clock.now += 1 / 30
        # One frame per 1/30 s, each at least LATENCY frames after it was sent.
        if self.played < len(self.sent_at) and self.sent_at[self.played] <= self.clock.now - self.LATENCY / 30:
            self.played += 1
        self.reports.append((self.clock.now + self.REPORT_DELAY / 30, self.played))
        while self.reports and self.reports[0][0] <= self.clock.now:
            controller._on_animation_state(None, AnimationState(num_audio_frames_played=self.reports.pop(0)[1]))
        self.s.state_at = self.clock.now

    def all_sound_played(self):
        last = self.c.anim_controller._last_sound_frame
        return last is not None and self.played >= last

    def frames(self, seconds):
        for _ in range(round(seconds * 30)):
            self.frame()

    def sent_audio(self):
        return [p for p in self.c.conn.sent if isinstance(p, OutputAudio)]

    def test_studio_speech_step_finishes_after_the_robot_played_it_and_cleanup_cuts_nothing(self):
        self.frames(1)
        with patch.object(self.s.media, 'speech_available', return_value=True), \
                patch('cozmonaute.robot.threading.Thread'):
            self.s.command('program_start', {'program': document([{'op': 'speech', 'text': 'Bonjour !'}])})
        self.c.cancel_anim.reset_mock()
        step = self.s.program.current
        with patch.object(self.s.media, 'synthesize', return_value=self.sentence):
            self.s._program_speech(step, 'fr')
        finished_at = None
        for _ in range(4 * 30):
            self.frame()
            self.s._program_tick(self.clock.now)
            if finished_at is None and self.s.program.state == 'finished':
                finished_at = self.clock.now
                self.finished_after_playback = self.all_sound_played()
        self.assertEqual(self.s.program.state, 'finished')
        self.assertEqual(self.s.program.results[0]['evidence'], 'audio_played')
        # Every frame of the sentence reached the robot and was played before the step ended.
        self.assertEqual(self.sent_audio(), self.sentence)
        self.assertTrue(self.finished_after_playback)
        # Nothing was cancelled while the sentence was queued or playing.
        sent = self.c.conn.sent
        first = sent.index(self.sentence[0])
        last = max(i for i, p in enumerate(sent) if isinstance(p, OutputAudio))
        self.assertFalse(any(isinstance(p, EndAnimation) for p in sent[first:last]))
        self.c.cancel_anim.assert_called_once()           # the final cleanup, after the step

    def test_companion_reaction_does_not_cut_interface_speech(self):
        self.s.brain.start(self.clock.now)
        self.frames(1)
        with patch.object(self.s.media, 'synthesize', return_value=self.sentence):
            self.s.command('speech', {'text': 'Bonjour'})
        self.frames(.3)
        self.c.cancel_anim.reset_mock()
        # Past the sentence's wall-clock length plus Cozmonaute's former 0.3 s margin, the robot still plays it.
        self.frames(1.0)
        self.assertFalse(self.all_sound_played())
        self.assertTrue(self.s.motion.speaking(self.c))
        self.assertFalse(self.s._play_fast_reaction('cube_startle', self.c, self.clock.now))
        clip = PreprocessedClip({0: [DisplayImage(image=b'eyes')]})
        self.assertEqual(self.s.motion.play_clip('compagnon', self.c, clip).code, 'speaking')
        self.c.cancel_anim.assert_not_called()
        while self.s.motion.speaking(self.c):
            self.frame()
        self.assertTrue(self.all_sound_played())
        self.assertEqual(self.sent_audio(), self.sentence)
        self.assertTrue(self.s._play_fast_reaction('cube_startle', self.c, self.clock.now))

    def test_stop_still_cuts_speech_at_once(self):
        self.frames(1)
        with patch.object(self.s.media, 'synthesize', return_value=self.sentence):
            self.s.command('speech', {'text': 'Bonjour'})
        self.frames(.2)
        self.s.command('stop', {})
        self.assertFalse(self.c.anim_controller.queue.audio_queue)
        self.assertFalse(self.s.motion.speaking(self.c))
        self.assertLess(len(self.sent_audio()), len(self.sentence))


if __name__ == '__main__':
    unittest.main()
