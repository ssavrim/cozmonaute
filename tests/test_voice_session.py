"""Voice session boundary, factual learning and v2 media regressions."""
import io
import math
from pathlib import Path
import random
import queue
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

import numpy as np
from pycozmo.anim import PreprocessedClip
from pycozmo.protocol_encoder import AnimHead, AnimLift, DisplayImage, OutputAudio

from cozmonaute import speech_development as p, vocalizations as v
from cozmonaute.creations import CreationError
from cozmonaute.animation_editor import compile_timeline, parse_timeline, preview_timeline
from cozmonaute.media import MediaLibrary
from cozmonaute.reactions import voice_emotion
from cozmonaute.robot import (RobotError, RobotSession, PROVISIONAL_CREATION_HEAD_TOLERANCE_DEG,
                              PROVISIONAL_CREATION_LIFT_TOLERANCE_MM)
from cozmonaute.memory import MemoryClosed
from cozmonaute.sequences import MAX_VOICE_VISUAL_DELAY_MS, with_voice
from support.robot import FakeRobot, place
from support.life_session import SessionFixture


def timeline(sound=True):
    tracks = {'head': [{'at_ms': 0, 'deg': -20}, {'at_ms': 500, 'deg': 20}],
              'face': [{'at_ms': 0, 'params': {'look': .2}}]}
    if sound:
        tracks['sound'] = [{'at_ms': 0, 'voice': {'emotion': 'joie'}}]
    return {'version': 2, 'kind': 'animation', 'name': 'voix', 'duration_ms': 1000, 'tracks': tracks}


class VoiceSessionTests(SessionFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.born()
        self.c = self.s.client
        self.c.enable_animations = lambda enabled: None
        self.played = []
        self.c.play_anim_ppclip = self.played.append
        self.c.anim_controller = SimpleNamespace(play_audio=lambda audio: None)
        self.s.brain.start(time.monotonic())

    def play(self, situation):
        self.s.state_at = time.monotonic()
        with patch.object(self.s, '_build_expression_clip', return_value=PreprocessedClip({
                0: [], 200: [AnimHead(duration_ms=100, angle_deg=10)], 1000: []})), \
                patch.object(self.s.motion, 'play_clip', side_effect=lambda origin, client, clip: self.played.append(clip)):
            return self.s._try_play_companion_clip('rea:joie', None, self.s.brain_generation,
                                                   self.c, False, situation, still=True)

    def test_emotions_replace_authored_audio_on_the_same_timeline(self):
        for situation, emotion in [('game_win', 'joie'), ('cube_sad', 'tristesse'),
                                   ('picked_up', 'peur'), ('game_sleep', 'fatigue'),
                                   ('notice', 'curiosite')]:
            with self.subTest(situation=situation), patch('cozmonaute.robot.vocalizations.synthesize', wraps=v.synthesize) as synth:
                self.assertTrue(self.play(situation))
                self.assertEqual(synth.call_args.args[0], emotion)
                clip = self.played[-1]
                self.assertTrue(any(isinstance(packet, OutputAudio) for ps in clip.keyframes.values() for packet in ps))
                head_at = next(at for at, ps in clip.keyframes.items()
                               if any(isinstance(packet, AnimHead) for packet in ps))
                self.assertGreaterEqual(head_at, 200)
                self.assertLessEqual(head_at, 200 + MAX_VOICE_VISUAL_DELAY_MS)

    def test_stop_cancels_audio_and_blocks_a_prepared_worker(self):
        self.play('game_win')
        generation = self.s.brain_generation
        self.s.command('stop', {})
        count = len(self.played)
        self.assertIn(('cancel',), self.c.commands)
        self.s._try_play_companion_clip('rea:joie', None, generation, self.c, False, 'game_win')
        self.assertEqual(len(self.played), count)
        self.assertIsNone(self.s._voice_pending)

    def test_volume_and_disable_never_raise_the_speaker_setting(self):
        self.s.command('volume', {'percent': 7})
        self.play('game_win')
        self.assertEqual([call for call in self.c.commands if call[0] == 'volume'], [('volume', 4587)])
        self.s.command('voice_settings', {'vocalisations': False})
        self.play('game_win')
        self.assertFalse(any(isinstance(packet, OutputAudio) for ps in self.played[-1].keyframes.values() for packet in ps))
        self.assertFalse(self.s.status()['voix']['vocalisations'])

    def test_factual_events_progress_and_survive_reconnection(self):
        self.born(days=31, stage='adulte')
        for _ in range(18):
            self.s._remember('visage_vu', subject=self.s._person('Alice'))
        for _ in range(10):
            self.s._remember('jeu_fini', data={'jeu': 'tap'})
        self.s._life_tick(force=True)
        self.assertEqual(self.s.speech_stage, p.SPEECH_PHRASES_COURTES)
        self.assertGreater(self.s.status()['voix']['vocabulaire'], 0)
        original = self.s.voice_personality
        vocabulary = self.s.vocabulary
        self.s.memoire.flush()
        self.reconnect()
        self.assertEqual(self.s.voice_personality, original)
        self.assertEqual(self.s.vocabulary, vocabulary)

    def test_honest_planner_and_piper_fallback_do_not_use_legacy_phrase(self):
        self.s.speech_stage = p.SPEECH_PHRASES_COURTES
        self.s.vision = SimpleNamespace(registry=SimpleNamespace(labels={1: 'Alice'}), closed=SimpleNamespace(set=lambda: None))
        self.s.face_name = 'Alice'
        for _ in range(4):
            self.s._observe_speech({'type': 'person_met', 'person_id': self.s._person('Alice'), 'name': 'Alice'})
        self.s.speech_rng.seed(0)
        planned = self.s._reaction_utterance('face_known')
        self.assertEqual(planned.text, 'Bonjour Alice !')
        self.assertNotIn('comprend', planned.text)
        with patch.object(self.s.media, 'voice_usable', return_value=False), \
                patch.object(self.s.media, 'synthesize') as speak:
            self.assertTrue(self.play('face_known'))
        speak.assert_not_called()
        self.assertEqual(self.s.last_utterance['texte'], '')
        self.assertEqual(self.s.last_utterance['type'], 'babbling')
        with patch.object(self.s.media, 'voice_usable', return_value=True), \
                patch.object(self.s.media, 'synthesize', return_value=[OutputAudio(samples=bytes(744))]) as speak:
            self.assertTrue(self.play('face_known'))
        self.assertEqual(speak.call_args.args[0], 'Bonjour Alice !')
        self.assertIsNone(self.s.vocabulary.words[-1].first_use)
        self.s._voice_tick(self.s._voice_pending['end'] + 1)
        self.assertIsNotNone(self.s.vocabulary.words[-1].first_use)

    def test_stop_after_speech_dispatch_does_not_teach_a_cancelled_utterance(self):
        self.s.speech_stage = p.SPEECH_MOTS_SIMPLES
        for _ in range(3):
            self.s._observe_speech({'type': 'game_won'})
        self.s._speech_new_word = None
        with patch.object(self.s.media, 'voice_usable', return_value=True), \
                patch.object(self.s.media, 'synthesize', return_value=[OutputAudio(samples=bytes(744))]):
            self.assertTrue(self.play('game_win'))
        self.assertIsNotNone(self.s._voice_pending)
        self.s.command('stop', {})
        self.s._voice_tick(time.monotonic() + 100)
        self.assertTrue(all(word.first_use is None for word in self.s.vocabulary.words))

    def test_forgetting_during_synthesis_discards_the_prepared_name(self):
        self.s.speech_stage = p.SPEECH_PRENOMS
        self.s.face_name = 'Alice'
        self.s.vision = SimpleNamespace(registry=SimpleNamespace(labels={1: 'Alice'}),
                                       closed=SimpleNamespace(set=lambda: None))
        for _ in range(4):
            self.s._observe_speech({'type': 'person_met', 'person_id': self.s._person('Alice'), 'name': 'Alice'})
        self.s._speech_new_word = None
        def synthesize(*args):
            self.s.vocabulary = p.Vocabulary()
            self.s.vision.registry.labels = {}
            return [OutputAudio(samples=bytes(744))]
        with patch.object(self.s.media, 'voice_usable', return_value=True), \
                patch.object(self.s.media, 'synthesize', side_effect=synthesize):
            self.assertFalse(self.play('face_known'))
        self.assertFalse(self.played)

    def test_creation_preview_save_load_play_and_refusals(self):
        with tempfile.TemporaryDirectory() as root:
            self.s.media = MediaLibrary(creations_root=root)
            doc = timeline()
            self.s.phase = 'disconnected'
            preview = self.s.command('creation_preview', {'document': doc})
            self.assertTrue(preview['frames'])
            saved = self.s.command('creation_save', {'document': doc})
            self.assertEqual(self.s.command('creation_load', {'name': 'voix'}), saved)
            self.assertFalse(self.played)
            self.s.phase = 'connected'
            self.c.head_angle = SimpleNamespace(radians=math.radians(40))
            self.c.lift_position = SimpleNamespace(height=SimpleNamespace(mm=80))
            with patch.object(self.s.motion, 'play_clip', return_value=None) as gate:
                self.s.command('creation_play', {'name': 'voix'})
            self.assertEqual(gate.call_args.args[0], 'interface')
            clip = gate.call_args.args[2]
            head = next(p for p in clip.keyframes[0] if isinstance(p, AnimHead))
            self.assertLessEqual(abs(head.angle_deg - 40), 4)
            for activity in ('game', 'program', 'navigation'):
                with self.subTest(activity=activity), patch.object(self.s, activity, SimpleNamespace(active=True)):
                    with self.assertRaisesRegex(RobotError, 'activity'):
                        self.s.command('creation_play', {'document': doc})

    def test_real_vision_queue_keeps_hand_detection_available(self):
        from PIL import Image
        from unittest.mock import Mock
        self.s.vision = SimpleNamespace(queue=queue.Queue(maxsize=1), inference_lock=threading.Lock(),
                                       closed=threading.Event())
        detector = SimpleNamespace(available=True, reason=None, skipped=False, detect=Mock(return_value=[]))
        self.s.hand_detector = detector
        for queued in (False, True):
            if queued:
                self.s.vision.queue.put(object())
            self.s.hand_worker_lock.acquire()
            with patch.object(self.s, '_hands_available', return_value=True), \
                    patch.object(self.s, '_process_hand_frame'), patch.object(self.s, '_set_camera'):
                self.s._run_hand_frame(self.c, Image.new('RGB', (16, 16)), time.monotonic(), self.s._hand_token())
            self.assertTrue(self.s.mains_status['disponible'])
        detector.detect.assert_called_once()

    def test_game_word_stays_related_to_an_actual_game(self):
        self.s.speech_stage = p.SPEECH_MOTS_SIMPLES
        for _ in range(3):
            self.s._observe_speech({'type': 'game_played', 'game': 'feu_vert'})
        self.s.game_recorded = True  # A finished game must not leak into other reactions.
        for situation in ('picked_up', 'falling', 'notice', 'angry', 'colour_found'):
            with self.subTest(situation=situation):
                self.assertEqual(self.s._reaction_utterance(situation).text, '')
        self.s._speech_new_word = None
        self.assertEqual(self.s._reaction_utterance('game_look').text, 'feu vert')
        self.s.cube_play = SimpleNamespace(game='tap')
        self.addCleanup(setattr, self.s, 'cube_play', None)
        with patch('cozmonaute.robot.speech_development.plan_utterance', wraps=p.plan_utterance) as planner:
            self.s._reaction_utterance('cube_win')
        self.assertEqual(planner.call_args.kwargs['game'], 'tap')

    def test_disabled_or_skipped_vocalization_preserves_authored_audio(self):
        authored = OutputAudio(samples=bytes(744))
        clip = PreprocessedClip({0: [authored], 100: []})
        self.s.command('voice_settings', {'vocalisations': False})
        with patch.object(self.s, '_build_expression_clip', return_value=clip), \
                patch.object(self.s.motion, 'play_clip') as gate:
            self.assertTrue(self.s._try_play_companion_clip('rea:joie', None, self.s.brain_generation,
                                                           self.c, False, 'fun'))
        self.assertIs(gate.call_args.args[2], clip)
        self.assertIs(gate.call_args.args[2].keyframes[0][0], authored)

    def test_offline_setting_survives_the_next_connection(self):
        self.s._disconnect_now()
        self.s.command('voice_settings', {'vocalisations': False})
        self.s.client, self.s.phase = self.c, 'connected'
        self.s._open_memory(self.c, self.s.connection_generation)
        self.assertFalse(self.s.vocalizations_enabled)
        self.s.memoire.flush()
        self.assertFalse(self.s.memoire.load_voice()['enabled'])

    def test_closed_memory_does_not_abort_voice_restore(self):
        self.s.memoire.close()
        self.s._restore_voice()
        self.assertEqual(self.s.vocabulary, p.Vocabulary())
        self.s.memoire.open(self.c.serial_number)
        with patch.object(self.s.memoire, 'load_voice', side_effect=MemoryClosed):
            self.s._restore_voice()
        self.assertEqual(self.s.speech_stage, p.SPEECH_BABILLAGE)
        self.s._voice_setting_pending = False
        with patch.object(self.s.memoire, 'save_voice', side_effect=MemoryClosed):
            self.s._restore_voice()
        self.assertIs(self.s._voice_setting_pending, False)

    def test_reaction_retries_never_teach_vocabulary(self):
        self.s._remember('visage_vu', subject=self.s._person('Alice'))
        self.s._remember('jeu_fini', data={'jeu': 'feu_vert', 'gagne': True})
        vocabulary = self.s.vocabulary
        with patch('cozmonaute.robot.threading.Thread'):
            for _ in range(3):
                self.s._companion_react('face_known', self.c, time.monotonic())
                self.s._companion_react('colour_found', self.c, time.monotonic(), {'couleur': 'bleu'})
                self.s._companion_react('game_win', self.c, time.monotonic())
        self.assertEqual(self.s.vocabulary, vocabulary)
        self.assertEqual(next(w.exposures for w in vocabulary.words if w.text == 'bonjour'), 1)
        self.assertEqual(next(w.exposures for w in vocabulary.words if w.text == 'Alice'), 1)
        self.assertEqual(next(w.exposures for w in vocabulary.words if w.text == 'feu vert'), 1)
        self.assertEqual(next(w.exposures for w in vocabulary.words if w.text == 'bravo'), 1)

    def test_disabling_only_removes_companion_vocal_audio(self):
        from pycozmo.anim_controller import AnimationQueue
        self.play('fun')
        audio_queue = AnimationQueue()
        vocal_packet = self.s._companion_vocal_audio[0]
        other_audio = OutputAudio(samples=bytes(744))
        face = DisplayImage(image=bytes(512))
        audio_queue.put_anim_frame(vocal_packet, face, [])
        audio_queue.put_anim_frame(other_audio, None, [])
        self.c.anim_controller.queue = audio_queue
        generation = self.s.brain_generation
        pending = self.s._voice_pending = {'manual': True}
        self.s.command('voice_settings', {'vocalisations': False})
        self.assertEqual(list(audio_queue.audio_queue), [None, other_audio])
        self.assertIs(audio_queue.image_queue[0], face)
        self.assertIs(self.s._voice_pending, pending)
        self.assertEqual(self.s.brain_generation, generation)
        self.assertNotIn(('cancel',), self.c.commands)

    def test_disabling_during_synthesis_keeps_original_audio(self):
        original = PreprocessedClip({0: [OutputAudio(samples=bytes(744))], 100: []})
        real_synthesize = v.synthesize
        def synthesize(*args, **kwargs):
            self.s.command('voice_settings', {'vocalisations': False})
            return real_synthesize(*args, **kwargs)
        with patch.object(self.s, '_build_expression_clip', return_value=original), \
                patch('cozmonaute.robot.vocalizations.synthesize', side_effect=synthesize), \
                patch.object(self.s.motion, 'play_clip') as gate:
            self.assertTrue(self.s._try_play_companion_clip('rea:joie', None, self.s.brain_generation,
                                                           self.c, False, 'fun'))
        self.assertIs(gate.call_args.args[2], original)
        self.assertFalse(self.s._companion_vocal_audio)
        self.assertIsNone(self.s._voice_pending)

    def test_total_erase_prevents_voice_writes_until_reconnection(self):
        self.s.memory_erase({'portee': 'tout'})
        with patch.object(self.s.memoire, 'save_voice') as save:
            self.s.command('voice_settings', {'vocalisations': False})
            self.s._remember('visage_vu', subject=self.s._person('Alice'))
            self.s._disconnect_now()
        save.assert_not_called()
        self.s.memoire.open(self.c.serial_number)
        self.assertIsNone(self.s.memoire.load_voice())

    def test_timeline_compiles_without_the_session_lock_and_revalidates(self):
        real_compose = self.s.media._compose
        def compose(recipe, **pose):
            self.assertFalse(self.s.lock._is_owned())
            return real_compose(recipe, **pose)
        with tempfile.TemporaryDirectory() as root:
            self.s.media = MediaLibrary(creations_root=root)
            real_compose = self.s.media._compose
            self.s.command('creation_save', {'document': timeline(False)})
            for command, payload in [('creation_play', {'name': 'voix'}),
                                     ('animation', {'name': 'mine:voix'})]:
                for change in ('stop', 'client', 'activity', 'telemetry', 'pose'):
                    with self.subTest(command=command, change=change):
                        self.s.command('resume', {})
                        self.s.brain.start(time.monotonic())
                        self.s.state_at = time.monotonic()
                        client = self.s.client
                        game = self.s.game
                        def altered(recipe, **pose):
                            clip = compose(recipe, **pose)
                            if change == 'stop':
                                self.s.command('stop', {})
                            elif change == 'client':
                                self.s.client = FakeRobot()
                            elif change == 'activity':
                                self.s.game = SimpleNamespace(active=True)
                            elif change == 'telemetry':
                                self.s.state_at = 0
                            else:
                                self.c.head_angle.radians += .1
                            return clip
                        with patch.object(self.s.media, '_compose', side_effect=altered) as build, \
                                patch.object(self.s.motion, 'play_clip') as gate:
                            try:
                                with self.assertRaises(RobotError):
                                    self.s.command(command, payload)
                                gate.assert_not_called()
                                build.assert_called_once()
                            finally:
                                self.s.client, self.s.game = client, game

    def test_creation_pose_accepts_jitter_and_refuses_large_changes(self):
        compose = self.s.media._compose
        for action, payload in [('creation_play', {'document': timeline(False)}),
                                ('animation', {'name': 'mine:voix'})]:
            with tempfile.TemporaryDirectory() as root:
                self.s.media = MediaLibrary(creations_root=root)
                compose = self.s.media._compose
                self.s.command('creation_save', {'document': timeline(False)})
                for axis, tolerance in [('head', PROVISIONAL_CREATION_HEAD_TOLERANCE_DEG),
                                        ('lift', PROVISIONAL_CREATION_LIFT_TOLERANCE_MM)]:
                    for accepted, factor in [(True, .5), (False, 2)]:
                        with self.subTest(action=action, axis=axis, accepted=accepted):
                            self.s.state_at = time.monotonic()
                            self.c.head_angle.radians = 0
                            self.c.lift_position.height.mm = 32
                            def jitter(recipe, **pose):
                                clip = compose(recipe, **pose)
                                if axis == 'head':
                                    self.c.head_angle.radians += math.radians(tolerance * factor)
                                else:
                                    self.c.lift_position.height.mm += tolerance * factor
                                return clip
                            with patch.object(self.s.media, '_compose', side_effect=jitter), \
                                    patch.object(self.s.motion, 'play_clip') as gate:
                                if accepted:
                                    self.s.command(action, payload)
                                    self.assertEqual(gate.call_args.args[0], 'interface')
                                else:
                                    with self.assertRaisesRegex(RobotError, 'posture'):
                                        self.s.command(action, payload)
                                    gate.assert_not_called()

    def test_feu_vert_completion_exposes_win_and_loss_words(self):
        for score, text in [(4, 'bravo'), (3, 'encore')]:
            with self.subTest(score=score):
                game = self.s.game
                now = time.monotonic()
                game.state, game.round, game.deadline = 'feedback', game.ROUNDS, now - 1
                game.results = [{'round': i + 1, 'outcome': 'hit' if i < score else 'miss',
                                 'elapsed_ms': 200 if i < score else None} for i in range(game.ROUNDS)]
                with patch.object(self.s, '_game_problem', return_value=None), \
                        patch.object(self.s, '_apply_game_light'), patch.object(self.s, '_restore_game_light'):
                    self.s._game_tick(now)
                self.assertTrue(self.s.memoire.flush())
                event = self.s.memoire.events(kind='jeu_fini', limit=1)[0]
                self.assertEqual(event['donnees']['gagne'], score >= 4)
                self.assertTrue(any(word.text == text for word in self.s.vocabulary.words))


    def test_real_expressive_clips_align_envelope_peak_to_a_visual_change(self):
        from pycozmo.robot import FRAME_RATE
        from cozmonaute.audio import pcm_to_packets
        for name, emotion in [('rea:joie', 'joie'), ('rea:sommeil', 'fatigue'),
                              ('rea:sursaut', 'surprise'), ('rea:timide', 'tristesse'),
                              ('rea:etude', 'curiosite')]:
            for still in (False, True):
                for seed in (0, 12):
                    with self.subTest(name=name, still=still, seed=seed):
                        original = self.s._build_expression_clip(name, still=still)
                        vocal = v.synthesize(emotion, seed=seed)
                        clip = with_voice(original, pcm_to_packets(vocal.samples), vocal.timing,
                                          urgent=name == 'rea:sursaut')
                        cue = clip.voice_timing
                        self.assertLessEqual(abs(cue['peak_ms'] - cue['visual_peak_ms']), 1000 / FRAME_RATE)
                        packets = clip.keyframes[cue['visual_peak_ms']]
                        self.assertTrue(any(isinstance(packet, (AnimHead, AnimLift, DisplayImage)) for packet in packets))
                        if not any(isinstance(packet, (AnimHead, AnimLift)) for packet in packets):
                            image = next(packet for packet in packets if isinstance(packet, DisplayImage))
                            authored_at = next(at for at, ps in original.keyframes.items()
                                               if any(packet is image for packet in ps))
                            self.assertIn(authored_at, original.voice_accents_ms)
                        audio_at = min(at for at, ps in clip.keyframes.items()
                                       if any(isinstance(packet, OutputAudio) for packet in ps))
                        measured_peak = audio_at + np.argmax(vocal.envelope) * 1000 / vocal.sample_rate
                        self.assertLessEqual(abs(measured_peak - cue['visual_peak_ms']), 1000 / FRAME_RATE)


class VoiceReviewTests(unittest.TestCase):
    def test_visual_alignment_is_bounded_and_urgent_reactions_are_immediate(self):
        head = AnimHead(duration_ms=100, angle_deg=10)
        face = DisplayImage(image=bytes(512))
        original = PreprocessedClip({0: [face], 100: [head], 300: []})
        audio = [OutputAudio(samples=bytes(744))]
        timing = v.Timing(.02, 1.5, 2)
        for urgent in (False, True):
            with self.subTest(urgent=urgent):
                clip = with_voice(original, audio, timing, urgent=urgent)
                head_at = next(at for at, packets in clip.keyframes.items() if head in packets)
                face_at = next(at for at, packets in clip.keyframes.items() if face in packets)
                self.assertEqual(head_at, 100 if urgent else 100 + MAX_VOICE_VISUAL_DELAY_MS)
                self.assertEqual(face_at, head_at - 100)
        self.assertEqual(original.keyframes[0], [face])

    def test_new_game_word_is_not_repeated_during_another_game(self):
        vocab = p.Vocabulary()
        for _ in range(3):
            vocab = p.observe_event(vocab, {'type': 'game_played', 'game': 'feu_vert'})
        for game in (None, 'tap'):
            plan = p.plan_utterance(vocab, 'surprised', p.SPEECH_MOTS_SIMPLES,
                rng=random.Random(1), game=game, new_word_key='game:feu vert')
            self.assertEqual(plan.text, '')
        plan = p.plan_utterance(vocab, 'game_played', p.SPEECH_MOTS_SIMPLES,
            rng=random.Random(1), game='tap', new_word_key='game:feu vert')
        self.assertEqual(plan.text, '')

    def test_falling_contours_at_low_personalities_and_max_duration(self):
        for pitch in (260, 330):
            for emotion in ('tristesse', 'fatigue'):
                vocal = v.synthesize(emotion, personality=v.Personality(pitch), syllables=6)
                active = vocal.pitch_hz[vocal.envelope > .1]
                self.assertGreater(np.median(active[:len(active)//4]), np.median(active[-len(active)//4:]) * 1.2)
                self.assertLessEqual(vocal.duration, v.MAX_DURATION_S)

    def test_rename_between_plan_and_play_does_not_record_usage(self):
        vocab = p.Vocabulary()
        for _ in range(4):
            vocab = p.expose_word(vocab, 'Alice', category='name', person_id='p1')
        utterance = p.plan_utterance(vocab, 'greeting', p.SPEECH_PRENOMS, rng=random.Random(1),
                                     known_people=('p1',), person_id='p1')
        renamed = p.expose_word(vocab, 'Aline', category='name', person_id='p1')
        self.assertEqual(p.record_use(renamed, utterance, 1), renamed)

    def test_event_validation_normalization_and_related_words(self):
        for event in (None, {}, {'type': []}, {'type': 'person_met', 'name': 'Alice'},
                      {'type': 'game_played', 'game': []}, {'type': 'colour_learned', 'colour': 4},
                      {'type': 'gesture_learned'}):
            with self.subTest(event=event), self.assertRaises(ValueError):
                p.observe_event(p.Vocabulary(), event)
        vocab = p.observe_event(p.Vocabulary(), {'type': 'colour_learned', 'colour': ' BLEU '})
        self.assertEqual(vocab.words[0].text, 'bleu')
        for category, text, context in [('game', 'feu vert', {'game': 'feu_vert'}),
                                         ('gesture', 'viens', {'gesture': 'viens'}),
                                         ('sign', 'bonjour', {'sign': 'bonjour'})]:
            vocab = p.Vocabulary()
            for _ in range(3):
                vocab = p.expose_word(vocab, text, category=category)
            plan = p.plan_utterance(vocab, 'related', p.SPEECH_MOTS_SIMPLES, rng=random.Random(1), **context)
            self.assertEqual(plan.text, text)
            self.assertEqual(plan.kind, 'word')
        payload = vocab.to_dict()
        payload['words'][0]['text'] = 'BONJOUR'
        self.assertEqual(p.Vocabulary.from_dict(payload).words[0].text, 'bonjour')
        with self.assertRaises(ValueError):
            p.expose_word(p.Vocabulary(), 'feu vert', category='gesture')

    def test_preview_unknown_keywords_and_redundant_faces(self):
        with self.assertRaises(CreationError):
            preview_timeline(timeline(), unknown=1)
        doc = timeline(False)
        doc['tracks']['face'] *= 1
        doc['tracks']['face'] = [{'at_ms': at, 'params': {'look': .2}} for at in (0, 100, 200)]
        self.assertEqual(len(parse_timeline(doc).tracks['face']), 1)
        clip = compile_timeline(doc)
        self.assertEqual(sum(isinstance(packet, DisplayImage) for ps in clip.keyframes.values()
                             for packet in ps), 1)


class TimelineMediaTests(unittest.TestCase):
    def test_stored_v2_catalog_playback_and_exports_without_original_resources(self):
        with tempfile.TemporaryDirectory() as root:
            library = MediaLibrary(creations_root=root)
            library.external_enabled = False
            doc = library.parse_creation(timeline()).to_document()
            library.creations.save(doc)
            library.creations.save({'version': 2, 'kind': 'animation', 'name': 'broken', 'tracks': None})
            catalog = library.animation_catalog()
            info = next(item for item in catalog if item['id'] == 'mine:voix')
            self.assertTrue(info['sound'])
            self.assertTrue(info['moves_head'])
            self.assertFalse(info['motion'])
            self.assertNotIn('mine:broken', [item['id'] for item in catalog])
            clip = library.build_animation('mine:voix', initial_head_deg=40)
            self.assertEqual(clip.duration_ms, info['duration_ms'])
            for fmt in ('wav', 'bin'):
                content, name, mime = library.export_creation('animation', 'voix', fmt)
                self.assertTrue(content)
                if fmt == 'wav':
                    with wave.open(io.BytesIO(content)) as stream:
                        self.assertEqual(stream.getframerate(), v.ROBOT_SAMPLE_RATE)
                        self.assertEqual(stream.getnchannels(), 1)
                else:
                    self.assertTrue(content.startswith(b'CZTL\x02'))

    def test_stored_and_original_pcm_provider_is_used_for_timeline_audio(self):
        with tempfile.TemporaryDirectory() as root:
            library = MediaLibrary(root=root, creations_root=Path(root) / 'mine')
            library.creations.save({'version': 1, 'kind': 'sound', 'name': 'hello', 'variants': [{'media': '123'}]})
            catalog = SimpleNamespace(media=lambda: {'123': None}, event_ids=lambda: {})
            library._originals = catalog
            doc = timeline()
            doc['tracks']['sound'] = [{'at_ms': 100, 'sound': 'hello'}, {'at_ms': 300, 'sound': '123'}]
            with patch.object(library, '_creation_pcm', return_value=np.ones(1000, dtype=np.int16) * 1500), \
                    patch.object(library, '_timeline_sound', wraps=library._timeline_sound) as load:
                catalog.media_pcm = lambda name: np.ones(1000, dtype=np.int16) * 2000
                clip, _ = library._compose(library.parse_creation(doc))
            self.assertEqual([call.args[0] for call in load.call_args_list], ['hello', '123'])
            self.assertGreater(np.max(clip.pcm), 0)
