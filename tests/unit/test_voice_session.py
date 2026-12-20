"""Voice session boundary, factual learning and v2 media regressions."""
import io
from pathlib import Path
import random
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

import numpy as np
from pycozmo.anim import PreprocessedClip
from pycozmo.protocol_encoder import AnimHead, DisplayImage, OutputAudio

from cozmonaute import speech_development as p, vocalizations as v
from cozmonaute.creations import CreationError
from cozmonaute.animation_editor import compile_timeline, parse_timeline, preview_timeline
from cozmonaute.media import MediaLibrary
from cozmonaute.sequences import MAX_VOICE_VISUAL_DELAY_MS, with_voice
from support.voice_session import timeline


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
