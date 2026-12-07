import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from cozmonaute import i18n, voice


def harmonic(rate=22050, seconds=1.0, f0=150.0):
    t = np.arange(int(rate * seconds)) / rate
    return sum(np.sin(2 * np.pi * f0 * k * t) / k for k in range(1, 12)) * 0.2


def median_pitch(x, rate):
    track, _, _ = voice._pitch_track(x, rate)
    return float(np.median(track[track > 0]))


class Response(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.headers = {'Content-Length': str(len(data))}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class VoiceTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(voice.Voices.parse('fr'), ('espeak', 'fr', None))
        self.assertEqual(voice.Voices.parse('espeak:fr+m3'), ('espeak', 'fr+m3', None))
        self.assertEqual(voice.Voices.parse('piper:siwis:aigu'), ('piper', 'siwis', 'aigu'))
        for bad in ('piper:inconnue:aigu', 'piper:siwis:robot', 'xx', None, 3, 'piper:siwis'):
            with self.assertRaises(ValueError):
                voice.Voices.parse(bad)

    def test_shift_keeps_duration_and_raises_pitch(self):
        x = harmonic()
        for ratio in (1.35, 1.65):
            y = voice.shift_voice(x, 22050, ratio, 1.1)
            self.assertEqual(len(y), len(x))
            self.assertAlmostEqual(median_pitch(y, 22050) / median_pitch(x, 22050), ratio, delta=0.12)
            self.assertLess(float(np.max(np.abs(y))), 2.0)

    def test_shift_leaves_neutral_and_silence_alone(self):
        x = harmonic()
        self.assertTrue(np.array_equal(voice.shift_voice(x, 22050, 1.0, 1.0), x))
        silence = np.zeros(22050)
        self.assertEqual(len(voice.shift_voice(silence, 22050, 1.5, 1.1)), len(silence))

    def test_choice_is_stored_and_invalid_values_ignored(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {'XDG_CONFIG_HOME': tmp}):
            self.assertEqual(voice.load_choice(), 'fr')
            voice.save_choice('piper:tom:clair')
            self.assertEqual(voice.load_choice(), 'piper:tom:clair')
            (Path(tmp) / 'cozmonaute/voice.json').write_text(json.dumps({'voice': 'n importe quoi'}))
            self.assertEqual(voice.load_choice(), 'fr')

    def test_download_installs_only_catalog_voices(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {'XDG_DATA_HOME': tmp}):
            asked = []

            def opener(url, timeout=0):
                asked.append(url)
                return Response(json.dumps({'audio': {'sample_rate': 22050}}).encode() if url.endswith('.json') else b'x' * 4096)

            downloads = voice.Downloads()
            with self.assertRaises(ValueError):
                downloads.start('http://exemple.test/voix', opener)
            downloads.start('siwis', opener)
            for _ in range(100):
                if downloads.snapshot('siwis').get('state') != 'downloading':
                    break
                time.sleep(.05)
            self.assertEqual(downloads.snapshot('siwis')['state'], 'done')
            self.assertTrue(voice.installed('siwis'))
            self.assertTrue(all(url.startswith(voice.BASE_URL) for url in asked))
            self.assertEqual(list(voice.data_dir().glob('*.part')), [])

    def test_failed_download_leaves_nothing(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {'XDG_DATA_HOME': tmp}):
            def opener(url, timeout=0):
                raise OSError('réseau coupé')
            downloads = voice.Downloads()
            downloads.start('tom', opener)
            for _ in range(100):
                if downloads.snapshot('tom').get('state') != 'downloading':
                    break
                time.sleep(.05)
            self.assertEqual(downloads.snapshot('tom')['state'], 'error')
            self.assertFalse(voice.installed('tom'))

    def test_remove_deletes_the_shared_model_and_forgets_it(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {'XDG_DATA_HOME': tmp}):
            voice.data_dir().mkdir(parents=True)
            for suffix in ('.onnx', '.onnx.json'):
                (voice.data_dir() / ('fr_FR-upmc-medium' + suffix)).write_bytes(b'x')
            voices = voice.Voices()
            snapshot = {v['id']: v for v in voices.snapshot(True)['catalog']}
            self.assertTrue(snapshot['pierre']['installed'] and snapshot['jessica']['installed'])
            self.assertEqual(snapshot['pierre']['shared_with'], ['Jessica'])
            voices.remove('pierre')
            self.assertFalse(voice.installed('pierre') or voice.installed('jessica'))
            self.assertEqual(list(voice.data_dir().iterdir()), [])
            with self.assertRaises(ValueError):
                voices.remove('inconnue')
            voices.remove('siwis')                       # already absent: no effect

    def test_remove_refused_while_downloading(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {'XDG_DATA_HOME': tmp}):
            voices = voice.Voices()
            voices.downloads.state['tom'] = {'state': 'downloading'}
            with self.assertRaises(ValueError):
                voices.remove('siwis')

    def test_snapshot_lists_engines_and_catalog(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {'XDG_DATA_HOME': tmp}):
            snap = voice.Voices().snapshot(True)
            self.assertTrue(snap['engines']['espeak']['available'])
            self.assertEqual({v['id'] for v in snap['catalog']}, set(voice.CATALOG))
            self.assertTrue(all(not v['installed'] for v in snap['catalog']))
            self.assertEqual([p['id'] for p in snap['presets']], list(voice.PRESETS))

    def test_snapshot_labels_follow_the_language(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {'XDG_DATA_HOME': tmp}):
            english = voice.Voices().snapshot(True)
            self.assertEqual(english['espeak'][0]['name'], 'Default voice')
            self.assertEqual(english['presets'][0]['name'], 'Natural')
            i18n.set_language('fr')
            self.addCleanup(i18n.set_language, 'en')
            french = voice.Voices().snapshot(True)
            self.assertEqual(french['espeak'][0]['name'], 'Voix par défaut')
            self.assertEqual(french['presets'][1]['name'], 'Claire, légèrement remontée')
            self.assertEqual(french['catalog'][0]['detail'], 'voix féminine')
            with self.assertRaisesRegex(ValueError, 'Voix inconnue'):
                voice.Voices.parse('nope')


if __name__ == '__main__':
    unittest.main()
