import io
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from cozmonaute import i18n
from cozmonaute.media import MediaLibrary
from support.media import ANIMATION, SOUND, fake_library
from support.sound_banks import soundbanks_info

_creations = None


def setUpModule():
    # Never read the user's own creations: every library here starts with an empty store.
    global _creations
    _creations = tempfile.TemporaryDirectory()
    os.environ['COZMO_CREATIONS'] = _creations.name


def tearDownModule():
    os.environ.pop('COZMO_CREATIONS', None)
    _creations.cleanup()


class IndependentMediaTests(unittest.TestCase):
    def test_default_ignores_extracted_resources(self):
        with tempfile.TemporaryDirectory() as empty, patch.dict(os.environ, {'COZMO_CREATIONS': empty}, clear=True), patch.object(Path, 'open', side_effect=AssertionError('No asset reads')):
            library = MediaLibrary()
            self.assertFalse(library.external_enabled)
            self.assertEqual(len(library.animation_names()), 11)
            self.assertEqual(len(library.voices()), 3)
            self.assertTrue(library.lifecycle_clip('sleep').keyframes)

    def test_packaged_labels_follow_language_changes_without_reloading_media(self):
        from cozmonaute import i18n
        self.addCleanup(i18n.set_language, 'en')
        with tempfile.TemporaryDirectory() as root:
            library = MediaLibrary(root)
            for code, animation, sound in (
                ('en', 'Hello · eyes and lights', 'Signal · Wake'),
                ('fr', 'Bonjour · yeux et lumières', 'Signal · Réveil'),
                ('en', 'Hello · eyes and lights', 'Signal · Wake'),
            ):
                with self.subTest(language=code):
                    i18n.set_language(code)
                    animations = {row['id']: row['name'] for row in library.animation_catalog()}
                    sounds = {row['id']: row['name'] for row in library.voices()}
                    self.assertEqual(animations['rea:bonjour'], animation)
                    self.assertEqual(sounds['rea:reveil'], sound)

    def test_builtins_work_with_empty_resource_directory(self):
        from pycozmo.protocol_encoder import AnimBackpackLights, DisplayImage, OutputAudio
        from pycozmo.image_encoder import ImageDecoder
        with tempfile.TemporaryDirectory() as root:
            library = MediaLibrary(root)
            client = Mock()
            from pycozmo.protocol_encoder import AnimHead, AnimLift
            from cozmonaute.sequences import EXPRESSIVE
            for name in library.animation_names():
                library.play_animation(client, name)
                clip = client.play_anim_ppclip.call_args.args[0]
                allowed = (DisplayImage, AnimBackpackLights) + (
                    (AnimHead, AnimLift, OutputAudio) if name in EXPRESSIVE else ())
                self.assertTrue(all(isinstance(packet, allowed)
                                    for frame in clip.keyframes.values() for packet in frame))
                self.assertLessEqual(max(clip.keyframes), 5000)
            client.play_anim.assert_not_called()
            for item in library.voices():
                packets = library.decode_voice(item['id'])
                self.assertTrue(0 < len(packets) < 30)
                self.assertTrue(all(isinstance(packet, OutputAudio) and len(packet.samples) == 744
                                    for packet in packets))
            # Decode the actual wire image to verify closing/opening of the eyes.
            counts = []
            for kind in ('wake', 'sleep'):
                clip = library.lifecycle_clip(kind)
                images = [p.image for at in sorted(clip.keyframes) for p in clip.keyframes[at]
                          if isinstance(p, DisplayImage)]
                counts.append([sum(ImageDecoder(data).decode()) for data in images])
            self.assertLess(counts[0][0], counts[0][-1])
            self.assertGreater(counts[1][0], counts[1][-1])

    def test_wake_and_sleep_use_our_clips_unless_originals_are_requested(self):
        with tempfile.TemporaryDirectory() as root:
            library = MediaLibrary(root)
            catalog = Mock()
            catalog.has.return_value = True
            library.originals = lambda: catalog
            with patch.dict(os.environ, {'COZMONAUTE_ANIMATIONS_ORIGINE': ''}):
                self.assertIsNone(library._original_lifecycle('wake'))
                self.assertTrue(library.lifecycle_clip('sleep').keyframes)
                catalog.clip.assert_not_called()
            with patch.dict(os.environ, {'COZMONAUTE_ANIMATIONS_ORIGINE': '1'}):
                self.assertIsNotNone(library._original_lifecycle('wake'))

    def test_external_resources_require_explicit_selection(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)
            sound = path / 'cozmo_resources/sound/AudioAssets'
            sound.mkdir(parents=True)
            (sound / '1.wem').write_bytes(b'local test fixture')
            # No sound bank: the media of SoundbanksInfo.xml are still listed.
            (sound / 'SoundbanksInfo.xml').write_text(soundbanks_info({1: 'robot_vo_fixture'}), encoding='utf-8')
            library = MediaLibrary(path)
            self.assertTrue(library.external_enabled)
            self.assertIn('1', [item['id'] for item in library.voices()])
            with patch.dict(os.environ, {'COZMO_RESOURCES': root}):
                self.assertTrue(MediaLibrary().external_enabled)

    def test_unknown_media_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            library = MediaLibrary(root)
            for ident in ('missing', None, {}):
                with self.assertRaises(ValueError):
                    library.decode_voice(ident)
            with self.assertRaises(ValueError):
                library.lifecycle_clip('other')
            with self.assertRaises(ValueError):
                library.play_animation(Mock(), 'missing')

    def test_speech_availability_respects_prefix_and_does_not_launch_a_process(self):
        with tempfile.TemporaryDirectory() as root:
            library = MediaLibrary(root)
            prefix = str(Path(root) / 'speech')
            # XDG_DATA_HOME: do not read user-downloaded Piper voices
            with patch.dict(os.environ, {'COZMO_ESPEAK_PREFIX':prefix, 'XDG_DATA_HOME':root}), patch('cozmonaute.media.shutil.which', return_value=None) as which, patch('cozmonaute.media.subprocess.run') as run:
                self.assertFalse(library.speech_available())
                which.assert_called_once_with(str(Path(prefix) / 'usr/bin/espeak-ng'))
                run.assert_not_called()
            with patch.dict(os.environ, {'COZMO_ESPEAK_PREFIX':prefix}), patch('cozmonaute.media.shutil.which', return_value='/fixture/espeak-ng'):
                self.assertTrue(library.speech_available())


def wem(format_tag, channels, data, fmt_extra=b''):
    """WEM file with the given audio data at 24,000 Hz; IMA ADPCM blocks are 0x24 bytes per channel."""
    import struct
    fmt = struct.pack('<HHIIHHHH', format_tag, channels, 24000, 0, 0x24 * channels, 4, 2, 0) + fmt_extra
    body = b'WAVE' + b'fmt ' + struct.pack('<I', len(fmt)) + fmt + b'data' + struct.pack('<I', len(data)) + data
    return b'RIFF' + struct.pack('<I', len(body)) + body


class WemDecodingTests(unittest.TestCase):
    """PyCozmo decodes the WEM files; no external program runs."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, PYCOZMO_DIR=str(self.root / 'pycozmo')))
        self.library = MediaLibrary(self.root)

    def decode(self, data):
        path = self.root / 'sound.wem'
        path.write_bytes(data)
        return self.library._decode_wem_raw(path)

    def test_ima_adpcm_channels_are_mixed(self):
        import struct
        # One stereo block: constant levels 1000 and 3000 (code 0 at step index 0 adds nothing).
        block = b''.join(struct.pack('<hbB', level, 0, 0) + bytes(32) for level in (1000, 3000))
        samples, rate = self.decode(wem(0x0002, 2, block))
        self.assertEqual(rate, 24000)
        self.assertEqual(samples.tolist(), [2000.0] * 64)

    def test_missing_codebooks_name_the_download_command(self):
        with self.assertRaisesRegex(ValueError, 'pycozmo_resources download'):
            self.decode(wem(0xffff, 1, bytes(64), fmt_extra=bytes(0x42 - 16)))

    def test_invalid_data_cannot_be_decoded(self):
        with self.assertRaisesRegex(ValueError, 'cannot be decoded'):
            self.decode(b'RIFF\x04\0\0\0WAVX')


EVENT_SOUND = {'version': 1, 'kind': 'sound', 'name': 'evt', 'variants': [{'event': 'Play__Fixture'}]}
class CreationMediaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.library = fake_library(self.tmp.name, Path(self.tmp.name) / 'creations')
        for document in (SOUND, EVENT_SOUND, ANIMATION):
            self.library.parse_creation(document)
            self.library.creations.save(document)

    def tearDown(self):
        self.tmp.cleanup()

    def test_listed_in_catalogs(self):
        self.assertIn('mine:hello', [v['id'] for v in self.library.voices() if v['group'] == 'My creations'])
        self.assertIn('mine:combo', self.library.animation_names())
        entry = next(e for e in self.library.animation_catalog() if e['id'] == 'mine:combo')
        self.assertEqual((entry['group'], entry['name'], entry['sound'], entry['moves_head']),
                         ('My creations', 'Combo', True, True))
        self.assertGreaterEqual(entry['duration_ms'], 500)

    def test_refused_without_catalog(self):
        from cozmonaute.creations import CreationError
        library = MediaLibrary(self.tmp.name + '/none', Path(self.tmp.name) / 'creations')
        with patch.dict(os.environ, {}, clear=True):
            library = MediaLibrary(None, Path(self.tmp.name) / 'creations')
        with self.assertRaisesRegex(CreationError, 'not selected'):
            library.parse_creation(SOUND)
        self.assertEqual([v for v in library.voices() if v['group'] == 'My creations'], [])

    def test_invalid_recipes_are_refused(self):
        from cozmonaute.creations import CreationError
        with self.assertRaises(CreationError):
            self.library.parse_creation({**SOUND, 'variants': [{'media': 'missing'}]})
        with self.assertRaises(CreationError):
            self.library.parse_creation({**ANIMATION, 'parts': [{'sound': 'nothing', 'at_ms': 0}]})

    def test_build_animation_and_voice(self):
        from pycozmo.protocol_encoder import OutputAudio
        clip = self.library.build_animation('mine:combo')
        packets = [p for frame in clip.keyframes.values() for p in frame]
        self.assertTrue(any(isinstance(p, OutputAudio) for p in packets))
        with self.assertRaises(ValueError):
            self.library.build_animation('mine:other')
        voice = self.library.decode_voice('mine:hello')
        self.assertTrue(all(isinstance(p, OutputAudio) for p in voice))
        loud = self.library._creation_pcm(self.library._creation_recipe('sound', 'mine:hello'))
        self.assertEqual(int(loud.max()), 500)

    def test_exports(self):
        import io
        import wave
        from pycozmo.anim_encoder import AnimClips, AnimRobotAudio
        data, name, kind = self.library.export_creation('sound', 'hello', 'wav')
        self.assertEqual((name, kind), ('hello.wav', 'audio/wav'))
        with wave.open(io.BytesIO(data)) as w:
            self.assertEqual(w.getnframes(), 1500)
        data, name, kind = self.library.export_creation('animation', 'combo', 'wav')
        self.assertEqual(kind, 'audio/wav')
        data, name, kind = self.library.export_creation('animation', 'combo', 'bin')
        self.assertEqual((name, kind), ('combo.bin', 'application/octet-stream'))
        # The stored FlatBuffers clip: each sound creation keeps its own id, from 2 ** 40.
        from cozmonaute.creation_clips import sound_id
        clips = AnimClips.from_fb_stream(io.BytesIO(data)).clips
        audio = [f for f in clips[0].keyframes if isinstance(f, AnimRobotAudio)]
        ids = [sound_id('sound:hello'), sound_id('sound:evt')]
        self.assertEqual([f.audio_event_ids for f in audio], [[ids[0]], [ids[1]]])
        self.assertEqual(data, (self.library.creations.root / 'animations/combo.bin').read_bytes())
        stored = data
        # The archive adds a WAV of each: one variant of each sound creation (the event rendered by its banks).
        import json
        import zipfile
        data, name, kind = self.library.export_creation('animation', 'combo', 'zip')
        self.assertEqual((name, kind), ('combo.zip', 'application/zip'))
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            manifest = json.loads(archive.read('sounds.json'))
            self.assertEqual([entry['id'] for entry in manifest['sounds']], ids)
            self.assertEqual(archive.read('combo.bin'), stored)
            for entry in manifest['sounds']:
                with wave.open(io.BytesIO(archive.read(entry['file']))) as w:
                    self.assertEqual((w.getframerate(), w.getnframes()), (22320, 1500))
            self.assertIn('register_anim_sound', archive.read('README.txt').decode())
        for fmt in ('bin', 'zip'):
            with self.assertRaises(ValueError):
                self.library.export_creation('sound', 'hello', fmt)

    def test_wav_export_keeps_start_offset(self):
        import io
        import wave
        data, _, _ = self.library.export_creation('animation', 'combo', 'wav')
        with wave.open(io.BytesIO(data)) as w:
            rate = w.getframerate()
            samples = w.readframes(w.getnframes())
        first = next(i for i in range(0, len(samples), 2) if samples[i:i + 2] != b'\x00\x00') // 2
        self.assertGreaterEqual(first, int(rate * 0.09))

    def test_bin_export_keeps_source_probabilities(self):
        import io
        from pycozmo.anim_encoder import AnimClips, AnimClip, AnimRobotAudio
        library = self.library
        original = library._originals.load

        def load(name):
            clip = original(name)
            clip.keyframes.append(AnimRobotAudio(50, [1234], 1.0, [0.25]))
            return clip
        library._originals.load = load
        doc = {**ANIMATION, 'name': 'keep', 'parts': [{'clip': 'src', 'tracks': ['head', 'audio']}]}
        library.parse_creation(doc)
        library.creations.save(doc)
        data, _, _ = library.export_creation('animation', 'keep', 'bin')
        audio = [f for f in AnimClips.from_fb_stream(io.BytesIO(data)).clips[0].keyframes if isinstance(f, AnimRobotAudio)]
        self.assertIn(0.25, [round(p, 2) for f in audio for p in f.probabilities])

    def test_catalog_follows_sound_deletion_and_restoration(self):
        ids = lambda: [e['id'] for e in self.library.animation_catalog()]
        self.assertIn('mine:combo', ids())
        self.library.creations.delete('sound', 'hello')
        self.assertNotIn('mine:combo', ids())
        self.library.creations.save(SOUND)
        self.assertIn('mine:combo', ids())


class AnimationDetailsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.library = MediaLibrary(self.tmp.name)
        self.folder = self.library.originals().animations_dir
        self.folder.mkdir(parents=True)

    def add(self, filename, data):
        (self.folder / filename).write_bytes(data)

    @staticmethod
    def encode(*names):
        from pycozmo.anim_encoder import AnimClips, AnimClip, AnimRobotAudio
        out = io.BytesIO()
        AnimClips([AnimClip(name, [AnimRobotAudio(100, [1234], 1.0, [1.0])]) for name in names]).to_fb_stream(out)
        return out.getvalue()

    def test_corrupt_files_are_skipped_whole_without_losing_the_others(self):
        self.add('a.bin', self.encode('first'))
        self.add('b_empty.bin', b'')
        self.add('c_garbage.bin', b'\xff' * 64)
        # The first clip of this file reads fine, the name of the second does not.
        partial = self.encode('partial', 'BADNAME')
        self.assertIn(b'BADNAME', partial)
        self.add('d_partial.bin', partial.replace(b'BADNAME', b'\xff' * 7))
        self.add('e.bin', self.encode('last'))
        details = self.library.animation_details()
        self.assertEqual(set(details), {'first', 'last'})
        self.assertEqual(details['last'], {'duration_ms': 100, 'sound': True, 'motion': False, 'moves_head': False})

    def test_oversized_file_is_skipped(self):
        small, large = self.encode('small'), self.encode('large')
        self.add('small.bin', small)
        self.add('large.bin', large + b'\0' * 1024)
        with patch('cozmonaute.media.MAX_ANIMATION_FILE', len(small) + 512):
            self.assertEqual(set(self.library.animation_details()), {'small'})


class FrenchMessageTests(unittest.TestCase):
    def setUp(self):
        i18n.set_language('fr')
        self.addCleanup(i18n.set_language, 'en')

    def test_creation_group_and_errors_use_the_french_wording(self):
        from cozmonaute.media import creation_group
        self.assertEqual(creation_group(), 'Mes créations')
        with tempfile.TemporaryDirectory() as tmp, self.assertRaisesRegex(ValueError, 'Saisissez un texte'):
            MediaLibrary(None, Path(tmp) / 'creations').synthesize('')
