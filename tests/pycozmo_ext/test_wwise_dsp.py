"""
Signal processing of the animation sound renderer, on synthetic signals.
"""

import math
import struct

import numpy as np
import pytest

from cozmonaute.pycozmo_ext import wwise_dsp


ROBOT_RATE = 22320


def tone(freq: float, rate: int, seconds: float = 1.0, amplitude: float = 10000.0) -> np.ndarray:
    t = np.arange(int(rate * seconds)) / rate
    return (amplitude * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def level_at(samples: np.ndarray, rate: int, freq: float) -> float:
    """ Amplitude of the component of samples at freq (Hz), measured with a Hann window away from the edges. """
    x = np.asarray(samples, np.float64)[len(samples) // 10:-len(samples) // 10]
    window = np.hanning(len(x))
    spectrum = np.abs(np.fft.rfft(x * window)) * 2 / window.sum()
    freqs = np.fft.rfftfreq(len(x), 1 / rate)
    near = np.abs(freqs - freq) < 30
    return float(spectrum[near].max())


def db(ratio: float) -> float:
    return 20 * math.log10(max(ratio, 1e-12))


@pytest.mark.parametrize("rate", [48000, 44100])
def test_resample_removes_aliasing_of_tones_above_the_target_nyquist_frequency(rate: int) -> None:
    # A 15 kHz tone cannot be represented at 22,320 samples/s: without a low-pass filter it would fold back to
    # 22,320 - 15,000 = 7,320 Hz.
    out = wwise_dsp.resample(tone(15000, rate), rate, ROBOT_RATE)
    assert len(out) == round(rate * ROBOT_RATE / rate)
    assert db(level_at(out, ROBOT_RATE, ROBOT_RATE - 15000) / 10000) < -60
    # Linear interpolation, which the renderer used before, folds it back almost unattenuated.
    positions = np.arange(len(out)) * rate / ROBOT_RATE
    linear = np.interp(positions, np.arange(rate), tone(15000, rate))
    assert db(level_at(linear, ROBOT_RATE, ROBOT_RATE - 15000) / 10000) > -20


@pytest.mark.parametrize("freq", [100, 1000, 5000, 8000])
def test_resample_keeps_the_pass_band(freq: int) -> None:
    out = wwise_dsp.resample(tone(freq, 48000), 48000, ROBOT_RATE)
    assert level_at(out, ROBOT_RATE, freq) == pytest.approx(10000, rel=0.02)


def test_resample_up_and_pitch_shift() -> None:
    # 16 kHz to the robot rate: no image of the tone above the source's Nyquist frequency (16,000 - 3,000 Hz, which
    # appears at 22,320 - 13,000 Hz).
    out = wwise_dsp.resample(tone(3000, 16000), 16000, ROBOT_RATE)
    assert level_at(out, ROBOT_RATE, 3000) == pytest.approx(10000, rel=0.02)
    assert db(level_at(out, ROBOT_RATE, ROBOT_RATE - 13000) / 10000) < -60
    # An octave up: the samples are read twice as fast.
    shifted = wwise_dsp.resample(tone(1000, ROBOT_RATE), ROBOT_RATE * 2.0, ROBOT_RATE)
    assert len(shifted) == ROBOT_RATE // 2
    assert level_at(shifted, ROBOT_RATE, 2000) == pytest.approx(10000, rel=0.02)
    # A constant level stays constant, also at the edges of blocks.
    flat = wwise_dsp.resample(np.full(20000, 1000.0), 48000, ROBOT_RATE)
    assert np.allclose(flat[100:-100], 1000.0, atol=1.0)
    assert wwise_dsp.resample(np.zeros(0), 48000, ROBOT_RATE).shape == (0,)
    with pytest.raises(ValueError):
        wwise_dsp.resample(np.zeros(10), 0, ROBOT_RATE)


def test_filter_cutoff_follows_the_wwise_table() -> None:
    lpf = [wwise_dsp.filter_cutoff_hz(v, False) for v in range(101)]
    assert lpf[0] == 20000 and lpf[30] == pytest.approx(7000) and lpf[100] == pytest.approx(17)
    assert lpf[50] == pytest.approx(1253, rel=0.01)
    assert all(a > b for a, b in zip(lpf, lpf[1:]))
    for v in (0, 20, 45, 70, 100):
        assert wwise_dsp.filter_cutoff_hz(v, True) == pytest.approx(wwise_dsp.filter_cutoff_hz(100 - v, False))
    assert wwise_dsp.filter_cutoff_hz(20, True) == pytest.approx(94, rel=0.02)
    assert wwise_dsp.filter_cutoff_hz(-5, False) == 20000 and wwise_dsp.filter_cutoff_hz(150, False) == 17


def reference_one_pole(x: np.ndarray, a: float) -> np.ndarray:
    y: list[float] = []
    acc = 0.0
    for v in x.tolist():
        acc = a * acc + (1 - a) * v
        y.append(acc)
    return np.array(y)


@pytest.mark.parametrize("cutoff", [50.0, 1000.0, 9000.0])
def test_one_pole_matches_its_recursion(cutoff: float) -> None:
    x = np.random.default_rng(1).normal(0, 3000, 10000).astype(np.float32)
    a = math.exp(-2 * math.pi * cutoff / ROBOT_RATE)
    low = reference_one_pole(x.astype(np.float64), a)
    assert np.allclose(wwise_dsp.one_pole(x, cutoff, ROBOT_RATE, False), low, atol=0.05)
    assert np.allclose(wwise_dsp.one_pole(x, cutoff, ROBOT_RATE, True), x - low, atol=0.05)
    # A low-pass filter above the Nyquist frequency leaves the samples as they are.
    assert np.array_equal(wwise_dsp.one_pole(x, 13500.0, ROBOT_RATE, False), x)


def compressor_params(threshold: float = -23.3, ratio: float = 2.5, attack: float = 0.001, release: float = 0.21,
                      output: float = 7.0) -> bytes:
    return struct.pack("<5f2B", threshold, ratio, attack, release, output, 1, 1)


def test_compressor_parameters() -> None:
    c = wwise_dsp.Compressor.from_params(compressor_params())
    assert (c.threshold_db, c.ratio, c.attack_s, c.release_s, c.output_db) == pytest.approx(
        (-23.3, 2.5, 0.001, 0.21, 7.0))
    with pytest.raises(ValueError):
        wwise_dsp.Compressor.from_params(b"\0" * 12)
    with pytest.raises(ValueError):
        wwise_dsp.Compressor.from_params(struct.pack("<5f", float("nan"), 1, 1, 1, 1))


def rms_db(samples: np.ndarray) -> float:
    x = np.asarray(samples, np.float64) / 32768
    return 10 * math.log10(np.mean(x ** 2))


def test_compressor_reduces_what_is_above_the_threshold() -> None:
    c = wwise_dsp.Compressor(threshold_db=-20.0, ratio=4.0, attack_s=0.001, release_s=0.1, output_db=3.0)
    # Below the threshold: only the output gain.
    quiet = tone(1000, ROBOT_RATE, amplitude=1000.0)
    assert np.allclose(c.process(quiet, ROBOT_RATE), quiet * 10 ** (3 / 20), rtol=1e-4)
    # 14 dB above the threshold: 14 / 4 = 3.5 dB above it in the steady state, plus the output gain.
    loud = tone(1000, ROBOT_RATE, amplitude=32768 * math.sqrt(2) * 10 ** (-6 / 20))
    out = c.process(loud, ROBOT_RATE)
    assert rms_db(out[ROBOT_RATE // 2:]) == pytest.approx(-20 + 14 / 4 + 3, abs=0.5)
    # The attack lets the start through louder than the steady state.
    assert np.abs(out[:200]).max() > np.abs(out[ROBOT_RATE // 2:]).max()
    assert c.process(np.zeros(0), ROBOT_RATE).shape == (0,)


def test_compressor_releases_slowly() -> None:
    c = wwise_dsp.Compressor(threshold_db=-30.0, ratio=10.0, attack_s=0.001, release_s=0.2, output_db=0.0)
    signal = np.concatenate([tone(500, ROBOT_RATE, 0.5, 20000.0), tone(500, ROBOT_RATE, 0.5, 2000.0)])
    out = c.process(signal, ROBOT_RATE)
    half = ROBOT_RATE // 2
    # Just after the loud part, the quiet part is still held down; it recovers after the release time.
    early = np.abs(out[half + 200:half + 600]).max() / 2000
    late = np.abs(out[-1000:]).max() / 2000
    assert early < late
