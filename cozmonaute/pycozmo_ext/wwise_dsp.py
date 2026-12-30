"""

Signal processing of the animation sound renderer (fork): band-limited resampling, the low-pass and high-pass filters
of WWise objects and the WWise Compressor effect.

Pure Python and NumPy. Samples are float arrays in the 16-bit range (full scale 32768).

Specification: ``docs/specs/pycozmo/animation-audio.md``.

"""

import dataclasses
import functools
import math
import struct

import numpy as np


__all__ = [
    "resample",
    "filter_cutoff_hz",
    "one_pole",
    "Compressor",
]


#: The pass band of the resampler ends at 45 % of the lower of the two sample rates, which leaves room for a
#: transition band below the Nyquist frequency: nothing above it folds back into the audible band.
RESAMPLE_CUTOFF = 0.45
#: Zero crossings of the sinc kernel on each side of a sample, at the cut-off frequency.
RESAMPLE_ZERO_CROSSINGS = 12
#: Kaiser window shape (about 65 dB of stop band attenuation).
RESAMPLE_BETA = 6.5
#: Fractional positions at which the kernel is tabulated.
RESAMPLE_PHASES = 1024
#: Output samples computed at once, to bound memory use.
_RESAMPLE_BLOCK = 4096

#: WWise Compressor: time constant of the RMS level detector, in seconds.
COMPRESSOR_RMS_TIME = 0.0232
#: Attack and release times are the time the gain takes to cover 80 % of a step (10 % to 90 %).
_RISE_TIME_FACTOR = 2.2
_FULL_SCALE = 32768.0


@functools.lru_cache(maxsize=16)
def _kernel_table(cutoff: float, half: int) -> np.ndarray:
    """
    Windowed sinc kernel at RESAMPLE_PHASES + 1 fractional positions: row p holds the weights of the input samples
    ``floor(x) - half + 1`` to ``floor(x) + half`` for a position x whose fraction is p / RESAMPLE_PHASES.
    ``cutoff`` is the cut-off frequency in cycles per input sample, times 2.
    """
    phases = np.arange(RESAMPLE_PHASES + 1)[:, None] / RESAMPLE_PHASES
    offsets = np.arange(-half + 1, half + 1)[None, :]
    distance = phases - offsets
    window = np.i0(RESAMPLE_BETA * np.sqrt(np.clip(1.0 - (distance / half) ** 2, 0.0, 1.0))) / np.i0(RESAMPLE_BETA)
    table = cutoff * np.sinc(cutoff * distance) * window
    table /= table.sum(axis=1, keepdims=True)
    return table.astype(np.float32)


def resample(samples: np.ndarray, rate: float, target: float) -> np.ndarray:
    """
    Resample mono samples from ``rate`` to ``target`` samples per second, with a windowed sinc low-pass filter that
    removes what the lower rate cannot represent (aliasing when the rate goes down, images when it goes up).

    Playing samples at a pitch shifted by ``c`` cents is resampling them from ``rate * 2 ** (c / 1200)``.
    Returns float32 samples, ``round(len(samples) * target / rate)`` of them.
    """
    x = np.asarray(samples, dtype=np.float32)
    if rate <= 0 or target <= 0:
        raise ValueError("Sample rates must be positive.")
    if rate == target or not len(x):
        return x.copy()
    step = rate / target                        # input samples per output sample
    count = int(round(len(x) / step))
    cutoff = 2.0 * RESAMPLE_CUTOFF * min(1.0, target / rate)
    half = int(math.ceil(RESAMPLE_ZERO_CROSSINGS / cutoff))
    table = _kernel_table(round(cutoff, 6), half)
    padded = np.concatenate([np.zeros(half, np.float32), x, np.zeros(half + 1, np.float32)])
    windows = np.lib.stride_tricks.sliding_window_view(padded, 2 * half)
    out = np.empty(count, np.float32)
    for start in range(0, count, _RESAMPLE_BLOCK):
        positions = np.arange(start, min(start + _RESAMPLE_BLOCK, count)) * step
        base = np.floor(positions)
        phase = np.rint((positions - base) * RESAMPLE_PHASES).astype(np.intp)
        # windows[i] starts at input sample i - half + 1.
        index = np.minimum(base.astype(np.intp) + 1, len(windows) - 1)
        out[start:start + len(positions)] = np.einsum("ij,ij->i", table[phase], windows[index])
    return out


def filter_cutoff_hz(value: float, highpass: bool) -> float:
    """
    Cut-off frequency of a WWise low-pass or high-pass filter value (0-100).

    WWise documents the LPF and HPF properties as values that it maps to cut-off frequencies with a table ("Associating
    low-pass and high-pass filter values with their corresponding cut-off frequencies", in the WWise Help). The table
    has this shape: LPF 0 is 20 kHz (no filtering) and the cut-off falls in a line to 7 kHz at 30, then by a constant
    ratio per step down to 17 Hz at 100. An HPF value h cuts where the LPF value 100 - h does: HPF 0 is 17 Hz (no
    filtering), 20 is about 95 Hz, 70 is 7 kHz and 100 is 20 kHz.
    """
    v = min(max(float(value), 0.0), 100.0)
    if highpass:
        v = 100.0 - v
    if v <= 30.0:
        return 20000.0 - v * (13000.0 / 30.0)
    return float(7000.0 * (17.0 / 7000.0) ** ((v - 30.0) / 70.0))


def _pole_filter(x: np.ndarray, a: float, y0: float = 0.0) -> np.ndarray:
    """ y[n] = a * y[n - 1] + (1 - a) * x[n], from y[-1] = y0, in float64. """
    x = np.asarray(x, dtype=np.float64)
    y = np.empty_like(x)
    if not len(x):
        return y
    if a <= 1e-12:
        y[:] = x
        return y
    # Within a block of b samples, y[k] = a^(k+1) y[-1] + (1 - a) a^k sum(a^-j x[j], j <= k). b keeps a^-b finite.
    b = int(max(1, min(4096, 600.0 / -math.log(a))))
    k = np.arange(b, dtype=np.float64)
    up, down = a ** -k, a ** k
    prev = y0
    for start in range(0, len(x), b):
        n = min(b, len(x) - start)
        block = (1.0 - a) * down[:n] * np.cumsum(x[start:start + n] * up[:n]) + prev * a * down[:n]
        y[start:start + n] = block
        prev = float(block[-1])
    return y


def one_pole(samples: np.ndarray, cutoff_hz: float, rate: float, highpass: bool) -> np.ndarray:
    """ First-order (6 dB per octave) low-pass or high-pass filter. A cut-off above 95 % of the Nyquist frequency of a
    low-pass filter leaves the samples as they are. """
    x = np.asarray(samples, dtype=np.float32)
    if not highpass and cutoff_hz >= 0.95 * rate / 2.0:
        return x.copy()
    a = math.exp(-2.0 * math.pi * min(cutoff_hz, rate / 2.0) / rate)
    low = _pole_filter(x, a)
    out: np.ndarray = (x - low if highpass else low).astype(np.float32)
    return out


@dataclasses.dataclass(frozen=True)
class Compressor:
    """
    WWise Compressor effect (plugin 0x006C0003).

    Its parameter block is ``float32 threshold (dB), ratio, attack (s), release (s), output gain (dB)``, then
    ``uint8 process LFE, channel link``. The level is detected with an RMS detector (time constant
    COMPRESSOR_RMS_TIME); above the threshold, the excess is divided by the ratio; the gain reduction moves with the
    attack and release times, in dB; the output gain is applied after it.
    """
    threshold_db: float = -12.0
    ratio: float = 4.0
    attack_s: float = 0.01
    release_s: float = 0.1
    output_db: float = 0.0

    @classmethod
    def from_params(cls, params: bytes) -> "Compressor":
        """ Compressor of a parameter block. Raises ValueError if it is too short. """
        if len(params) < 20:
            raise ValueError("Compressor parameters of {} bytes.".format(len(params)))
        threshold, ratio, attack, release, output = struct.unpack_from("<5f", params)
        values = (threshold, ratio, attack, release, output)
        if not all(math.isfinite(v) for v in values):
            raise ValueError("Compressor parameters are not finite.")
        return cls(threshold, max(ratio, 1.0), max(attack, 0.001), max(release, 0.001), output)

    def process(self, samples: np.ndarray, rate: float) -> np.ndarray:
        """ Compressed samples. Each call starts from silence, as a new voice does. """
        x = np.asarray(samples, dtype=np.float32)
        makeup = 10.0 ** (self.output_db / 20.0)
        if not len(x):
            return x.copy()
        power = _pole_filter((x.astype(np.float64) / _FULL_SCALE) ** 2, math.exp(-1.0 / (COMPRESSOR_RMS_TIME * rate)))
        over = np.maximum(10.0 * np.log10(power + 1e-25) - self.threshold_db, 0.0)
        if not over.any():
            out: np.ndarray = x * np.float32(makeup)
            return out
        attack = math.exp(-_RISE_TIME_FACTOR / (self.attack_s * rate))
        release = math.exp(-_RISE_TIME_FACTOR / (self.release_s * rate))
        reduction = np.empty(len(over))
        g = 0.0
        # The only loop over samples: the gain follows the excess with a different speed up and down.
        for i, target in enumerate(over.tolist()):
            g = (g - target) * (attack if target > g else release) + target
            reduction[i] = g
        gain = 10.0 ** (reduction * (1.0 / self.ratio - 1.0) / 20.0) * makeup
        compressed: np.ndarray = (x * gain).astype(np.float32)
        return compressed
