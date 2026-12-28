"""Speech held by the motion gate until the robot has played it (motion-protection.md, "Held speech")."""
import unittest
from unittest.mock import Mock

from pycozmo.anim import PreprocessedClip
from pycozmo.protocol_encoder import AnimBody, DisplayImage, OutputAudio

from cozmonaute.protection import MotionGate
from cozmonaute.sequences import shake_reaction


def face_clip():
    return PreprocessedClip({0: [DisplayImage(image=b'eyes')], 500: [DisplayImage(image=b'eyes')]})


class SpeechHoldTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.client = Mock()
        self.client.anim_controller.sound_pending.return_value = True
        self.state = dict(connected=True, state_at=self.now, edges_safe=True,
                          known_floor=True, clearance_mm=150, companion_wheels=True)
        self.gate = MotionGate(self.client, state=lambda: self.state, clock=lambda: self.now)
        self.speech = [OutputAudio(samples=bytes(744))] * 60      # 2 s

    def calls(self):
        return [name for name, _, _ in self.client.mock_calls]

    def test_companion_clip_waits_until_the_robot_has_played_interface_speech(self):
        self.assertIsNone(self.gate.audio('interface', self.client, self.speech))
        # Past the sentence's wall-clock length the robot still reports sound to play (lead, latency).
        self.now += 2.5
        refusal = self.gate.play_clip('compagnon', self.client, face_clip())
        self.assertEqual(refusal.code, 'speaking')
        self.assertNotIn('play_anim_ppclip', self.calls())
        self.assertNotIn('cancel_anim', self.calls())
        self.assertTrue(self.gate.speech_blocks('compagnon', self.client))

        self.client.anim_controller.sound_pending.return_value = False
        # The reports run ahead of the robot by the frames in flight at PyCozmo's first report: a short tail.
        self.assertEqual(self.gate.play_clip('compagnon', self.client, face_clip()).code, 'speaking')
        self.now += .5
        self.assertIsNone(self.gate.play_clip('compagnon', self.client, face_clip()))
        self.assertIn('play_anim_ppclip', self.calls())
        self.assertEqual(self.gate.speech_ended, 'played')

    def test_sequence_speech_blocks_companion_and_sequence_clips(self):
        self.gate.audio('sequence', self.client, self.speech)
        self.assertEqual(self.gate.play_clip('sequence', self.client, face_clip()).code, 'speaking')
        self.assertEqual(self.gate.play_clip('compagnon', self.client, face_clip()).code, 'speaking')

    def test_stop_safety_physical_reactions_and_the_user_still_cut_speech(self):
        for origin in ('securite', 'secousse', 'interface'):
            self.gate.audio('compagnon', self.client, self.speech)
            clip = shake_reaction('startle') if origin == 'secousse' else face_clip()
            result = self.gate.play_clip(origin, self.client, clip)
            self.assertTrue(result is None or result, (origin, result))
            if result:
                self.gate.finish(result)
            self.assertIsNone(self.gate.speech, origin)
            self.assertEqual(self.gate.speech_ended, 'cut')
        self.gate.audio('interface', self.client, self.speech)
        self.gate.stop(self.client)
        self.assertIsNone(self.gate.speech)
        self.assertEqual(self.gate.speech_ended, 'stopped')
        self.assertIn('cancel_anim', self.calls())

    def test_a_life_transition_is_not_refused(self):
        self.gate.audio('interface', self.client, self.speech)
        self.assertIsNone(self.gate.play_clip('compagnon', self.client, face_clip(), lifecycle=True))

    def test_without_robot_reports_speech_is_held_for_its_length_and_the_latency(self):
        del self.client.anim_controller.sound_pending
        self.gate.audio('interface', self.client, self.speech)
        self.now += 2.9
        self.assertTrue(self.gate.speaking(self.client))
        self.now += .2
        self.assertFalse(self.gate.speaking(self.client))
        self.assertEqual(self.gate.speech_ended, 'elapsed')

    def test_a_robot_that_never_confirms_does_not_block_the_companion_for_good(self):
        self.gate.audio('interface', self.client, self.speech)
        self.now += 2 * 1.25 + 3
        self.assertFalse(self.gate.speaking(self.client))
        self.assertIsNone(self.gate.play_clip('compagnon', self.client, face_clip()))

    def test_speech_first_ends_a_companion_wheel_clip_whose_expiry_would_clear_it(self):
        wheels = PreprocessedClip({0: [AnimBody(speed=20)], 1000: [AnimBody(speed=0)]})
        lease = self.gate.play_clip('compagnon', self.client, wheels)
        self.assertTrue(lease)
        self.client.reset_mock()
        self.gate.audio('interface', self.client, self.speech)
        self.assertEqual(lease.stopped_by, 'preempted')
        calls = self.calls()
        self.assertLess(calls.index('cancel_anim'), calls.index('anim_controller.play_audio'))
        # The lease is gone: its deadline can no longer clear the sentence.
        self.now += 1.5
        self.client.reset_mock()
        self.gate.tick()
        self.assertNotIn('cancel_anim', self.calls())

    def test_an_interface_clip_with_sound_is_held_like_speech(self):
        clip = PreprocessedClip({0: [OutputAudio(samples=bytes(744))], 1000: [DisplayImage(image=b'eyes')]})
        self.gate.play_clip('interface', self.client, clip)
        self.assertEqual(self.gate.play_clip('compagnon', self.client, face_clip()).code, 'speaking')
        self.gate.play_clip('interface', self.client, face_clip())
        self.assertIsNone(self.gate.speech)


if __name__ == '__main__':
    unittest.main()
