"""Pure timeline validation, constrained trajectories and playable packet output."""

from copy import deepcopy
import json
import math
import unittest

import numpy as np
from pycozmo.anim import PreprocessedClip
from pycozmo.protocol_encoder import (AnimBackpackLights, AnimHead, AnimLift,
                                      DisplayImage, OutputAudio)

from cozmonaute import i18n
from cozmonaute.audio import FRAME_SAMPLES, ROBOT_SAMPLE_RATE, pcm_to_packets
from cozmonaute.creations import CreationError, MAX_DURATION_MS, parse_animation
from cozmonaute.animation_editor import (
    EASINGS, FACE_LIMITS, FRAME_MS, HEAD_MAX_DEG, HEAD_MIN_DEG,
    LIFT_MAX_MM, LIFT_MIN_MM, MAX_AUDIO_PEAK, MAX_HEAD_SPEED_DEG_S,
    MAX_LIFT_SPEED_MM_S, MAX_PREVIEW_FRAMES, MAX_SOUND_FRAMES, MAX_VOLUME,
    Timeline, ease, parse_timeline, preview_timeline, sample_timeline,
)
from cozmonaute.protection import MotionGate
from cozmonaute.sequences import face_params
from cozmonaute.vocalizations import Personality, synthesize
from support.creation_clips import play_timeline


def document(tracks=None, duration_ms=1200, **changes):
    result = {'version': 2, 'kind': 'animation', 'name': 'salut', 'label': 'Salut',
              'duration_ms': duration_ms, 'tracks': tracks if tracks is not None else {
                  'face': [{'at_ms': 0, 'params': {}},
                           {'at_ms': 600, 'params': {'look': .6, 'lid': .3}, 'ease': 'doux'}]}}
    result.update(changes)
    return result


def full_document():
    return document({
        'face': [{'at_ms': 0, 'params': {}},
                 {'at_ms': 400, 'params': {'shift_x': 5, 'scale_y': .8,
                                          'left': {'lid': .4}, 'right': {'height': 1.2}}, 'ease': 'élan'}],
        'head': [{'at_ms': 0, 'angle_deg': 0}, {'at_ms': 600, 'angle_deg': 15, 'ease': 'doux'}],
        'lift': [{'at_ms': 0, 'height_mm': 32}, {'at_ms': 600, 'height_mm': 45, 'ease': 'rebond'}],
        'lights': [{'at_ms': 0, 'color': [0, 40, 80]}, {'at_ms': 600, 'color': [30, 0, 80]}],
        'sound': [{'at_ms': 200, 'voice': {'emotion': 'joie', 'pitch_hz': 440, 'seed': 12}}],
    })


class CurveTests(unittest.TestCase):
    def test_endpoints_bounds_and_aliases(self):
        for curve in EASINGS:
            with self.subTest(curve=curve):
                self.assertEqual(ease(curve, -10), 0)
                self.assertEqual(ease(curve, 10), 1)
                self.assertTrue(all(math.isfinite(ease(curve, i / 100)) for i in range(101)))
        for alias, name in [('in_out', 'doux'), ('elastic_out', 'rebond'),
                            ('back_out', 'élan'), ('elan', 'élan')]:
            self.assertEqual(ease(alias, .7), ease(name, .7))
        self.assertEqual(ease('linear', .25), .25)
        self.assertEqual(ease('doux', .5), .5)
        self.assertLess(ease('doux', .1), ease('linear', .1))
        self.assertGreater(ease('doux', .9), ease('linear', .9))
        self.assertEqual(ease('step', .99), 0)
        self.assertEqual(ease('step', 1), 1)

    def test_anticipation_bounce_and_continuity(self):
        self.assertLess(ease('élan', .2), 0)
        self.assertGreater(ease('élan', .8), 1)
        self.assertGreater(ease('rebond', .36), ease('rebond', .55))
        for boundary in (1 / 2.75, 2 / 2.75, 2.5 / 2.75):
            self.assertAlmostEqual(ease('rebond', boundary - 1e-8),
                                   ease('rebond', boundary + 1e-8), places=6)
        for value in ('?', None, [], True):
            with self.assertRaises(CreationError):
                ease(value, .5)
        for value in (True, '1', float('nan'), float('inf')):
            with self.assertRaises(CreationError):
                ease('linear', value)


class ValidationTests(unittest.TestCase):
    def test_round_trip_copy_aliases_and_old_parser_dispatch(self):
        source = full_document()
        before = deepcopy(source)
        timeline = parse_timeline(source)
        self.assertEqual(source, before)
        canonical = timeline.to_document()
        self.assertEqual(parse_timeline(json.loads(json.dumps(canonical))).to_document(), canonical)
        source['tracks']['face'][0]['params']['lid'] = 1
        self.assertEqual(timeline.tracks['face'][0].value, tuple(face_params()))
        canonical['tracks']['face'][0]['parameters'][0] = 30
        self.assertEqual(timeline.tracks['face'][0].value[0], 0)
        self.assertIsInstance(parse_animation(before, None, lambda _: True, None), Timeline)
        alias = parse_timeline(document({'head': [{'at': 500, 'deg': 10}],
                                         'lift': [{'at': 600, 'mm': 42}],
                                         'lights': [{'at': 0, 'rgb': [1, 2, 3]}]}))
        self.assertEqual(alias.tracks['head'][0].at_ms, 500)
        self.assertEqual(alias.tracks['lift'][0].value, 42)

    def test_clamps_all_physical_values_with_french_messages(self):
        timeline = parse_timeline(document({
            'face': [{'at_ms': -50, 'params': {'shift_x': 500, 'lid': 4, 'height': -4, 'scale_x': 9}}],
            'head': [{'at_ms': 0, 'angle_deg': 100}],
            'lift': [{'at_ms': 0, 'height_mm': -20}],
            'lights': [{'at_ms': 50000, 'color': [-10, 300, 2.7]}],
            'sound': [{'at_ms': 0, 'volume': 3, 'voice': {'emotion': 'peur',
                       'intensity': 5, 'pitch_hz': 900, 'syllables': 10, 'seed': -4}}],
        }, duration_ms=50000))
        self.assertEqual(timeline.duration_ms, MAX_DURATION_MS)
        self.assertEqual(timeline.tracks['head'][0].value, HEAD_MAX_DEG)
        self.assertEqual(timeline.tracks['lift'][0].value, LIFT_MIN_MM)
        self.assertEqual(timeline.tracks['lights'][0].value, (0, 255, 3))
        self.assertEqual(timeline.tracks['lights'][0].at_ms, MAX_DURATION_MS)
        sound = timeline.tracks['sound'][0].value
        self.assertEqual(sound['volume'], MAX_VOLUME)
        self.assertEqual(sound['voice'], {'emotion': 'peur', 'intensity': 1, 'pitch_hz': 650,
                                           'syllables': 6, 'seed': 0})
        for value, (low, high) in zip(timeline.tracks['face'][0].value, FACE_LIMITS):
            self.assertTrue(low <= value <= high)
        joined = ' '.join(timeline.messages)
        for word in ('Duration', 'Head', 'Lift', 'Face', 'Lights', 'Volume', 'Voice'):
            self.assertIn(word, joined)
        self.assertEqual(len(timeline.messages), len(set(timeline.messages)))
        self.assertGreaterEqual(parse_timeline(document(duration_ms=-5)).duration_ms, 66)

    def test_untrusted_documents_are_rejected(self):
        bad = [None, [], {}, document(version=True), document(version=3), document(kind='sound'),
               document(name='../x'), document(label='x' * 61), document(motion=True), document(motion=0),
               document(duration_ms=True), document(tracks={}), document(tracks=[]),
               document({'wheels': []}), document({'body': []}), document({'face': {}}),
               document({'head': [None]}), document({'head': [{'at_ms': 0}]}),
               document({'head': [{'at_ms': 0, 'at': 0, 'deg': 2}]}),
               document({'head': [{'at_ms': .5, 'deg': 2}]}),
               document({'head': [{'at_ms': 0, 'deg': 2, 'extra': 0}]}),
               document({'head': [{'at_ms': 0, 'deg': 2, 'ease': []}]}),
               document({'head': [{'at_ms': 0, 'deg': 2}, {'at_ms': 1, 'deg': 3}]}),
               document({'face': [{'at_ms': 0, 'parameters': [0] * 42}]}),
               document({'face': [{'at_ms': 0, 'params': {'left': {'extra': 1}}}]}),
               document({'face': [{'at_ms': 0, 'params': {'left': []}}]}),
               document({'face': [{'at_ms': 0, 'params': {'lid': True}}]}),
               document({'lights': [{'at_ms': 0, 'color': [1, 2]}]}),
               document({'sound': [{'at_ms': 0}]}),
               document({'sound': [{'at_ms': 0, 'sound': 'x', 'voice': {'emotion': 'joie'}}]}),
               document({'sound': [{'at_ms': 0, 'sound': 'x' * 161}]}),
               document({'sound': [{'at_ms': 0, 'voice': {'emotion': []}}]}),
               document({'sound': [{'at_ms': 0, 'voice': {'emotion': 'joie', 'seed': .1}}]}),
               document({'sound': [{'at_ms': 0, 'voice': {'emotion': 'joie', 'unknown': 0}}]}),
               document({'head': [{'at_ms': 0, 'deg': 2}] * 2001}),
               document({'sound': [{'at_ms': 0, 'sound': 'x'}] * (MAX_SOUND_FRAMES + 1)}),
               document(label='\ud800'), document(extra=[[[[[[[[[0]]]]]]]]])]
        for value in (None, True, '1', float('nan'), float('inf'), 10 ** 400):
            bad.append(document({'head': [{'at_ms': 0, 'deg': value}]}))
        for item in bad:
            with self.subTest(document=repr(item)[:150]), self.assertRaises(CreationError):
                parse_timeline(item)
        with self.assertRaises(CreationError):
            parse_timeline(document({'sound': [{'at_ms': 0, 'sound': 'missing'}]}), known_sound=lambda _: False)


class SamplingTests(unittest.TestCase):
    def test_curves_are_incoming_and_face_values_hold(self):
        timeline = document({'face': [{'at_ms': 0, 'params': {'shift_x': 0}},
                                     {'at_ms': 400, 'params': {'shift_x': 20}, 'ease': 'linear'}]}, 800)
        sampled = sample_timeline(timeline)
        self.assertEqual(sampled.frames[6]['at_ms'], 200)
        self.assertEqual(sampled.frames[6]['face'][0], 10)
        self.assertEqual(sampled.frames[-1]['face'][0], 20)
        timeline['tracks']['face'][1]['ease'] = 'doux'
        sampled = sample_timeline(timeline)
        self.assertLess(sampled.frames[3]['face'][0], 5)

    def test_motor_ranges_speeds_quantization_and_overshoot(self):
        timeline = document({
            'head': [{'at_ms': 0, 'deg': -100}, {'at_ms': 200, 'deg': 100, 'ease': 'élan'},
                     {'at_ms': 400, 'deg': -100, 'ease': 'rebond'}],
            'lift': [{'at_ms': 0, 'mm': 0}, {'at_ms': 200, 'mm': 200, 'ease': 'élan'}],
            'face': [{'at_ms': 0, 'params': {'lid': 0}},
                     {'at_ms': 400, 'params': {'lid': 1}, 'ease': 'élan'}],
        })
        sampled = sample_timeline(timeline)
        self.assertEqual((sampled.frames[0]['head'], sampled.frames[0]['lift']), (0, 32))
        for left, right in zip(sampled.frames, sampled.frames[1:]):
            seconds = (right['at_ms'] - left['at_ms']) / 1000
            for track, lo, hi, speed in [('head', HEAD_MIN_DEG, HEAD_MAX_DEG, MAX_HEAD_SPEED_DEG_S),
                                         ('lift', LIFT_MIN_MM, LIFT_MAX_MM, MAX_LIFT_SPEED_MM_S)]:
                self.assertTrue(lo <= right[track] <= hi)
                self.assertLessEqual(abs(right[track] - left[track]) / seconds, speed + 1e-6)
            self.assertTrue(all(lo <= v <= hi for v, (lo, hi) in zip(right['face'], FACE_LIMITS)))
        self.assertIn('Head speed limited', ' '.join(sampled.messages))
        self.assertIn('Lift speed limited', ' '.join(sampled.messages))
        self.assertIn('curve overshoot', ' '.join(sampled.messages))

    def test_preview_is_bounded_serializable_and_matches_samples(self):
        timeline = full_document()
        timeline['duration_ms'] = MAX_DURATION_MS
        sampled = sample_timeline(timeline)
        preview = preview_timeline(timeline)
        self.assertLessEqual(len(preview['frames']), MAX_PREVIEW_FRAMES)
        self.assertLess(len(json.dumps(preview)), 60000)
        self.assertEqual((preview['frames'][0]['at_ms'], preview['frames'][-1]['at_ms']), (0, MAX_DURATION_MS))
        by_time = {f['at_ms']: f for f in sampled.frames}
        for frame in preview['frames']:
            self.assertEqual(frame['head_deg'], by_time[frame['at_ms']]['head'])
            self.assertEqual(frame['lift_mm'], by_time[frame['at_ms']]['lift'])
            self.assertEqual(len(frame['parameters']), 43)
        self.assertEqual(preview['sounds'][0]['at_ms'], 200)
        for value in (1, 122, True, .5):
            with self.assertRaises(CreationError):
                preview_timeline(timeline, max_frames=value)
        sound_only = preview_timeline(document({'sound': [{'at_ms': 0, 'sound': 'a'}]}))
        self.assertEqual(sound_only['frames'][0]['parameters'], face_params())
        self.assertEqual((sound_only['frames'][0]['head_deg'], sound_only['frames'][0]['lift_mm']), (0, 32))


def compile_timeline(timeline, load_sound=None, **options):
    """The timeline compiled to a FlatBuffers clip and played like an original clip (no resources)."""
    return play_timeline(timeline, load_sound, **options)[0]


class CompileTests(unittest.TestCase):
    def test_playable_round_trip_motor_segments_and_still_mode(self):
        timeline = parse_timeline(full_document())
        compiled = compile_timeline(timeline)
        second = compile_timeline(parse_timeline(timeline.to_document()))
        self.assertIsInstance(compiled, PreprocessedClip)
        self.assertFalse(MotionGate.has_wheels(compiled))
        self.assertEqual(list(compiled.keyframes), list(second.keyframes))
        for at, packets in compiled.keyframes.items():
            self.assertEqual([type(p) for p in packets], [type(p) for p in second.keyframes[at]])
            for first, other in zip(packets, second.keyframes[at]):
                if isinstance(first, DisplayImage):
                    self.assertEqual(first.image, other.image)
                if isinstance(first, OutputAudio):
                    self.assertEqual(first.samples, other.samples)
                if isinstance(first, (AnimHead, AnimLift)):
                    self.assertGreaterEqual(first.duration_ms, 66)
        sampled = sample_timeline(timeline)
        for index in range(0, len(sampled.frames) - 2, 2):
            packets = compiled.keyframes[sampled.frames[index]['at_ms']]
            head = next(p for p in packets if isinstance(p, AnimHead))
            lift = next(p for p in packets if isinstance(p, AnimLift))
            self.assertEqual(head.angle_deg, sampled.frames[index + 2]['head'])
            self.assertEqual(lift.height_mm, sampled.frames[index + 2]['lift'])
        still = compile_timeline(timeline, still=True)
        self.assertFalse(any(isinstance(p, (AnimHead, AnimLift)) for ps in still.keyframes.values() for p in ps))
        self.assertEqual(tuple(compiled.keyframes[1200][-1].colors), (0,) * 5)

    def test_sound_alignment_and_seeded_synthesis(self):
        timeline = document({'face': [{'at_ms': 0, 'params': {}}],
                             'sound': [{'at_ms': 400, 'volume': .5,
                                        'voice': {'emotion': 'surprise', 'seed': 12, 'pitch_hz': 440}}]})
        clip = compile_timeline(timeline)
        voice = synthesize('surprise', personality=Personality(base_pitch=440), seed=12)
        expected = pcm_to_packets(np.rint(voice.samples.astype(float) * .5).astype(np.int16))
        actual = {at: p for at, ps in clip.keyframes.items() for p in ps if isinstance(p, OutputAudio)}
        start_index = 12
        for index, packet in enumerate(expected):
            at = round((start_index + index) * FRAME_MS)
            if at in actual:
                self.assertEqual(actual[at].samples, packet.samples)
            else:   # silent frames at the end of the sound are not sent, as for original clips
                self.assertFalse(any(packet.samples))
        self.assertTrue(all(not any(actual[at].samples) for at in actual if at < 400))
        cue = clip.sound_cues[0]
        self.assertEqual(cue['at_ms'], 400)
        self.assertAlmostEqual(cue['onset_ms'], 400 + voice.timing.onset * 1000)
        self.assertAlmostEqual(cue['peak_ms'], 400 + voice.timing.peak * 1000)
        self.assertAlmostEqual(cue['end_ms'], 400 + voice.duration * 1000)

    def test_mixing_peak_limit_existing_pcm_and_duration(self):
        source = np.full(FRAME_SAMPLES * 3, 20000, dtype=np.int16)
        timeline = document({'sound': [{'at_ms': 200, 'sound': 'a', 'volume': .8},
                                        {'at_ms': 200, 'sound': 'b', 'volume': .8}]})
        clip, compiled = play_timeline(timeline, lambda _: source)
        self.assertEqual(np.max(clip.pcm), MAX_AUDIO_PEAK)
        self.assertTrue(np.all(clip.pcm[:6 * FRAME_SAMPLES] == 0))
        self.assertIn('Mix volume limited', ' '.join(clip.messages))
        self.assertEqual(len(clip.sound_cues), 2)
        self.assertEqual(len(compiled.pcm), 1)      # the same PCM is stored once
        late = document({'sound': [{'at_ms': MAX_DURATION_MS - 800, 'sound': 'a'},
                                   {'at_ms': MAX_DURATION_MS, 'sound': 'a'}]}, MAX_DURATION_MS)
        clip = compile_timeline(late, load_sound=lambda _: np.ones(ROBOT_SAMPLE_RATE))
        self.assertLessEqual(clip.duration_ms, MAX_DURATION_MS)
        self.assertLessEqual(max(clip.keyframes), MAX_DURATION_MS)
        self.assertIn('Sound shortened', ' '.join(clip.messages))
        self.assertLessEqual(clip.sound_cues[0]['end_ms'], MAX_DURATION_MS - 660)

    def test_pcm_validation_and_starting_pose(self):
        timeline = document({'sound': [{'at_ms': 0, 'sound': 'a'}]})
        with self.assertRaises(CreationError):
            compile_timeline(timeline)
        for pcm in (None, 'bytes', np.array(3), [True], [[1]], [[1], []], [float('nan')], [float('inf')],
                    ['1'], np.zeros(ROBOT_SAMPLE_RATE * 31)):
            with self.subTest(pcm=type(pcm)), self.assertRaises(CreationError):
                compile_timeline(timeline, load_sound=lambda _: pcm)
        def unavailable(_):
            raise KeyError('missing')
        with self.assertRaises(CreationError):
            compile_timeline(timeline, load_sound=unavailable)
        clip = compile_timeline(timeline, load_sound=lambda _: [1e200, -1e200])
        self.assertIn('16-bit PCM range', ' '.join(clip.messages))
        pose = document({'head': [{'at_ms': 0, 'deg': 20}], 'lift': [{'at_ms': 0, 'mm': 45}]})
        sampled = sample_timeline(pose, initial_head_deg=20, initial_lift_mm=45)
        self.assertEqual(sampled.frames[0]['head'], 20)
        self.assertFalse(sampled.messages)
        played = compile_timeline(pose, initial_head_deg=20, initial_lift_mm=45)
        self.assertFalse(played.messages)
        self.assertIn('Head speed limited', ' '.join(compile_timeline(pose).messages))

    def test_extreme_faces_render_and_all_packets_encode_on_wire(self):
        timeline = document({
            'face': [{'at_ms': 0, 'parameters': [float(lo) for lo, _ in FACE_LIMITS]},
                     {'at_ms': 400, 'parameters': [float(hi) for _, hi in FACE_LIMITS], 'ease': 'élan'}],
            'head': [{'at_ms': 0, 'deg': 44.5}],
            'lift': [{'at_ms': 0, 'mm': 92}],
            'lights': [{'at_ms': 0, 'rgb': [255, 255, 255]}],
            'sound': [{'at_ms': 200, 'voice': {'emotion': 'babil', 'pitch_hz': 650, 'syllables': 6}}],
        })
        clip = compile_timeline(timeline)
        for packets in clip.keyframes.values():
            for packet in packets:
                self.assertTrue(packet.to_bytes())

    def test_dense_face_timeline_remains_valid_after_parameter_expansion(self):
        timeline = document({'face': [{'at_ms': round(i * FRAME_MS), 'params': {'look': .2}}
                                      for i in range(500)]}, MAX_DURATION_MS)
        parsed = parse_timeline(timeline)
        canonical = parsed.to_document()
        self.assertEqual(parse_timeline(canonical).to_document(), canonical)
        self.assertEqual(len(preview_timeline(parsed)['frames']), MAX_PREVIEW_FRAMES)

    def test_long_clip_has_one_packet_per_robot_frame_without_drift(self):
        timeline = document({'sound': [{'at_ms': 0, 'sound': 'long'}]}, MAX_DURATION_MS)
        clip = compile_timeline(timeline, load_sound=lambda _: np.full(ROBOT_SAMPLE_RATE * 29, 1000))
        indices = [round(at * 30 / 1000) for at, ps in clip.keyframes.items()
                   if any(isinstance(p, OutputAudio) for p in ps)]
        self.assertEqual(indices, list(range(870)))
        self.assertEqual(max(clip.keyframes), MAX_DURATION_MS)


class FrenchMessageTests(unittest.TestCase):
    def setUp(self):
        i18n.set_language('fr')
        self.addCleanup(i18n.set_language, 'en')

    def test_clamp_messages_keep_their_french_wording(self):
        timeline = parse_timeline(document({
            'head': [{'at_ms': 0, 'deg': -100}],
            'lift': [{'at_ms': 0, 'mm': 0}],
            'lights': [{'at_ms': 0, 'rgb': [0, 255, 3]}],
        }, duration_ms=1))
        joined = ' '.join(timeline.messages)
        for text in ('Durée limitée aux possibilités du robot.', 'Tête\u00a0: position limitée entre -25 et 44.',
                     'Bras\u00a0: position limitée entre 32 et 92.'):
            self.assertIn(text, joined)

    def test_errors_are_translated(self):
        with self.assertRaises(CreationError) as raised:
            parse_timeline(document({}))
        self.assertEqual(str(raised.exception), 'Ajoutez au moins un point clé.')


if __name__ == '__main__':
    unittest.main()
