import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import wave

import numpy as np

from cozmonaute.audio import FRAME_SAMPLES, ROBOT_SAMPLE_RATE, pcm_to_packets
from cozmonaute.vocalizations import (
    EMOTIONS, MAX_DURATION_S, MAX_PEAK_DBFS, MAX_SYLLABLE_S,
    MIN_SYLLABLE_S, Personality, SPEAKER_HIGH_HZ, SPEAKER_LOW_HZ,
    STAGES, TARGET_RMS_DBFS, babil, synthesize,
)


def rms(samples):
    return float(np.sqrt(np.mean(np.asarray(samples, dtype=float) ** 2)))


def measured_pitch(samples):
    """Estimate audible F0 independently of the synthesis pitch metadata."""
    x = np.asarray(samples, dtype=float)
    x = (x - x.mean()) * np.hanning(len(x))
    spectrum = np.fft.rfft(x, 2 * len(x))
    correlation = np.fft.irfft(abs(spectrum) ** 2)
    low, high = int(ROBOT_SAMPLE_RATE / 1700), int(ROBOT_SAMPLE_RATE / 210)
    peaks = [i for i in range(low + 1, high)
             if correlation[i] > correlation[i - 1] and correlation[i] >= correlation[i + 1]]
    lag = max(peaks, key=lambda i: correlation[i])
    return ROBOT_SAMPLE_RATE / lag


class VocalisesTests(unittest.TestCase):
    def test_emotion_inventory_pcm_shapes_and_duration_bounds(self):
        self.assertEqual(set(EMOTIONS), {'joie', 'tristesse', 'surprise', 'colere',
                                        'peur', 'fatigue', 'curiosite'})
        for emotion in (*EMOTIONS, 'babil'):
            for count in (1, 6):
                with self.subTest(emotion=emotion, count=count):
                    clip = synthesize(emotion, syllables=count, seed=9)
                    self.assertEqual(clip.samples.dtype, np.dtype('int16'))
                    self.assertEqual(clip.samples.ndim, 1)
                    self.assertEqual(clip.sample_rate, ROBOT_SAMPLE_RATE)
                    self.assertEqual(clip.envelope.shape, clip.samples.shape)
                    self.assertEqual(clip.pitch_hz.shape, clip.samples.shape)
                    self.assertTrue(np.isfinite(clip.envelope).all())
                    self.assertTrue(np.isfinite(clip.pitch_hz).all())
                    self.assertGreater(clip.duration, MIN_SYLLABLE_S)
                    self.assertLessEqual(clip.duration, MAX_DURATION_S)
                    self.assertEqual(len(clip.syllables), count)
                    for unit in clip.syllables:
                        self.assertGreaterEqual(unit.end - unit.onset, MIN_SYLLABLE_S - 1 / ROBOT_SAMPLE_RATE)
                        self.assertLessEqual(unit.end - unit.onset, MAX_SYLLABLE_S + 1 / ROBOT_SAMPLE_RATE)

    def test_speaker_band_peak_and_loudness_at_personality_extremes(self):
        for emotion in (*EMOTIONS, 'babil'):
            for pitch, timbre in ((260, .75), (650, 1.35)):
                with self.subTest(emotion=emotion, pitch=pitch):
                    clip = synthesize(emotion, intensity=1, personality=Personality(pitch, timbre), seed=5)
                    x = clip.samples.astype(float)
                    self.assertGreater(rms(x), 100)
                    self.assertLessEqual(np.max(abs(x)), math.ceil(32768 * 10 ** (MAX_PEAK_DBFS / 20)))
                    power = abs(np.fft.rfft(x)) ** 2
                    frequencies = np.fft.rfftfreq(len(x), 1 / clip.sample_rate)
                    outside = (frequencies < SPEAKER_LOW_HZ) | (frequencies > SPEAKER_HIGH_HZ)
                    self.assertLess(power[outside].sum() / power.sum(), .005)
                    self.assertLess(abs(x.mean()), 3)

    def test_normalization_and_intensity(self):
        for emotion in (*EMOTIONS, 'babil'):
            levels = []
            for intensity in (.2, .6, 1):
                clip = synthesize(emotion, seed=1, intensity=intensity)
                level = rms(clip.samples[clip.envelope > .01])
                target = 32768 * 10 ** (TARGET_RMS_DBFS / 20) * intensity
                self.assertAlmostEqual(level, target, delta=target * .02)
                levels.append(level)
            self.assertLess(levels[0], levels[1])
            self.assertLess(levels[1], levels[2])

    def test_zero_intensity_is_silence_without_audible_cues(self):
        for emotion in (*EMOTIONS, 'babil'):
            clip = synthesize(emotion, intensity=0)
            self.assertFalse(clip.samples.any())
            self.assertFalse(clip.envelope.any())
            self.assertFalse(clip.pitch_hz.any())
            self.assertEqual(clip.timing.onset, 0)
            self.assertEqual(clip.timing.peak, 0)
            self.assertEqual(clip.syllables, ())
            self.assertEqual(clip.timing.end, clip.duration)

    def test_sync_cues_match_envelope_and_silent_gaps(self):
        for emotion in (*EMOTIONS, 'babil'):
            clip = synthesize(emotion, seed=3)
            gate = clip.envelope
            onset = int(np.flatnonzero(gate)[0])
            peak = int(np.argmax(gate))
            self.assertEqual(clip.timing.onset, onset / clip.sample_rate)
            self.assertEqual(clip.timing.peak, peak / clip.sample_rate)
            self.assertEqual(clip.timing.end, clip.duration)
            self.assertLess(clip.timing.onset, clip.timing.peak)
            self.assertLess(clip.timing.peak, clip.timing.end)
            self.assertEqual(gate.max(), 1)
            self.assertGreaterEqual(gate.min(), 0)
            self.assertTrue((clip.samples[gate == 0] == 0).all())
            self.assertTrue((clip.pitch_hz[gate == 0] == 0).all())
            last = 0
            for unit in clip.syllables:
                start, end = round(unit.onset * clip.sample_rate), round(unit.end * clip.sample_rate)
                self.assertLess(last, start)
                self.assertTrue((gate[last:start] == 0).all())
                self.assertEqual(round(unit.peak * clip.sample_rate), start + int(np.argmax(gate[start:end])))
                self.assertEqual(gate[start], 0)
                self.assertEqual(gate[end - 1], 0)
                last = end
            self.assertTrue((gate[last:] == 0).all())
            # Smooth edges avoid a rectangular PCM cut and audible clicks.
            self.assertLess(np.max(abs(np.diff(gate))), .01)

    def test_pitch_contours_in_metadata_and_actual_pcm(self):
        for emotion, direction in (('joie', 1), ('surprise', 1), ('curiosite', 1),
                                   ('tristesse', -1), ('fatigue', -1)):
            for seed in (0, 17, 81):
                with self.subTest(emotion=emotion, seed=seed):
                    clip = synthesize(emotion, seed=seed)
                    active = np.flatnonzero(clip.envelope > .15)
                    early = active[len(active) // 8]
                    late = active[7 * len(active) // 8]
                    radius = round(.018 * clip.sample_rate)
                    a = clip.samples[early - radius:early + radius]
                    b = clip.samples[late - radius:late + radius]
                    self.assertGreater(direction * (measured_pitch(b) - measured_pitch(a)), 25)
                    self.assertGreater(direction * (np.median(clip.pitch_hz[late-radius:late+radius])
                                                     - np.median(clip.pitch_hz[early-radius:early+radius])), 25)

    def test_seed_determinism_variation_and_global_rng_isolation(self):
        np.random.seed(742)
        expected = np.random.random(4)
        np.random.seed(742)
        for emotion in (*EMOTIONS, 'babil'):
            a = synthesize(emotion, seed=1)
            b = synthesize(emotion, seed=1)
            c = synthesize(emotion, seed=2)
            np.testing.assert_array_equal(a.samples, b.samples)
            np.testing.assert_array_equal(a.envelope, b.envelope)
            np.testing.assert_array_equal(a.pitch_hz, b.pitch_hz)
            self.assertEqual(a.timing, b.timing)
            self.assertEqual(a.syllables, b.syllables)
            self.assertFalse(np.array_equal(a.samples, c.samples))
            # Calls return independent storage.
            self.assertFalse(np.shares_memory(a.samples, b.samples))
        np.testing.assert_array_equal(np.random.random(4), expected)

    def test_identity_changes_pitch_and_timbre_independently(self):
        a = synthesize('curiosite', seed=19)
        higher = synthesize('curiosite', seed=19, personality=Personality(500, 1))
        brighter = synthesize('curiosite', seed=19, personality=Personality(430, 1.3))
        active = a.envelope > .1
        np.testing.assert_allclose(higher.pitch_hz[active] / a.pitch_hz[active], 500 / 430)
        np.testing.assert_array_equal(brighter.pitch_hz, a.pitch_hz)
        self.assertFalse(np.array_equal(brighter.samples, a.samples))
        def centroid(clip):
            power = abs(np.fft.rfft(clip.samples.astype(float))) ** 2
            return np.average(np.fft.rfftfreq(len(clip.samples), 1 / clip.sample_rate), weights=power)
        self.assertGreater(centroid(brighter), centroid(a))

    def test_babbling_stages_remain_nonverbal_and_seeded(self):
        clips = []
        for stage in STAGES:
            a = babil(stage=stage, seed=4, syllables=6)
            b = synthesize('babil', stage=stage, seed=4, syllables=6)
            np.testing.assert_array_equal(a.samples, b.samples)
            allowed = {'bebe': {'m', 'w'}, 'enfant': {'m', 'w', 'b'},
                       'adulte': {'m', 'w', 'b', 'h'}}[stage]
            self.assertTrue(all(c.consonant in allowed and c.vowel in {'a', 'i', 'u'} for c in a.syllables))
            clips.append(a)
        self.assertGreater(clips[0].pitch_hz.max(), clips[-1].pitch_hz.max())
        self.assertFalse(np.array_equal(clips[0].samples, clips[1].samples))

    def test_encoding_reuses_the_existing_robot_packet_boundary(self):
        clip = synthesize('surprise')
        packets = pcm_to_packets(clip.samples)
        self.assertEqual(len(packets), math.ceil(len(clip.samples) / FRAME_SAMPLES))
        self.assertTrue(all(len(packet.samples) == FRAME_SAMPLES for packet in packets))
        self.assertEqual(bytes(packets[0].samples[:100]), bytes(100))

    def test_rejects_invalid_parameters(self):
        cases = [dict(emotion='mot'), dict(emotion=None), dict(intensity=-.01), dict(intensity=1.01),
                 dict(intensity=float('nan')), dict(intensity=float('inf')), dict(intensity=None),
                 dict(seed=-1), dict(seed=True), dict(seed=1.5), dict(seed=None),
                 dict(syllables=0), dict(syllables=7), dict(syllables=True), dict(syllables=2.5),
                 dict(stage='inconnu'), dict(stage=None), dict(personality={})]
        for case in cases:
            with self.subTest(case=case), self.assertRaises(ValueError):
                synthesize(**({'emotion': 'joie'} | case))
        for kwargs in (dict(base_pitch=0), dict(base_pitch=float('nan')), dict(timbre=2), dict(timbre=None)):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                Personality(**kwargs)

    def test_listening_script_exports_all_emotions_and_metadata(self):
        script = Path(__file__).resolve().parents[2] / 'scripts' / 'listen_vocalizations.py'
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / 'ecoute'
            result = subprocess.run([sys.executable, str(script), str(folder), '--variants', '1', '--seed', '3'],
                                    capture_output=True, text=True, check=True)
            self.assertIn('8 WAV files', result.stdout)
            metadata = json.loads((folder / 'reperes.json').read_text(encoding='utf-8'))
            self.assertEqual(len(metadata['clips']), 8)
            for cue in metadata['clips']:
                path = folder / cue['file']
                with wave.open(str(path)) as source:
                    self.assertEqual(source.getnchannels(), 1)
                    self.assertEqual(source.getsampwidth(), 2)
                    self.assertEqual(source.getframerate(), ROBOT_SAMPLE_RATE)
                    self.assertEqual(source.getnframes() / ROBOT_SAMPLE_RATE, cue['end_s'])
                    actual = np.frombuffer(source.readframes(source.getnframes()), dtype='<i2')
                emotion = path.stem.rsplit('_', 1)[0]
                np.testing.assert_array_equal(actual, synthesize(emotion, seed=3).samples)


if __name__ == '__main__':
    unittest.main()
