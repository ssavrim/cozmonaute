"""Creation recipes use synthetic local resources only."""

from copy import deepcopy
import json
import os
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

from pycozmo import anim as pycozmo_anim
from pycozmo import anim_encoder as anim
from pycozmo.lights import Color

from cozmonaute.creations import (
    AnimationRecipe, CreationError, CreationStore, MAX_DURATION_MS,
    MAX_DOCUMENT_BYTES, MAX_KEYFRAMES, SOUND_ID_BASE, TRACKS, VariantPicker, compose,
    parse_animation, parse_sound,
)


def sound(**changes):
    document = {'version': 1, 'kind': 'sound', 'name': 'beep',
                'variants': [{'media': '123'}]}
    document.update(changes)
    return document


def animation(parts=None, **changes):
    document = {'version': 1, 'kind': 'animation', 'name': 'dance',
                'parts': parts if parts is not None else [{'clip': 'local', 'tracks': ['head']}]}
    document.update(changes)
    return document


def event_id(name):
    return {'Play_Test': (1 << 32) - 1}.get(name)


def parse_s(document):
    return parse_sound(document, lambda name: name in ('123', '456', '789'), event_id)


def parse_a(document):
    return parse_animation(document, lambda name: name == 'local',
                           lambda name: name == 'beep', event_id)


class ParseTests(unittest.TestCase):
    def assert_refused(self, parser, documents):
        for document in documents:
            with self.subTest(document=document):
                with self.assertRaises(CreationError):
                    parser(document)

    def test_header_validation(self):
        for parser, factory in ((parse_s, sound), (parse_a, animation)):
            self.assert_refused(parser, [
                None, [], factory(extra=1), factory(version=True), factory(version=1.0),
                factory(version=2), factory(kind='other'), factory(name='../x'),
                factory(name='Upper'), factory(name='x' * 41), factory(name=''),
                factory(name='x\n'), factory(name=1), factory(label=''),
                factory(label='x' * 61), factory(label=False),
                {key: value for key, value in factory().items() if key != 'name'},
            ])

    def test_sound_defaults_and_events(self):
        recipe = parse_s(sound())
        self.assertEqual((recipe.name, recipe.label), ('beep', 'beep'))
        self.assertEqual((recipe.variants[0].media, recipe.variants[0].event_id,
                          recipe.variants[0].weight, recipe.variants[0].volume),
                         ('123', None, 1.0, 1.0))
        recipe = parse_s(sound(label='Écho', variants=[{'event': 'Play_Test', 'weight': 2,
                                                       'volume': 0.9}]))
        self.assertEqual(recipe.label, 'Écho')
        self.assertEqual(recipe.variants[0].event_id, (1 << 32) - 1)
        self.assertEqual(recipe.variants[0].weight, 2)
        self.assertEqual(recipe.variants[0].volume, 0.9)

    def test_sound_validation(self):
        bad_variants = [None, {}, [], [{}] * 17, [None], [{}],
                        [{'media': '123', 'event': 'Play_Test'}],
                        [{'media': 'missing'}], [{'media': 123}],
                        [{'event': 'missing'}], [{'event': False}],
                        [{'media': '123', 'extra': 1}]]
        for field, values in (
                ('weight', [0, -1, 101, True, None, '1', float('nan'), float('inf')]),
                ('volume', [-0.1, 1.1, False, [], float('nan'), float('-inf')])):
            bad_variants.extend([[{'media': '123', field: value}] for value in values])
        self.assert_refused(parse_s, [sound(variants=v) for v in bad_variants])
        self.assert_refused(parse_s, [{'version': 1, 'kind': 'sound', 'name': 'beep'}])
        for value in (True, -1, 1 << 32, '1'):
            with self.subTest(resolved=value), self.assertRaises(CreationError):
                parse_sound(sound(variants=[{'event': 'test'}]), lambda _: True, lambda _: value)

    def test_animation_defaults_and_copy(self):
        document = animation([{'clip': 'local', 'tracks': ['head']},
                              {'sound': 'beep', 'at_ms': 2},
                              {'event': 'Play_Test', 'at_ms': 3}])
        before = deepcopy(document)
        recipe = parse_a(document)
        self.assertEqual(document, before)
        self.assertFalse(recipe.motion)
        self.assertEqual(recipe.label, 'dance')
        self.assertEqual(recipe.parts[0], {'clip': 'local', 'tracks': ['head'],
                                           'from_ms': 0, 'to_ms': None, 'at_ms': 0})
        self.assertEqual(recipe.parts[1], {'sound': 'beep', 'at_ms': 2, 'volume': 1})
        self.assertEqual(recipe.parts[2]['event_id'], (1 << 32) - 1)
        document['parts'][0]['tracks'].append('lift')
        self.assertEqual(recipe.parts[0]['tracks'], ['head'])

    def test_animation_parts_validation(self):
        self.assert_refused(parse_a, [animation(parts=p) for p in ([], {}, [None], [{}] * 65)])
        self.assert_refused(parse_a, [animation(motion=v) for v in (0, 1, None, 'true')])
        bad = [{}, {'clip': 'local', 'sound': 'beep', 'tracks': ['head']},
               {'clip': 'local'}, {'clip': 'missing', 'tracks': ['head']},
               {'clip': False, 'tracks': ['head']}, {'clip': 'local', 'tracks': []},
               {'clip': 'local', 'tracks': ['head', 'head']},
               {'clip': 'local', 'tracks': ['other']},
               {'clip': 'local', 'tracks': [False]},
               {'clip': 'local', 'tracks': [['head']]},
               {'clip': 'local', 'tracks': ['wheels']},
               {'clip': 'local', 'tracks': ['head'], 'volume': 1},
               {'clip': 'local', 'tracks': ['head'], 'extra': 1},
               {'clip': 'local', 'tracks': ['head'], 'from_ms': 2, 'to_ms': 2},
               {'clip': 'local', 'tracks': ['head'], 'from_ms': 2, 'to_ms': 1},
               {'sound': 'missing', 'at_ms': 0}, {'event': 'missing', 'at_ms': 0},
               {'sound': 'beep'}, {'event': 'Play_Test'},
               {'sound': 'beep', 'at_ms': 0, 'tracks': ['head']},
               {'keyframes': [], 'at_ms': 0}]
        for field in ('from_ms', 'to_ms', 'at_ms'):
            for value in (-1, True, 1.5, '1', None, float('nan'), float('inf')):
                bad.append({'clip': 'local', 'tracks': ['head'], field: value})
        bad.append({'clip': 'local', 'tracks': ['head'], 'at_ms': MAX_DURATION_MS + 1})
        for kind, name in (('sound', 'beep'), ('event', 'Play_Test')):
            for value in (-1, MAX_DURATION_MS + 1, True, 0.1, float('nan')):
                bad.append({kind: name, 'at_ms': value})
            for value in (-1, 2, True, '1', float('nan'), float('inf')):
                bad.append({kind: name, 'at_ms': 0, 'volume': value})
        self.assert_refused(parse_a, [animation([part]) for part in bad])
        self.assertTrue(parse_a(animation([{'clip': 'local', 'tracks': ['wheels']}], motion=True)).motion)

    def test_keyframe_validation_and_normalization(self):
        frames = [{'track': 'head', 'at_ms': 0, 'duration_ms': 5000, 'angle_deg': -25},
                  {'track': 'lift', 'at_ms': 30, 'duration_ms': 0, 'height_mm': 92},
                  {'track': 'lights', 'at_ms': 40, 'duration_ms': 10, 'color': [0, 255, 12]}]
        recipe = parse_a(animation([{'keyframes': frames}]))
        self.assertEqual(recipe.parts[0]['keyframes'], frames)
        frames[2]['color'][0] = 20
        self.assertEqual(recipe.parts[0]['keyframes'][2]['color'][0], 0)
        bad = [None, {}, {'track': 'other', 'at_ms': 0, 'duration_ms': 0}]
        frame = frames[0]
        for key in frame:
            bad.append({k: v for k, v in frame.items() if k != key})
        for field, values in (
                ('track', [False, [], 'face']), ('at_ms', [-1, 30001, True, 1.5]),
                ('duration_ms', [-1, 5001, False, 1.5, float('nan')]),
                ('angle_deg', [-26, 45, True, '1', float('nan'), float('inf')])):
            bad.extend([dict(frame, **{field: value}) for value in values])
        bad.append(dict(frame, extra=1))
        bad.append(dict(frame, height_mm=1))
        for value in (-1, 93, True, None, float('nan')):
            bad.append(dict(frames[1], height_mm=value))
        for value in ([], [1, 2], [1, 2, 3, 4], [0, -1, 0], [256, 0, 0],
                      [True, 0, 0], [1.5, 0, 0], [float('nan'), 0, 0]):
            bad.append(dict(frames[2], color=value))
        self.assert_refused(parse_a, [animation([{'keyframes': [v]}]) for v in bad])
        self.assert_refused(parse_a, [animation([{'keyframes': v}])
                                     for v in ([], None, [frame] * 201)])


class ComposeTests(unittest.TestCase):
    def test_track_mapping_and_source_independence(self):
        frames = [anim.AnimProceduralFace(100, left_eye=[0] * 19, right_eye=[0] * 19),
                  anim.AnimFaceAnimation(100, 'face'), anim.AnimHeadAngle(100, 10, 10),
                  anim.AnimLiftHeight(100, 10, 20), anim.AnimBackpackLights(100, 10),
                  anim.AnimRobotAudio(100, [4], 0.5, [1.0], False),
                  anim.AnimBodyMotion(100, 10), anim.AnimRecordHeading(100),
                  anim.AnimTurnToRecordedHeading(100, 10), anim.AnimEvent(100, 'test')]
        source = anim.AnimClip('local', frames)
        before = deepcopy(source.to_dict())
        expected = {'face': [0, 1], 'head': [2], 'lift': [3], 'lights': [4],
                    'audio': [5], 'wheels': [6, 7, 8], 'events': [9]}
        for track in TRACKS:
            with self.subTest(track=track):
                recipe = parse_a(animation([{'clip': 'local', 'tracks': [track],
                                              'from_ms': 100, 'at_ms': 20}], motion=True))
                result = compose(recipe, lambda _: source, lambda _: SOUND_ID_BASE)
                self.assertEqual([type(f) for f in result.keyframes],
                                 [type(frames[i]) for i in expected[track]])
                self.assertTrue(all(f.trigger_time_ms == 20 for f in result.keyframes))
                for frame in result.keyframes:
                    frame.trigger_time_ms = 999
                    if isinstance(frame, anim.AnimProceduralFace):
                        frame.left_eye[0] = 9
                    if isinstance(frame, anim.AnimRobotAudio):
                        frame.audio_event_ids.append(8)
                    if isinstance(frame, anim.AnimBackpackLights):
                        frame.left.red = 77
                self.assertEqual(source.to_dict(), before)

    def test_cut_shift_stable_sort_and_audio(self):
        source = anim.AnimClip('local', [anim.AnimHeadAngle(t, 8, i)
                                       for i, t in enumerate((200, 100, 99, 300))])
        recipe = parse_a(animation([
            {'clip': 'local', 'tracks': ['head'], 'from_ms': 100, 'to_ms': 300, 'at_ms': 30},
            {'sound': 'beep', 'at_ms': 30, 'volume': 0.4},
            {'event': 'Play_Test', 'at_ms': 5},
        ]))
        result = compose(recipe, lambda _: source, lambda _: SOUND_ID_BASE + 3)
        self.assertEqual(result.name, 'dance')
        self.assertEqual([f.trigger_time_ms for f in result.keyframes], [5, 30, 30, 130])
        self.assertEqual(result.keyframes[1].angle_deg, 1)
        self.assertEqual(result.keyframes[3].angle_deg, 0)
        self.assertEqual(result.keyframes[3].duration_ms, 8)
        event, custom = result.keyframes[0], result.keyframes[2]
        self.assertEqual(event.audio_event_ids, [(1 << 32) - 1])
        self.assertEqual(custom.audio_event_ids, [SOUND_ID_BASE + 3])
        self.assertEqual(custom.volume, 0.4)
        self.assertEqual(custom.probabilities, [1.0])
        self.assertFalse(custom.has_alts)
        for invalid in (True, 0, SOUND_ID_BASE - 1, 1 << 63):
            with self.assertRaises(CreationError):
                compose(recipe, lambda _: source, lambda _: invalid)

    def test_manual_frames(self):
        recipe = parse_a(animation([{'keyframes': [
            {'track': 'head', 'at_ms': 3, 'duration_ms': 10, 'angle_deg': 44},
            {'track': 'lift', 'at_ms': 2, 'duration_ms': 20, 'height_mm': 92},
            {'track': 'lights', 'at_ms': 1, 'duration_ms': 30, 'color': [1, 2, 255]},
        ]}]))
        result = compose(recipe, None, None)
        lights, lift, head = result.keyframes
        self.assertEqual(head.angle_deg, 44)
        self.assertEqual(head.variability_deg, 0)
        self.assertEqual(lift.height_mm, 92)
        self.assertEqual(lift.variability_mm, 0)
        for light in (lights.left, lights.front, lights.middle, lights.back, lights.right):
            self.assertEqual((light.red, light.green, light.blue, light.ir), (1 / 255, 2 / 255, 1, 0))
        # The packet that the robot receives holds the colour of the recipe, in 5 bits per component.
        clip = pycozmo_anim.PreprocessedClip.from_anim_clip(compose(parse_a(animation([{'keyframes': [
            {'track': 'lights', 'at_ms': 0, 'duration_ms': 30, 'color': [255, 128, 0]}]}])), None, None))
        self.assertEqual(clip.keyframes[0][0].colors[0], Color(rgb=(255, 128, 0)).to_int16())

    def test_limits_and_open_ended_cut(self):
        recipe = parse_a(animation())
        source = anim.AnimClip('local', [anim.AnimHeadAngle(MAX_DURATION_MS - 1, 1)])
        self.assertEqual(len(compose(recipe, lambda _: source, None).keyframes), 1)
        source.keyframes[0].duration_ms = 2
        with self.assertRaises(CreationError):
            compose(recipe, lambda _: source, None)
        source.keyframes = [anim.AnimHeadAngle(MAX_DURATION_MS + 1)]
        with self.assertRaises(CreationError):
            compose(recipe, lambda _: source, None)
        source.keyframes = [anim.AnimHeadAngle()] * MAX_KEYFRAMES
        self.assertEqual(len(compose(recipe, lambda _: source, None).keyframes), MAX_KEYFRAMES)
        source.keyframes.append(anim.AnimHeadAngle())
        with self.assertRaises(CreationError):
            compose(recipe, lambda _: source, None)
        manual = parse_a(animation([{'keyframes': [{'track': 'head', 'at_ms': MAX_DURATION_MS,
                                                   'duration_ms': 1, 'angle_deg': 0}]}]))
        with self.assertRaises(CreationError):
            compose(manual, None, None)


class PickerTests(unittest.TestCase):
    def test_weights_after_excluding_previous(self):
        recipe = parse_s(sound(variants=[{'media': media, 'weight': weight}
                                        for media, weight in [('123', 1), ('456', 2), ('789', 4)]]))
        picker = VariantPicker(random.Random(42))
        transitions = {variant: dict.fromkeys(recipe.variants, 0) for variant in recipe.variants}
        previous = picker.pick(recipe)
        for _ in range(30000):
            current = picker.pick(recipe)
            self.assertNotEqual(previous, current)
            transitions[previous][current] += 1
            previous = current
        for previous, counts in transitions.items():
            total = sum(counts.values())
            for current, count in counts.items():
                expected = 0 if current == previous else current.weight / (7 - previous.weight)
                self.assertAlmostEqual(count / total, expected, delta=0.025)

    def test_initial_weights_and_single_variant(self):
        recipe = parse_s(sound(variants=[{'media': '123'}, {'media': '456', 'weight': 3}]))
        picker = VariantPicker(random.Random(8))
        # Distinct names provide independent first draws without a previous choice.
        count = 0
        for i in range(10000):
            independent = type(recipe)(str(i), recipe.label, recipe.variants)
            count += picker.pick(independent).media == '456'
        self.assertAlmostEqual(count / 10000, 0.75, delta=0.02)
        previous = picker.pick(recipe)
        for _ in range(100):
            current = picker.pick(recipe)
            self.assertNotEqual(previous, current)
            previous = current
        single = parse_s(sound())
        for _ in range(10):
            self.assertEqual(picker.pick(single), single.variants[0])

    def test_equal_duplicate_entries_are_distinct_choices(self):
        recipe = parse_s(sound(variants=[{'media': '123'}, {'media': '123'}]))
        picker = VariantPicker(random.Random(2))
        previous = picker.pick(recipe)
        for _ in range(10):
            current = picker.pick(recipe)
            self.assertIsNot(previous, current)
            previous = current


class StoreTests(unittest.TestCase):
    def test_versioned_timelines_and_legacy_documents_coexist(self):
        from cozmonaute.animation_editor import Timeline, parse_timeline
        from pycozmo.anim_encoder import AnimClip
        new = {'version': 2, 'kind': 'animation', 'name': 'timeline',
               'duration_ms': 800, 'tracks': {
                   'face': [{'at_ms': 0, 'params': {'lid': .4}}],
                   'head': [{'at_ms': 400, 'angle_deg': 10}],
                   'sound': [{'at_ms': 200, 'voice': {'emotion': 'surprise'}}]}}
        with tempfile.TemporaryDirectory() as directory:
            store = CreationStore(directory)
            for item in (sound(), animation(), new):
                store.save(item)
            self.assertEqual(store.get('animation', 'dance'), animation())
            self.assertEqual(store.get('animation', 'timeline'), new)
            self.assertEqual([d['name'] for d in store.list()['animations']], ['dance', 'timeline'])
            self.assertIsInstance(parse_a(store.get('animation', 'dance')), AnimationRecipe)
            parsed = parse_a(store.get('animation', 'timeline'))
            self.assertIsInstance(parsed, Timeline)
            self.assertEqual(parse_timeline(parsed.to_document()).to_document(), parsed.to_document())
            from cozmonaute.creation_clips import compile_timeline
            self.assertIsInstance(compile_timeline(parsed).clip(), AnimClip)

    def test_size_depth_unicode_and_numeric_limits_before_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            store = CreationStore(directory)
            invalid = [sound(label='a' * MAX_DOCUMENT_BYTES), sound(label='\ud800'),
                       sound(label=float('nan')), sound(label=float('inf')),
                       sound(label=10 ** 400), sound(label=[[[[[[[[[[]]]]]]]]]])]
            circular = sound()
            circular['extra'] = circular
            invalid.append(circular)
            for item in invalid:
                with self.subTest(item=repr(item)[:80]), self.assertRaises(CreationError):
                    store.save(item)
            self.assertEqual(list(Path(directory).iterdir()), [])
            store.save(sound())
            path = Path(directory) / 'sounds' / 'beep.json'
            path.write_text(' ' * (MAX_DOCUMENT_BYTES + 1), encoding='utf-8')
            self.assertIsNone(store.get('sound', 'beep'))
            path.write_text(json.dumps(sound(label=float('nan'))), encoding='utf-8')
            self.assertIsNone(store.get('sound', 'beep'))

    def test_round_trip_sorted_list_delete_and_atomic_cleanup(self):
        with tempfile.TemporaryDirectory() as directory:
            store = CreationStore(directory)
            self.assertEqual(store.list(), {'sounds': [], 'animations': []})
            first = sound(label='Écho')
            second = sound(name='aaa')
            store.save(first)
            store.save(second)
            store.save(animation())
            self.assertEqual(store.get('sound', 'beep'), first)
            self.assertEqual(store.list(), {'sounds': [second, first], 'animations': [animation()]})
            first['label'] = 'Nouveau'
            store.save(first)
            self.assertEqual(store.get('sound', 'beep'), first)
            folder = Path(directory) / 'sounds'
            self.assertEqual(sorted(p.name for p in folder.iterdir()), ['aaa.json', 'beep.json'])
            self.assertIn('\n ', (folder / 'beep.json').read_text(encoding='utf-8'))
            self.assertTrue(store.delete('sound', 'beep'))
            self.assertFalse(store.delete('sound', 'beep'))
            self.assertIsNone(store.get('sound', 'beep'))

    def test_default_data_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {'XDG_DATA_HOME': directory}):
                store = CreationStore()
                store.save(sound())
                self.assertEqual(store.root, Path(directory) / 'cozmonaute' / 'creations')
                self.assertTrue((store.root / 'sounds' / 'beep.json').is_file())
            with patch.dict(os.environ, {'XDG_DATA_HOME': ''}), patch.object(Path, 'home', return_value=Path(directory)):
                self.assertEqual(CreationStore().root,
                                 Path(directory) / '.local' / 'share' / 'cozmonaute' / 'creations')

    def test_names_and_kinds_refused_before_path_access(self):
        with tempfile.TemporaryDirectory() as directory:
            store = CreationStore(directory)
            for name in ('../escape', '/absolute', 'a/b', '', 'x\n', 'A', None, True, 'x' * 41):
                with self.subTest(name=name):
                    for call in (lambda: store.get('sound', name),
                                 lambda: store.delete('sound', name),
                                 lambda: store.save(sound(name=name))):
                        with self.assertRaises(CreationError):
                            call()
            for kind in ('other', '../sound', None, []):
                for call in (lambda: store.get(kind, 'beep'), lambda: store.delete(kind, 'beep'),
                             lambda: store.save(sound(kind=kind))):
                    with self.assertRaises(CreationError):
                        call()
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_invalid_and_unreadable_files_skipped(self):
        with tempfile.TemporaryDirectory() as directory:
            store = CreationStore(directory)
            store.save(sound())
            folder = Path(directory) / 'sounds'
            (folder / 'bad.json').write_text('{', encoding='utf-8')
            (folder / 'bytes.json').write_bytes(b'\xff')
            (folder / 'array.json').write_text('[]', encoding='utf-8')
            (folder / 'wrong.json').write_text(json.dumps(sound()), encoding='utf-8')
            (folder / 'Upper.json').write_text(json.dumps(sound(name='Upper')), encoding='utf-8')
            (folder / 'folder.json').mkdir()
            self.assertEqual(store.list(), {'sounds': [sound()], 'animations': []})
            with patch.object(Path, 'open', side_effect=PermissionError):
                self.assertIsNone(store.get('sound', 'beep'))

    def test_failed_replace_preserves_previous_and_removes_temporary(self):
        with tempfile.TemporaryDirectory() as directory:
            store = CreationStore(directory)
            store.save(sound())
            with patch('cozmonaute.creations.os.replace', side_effect=OSError):
                with self.assertRaises(OSError):
                    store.save(sound(label='Nouveau'))
            self.assertEqual(store.get('sound', 'beep'), sound())
            self.assertEqual(len(list((Path(directory) / 'sounds').iterdir())), 1)


if __name__ == '__main__':
    unittest.main()
