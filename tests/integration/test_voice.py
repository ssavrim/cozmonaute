import hashlib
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


CONFIG = json.dumps({'audio': {'sample_rate': 22050}}).encode()
MODEL = b'x' * 4096


def fake_pins():
    files = {suffix: (hashlib.sha256(data).hexdigest(), len(data))
             for suffix, data in (('.onnx', MODEL), ('.onnx.json', CONFIG))}
    return mock.patch.dict(voice.PINS, {info['model']: files for info in voice.CATALOG.values()})


def finished(downloads, ident):
    for _ in range(100):
        if downloads.snapshot(ident).get('state') != 'downloading':
            break
        time.sleep(.05)
    return downloads.snapshot(ident)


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
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {'XDG_DATA_HOME': tmp}), fake_pins():
            asked = []

            def opener(url, timeout=0):
                asked.append(url)
                return Response(CONFIG if url.endswith('.json') else MODEL)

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

    def test_downloads_are_pinned_to_a_revision_for_every_voice(self):
        self.assertIn('/resolve/3aa81dc90fa03bbac332095ba85e1f705d495d13/', voice.BASE_URL)
        self.assertEqual(set(voice.PINS), {info['model'] for info in voice.CATALOG.values()})
        for files in voice.PINS.values():
            self.assertEqual(set(files), {'.onnx', '.onnx.json'})
            for digest, size in files.values():
                self.assertRegex(digest, r'\A[0-9a-f]{64}\Z')
                self.assertTrue(0 < size <= voice.MAX_DOWNLOAD)

    def test_mismatching_file_is_rejected_and_nothing_is_installed(self):
        cases = {'model digest': (CONFIG, b'y' * len(MODEL), '.onnx'),
                 'model truncated': (CONFIG, MODEL[:-1], '.onnx'),
                 'model too long': (CONFIG, MODEL + b'x', '.onnx'),
                 'config digest': (CONFIG.replace(b'22050', b'16000'), MODEL, '.onnx.json'),
                 'config size': (CONFIG + b' ', MODEL, '.onnx.json')}
        for label, (config, model, rejected) in cases.items():
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.dict(os.environ, {'XDG_DATA_HOME': tmp}), fake_pins():
                downloads = voice.Downloads()
                downloads.start('tom', lambda url, timeout=0: Response(config if url.endswith('.json') else model))
                state = finished(downloads, 'tom')
                self.assertEqual(state['state'], 'error')
                self.assertIn(f'fr_FR-tom-medium{rejected}.', state['error'])
                self.assertEqual(list(voice.data_dir().iterdir()), [])

    def test_mismatch_keeps_the_installed_files(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {'XDG_DATA_HOME': tmp}), fake_pins():
            voice.data_dir().mkdir(parents=True)
            for path in voice._files('tom'):
                path.write_bytes(b'old')
            downloads = voice.Downloads()
            downloads.start('tom', lambda url, timeout=0: Response(CONFIG if url.endswith('.json') else b'bad'))
            self.assertEqual(finished(downloads, 'tom')['state'], 'error')
            self.assertEqual([path.read_bytes() for path in voice._files('tom')], [b'old', b'old'])
            self.assertEqual(len(list(voice.data_dir().iterdir())), 2)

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

    def test_piper_tts_is_preferred_over_legacy_piper(self):
        new_pkg, old_pkg = object(), object()
        with mock.patch.dict('sys.modules', {'piper_tts': new_pkg, 'piper': old_pkg}):
            self.assertIs(voice._piper(), new_pkg)
            self.assertTrue(voice.piper_available())

    def test_legacy_piper_is_used_without_piper_tts(self):
        old_pkg = object()
        with mock.patch.dict('sys.modules', {'piper_tts': None, 'piper': old_pkg}):
            self.assertIs(voice._piper(), old_pkg)
            self.assertTrue(voice.piper_available())

    def test_piper_absent_degrades_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {'XDG_DATA_HOME': tmp}), \
                mock.patch.dict('sys.modules', {'piper_tts': None, 'piper': None}):
            self.assertFalse(voice.piper_available())
            voices = voice.Voices()
            self.assertFalse(voices.snapshot(True)['engines']['piper']['available'])
            name = next(iter(voice.CATALOG))
            self.assertFalse(voices.usable('piper:' + name + ':naturelle'))
            self.assertTrue(voices.usable('espeak:fr'))
            with self.assertRaisesRegex(ValueError, 'Piper is not installed'):
                voices.synthesize('bonjour', 'piper:' + name + ':naturelle')

    def test_saved_piper_choice_falls_back_without_overwriting_file(self):
        from cozmonaute.robot import RobotSession
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {'XDG_DATA_HOME': tmp, 'XDG_CONFIG_HOME': tmp}), \
                mock.patch.dict('sys.modules', {'piper_tts': None, 'piper': None}):
            name = next(iter(voice.CATALOG))
            saved = 'piper:' + name + ':naturelle'
            voice.save_choice(saved)
            path = voice._choice_path()
            before = path.read_text()
            session = RobotSession()
            self.addCleanup(session.close)
            self.assertEqual(session.voice_variant, 'espeak:fr')
            self.assertEqual(path.read_text(), before)
            self.assertEqual(voice.load_choice(), saved)
            for attempt in (lambda: session.select_voice(saved),
                            lambda: session._cmd_voice_variant('voice_variant', None, {'voice': saved}, None)):
                with self.assertRaisesRegex(ValueError, r'uv sync --extra piper'):
                    attempt()
            self.assertEqual(path.read_text(), before)


if __name__ == '__main__':
    unittest.main()
