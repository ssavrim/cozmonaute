"""PCM to Cozmo audio packets with the robot's 8-bit companding.

Each sample is coded as sign (0x80) | segment << 4 | mantissa, where the
magnitude is |s| (−s−1 for negatives), the segment is the position of the
highest set bit of ``magnitude >> 8`` (0 to 7) and the mantissa is
``magnitude >> 4`` in segment 0, otherwise ``(magnitude >> (segment + 3)) & 15``.
There is no μ-law bias and no inversion.

PyCozmo's former ``u_law_encoding`` added a bias of 132 and then 1 to every code,
so a silent signal was sent as ±132 flipping at each zero crossing and the loudest
positive code wrapped to the negative sign: the robot played original voices
with a level-independent distortion (hardware 2026-11-12). PyCozmo's
``audio.encode_sample`` now uses the same format, with negative magnitudes
taken as |s| instead of −s−1.
"""
import struct
import wave

from pycozmo.audio import SAMPLES_PER_FRAME
from pycozmo.protocol_encoder import OutputAudio
from pycozmo.robot import FRAME_RATE
from .i18n import _


#: PyCozmo's audio constants: one 744-sample frame per animation frame, 30 frames per second.
FRAME_SAMPLES = SAMPLES_PER_FRAME
#: 22,320 samples per second.
ROBOT_SAMPLE_RATE = FRAME_SAMPLES * FRAME_RATE


def encode_mulaw(samples):
    """Anki's encoding of int16 samples; returns bytes of the same length."""
    import numpy as np
    s = np.asarray(samples, dtype=np.int32)
    magnitude = np.where(s < 0, -s - 1, s)
    high = magnitude >> 8
    segment = np.zeros_like(high)
    nonzero = high > 0
    segment[nonzero] = np.floor(np.log2(high[nonzero])).astype(np.int32) + 1
    mantissa = np.where(segment == 0, magnitude >> 4, (magnitude >> (segment + 3)) & 0xF)
    code = np.where(s < 0, 0x80, 0) | (segment << 4) | mantissa
    return code.astype(np.uint8).tobytes()


def encode_samples(pcm, rate_divisor=1, channels=1):
    """Encode one PCM frame; pad incomplete frames as PyCozmo does."""
    if rate_divisor not in (1, 2) or channels not in (1, 2) or len(pcm) % 2:
        raise ValueError(_('Invalid PCM format.'))
    samples = struct.unpack('<{}h'.format(len(pcm) // 2), pcm)[::rate_divisor * channels]
    if len(samples) > FRAME_SAMPLES:
        raise ValueError(_('Audio frame too long.'))
    frame = bytearray(FRAME_SAMPLES)       # padding: code 0 is silence
    frame[:len(samples)] = encode_mulaw(samples)
    return frame


def load_wav(filename):
    """Read a 16-bit PCM WAV (mono or stereo, any rate) into robot audio packets."""
    import numpy as np
    with wave.open(str(filename), 'rb') as source:
        width, rate, channels = source.getsampwidth(), source.getframerate(), source.getnchannels()
        if width != 2 or channels not in (1, 2) or not 8000 <= rate <= 96000:
            raise ValueError(_('Incompatible audio file: 16-bit PCM, mono or stereo, 8 to 96 kHz required.'))
        pcm = np.frombuffer(source.readframes(source.getnframes()), dtype='<i2').reshape(-1, channels)
    return pcm_to_packets(resample(pcm.astype(np.float64).mean(axis=1), rate))


def resample(samples, rate, target=ROBOT_SAMPLE_RATE, taps=101):
    """Mono float samples to int16 at ``target`` Hz.

    Downsampling first applies a windowed-sinc low-pass (cut-off 0.45 × target):
    plain interpolation of 44.1/48 kHz sounds folded their high frequencies
    back into the audible band (heard as crackle on the robot, 2026-11-12).
    """
    import numpy as np
    samples = np.asarray(samples, dtype=np.float64)
    if rate != target and len(samples):
        if rate > target:
            cutoff = 0.45 * target / rate                 # cycles per input sample
            n = np.arange(taps) - (taps - 1) / 2
            kernel = 2 * cutoff * np.sinc(2 * cutoff * n) * np.hamming(taps)
            samples = np.convolve(samples, kernel / kernel.sum(), mode='same')
        positions = np.arange(round(len(samples) * target / rate)) * rate / target
        samples = np.interp(positions, np.arange(len(samples)), samples)
    return np.clip(np.round(samples), -32768, 32767).astype(np.int16)


def pcm_to_packets(pcm):
    """int16 PCM at ROBOT_SAMPLE_RATE to OutputAudio packets of FRAME_SAMPLES samples."""
    import numpy as np
    pcm = np.asarray(pcm, dtype='<i2')
    return [OutputAudio(samples=encode_samples(pcm[i:i + FRAME_SAMPLES].tobytes()))
            for i in range(0, len(pcm), FRAME_SAMPLES)]


# --- Filters and compressor (used by the synthesized vocalizations) -----------

def one_pole(samples, cutoff_hz, rate, high_pass=False):
    import numpy as np
    x = np.asarray(samples, dtype=np.float64)
    a = float(np.exp(-2 * np.pi * min(cutoff_hz, rate / 2) / rate))
    y = np.empty_like(x)
    acc = 0.0
    for i, v in enumerate(x):
        acc = (1 - a) * v + a * acc
        y[i] = acc
    return x - y if high_pass else y


def compress(samples, threshold_db, ratio, attack_s, release_s, output_db, rate=ROBOT_SAMPLE_RATE, **_):
    """Feed-forward compressor on a peak envelope, levels in dBFS (full scale = 1.0)."""
    import math
    import numpy as np
    x = np.asarray(samples, dtype=np.float64) / 32768.0
    att = math.exp(-1 / max(attack_s * rate, 1e-9))
    rel = math.exp(-1 / max(release_s * rate, 1e-9))
    slope = 1 - 1 / max(ratio, 1.0)
    makeup = 10 ** (output_db / 20)
    env, out = 0.0, np.empty_like(x)
    for i, v in enumerate(x):
        level = abs(v)
        coef = att if level > env else rel
        env = coef * env + (1 - coef) * level
        over = 20 * math.log10(env + 1e-12) - threshold_db
        gain = 10 ** (-over * slope / 20) if over > 0 else 1.0
        out[i] = v * gain * makeup
    return out * 32768.0
