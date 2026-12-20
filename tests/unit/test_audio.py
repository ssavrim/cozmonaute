import struct
import tempfile
import unittest
import wave
from pathlib import Path

from cozmonaute.audio import FRAME_SAMPLES, encode_mulaw, encode_samples, load_wav

# Reference exponent table (128 bytes).
TABLE = [0, 1, 2, 2] + [3] * 4 + [4] * 8 + [5] * 16 + [6] * 32 + [7] * 64


def engine_reference(s):
    """Line-by-line transcription of encodeMuLaw at 0x4e4c34 (Thumb-2)."""
    r6 = (s ^ ((s & 0xffffffff) >> 15)) & 0xffff      # eor r5, r4, r4, lsr #15 ; sxth
    r6 = r6 - 0x10000 if r6 & 0x8000 else r6
    e = TABLE[r6 >> 8]
    m = r6 >> 4 if r6 >> 8 == 0 else (r6 >> (e + 3)) & 0xF
    return (0x80 if s < 0 else 0) | (e << 4) | m          # orrlt r7, 0x80, e << 4 ; orr m


class AudioTests(unittest.TestCase):
    def test_every_pcm_value_matches_the_engine_encoder(self):
        for start in range(-32768, 32768, FRAME_SAMPLES):
            samples = list(range(start, min(start + FRAME_SAMPLES, 32768)))
            frame = encode_samples(struct.pack('<{}h'.format(len(samples)), *samples))
            self.assertEqual(len(frame), FRAME_SAMPLES)
            self.assertEqual(list(frame[:len(samples)]), [engine_reference(s) for s in samples])

    def test_silence_is_silent_and_sign_is_symmetric(self):
        # The PyCozmo encoder sent ±132 around zero; the engine sends code 0.
        self.assertEqual(list(encode_mulaw([0, 1, 15, -1, -16])), [0, 0, 0, 0x80, 0x80])
        self.assertEqual(list(encode_mulaw([32767, -32768])), [0x7F, 0xFF])
        self.assertEqual(list(encode_mulaw([1000, -1001])), [0x2F, 0xAF])

    def test_extreme_wav_loads_into_complete_packets(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'extreme.wav'
            samples = [-32768, -31612, -31611, 0, 32767] * 200
            with wave.open(str(path), 'wb') as out:
                out.setnchannels(1); out.setsampwidth(2); out.setframerate(22050)
                out.writeframes(struct.pack('<{}h'.format(len(samples)), *samples))
            packets = load_wav(path)
            self.assertEqual(len(packets), 2)
            self.assertEqual(len(packets[0].samples), FRAME_SAMPLES)
            self.assertEqual(packets[0].samples[0], 0xFF)   # -32768
            self.assertEqual(packets[0].samples[1], 0xFE)   # -31612
            self.assertEqual(packets[0].samples[4] & 0xF0, 0x70)   # near 32767, resampled to 22,320 Hz
            self.assertEqual(packets[-1].samples[-1], 0)

    def test_rejects_oversize_frame(self):
        with self.assertRaises(ValueError):
            encode_samples(b'\0\0' * (FRAME_SAMPLES + 1))

if __name__ == '__main__': unittest.main()
