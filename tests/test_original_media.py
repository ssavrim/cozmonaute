"""Local original catalog: animation sounds, 33 ms grid, wake/sleep."""
import csv
import json
import os
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

from pycozmo import anim_encoder as enc
from pycozmo.protocol_encoder import AnimBody, AnimHead, DisplayImage, DriveWheels, OutputAudio, TurnInPlaceAtSpeed

from cozmonaute import i18n
from cozmonaute.media import MediaLibrary
from cozmonaute.original_media import (CREATION_SOUND_BASE, FRAME_MS, OriginalCatalog, add_audio,
                                       clip_to_bin, on_grid, pcm_to_wav)


def drives_treads(packet):
    """Any packet that moves the treads: AnimBody with a speed (animations), or direct wheel commands."""
    return (isinstance(packet, AnimBody) and packet.speed != 0) or isinstance(packet, (DriveWheels, TurnInPlaceAtSpeed))


EYE = [0.0] * 4 + [1.0] * 2 + [0.0] * 13


def build_catalog(root):
    """Synthetic catalog laid out like a local resources folder (no original data)."""
    anims = root / 'obb/assets/cozmo_resources/assets/animations'
    anims.mkdir(parents=True)
    sounds = root / 'obb/assets/cozmo_resources/sound'
    sounds.mkdir(parents=True)
    for media_id in ('11', '12'):
        (sounds / f'{media_id}.wem').write_bytes(b'RIFF')
    face = lambda at: enc.AnimProceduralFace(trigger_time_ms=at, left_eye=EYE, right_eye=EYE)
    clips = enc.AnimClips([
        enc.AnimClip('anim_gotosleep_getin_01', [
            face(0), face(50), enc.AnimHeadAngle(trigger_time_ms=10, duration_ms=100, angle_deg=-10),
            enc.AnimBodyMotion(trigger_time_ms=0, duration_ms=100, radius_mm='STRAIGHT', speed=20),
            enc.AnimRobotAudio(trigger_time_ms=66, audio_event_ids=[1001], probabilities=[1.0]),
            enc.AnimRobotAudio(trigger_time_ms=99, audio_event_ids=[1002], probabilities=[1.0])]),
        enc.AnimClip('anim_energy_wakeup_01', [face(0), enc.AnimRobotAudio(trigger_time_ms=0, audio_event_ids=[1001], probabilities=[1.0])]),
    ])
    clips.to_fb_file(str(anims / 'test.bin'))
    with (root / 'audio-index.csv').open('w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['media_id', 'nom_source', 'langue', 'fichier_wem'])
        w.writerow(['11', 'Robot_VO__Fall_Asleep_01.wav', 'English(US)', 'obb/assets/cozmo_resources/sound/11.wem'])
        w.writerow(['12', 'Robot_SFX__Sad_01.wav', 'SFX', 'obb/assets/cozmo_resources/sound/12.wem'])
    events = {'1001': [{'source_ids': [11, 999]}], '1002': [{'source_ids': [12]}]}
    (root / 'wwiser-candidate-media.json').write_text(json.dumps({'events': events}))


def fake_decode(path, params=None, rng=None):
    # Three frames of constant PCM whose level is the media id × 100.
    import numpy as np
    return np.full(3 * 744, int(Path(path).stem) * 100, dtype=np.int16)


def fake_decode_packets(path):
    from cozmonaute.audio import pcm_to_packets
    return pcm_to_packets(fake_decode(path))


class GridTests(unittest.TestCase):
    def test_keyframes_snap_to_frames_and_audio_does_not_overlap(self):
        a, b = DisplayImage(image=b'a'), DisplayImage(image=b'b')
        grid = on_grid({0: [a], 20: [b], 50: [AnimHead()]})
        self.assertEqual(sorted(grid), [0, 33, 66])
        self.assertEqual(grid[33], [b])
        first = [OutputAudio(samples=b'\x01' * 744)] * 2
        second = [OutputAudio(samples=b'\x02' * 744)] * 2
        add_audio(grid, 0, first)
        add_audio(grid, 33, second)          # slot 33 already holds audio
        self.assertTrue(all(sorted(grid)[i] % FRAME_MS == 0 for i in range(len(grid))))
        self.assertEqual(grid[33][-1].samples[0], 1)
        self.assertEqual(grid[66][-1].samples[0], 2)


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


class WwiseRenderTests(unittest.TestCase):
    def test_static_chain_applies_volume_pitch_filter_and_compressor(self):
        import numpy as np
        from cozmonaute.audio import ROBOT_SAMPLE_RATE, wwise_render
        t = np.arange(44100) / 44100
        quiet = 1000 * np.sin(2 * np.pi * 440 * t)
        plain = wwise_render(quiet, 44100, {})
        self.assertEqual(len(plain), ROBOT_SAMPLE_RATE)
        louder = wwise_render(quiet, 44100, {'volume_db': 6.0})
        self.assertAlmostEqual(np.abs(louder).max() / np.abs(plain).max(), 10 ** (6 / 20), places=1)
        higher = wwise_render(quiet, 44100, {'pitch_cents': 1200})   # one octave up: half the duration
        self.assertAlmostEqual(len(higher) / len(plain), .5, places=2)
        comp = {'plugin': 'Wwise Compressor', 'threshold_db': -23.3, 'ratio': 2.5,
                'attack_s': .001, 'release_s': .21, 'output_db': 7.0}
        loud = 20000 * np.sin(2 * np.pi * 440 * t)
        squeezed = wwise_render(loud, 44100, {'effects': [comp]})
        lifted = wwise_render(quiet, 44100, {'effects': [comp]})
        # Cozmo_Voice_Master_Compressor narrows the 26 dB gap between both inputs.
        gap = 20 * np.log10(np.abs(squeezed[5000:]).max() / np.abs(lifted[5000:]).max())
        self.assertLess(gap, 18)
        self.assertGreater(np.abs(lifted).max(), np.abs(plain).max())


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        build_catalog(self.root)
        self.catalog = OriginalCatalog(self.root, fake_decode, random.Random(1))

    def tearDown(self):
        self.tmp.cleanup()

    def audio_slots(self, clip):
        return {at: bytes(p.samples[:4]) for at, packets in clip.keyframes.items() for p in packets if isinstance(p, OutputAudio)}

    def test_overlapping_sounds_are_mixed_not_truncated(self):
        # Hardware 2026-11-12: the "fall asleep" voice started mid-word when an
        # earlier effect held its frames. Both sounds must now be heard together.
        from cozmonaute.audio import encode_samples
        import numpy as np
        level = lambda v: bytes(encode_samples(np.full(744, v, dtype='<i2').tobytes())[:4])
        clip = self.catalog.clip('anim_gotosleep_getin_01')
        self.assertEqual(self.audio_slots(clip), {66: level(1100), 99: level(2300), 132: level(2300), 165: level(1200)})
        self.assertTrue(all(at % FRAME_MS == 0 for at in clip.keyframes))
        self.assertEqual([x[2] for x in self.catalog.last_audio], ['Robot_VO__Fall_Asleep_01.wav', 'Robot_SFX__Sad_01.wav'])

    def test_motion_filter_drops_treads_but_keeps_head(self):
        packets = [p for ps in self.catalog.clip('anim_gotosleep_getin_01', motion=False).keyframes.values() for p in ps]
        self.assertFalse(any(drives_treads(p) for p in packets))
        self.assertTrue(any(isinstance(p, AnimHead) for p in packets))
        with_motion = [p for ps in self.catalog.clip('anim_gotosleep_getin_01').keyframes.values() for p in ps]
        self.assertTrue(any(drives_treads(p) for p in with_motion))

    def test_missing_decoder_keeps_a_silent_clip(self):
        def broken(*_):
            raise ValueError('The vgmstream-cli decoder was not found.')
        catalog = OriginalCatalog(self.root, broken)
        clip = catalog.clip('anim_gotosleep_getin_01')
        self.assertEqual(self.audio_slots(clip), {})
        self.assertTrue(any(isinstance(p, DisplayImage) for ps in clip.keyframes.values() for p in ps))
        self.assertIn('not found', catalog.last_audio[0][2])


class CreationRenderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        build_catalog(self.root)
        sb = self.root / 'obb/assets/cozmo_resources/sound/AudioAssets'
        sb.mkdir(parents=True)
        (sb / 'SoundbanksInfo.xml').write_text(
            '<R><Event Id="1001" Name="Play_A"/>\n<Event Id="1002" Name="Play_B"/></R>', encoding='utf-8')
        self.catalog = OriginalCatalog(self.root, fake_decode, random.Random(1))
        self.base = CREATION_SOUND_BASE

    def tearDown(self):
        self.tmp.cleanup()

    def source(self, *ids, volume=1.0, at=0):
        return enc.AnimClip('x', [enc.AnimRobotAudio(
            trigger_time_ms=at, audio_event_ids=list(ids), probabilities=[1.0] * len(ids), volume=volume)])

    def test_resolver_media_event_skip_and_volume(self):
        table = {self.base: ('12', None, 0.5), self.base + 1: (None, 1001, 1.0), self.base + 2: None}
        sounds = self.catalog._sounds(self.source(self.base, self.base + 1, self.base + 2, volume=0.5),
                                      table.get)
        self.assertEqual([(at, int(p[0]), v) for at, p, v in sounds], [(0, 1200, 0.25), (0, 1100, 0.5)])
        self.assertEqual([x[2] for x in self.catalog.last_audio],
                         ['Robot_SFX__Sad_01.wav', 'Robot_VO__Fall_Asleep_01.wav', 'no media'])
        clip = self.catalog.render(self.source(self.base, self.base + 1), resolve=table.get)
        self.assertTrue(any(isinstance(p, OutputAudio) for ps in clip.keyframes.values() for p in ps))

    def test_creation_media_play_without_the_effects_chain(self):
        seen = []
        def recording(path, params, rng):
            seen.append(params)
            return fake_decode(path, params, rng)
        catalog = OriginalCatalog(self.root, recording, random.Random(1))
        catalog._params = {'12': {'volume_db': -6.0}, '11': {'volume_db': -6.0}}
        table = {self.base: ('12', None, 1.0)}
        catalog._sounds(self.source(self.base), table.get)
        self.assertEqual(seen, [None])           # a chosen media: as in the sound list

    def test_sound_is_followed_by_silence_before_the_clip_ends(self):
        from cozmonaute.original_media import SOUND_TAIL_MS
        clip = self.catalog.render(self.source(self.base), resolve={self.base: ('12', None, 1.0)}.get)
        last_sound = max(at for at, ps in clip.keyframes.items() if any(isinstance(p, OutputAudio) for p in ps))
        self.assertGreaterEqual(max(clip.keyframes), last_sound + SOUND_TAIL_MS)

    def test_ids_below_base_ignore_resolver_and_none_resolver_skips_nothing(self):
        calls = []
        sounds = self.catalog._sounds(self.source(1001), lambda i: calls.append(i))
        self.assertEqual(len(sounds), 1)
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
        self.assertEqual([int(pcm[0]), int(pcm[744]), int(pcm[3 * 744])], [1100, 2300, 1200])

    def test_media_and_event_pcm(self):
        self.assertEqual(int(self.catalog.media_pcm('11')[0]), 1100)
        self.assertEqual(int(self.catalog.event_pcm(1002)[0]), 1200)
        with self.assertRaises(ValueError):
            self.catalog.media_pcm('nope')
        with self.assertRaises(ValueError):
            self.catalog.event_pcm(5)

    def test_event_ids_parsed_and_cached(self):
        self.assertEqual(self.catalog.event_ids(), {'Play_A': 1001, 'Play_B': 1002})
        (self.root / 'obb/assets/cozmo_resources/sound/AudioAssets/SoundbanksInfo.xml').unlink()
        self.assertEqual(self.catalog.event_ids()['Play_A'], 1001)
        self.assertEqual(OriginalCatalog(self.root, fake_decode).event_ids(), {})
        self.assertEqual(self.catalog.clip_names(), ['anim_energy_wakeup_01', 'anim_gotosleep_getin_01'])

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


class MediaLibraryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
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
