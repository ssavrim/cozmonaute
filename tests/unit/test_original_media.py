"""Local original catalog: animation sounds, PyCozmo's frame timing, wake/sleep."""
import os
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

from pycozmo import anim_encoder as enc
from pycozmo.protocol_encoder import AnimBody, AnimHead, DisplayImage, DriveArc, DriveWheels, OutputAudio

from cozmonaute import i18n
from cozmonaute.media import MediaLibrary
from cozmonaute.original_media import (CREATION_SOUND_BASE, FRAME_MS, OriginalCatalog, add_audio,
                                       clip_to_bin, frame_index, frame_time, load_renderer, on_grid, pcm_to_wav)
from support.original_media import MEDIA, build_catalog, isolate_codebooks
from support.sound_banks import soundbanks_info


def drives_treads(packet):
    """Any packet that moves the treads: AnimBody with a speed (animations), or direct wheel commands."""
    return (isinstance(packet, AnimBody) and packet.speed != 0) or isinstance(packet, (DriveWheels, DriveArc))


def fake_decode(media):
    # Three frames of constant PCM whose level is the media id × 100 (a BankMedia, or a path named after it).
    import numpy as np
    ident = media.media_id if hasattr(media, 'media_id') else int(Path(media).stem)
    return np.full(3 * 744, ident * 100, dtype=np.int16)


def fake_decode_packets(path):
    from cozmonaute.audio import pcm_to_packets
    return pcm_to_packets(fake_decode(path))


class GridTests(unittest.TestCase):
    def test_keyframes_snap_to_frames_and_audio_does_not_overlap(self):
        a, b = DisplayImage(image=b'a'), DisplayImage(image=b'b')
        grid = on_grid({0: [a], 20: [b], 50: [AnimHead()]})
        self.assertEqual(sorted(grid), [0, 33, 67])     # frames 0, 1 and 2 (50 ms: round(1.5) is frame 2)
        self.assertEqual(grid[33], [b])
        first = [OutputAudio(samples=b'\x01' * 744)] * 2
        second = [OutputAudio(samples=b'\x02' * 744)] * 2
        add_audio(grid, 0, first)
        add_audio(grid, 33, second)          # slot 33 already holds audio
        self.assertTrue(all(at == frame_time(frame_index(at)) for at in grid))
        self.assertEqual(grid[33][-1].samples[0], 1)
        self.assertEqual(grid[67][-1].samples[0], 2)

    def test_frame_times_are_pycozmo_frames(self):
        self.assertEqual(FRAME_MS, 1000 / 30)
        self.assertEqual([frame_time(i) for i in range(7)], [0, 33, 67, 100, 133, 167, 200])
        self.assertTrue(all(frame_index(frame_time(i)) == i for i in range(30 * 120)))


class PyCozmoFrameTests(unittest.TestCase):
    """Clips as PyCozmo's ``play_anim_ppclip`` sends them, frame by frame (no robot, no thread)."""

    @staticmethod
    def sent_frames(clip):
        from types import SimpleNamespace
        from cozmonaute.pycozmo_ext.motion import MotionMixin
        frames = []
        client = SimpleNamespace(anim_controller=SimpleNamespace(play_anim_frame=lambda *frame: frames.append(frame)),
                                 cancel_anim=lambda: None, _next_anim_id=1, _current_anim_id=None)
        MotionMixin.play_anim_ppclip(client, clip)
        return frames[1:-1]     # without the start and end packets

    def test_long_clip_keeps_every_keyframe_slot_and_audio_packet(self):
        from pycozmo.anim import PreprocessedClip
        # Original clips are authored on 33 ms ticks: 25 s of face changes and 25 s of sound.
        images = [DisplayImage(image=bytes([i % 256, i // 256])) for i in range(750)]
        grid = on_grid({33 * i: [image] for i, image in enumerate(images)})
        sound = [OutputAudio(samples=bytes([i % 256, i // 256]) + bytes(742)) for i in range(750)]
        add_audio(grid, 0, sound)
        # No two slots fall in the same PyCozmo frame.
        self.assertEqual(len({frame_index(at) for at in grid}), len(grid))
        frames = self.sent_frames(PreprocessedClip(grid))
        sent = [audio for audio, _image, _packets in frames if audio is not None]
        self.assertEqual(sent, sound)                           # every packet, in order, one per frame
        self.assertEqual([i for i, (audio, *_rest) in enumerate(frames) if audio is not None], list(range(750)))
        # Ticks of 33 ms gain a frame on 1000/30 ms frames about every 100 frames: then two ticks share a frame
        # and the later image wins, as when PyCozmo plays the clip itself.
        shown = [image for _audio, image, _packets in frames if image is not None]
        self.assertEqual(len(shown), len({frame_index(33 * i) for i in range(750)}))
        self.assertGreater(len(shown), 740)

    def test_a_33_ms_grid_delays_audio_packets(self):
        """What this timing fixes: on a 33 ms grid, PyCozmo put two slots in one frame about every 100 frames.

        PyCozmo used to drop the later audio packet; since fork PR #43 it moves it to the next free frame, with a
        warning, so the sound falls a frame behind instead of losing 1/30 s."""
        from pycozmo.anim import PreprocessedClip
        sound = [OutputAudio(samples=bytes([i % 256, i // 256]) + bytes(742)) for i in range(750)]
        with self.assertLogs('pycozmo.general', 'WARNING') as logs:
            frames = self.sent_frames(PreprocessedClip({33 * i: [packet] for i, packet in enumerate(sound)}))
        self.assertIn('moved to the next free frame', logs.output[0])
        sent = [audio for audio, *_rest in frames if audio is not None]
        self.assertEqual(sent, sound)


class ResampleTests(unittest.TestCase):
    def test_downsampling_filters_frequencies_above_the_new_band(self):
        import numpy as np
        from cozmonaute.audio import resample
        t = np.arange(48000) / 48000
        low = resample(10000 * np.sin(2 * np.pi * 1000 * t), 48000)
        high = resample(10000 * np.sin(2 * np.pi * 20000 * t), 48000)
        self.assertEqual(len(low), 22320)          # the robot's rate: 744 samples × 30
        self.assertGreater(np.abs(low[500:-500]).max(), 9000)
        self.assertLess(np.abs(high[500:-500]).max(), 600)   # would alias to 2,320 Hz


def frame_levels(pcm, offset=20):
    """One sample per frame, ``offset`` samples into it: sounds start within a millisecond of their frame."""
    return [int(pcm[i + offset]) for i in range(0, len(pcm), 744)]


class CatalogTests(unittest.TestCase):
    """The sound of original clips comes from PyCozmo's renderer reading (synthetic) sound banks."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        isolate_codebooks(self, self.root)
        build_catalog(self.root)
        self.catalog = OriginalCatalog(self.root, fake_decode, random.Random(1))

    def tearDown(self):
        self.tmp.cleanup()

    def audio_slots(self, clip):
        return sorted(at for at, packets in clip.keyframes.items() if any(isinstance(p, OutputAudio) for p in packets))

    def test_overlapping_sounds_are_mixed_not_truncated(self):
        # Hardware 2026-11-12: the "fall asleep" voice started mid-word when an
        # earlier effect held its frames. Both sounds must now be heard together.
        clip = self.catalog.clip('anim_gotosleep_getin_01')
        self.assertEqual(self.audio_slots(clip), [67, 100, 133, 167])
        self.assertTrue(all(at == frame_time(frame_index(at)) for at in clip.keyframes))
        start, pcm = self.catalog.audio_track(self.catalog.load('anim_gotosleep_getin_01'))
        self.assertEqual(start, 67)
        self.assertEqual(frame_levels(pcm), [1100, 2300, 2300, 1200])
        self.assertEqual([(at, event, status) for at, event, _name, status in self.catalog.last_audio],
                         [(67, 1001, ''), (100, 1002, '')])

    def test_sounds_start_on_the_frame_of_their_keyframe(self):
        # The renderer and the grid both count 1000/30 ms per frame: 1 s is frame 30, with no rescaling.
        clip = enc.AnimClip('late', [enc.AnimRobotAudio(trigger_time_ms=1000, audio_event_ids=[1002], probabilities=[1.0])])
        start, pcm = self.catalog.audio_track(clip)
        self.assertEqual(start, 1000)
        self.assertEqual(frame_levels(pcm), [1200] * 3)
        # 15 s in, a sound is where its keyframe says (a 33 ms grid drifted by 1 %, 150 ms).
        clip = enc.AnimClip('later', [enc.AnimRobotAudio(trigger_time_ms=15000, audio_event_ids=[1002], probabilities=[1.0])])
        self.assertEqual(self.catalog.audio_track(clip)[0], 15000)

    def test_no_audio_packet_is_lost_over_a_long_original_clip(self):
        # A sound every 99 ms (three 33 ms ticks) for 20 s: a continuous track of about 600 frames.
        frames = [enc.AnimRobotAudio(trigger_time_ms=99 * i, audio_event_ids=[1001 + i % 2], probabilities=[1.0])
                  for i in range(202)]
        source = enc.AnimClip('long', frames)
        start, pcm = self.catalog.audio_track(source)
        clip = self.catalog.render(source)
        audio = [at for at in sorted(clip.keyframes) if any(isinstance(p, OutputAudio) for p in clip.keyframes[at])]
        self.assertEqual(len(audio), len(pcm) // 744)
        self.assertEqual([frame_index(at) for at in audio], list(range(frame_index(start), frame_index(start) + len(audio))))
        sent = [frame for frame in PyCozmoFrameTests.sent_frames(clip) if frame[0] is not None]
        self.assertEqual(len(sent), len(audio))

    def test_motion_filter_drops_treads_but_keeps_head(self):
        packets = [p for ps in self.catalog.clip('anim_gotosleep_getin_01', motion=False).keyframes.values() for p in ps]
        self.assertFalse(any(drives_treads(p) for p in packets))
        self.assertTrue(any(isinstance(p, AnimHead) for p in packets))
        with_motion = [p for ps in self.catalog.clip('anim_gotosleep_getin_01').keyframes.values() for p in ps]
        self.assertTrue(any(drives_treads(p) for p in with_motion))

    def test_without_sound_banks_the_clip_is_silent_and_says_why(self):
        (self.root / 'obb/assets/cozmo_resources/sound/AudioAssets/Cozmo.bnk').unlink()
        catalog = OriginalCatalog(self.root, fake_decode)
        self.assertFalse(catalog.has_sound_banks())
        clip = catalog.clip('anim_gotosleep_getin_01')
        self.assertEqual(self.audio_slots(clip), [])
        self.assertTrue(any(isinstance(p, DisplayImage) for ps in clip.keyframes.values() for p in ps))
        self.assertEqual(catalog.last_audio[0][3], 'no sound banks')
        self.assertIsNone(catalog.renderer())

    def test_unreadable_sound_banks_keep_a_silent_clip(self):
        (self.root / 'obb/assets/cozmo_resources/sound/AudioAssets/Cozmo.bnk').write_bytes(b'BKHD' + bytes(8))
        catalog = OriginalCatalog(self.root, fake_decode)
        with self.assertLogs('cozmonaute.original_media', 'WARNING'):
            self.assertIsNone(catalog.renderer())
        self.assertEqual(self.audio_slots(catalog.clip('anim_energy_wakeup_01')), [])

    def test_unknown_events_and_missing_codebooks_are_reported(self):
        clip = enc.AnimClip('x', [enc.AnimRobotAudio(trigger_time_ms=0, audio_event_ids=[777], probabilities=[1.0])])
        self.assertIsNone(self.catalog.audio_track(clip))
        self.assertEqual(self.catalog.last_audio, [(0, 777, '777', 'not in the sound banks')])
        from cozmonaute.pycozmo_ext import wem
        self.assertTrue(self.catalog.sound_available())
        wem.codebooks_path().unlink()
        self.assertFalse(self.catalog.sound_available())
        # The synthetic media are IMA ADPCM: they still play. A WWise Vorbis media cannot be read without the
        # codebooks, and PyCozmo's pick of the keyframe tells so.
        from pycozmo.audiokinetic.exception import AudioKineticIOError
        renderer = self.catalog.renderer()
        renderer._decoded.clear()
        renderer._resampled.clear()
        with patch('cozmonaute.pycozmo_ext.wem.decode_wem', side_effect=AudioKineticIOError('codebooks')), \
                self.assertLogs('pycozmo.animation', 'WARNING'):
            self.catalog.audio_track(self.catalog.load('anim_energy_wakeup_01'))
        self.assertIn('cozmonaute-resources download', self.catalog.last_audio[0][3])

    def test_the_renderer_is_loaded_once_from_the_sound_directory(self):
        with patch('cozmonaute.original_media.load_renderer', wraps=load_renderer) as load:
            catalog = OriginalCatalog(self.root, fake_decode)
            catalog.clip('anim_energy_wakeup_01')
            catalog.clip('anim_gotosleep_getin_01')
        load.assert_called_once_with(self.root / 'obb/assets/cozmo_resources/sound', catalog.rng)
        prepared = Path(self.tmp.name) / 'prepared'
        (prepared / 'cozmo_resources/sound').mkdir(parents=True)
        self.assertEqual(OriginalCatalog(prepared, fake_decode).sound_dir, prepared / 'cozmo_resources/sound')

    def test_clips_are_loaded_by_pycozmo_library_in_both_layouts(self):
        from cozmonaute.pycozmo_ext.anim_library import AnimationLibrary
        prepared = Path(self.tmp.name) / 'prepared'
        prepared.mkdir()
        (self.root / 'obb/assets/cozmo_resources').rename(prepared / 'cozmo_resources')
        catalog = OriginalCatalog(prepared, fake_decode)
        library = catalog.library()
        self.assertIsInstance(library, AnimationLibrary)
        self.assertEqual(library.anim_dir, prepared / 'cozmo_resources/assets/animations')
        self.assertEqual(catalog.clip_names(), ('anim_energy_wakeup_01', 'anim_gotosleep_getin_01'))
        self.assertIs(catalog.load('anim_gotosleep_getin_01'), library.clip('anim_gotosleep_getin_01'))
        with self.assertRaisesRegex(ValueError, 'Unknown animation'):
            catalog.load('anim_missing')
        # The manual layout (obb/assets/cozmo_resources) and a folder without animations.
        (prepared / 'cozmo_resources').rename(self.root / 'obb/assets/cozmo_resources')
        self.assertEqual(OriginalCatalog(self.root, fake_decode).library().root, self.root / 'obb/assets')
        empty = OriginalCatalog(prepared, fake_decode)
        self.assertIsNone(empty.library())
        self.assertEqual(empty.clip_names(), ())
        self.assertFalse(empty.has('anim_gotosleep_getin_01'))

    def test_sound_can_be_left_out(self):
        self.assertEqual(self.audio_slots(self.catalog.clip('anim_gotosleep_getin_01', sound=False)), [])


class CreationRenderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        isolate_codebooks(self, self.root)
        build_catalog(self.root)
        sb = self.root / 'obb/assets/cozmo_resources/sound/AudioAssets'
        (sb / 'SoundbanksInfo.xml').write_text(soundbanks_info(MEDIA, {1001: 'Play_A', 1002: 'Play_B'}), encoding='utf-8')
        self.catalog = OriginalCatalog(self.root, fake_decode, random.Random(1))
        self.base = CREATION_SOUND_BASE

    def tearDown(self):
        self.tmp.cleanup()

    def source(self, *ids, volume=1.0, at=0):
        return enc.AnimClip('x', [enc.AnimRobotAudio(
            trigger_time_ms=at, audio_event_ids=list(ids), probabilities=[1.0] * len(ids), volume=volume)])

    def test_resolver_media_event_skip_and_volume(self):
        # A creation media is decoded here (1200 × 0.5 × 0.5); a creation event is rendered by PyCozmo (1100 × 0.5).
        table = {self.base: ('12', None, 0.5), self.base + 1: (None, 1001, 1.0), self.base + 2: None}
        start, pcm = self.catalog.audio_track(self.source(self.base, self.base + 1, self.base + 2, volume=0.5),
                                              table.get)
        self.assertEqual((start, frame_levels(pcm)), (0, [850] * 3))
        self.assertEqual(sorted((name, status) for _at, _id, name, status in self.catalog.last_audio),
                         [('', 'no media'), ('Play_A', ''), ('Robot_SFX__Sad_01.wav', '')])
        clip = self.catalog.render(self.source(self.base, self.base + 1), resolve=table.get)
        self.assertTrue(any(isinstance(p, OutputAudio) for ps in clip.keyframes.values() for p in ps))

    def test_creation_media_are_decoded_as_they_are(self):
        seen = []
        def recording(path):
            seen.append(path)
            return fake_decode(path)
        catalog = OriginalCatalog(self.root, recording, random.Random(1))
        catalog.audio_track(self.source(self.base), {self.base: ('12', None, 1.0)}.get)
        self.assertEqual([media.media_id for media in seen], [12])
        self.assertEqual(seen[0].read_bytes(),
                         (self.root / 'obb/assets/cozmo_resources/sound/AudioAssets/12.wem').read_bytes())

    def test_sound_is_followed_by_silence_before_the_clip_ends(self):
        from cozmonaute.original_media import SOUND_TAIL_FRAMES
        for source, resolve in ((self.source(self.base), {self.base: ('12', None, 1.0)}.get), (self.source(1002), None)):
            clip = self.catalog.render(source, resolve=resolve)
            last_sound = max(at for at, ps in clip.keyframes.items() if any(isinstance(p, OutputAudio) for p in ps))
            self.assertGreaterEqual(frame_index(max(clip.keyframes)), frame_index(last_sound) + SOUND_TAIL_FRAMES)

    def test_ids_below_base_ignore_resolver(self):
        calls = []
        track = self.catalog.audio_track(self.source(1001), lambda i: calls.append(i))
        self.assertEqual(frame_levels(track[1]), [1100] * 3)
        self.assertEqual(calls, [])

    def test_clip_unchanged(self):
        direct = self.catalog.clip('anim_gotosleep_getin_01')
        again = self.catalog.render(self.catalog.load('anim_gotosleep_getin_01'))
        self.assertEqual(sorted(direct.keyframes), sorted(again.keyframes))

    def test_audio_track(self):
        self.assertIsNone(self.catalog.audio_track(self.source()))
        clip = enc.AnimClip('y', [
            enc.AnimRobotAudio(trigger_time_ms=0, audio_event_ids=[1001], probabilities=[1.0]),
            enc.AnimRobotAudio(trigger_time_ms=33, audio_event_ids=[1002], probabilities=[1.0])])
        start, pcm = self.catalog.audio_track(clip)
        self.assertEqual(start, 0)
        self.assertEqual(len(pcm), 4 * 744)
        self.assertEqual(frame_levels(pcm), [1100, 2300, 2300, 1200])

    def test_media_and_event_pcm(self):
        self.assertEqual(int(self.catalog.media_pcm('11')[0]), 1100)
        self.assertEqual(frame_levels(self.catalog.event_pcm(1002)), [1200] * 3)
        with self.assertRaises(ValueError):
            self.catalog.media_pcm('nope')
        with self.assertRaisesRegex(ValueError, 'No media'):
            self.catalog.event_pcm(5)
        with patch('cozmonaute.original_media.codebooks_present', return_value=False):
            with self.assertRaisesRegex(ValueError, 'cozmonaute-resources download'):
                self.catalog.event_pcm(5)

    def test_event_ids_parsed_and_cached(self):
        self.assertEqual(self.catalog.event_ids(), {'Play_A': 1001, 'Play_B': 1002})
        self.assertEqual(self.catalog.event_name(1002), 'Play_B')
        (self.root / 'obb/assets/cozmo_resources/sound/AudioAssets/SoundbanksInfo.xml').unlink()
        self.assertEqual(self.catalog.event_ids()['Play_A'], 1001)
        self.assertEqual(OriginalCatalog(self.root, fake_decode).event_ids(), {})
        self.assertEqual(self.catalog.clip_names(), ('anim_energy_wakeup_01', 'anim_gotosleep_getin_01'))

    def test_clip_to_bin_round_trip(self):
        import io
        clip = self.catalog.load('anim_gotosleep_getin_01')
        back = enc.AnimClips.from_fb_stream(io.BytesIO(clip_to_bin(clip))).clips
        self.assertEqual([c.name for c in back], ['anim_gotosleep_getin_01'])
        self.assertEqual(len(back[0].keyframes), len(clip.keyframes))

    def test_pcm_to_wav(self):
        import io
        import wave
        import numpy as np
        from cozmonaute.audio import ROBOT_SAMPLE_RATE
        with wave.open(io.BytesIO(pcm_to_wav(np.arange(100, dtype=np.int16)))) as w:
            self.assertEqual((w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()),
                             (1, 2, ROBOT_SAMPLE_RATE, 100))


class SoundBankMediaTests(unittest.TestCase):
    """The sound list, voices and creation media come from the sound banks through PyCozmo, not audio-index.csv."""

    def setUp(self):
        from support.sound_banks import ima_wem, media_bank
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        isolate_codebooks(self, self.root)
        build_catalog(self.root)
        sounds = self.root / 'obb/assets/cozmo_resources/sound/AudioAssets'
        # A voice embedded in a bank, with no .wem file of its own.
        (sounds / 'Voices.bnk').write_bytes(media_bank({13: ima_wem(1300, 3)}))
        (sounds / 'SoundbanksInfo.xml').write_text(
            soundbanks_info(MEDIA, embedded={13: 'Robot_VO__Embedded_01.wav'}), encoding='utf-8')
        self.library = MediaLibrary(self.root, self.root / 'creations')

    def test_voices_are_the_bank_media_named_robot_vo(self):
        voices = {v['id']: v['source'] for v in self.library.voices() if v['id'].isdigit()}
        self.assertEqual(voices, {'11': 'Robot_VO__Fall_Asleep_01.wav', '13': 'Robot_VO__Embedded_01.wav'})
        self.assertEqual(len(self.library.decode_voice('11')), 3)
        self.assertEqual(len(self.library.decode_voice('13')), 3)
        with self.assertRaisesRegex(ValueError, 'Unknown vocal sound'):
            self.library.decode_voice('12')          # a sound effect, not a voice

    def test_an_old_audio_index_is_ignored(self):
        (self.root / 'audio-index.csv').write_text('media_id,nom_source,langue,fichier_wem\n'
                                                  '99,Robot_VO__Gone.wav,SFX,missing.wem\n', encoding='utf-8')
        library = MediaLibrary(self.root, self.root / 'creations')
        self.assertNotIn('99', library.media)
        self.assertEqual(set(library.media), {'11', '12', '13'})

    def test_saved_creations_keep_their_media_ids(self):
        # Creations saved with audio-index.csv name Wwise media ids, the ids of SoundbanksInfo.xml.
        document = {'version': 1, 'kind': 'sound', 'name': 'old', 'variants': [{'media': '11'}, {'media': '13'}]}
        self.library.parse_creation(document)
        self.library.creations.save(document)
        levels = set()
        for _ in range(8):
            pcm = self.library._creation_pcm(self.library._creation_recipe('sound', 'mine:old'))
            levels.add(int(pcm[len(pcm) // 2]))
        self.assertEqual(levels, {1100, 1300})
        self.assertTrue(self.library.decode_voice('mine:old'))
        # A timeline names the media; it is decoded at playback, never copied into the creations.
        self.assertEqual(self.library._timeline_sound('12'), {'media': '12'})
        self.assertEqual(self.library.originals().media_pcm('12')[1000], 1200)
        with self.assertRaises(ValueError):
            self.library.parse_creation({**document, 'variants': [{'media': '99'}]})

    def test_event_names_come_from_soundbanks_info(self):
        (self.root / 'obb/assets/cozmo_resources/sound/AudioAssets/SoundbanksInfo.xml').write_text(
            soundbanks_info(MEDIA, {1001: 'Play_A'}), encoding='utf-8')
        catalog = MediaLibrary(self.root, self.root / 'creations').originals()
        self.assertEqual(catalog.event_ids(), {'Play_A': 1001})
        self.assertEqual(catalog.event_name(1001), 'Play_A')

    def test_unreadable_soundbanks_info_gives_no_sound_list(self):
        (self.root / 'obb/assets/cozmo_resources/sound/AudioAssets/SoundbanksInfo.xml').write_text('<a><b>', encoding='utf-8')
        with self.assertLogs('cozmonaute.original_media', 'WARNING'):
            library = MediaLibrary(self.root, self.root / 'creations')
            self.assertEqual(library.media, {})
        self.assertEqual(library.originals().event_ids(), {})


class MediaLibraryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        isolate_codebooks(self, self.root)
        build_catalog(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_lifecycle_uses_originals_only_with_selected_catalog(self):
        with patch.object(MediaLibrary, '_decode_wem_pcm', side_effect=fake_decode):
            library = MediaLibrary(root=str(self.root))
            clip = library.lifecycle_clip('sleep')
            self.assertEqual(library.lifecycle_audio('sleep'), [])
            self.assertTrue(any(isinstance(p, OutputAudio) for ps in clip.keyframes.values() for p in ps))
            self.assertFalse(any(drives_treads(p) for ps in clip.keyframes.values() for p in ps))
        with patch.dict(os.environ, {'COZMO_RESOURCES': ''}):
            plain = MediaLibrary()
            self.assertIsNone(plain.originals())
            ours = plain.lifecycle_clip('sleep')                   # rea:sommeil, own sound inside
            self.assertTrue(any(isinstance(p, OutputAudio) for ps in ours.keyframes.values() for p in ps))

    def test_catalog_animations_do_not_drive_the_treads_unless_asked(self):
        # Hardware 2026-11-13: catalog clips moved the robot on a desk.
        with patch.object(MediaLibrary, '_decode_wem_pcm', side_effect=fake_decode):
            library = MediaLibrary(root=str(self.root))
            still = library.build_animation('anim_gotosleep_getin_01')
            moving = library.build_animation('anim_gotosleep_getin_01', motion=True)
        wheels = lambda clip: any(drives_treads(p) for ps in clip.keyframes.values() for p in ps)
        self.assertFalse(wheels(still))
        self.assertTrue(wheels(moving))

    def test_catalog_lists_sound_when_banks_and_codebooks_are_present(self):
        # Settings installations have no wwiser index: the sound banks are enough.
        library = MediaLibrary(root=str(self.root))
        sound = lambda: next(e for e in library.animation_catalog() if e['id'] == 'anim_energy_wakeup_01')['sound']
        with patch('cozmonaute.original_media.codebooks_present', return_value=True):
            self.assertTrue(sound())
        with patch('cozmonaute.original_media.codebooks_present', return_value=False):
            self.assertFalse(sound())

    def test_catalog_animation_is_played_with_its_sound(self):
        played = []
        client = type('C', (), {'play_anim_ppclip': lambda self, clip: played.append(clip)})()
        with patch.object(MediaLibrary, '_decode_wem_pcm', side_effect=fake_decode):
            library = MediaLibrary(root=str(self.root))
            library.play_animation(client, 'anim_energy_wakeup_01')
        self.assertTrue(any(isinstance(p, OutputAudio) for p in played[0].keyframes[0]))


class FrenchMessageTests(unittest.TestCase):
    def setUp(self):
        i18n.set_language('fr')
        self.addCleanup(i18n.set_language, 'en')

    def test_group_labels_and_errors_use_the_french_wording(self):
        from cozmonaute.catalog_labels import animation_label, sound_group
        self.assertEqual(sound_group('Robot_VO__Nurture_Hungry_01.wav'), 'Besoins')
        self.assertEqual(animation_label('anim_hiking_getin_01'), 'Balade · entrée 01')
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, 'Animation inconnue'):
                OriginalCatalog(Path(tmp), lambda path: b'').clip('anim_does_not_exist')


if __name__ == '__main__':
    unittest.main()
