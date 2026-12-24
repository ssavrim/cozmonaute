"""Creations compiled to FlatBuffers clips: equivalence with the former paths, storage, export, PyCozmo playback.

The former paths are the editor's own compiler of v2 timelines (``support.legacy_timeline``, a copy of
Cozmonaute 431cf02) and the in-memory composition of v1 recipes. Sounds are synthetic: no original resources.
"""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import wave
import zipfile

import numpy as np
from pycozmo import anim_encoder as enc
from pycozmo.protocol_encoder import AnimBackpackLights, AnimHead, AnimLift, DisplayImage, OutputAudio

from cozmonaute import creation_clips
from cozmonaute.animation_editor import EASINGS, parse_timeline
from cozmonaute.audio import FRAME_SAMPLES, ROBOT_SAMPLE_RATE
from cozmonaute.creation_clips import (MAX_SOUND_SECONDS, compile_recipe, compile_timeline, play,
                                       retarget_motion, sound_id)
from cozmonaute.creations import SOUND_ID_BASE, CreationError, compose, parse_animation
from cozmonaute.media import MediaLibrary
from cozmonaute.original_media import ClipPlayer, CreationSound, frame_index
from support.creation_clips import play_timeline
from support.legacy_timeline import compile_timeline as legacy_compile

POSES = ({'initial_head_deg': 0, 'initial_lift_mm': 32}, {'initial_head_deg': 23.4, 'initial_lift_mm': 61})
SIGNAL = np.round(3000 * np.sin(np.arange(4000) * 2 * np.pi * 440 / ROBOT_SAMPLE_RATE)).astype(np.int16)


def timeline(curve, duration_ms=1500, sound=None):
    """Every track of the editor, the second keyframe of each with ``curve``; sounds on multiples of 100 ms."""
    return {'version': 2, 'kind': 'animation', 'name': 'essai', 'duration_ms': duration_ms, 'tracks': {
        'face': [{'at_ms': 0, 'params': {}},
                 {'at_ms': 500, 'params': {'look': .7, 'lid': .3, 'left': {'height': 1.3}}, 'ease': curve},
                 {'at_ms': 1100, 'params': {'shift_y': -4, 'scale_x': 1.2}, 'ease': curve}],
        'head': [{'at_ms': 300, 'deg': 30, 'ease': curve}, {'at_ms': 1000, 'deg': -12, 'ease': curve}],
        'lift': [{'at_ms': 0, 'mm': 40}, {'at_ms': 800, 'mm': 85, 'ease': curve}],
        'lights': [{'at_ms': 0, 'rgb': [0, 30, 60]}, {'at_ms': 700, 'rgb': [255, 120, 0], 'ease': curve}],
        'sound': sound if sound is not None else [
            {'at_ms': 300, 'voice': {'emotion': 'joie', 'seed': 4}, 'volume': .7},
            {'at_ms': 900, 'sound': 'signal', 'volume': .5}]}}


def by_type(clip, kind, value):
    return {at: value(p) for at in sorted(clip.keyframes) for p in clip.keyframes[at] if isinstance(p, kind)}


def lights_state(clip, times):
    """Colour of the backpack lights at each frame (5 bits per channel: bit 15, the alpha flag, aside)."""
    changes = by_type(clip, AnimBackpackLights, lambda p: tuple(c & 0x7fff for c in p.colors))
    state, result = None, {}
    for at in times:
        state = changes.get(at, state)
        result[at] = state
    return result


def decoded(packet):
    from pycozmo.image_encoder import ImageDecoder
    return np.array(ImageDecoder(bytes(packet.image)).decode())


def last_sound(pcm):
    loud = np.flatnonzero(pcm)
    return int(loud[-1]) if len(loud) else -1


class TimelineEquivalenceTests(unittest.TestCase):
    """Former compiler versus compile -> .bin -> PyCozmo -> PreprocessedClip, for every curve and track."""

    def assert_equivalent(self, document, load_sound=None, pcm_tolerance=1, **pose):
        parsed = parse_timeline(document)
        old = legacy_compile(parsed, load_sound=load_sound, **pose)
        new, compiled = play_timeline(parsed, load_sound, **pose)
        # Faces: one image per change, the same pixels. The parameters go through FlatBuffers' 32-bit floats: now
        # and then a face edge falls on the other side of a pixel (at most 16 of the 4096 pixels of an image).
        old_faces, new_faces = by_type(old, DisplayImage, decoded), by_type(new, DisplayImage, decoded)
        self.assertEqual(sorted(old_faces), sorted(new_faces))
        differences = [int((old_faces[at] != new_faces[at]).sum()) for at in old_faces]
        self.assertLessEqual(max(differences, default=0), 16)
        self.assertLessEqual(sum(1 for d in differences if d) * 20, len(differences))
        # Motors: the same segments, angles and heights, limited from the same measured pose.
        for kind, value in ((AnimHead, lambda p: (p.duration_ms, p.angle_deg)),
                            (AnimLift, lambda p: (p.duration_ms, p.height_mm))):
            self.assertEqual(by_type(old, kind, value), by_type(new, kind, value))
        # Lights: the same colour at every frame (sent when it changes rather than at every frame).
        times = sorted(set(old.keyframes) | set(new.keyframes))
        self.assertEqual(lights_state(old, times), lights_state(new, times))
        # The clip ends with its timeline, or 20 frames after its last sound frame, as original clips do (the former
        # compiler counted one frame more).
        self.assertIn(frame_index(max(old.keyframes)) - frame_index(max(new.keyframes)), (0, 1))
        # Sound: the same samples (float32 mixing: 1 LSB) and the same duration.
        length = max(len(old.pcm), len(new.pcm))
        a = np.pad(old.pcm.astype(int), (0, length - len(old.pcm)))
        b = np.pad(new.pcm.astype(int), (0, length - len(new.pcm)))
        self.assertLessEqual(int(np.max(np.abs(a - b), initial=0)), pcm_tolerance)
        self.assertEqual(last_sound(a), last_sound(b))
        return old, new, compiled

    def test_every_curve_and_track_from_two_poses(self):
        for curve in EASINGS:
            for pose in POSES:
                with self.subTest(curve=curve, **pose):
                    self.assert_equivalent(timeline(curve), lambda _name: SIGNAL, **pose)

    def test_a_late_first_keyframe_starts_from_the_measured_pose(self):
        document = timeline('élan')
        document['tracks']['head'] = [{'at_ms': 900, 'deg': -20, 'ease': 'rebond'}]
        document['tracks']['lift'] = [{'at_ms': 1200, 'mm': 90, 'ease': 'in'}]
        for pose in POSES + ({'initial_head_deg': 44, 'initial_lift_mm': 92},
                             {'initial_head_deg': -80, 'initial_lift_mm': 0}):
            with self.subTest(**pose):
                self.assert_equivalent(document, lambda _name: SIGNAL, **pose)

    def test_peak_limit_and_sound_cut_at_the_end(self):
        loud = np.full(ROBOT_SAMPLE_RATE, 9000, dtype=np.int16)
        sounds = [{'at_ms': 200, 'sound': 'a', 'volume': .8}, {'at_ms': 500, 'sound': 'b', 'volume': .8},
                  {'at_ms': 1200, 'voice': {'emotion': 'surprise', 'seed': 2}}]
        old, new, _compiled = self.assert_equivalent(timeline('linear', sound=sounds),
                                                     lambda name: loud if name == 'a' else loud // 2,
                                                     pcm_tolerance=2)
        for clip in (old, new):
            self.assertIn('Mix volume limited to protect the speaker.', clip.messages)
            self.assertIn('Sound shortened to respect the maximum animation duration.', clip.messages)
            self.assertEqual(int(np.max(np.abs(clip.pcm))), 10000)

    def test_faces_lights_or_motors_alone(self):
        base = timeline('doux')
        for track in ('face', 'head', 'lift', 'lights', 'sound'):
            with self.subTest(track=track):
                document = dict(base, tracks={track: base['tracks'][track]})
                self.assert_equivalent(document, lambda _name: SIGNAL)

    def test_sound_between_frames_starts_within_seven_samples(self):
        """PyCozmo starts a sound at round(t * 22.32) samples; t is a whole millisecond, so a frame that is not a
        multiple of 100 ms starts 7 samples (0.3 ms) away from the frame boundary. Deliberate difference."""
        document = timeline('linear', sound=[{'at_ms': 433, 'sound': 'signal', 'volume': 1}])
        parsed = parse_timeline(document)
        old = legacy_compile(parsed, load_sound=lambda _name: SIGNAL)
        new, _compiled = play_timeline(parsed, lambda _name: SIGNAL)
        frame = 13 * FRAME_SAMPLES
        self.assertEqual(int(np.flatnonzero(old.pcm)[0]), frame + 1)
        self.assertEqual(int(np.flatnonzero(new.pcm)[0]), frame + 1 - 7)
        n = len(SIGNAL)
        self.assertLessEqual(int(np.max(np.abs(old.pcm[frame:frame + n].astype(int)
                                               - new.pcm[frame - 7:frame - 7 + n]))), 1)


def source_clip():
    """A clip with a keyframe of every type, as an original clip would have."""
    face = enc.AnimProceduralFace(100, angle=3, center_x=2, center_y=-1, scale_x=1.1, scale_y=.9,
                                  left_eye=[.1] * 19, right_eye=[.2] * 19)
    light = enc.AnimLight(.5, .25, 1)
    return enc.AnimClip('src', [
        enc.AnimHeadAngle(0, 200, 20, 0), enc.AnimLiftHeight(66, 300, 70, 0), face,
        enc.AnimBackpackLights(133, 400, light, light, light, light, light),
        enc.AnimRecordHeading(0), enc.AnimBodyMotion(200, 300, 'TURN_IN_PLACE', 50),
        enc.AnimTurnToRecordedHeading(600, 0, 100, 200, 200, 2, 0, True),
        enc.AnimEvent(300, 'DEVICE_AUDIO_TRIGGER'),
        enc.AnimRobotAudio(233, [1001, 1002], .8, [.25, .5], False)])


RECIPE = {'version': 1, 'kind': 'animation', 'name': 'assemblage', 'motion': True, 'parts': [
    {'clip': 'src', 'tracks': ['face', 'head', 'lift', 'lights', 'audio', 'wheels', 'events'], 'at_ms': 100},
    {'keyframes': [{'track': 'head', 'at_ms': 900, 'duration_ms': 300, 'angle_deg': -10.6},
                   {'track': 'lift', 'at_ms': 1000, 'duration_ms': 200, 'height_mm': 50.5},
                   {'track': 'lights', 'at_ms': 1100, 'duration_ms': 300, 'color': [10, 200, 255]}]},
    {'sound': 'salut', 'at_ms': 400, 'volume': .5}, {'sound': 'salut', 'at_ms': 1300},
    {'event': 'Play__Fixture', 'at_ms': 600, 'volume': .7}]}


class RecipeEquivalenceTests(unittest.TestCase):
    """In-memory composition versus compile -> .bin -> PyCozmo, for a recipe that uses every track."""

    def test_every_track_survives_flatbuffers_exactly(self):
        recipe = parse_animation(RECIPE, lambda name: name == 'src', lambda name: name == 'salut',
                                 {'Play__Fixture': 1234}.get)
        tone = np.full(3 * FRAME_SAMPLES, 1500, dtype=np.int16)
        resolve = lambda audio_id: CreationSound(name='salut', pcm=tone) if audio_id >= SOUND_ID_BASE else None
        old = ClipPlayer().render(compose(recipe, lambda _name: source_clip(), lambda _name: SOUND_ID_BASE),
                                  motion=True, resolve=resolve)
        compiled = compile_recipe(recipe, lambda _name: source_clip())
        new = play(compiled, ClipPlayer(), resolve, motion=True)
        self.assertEqual(sorted(old.keyframes), sorted(new.keyframes))
        for at in old.keyframes:
            self.assertEqual([(type(p).__name__, bytes(p.to_bytes())) for p in old.keyframes[at]],
                             [(type(p).__name__, bytes(p.to_bytes())) for p in new.keyframes[at]], at)
        self.assertTrue(any(isinstance(p, OutputAudio) for ps in new.keyframes.values() for p in ps))
        self.assertEqual(compiled.manifest['sounds'], [{'id': sound_id('sound:salut'), 'sound': 'salut',
                                                        'name': 'salut'}])
        self.assertEqual(compiled.manifest['info'], {'sound': True, 'motion': True, 'moves_head': True})


class CompilerTests(unittest.TestCase):
    def test_sound_ids_are_stable_and_out_of_the_wwise_range(self):
        self.assertEqual(sound_id('voice:{"a": 1}'), sound_id('voice:{"a": 1}'))
        self.assertNotEqual(sound_id('sound:a'), sound_id('sound:b'))
        self.assertTrue(SOUND_ID_BASE <= sound_id('x') < 2 * SOUND_ID_BASE)
        first = compile_timeline(parse_timeline(timeline('doux')), lambda _name: SIGNAL)
        again = compile_timeline(parse_timeline(timeline('doux')), lambda _name: SIGNAL)
        self.assertEqual(first.data, again.data)
        self.assertEqual(first.manifest, again.manifest)

    def test_the_clip_reads_back_with_pycozmo_keyframe_classes(self):
        compiled = compile_timeline(parse_timeline(timeline('rebond')), lambda _name: SIGNAL)
        clips = enc.AnimClips.from_fb_stream(io.BytesIO(compiled.data)).clips
        self.assertEqual([clip.name for clip in clips], ['essai'])
        kinds = {type(f).__name__ for f in clips[0].keyframes}
        self.assertEqual(kinds, {'AnimProceduralFace', 'AnimHeadAngle', 'AnimLiftHeight', 'AnimBackpackLights',
                                 'AnimRobotAudio'})
        audio = [f for f in clips[0].keyframes if isinstance(f, enc.AnimRobotAudio)]
        self.assertTrue(all(f.audio_event_ids[0] >= SOUND_ID_BASE for f in audio))
        self.assertEqual({entry['id'] for entry in compiled.manifest['sounds']}, set(compiled.pcm))

    def test_stored_sounds_are_limited(self):
        long = lambda name: np.full(25 * ROBOT_SAMPLE_RATE, ord(name), dtype=np.int16)
        sounds = [{'at_ms': 0, 'sound': name} for name in 'abc']
        with self.assertRaisesRegex(CreationError, str(MAX_SOUND_SECONDS)):
            compile_timeline(parse_timeline(timeline('linear', 30000, sounds)), long)

    def test_retargeting_only_moves_head_and_lift(self):
        compiled = compile_timeline(parse_timeline(timeline('élan')), lambda _name: SIGNAL)
        clip = compiled.clip()
        before = [(type(f).__name__, f.trigger_time_ms) for f in clip.keyframes]
        messages = retarget_motion(clip, compiled.manifest['motion'], 40, 90)
        self.assertEqual([(type(f).__name__, f.trigger_time_ms) for f in clip.keyframes], before)
        self.assertTrue(any('speed limited' in message for message in messages))
        self.assertEqual(retarget_motion(clip, {}, 40, 90), ())


class StorageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.library = MediaLibrary(self.root / 'resources', self.root / 'creations')
        self.folder = self.root / 'creations/animations'
        self.document = parse_timeline(timeline('doux', sound=[
            {'at_ms': 300, 'voice': {'emotion': 'joie', 'seed': 4}},
            {'at_ms': 600, 'sound': 'rea:bonjour'}])).to_document()

    def files(self):
        return sorted(path.name for path in self.folder.iterdir())

    def test_saving_compiles_and_stores_the_clip_with_its_sounds(self):
        self.library.save_creation(self.document)
        files = self.files()
        self.assertEqual([name for name in files if not name.endswith('.wav')], ['essai.bin', 'essai.bin.json', 'essai.json'])
        self.assertEqual(len([name for name in files if name.endswith('.wav')]), 2)
        manifest = json.loads((self.folder / 'essai.bin.json').read_text())
        self.assertEqual(manifest['compiler'], creation_clips.COMPILER_VERSION)
        for entry in manifest['sounds']:
            with wave.open(str(self.folder / entry['wav'])) as w:
                self.assertEqual((w.getnchannels(), w.getsampwidth(), w.getframerate()), (1, 2, ROBOT_SAMPLE_RATE))
        # Listed and played from the stored clip, without compiling again.
        with patch.object(self.library, '_compile', side_effect=AssertionError('compiled again')):
            entry = next(e for e in self.library.animation_catalog() if e['id'] == 'mine:essai')
            self.assertEqual((entry['duration_ms'], entry['sound'], entry['moves_head']),
                             (self.document['duration_ms'], True, True))
            clip = self.library.build_animation('mine:essai')
        self.assertTrue(any(isinstance(p, OutputAudio) for ps in clip.keyframes.values() for p in ps))
        self.assertEqual(self.library.creations.list()['animations'], [self.document])

    def test_missing_stale_or_damaged_clips_are_compiled_again_on_load(self):
        self.library.creations.save(self.document)     # an existing creation, saved before this version
        self.assertEqual(self.files(), ['essai.json'])
        self.library.build_animation('mine:essai')
        self.assertIn('essai.bin', self.files())
        stored = (self.folder / 'essai.bin').read_bytes()
        changes = {
            'json': lambda: self.library.creations.save({**self.document, 'duration_ms': 900}),
            'compiler': lambda: patch.object(creation_clips, 'COMPILER_VERSION', 99).start(),
            'bin': lambda: (self.folder / 'essai.bin').write_bytes(stored[:-8]),
            'wav': lambda: next(self.folder.glob('*.wav')).unlink(),
        }
        for change, apply in changes.items():
            with self.subTest(change=change):
                self.library._creation_info.clear()
                apply()
                with patch.object(self.library, '_compile', wraps=self.library._compile) as compile_:
                    self.library.build_animation('mine:essai')
                compile_.assert_called_once()
                self.assertEqual(self.library.creations.compiled_manifest('essai')['source'],
                                 creation_clips.recipe_key(self.library.parse_creation(
                                     self.library.creations.get('animation', 'essai'))))
                patch.stopall()
        self.assertEqual(len(list(self.folder.glob('*.wav'))), 2)   # no sound of an earlier compilation left

    def test_an_unsaved_document_plays_without_touching_the_store(self):
        self.library.save_creation(self.document)
        before = {path.name: path.stat().st_mtime_ns for path in self.folder.iterdir()}
        changed = parse_timeline({**self.document, 'duration_ms': 1200})
        clip, compiled = self.library._compose(changed)
        self.assertEqual(compiled.manifest['duration_ms'], 1200)
        self.assertEqual({path.name: path.stat().st_mtime_ns for path in self.folder.iterdir()}, before)

    def test_a_tampered_sidecar_is_ignored(self):
        self.library.save_creation(self.document)
        path = self.folder / 'essai.bin.json'
        manifest = json.loads(path.read_text())
        manifest['sounds'][0]['wav'] = '../../secret.wav'
        path.write_text(json.dumps(manifest))
        self.assertIsNone(self.library.creations.compiled_manifest('essai'))
        self.library.build_animation('mine:essai')
        self.assertIsNotNone(self.library.creations.compiled_manifest('essai'))

    def test_deleting_removes_the_compiled_files(self):
        self.library.save_creation(self.document)
        self.library.save_creation({**self.document, 'name': 'autre'})
        self.assertTrue(self.library.creations.delete('animation', 'essai'))
        self.assertTrue(all(name.startswith('autre.') for name in self.files()))


class ExportTests(unittest.TestCase):
    def test_exported_archive_plays_with_pycozmo_alone(self):
        """The .zip of a creation plays with PyCozmo's own path: register its sounds, then from_anim_clip."""
        from pycozmo import anim, wwise_audio
        with tempfile.TemporaryDirectory() as root:
            library = MediaLibrary(Path(root) / 'resources', Path(root) / 'creations')
            library.save_creation(parse_timeline(timeline('linear', sound=[
                {'at_ms': 200, 'voice': {'emotion': 'joie', 'seed': 4}}])).to_document())
            data, name, kind = library.export_creation('animation', 'essai', 'zip')
            self.assertEqual((name, kind), ('essai.zip', 'application/zip'))
            renderer = wwise_audio.AnimAudioRenderer.empty()
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                clip = enc.AnimClips.from_fb_stream(io.BytesIO(archive.read('essai.bin'))).clips[0]
                for sound in json.loads(archive.read('sounds.json'))['sounds']:
                    with wave.open(io.BytesIO(archive.read(sound['file']))) as w:
                        samples = np.frombuffer(w.readframes(w.getnframes()), dtype='<i2')
                        renderer.register_sound(sound['id'], samples, w.getframerate())
            ppclip = anim.PreprocessedClip.from_anim_clip(clip, audio=renderer)
            packets = [p for ps in ppclip.keyframes.values() for p in ps]
            self.assertTrue(any(isinstance(p, OutputAudio) for p in packets))
            self.assertTrue(any(isinstance(p, DisplayImage) for p in packets))
            self.assertEqual(ppclip.duration_ms, 1467)     # 1500 ms on whole two-frame motor segments
            mix = renderer.mix_with_picks(clip)
            self.assertEqual([pick.status for pick in mix.picks], [wwise_audio.PickStatus.PLAYED])
            self.assertTrue(mix.picks[0].custom)


if __name__ == '__main__':
    unittest.main()
