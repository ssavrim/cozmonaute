"""Cozmo voice: eSpeak NG or Piper, downloadable Piper voices, adjustable pitch and timbre.

Voice identifiers: ``espeak:fr`` (variants ``fr+m3``, ``fr+f3``, ``fr+croak``) or
``piper:<voice>:<preset>`` with a preset from ``naturelle``, ``clair`` and ``aigu``.
Legacy bare identifiers (``fr``, ``fr+m3``...) remain accepted.
"""
import hashlib
import json
import os
import re
import tempfile
import threading
import urllib.request
from pathlib import Path

import numpy as np
from .i18n import N_, _, _ as translate

ESPEAK_VARIANTS = {'fr': N_('Default voice'), 'fr+m3': N_('Deeper'), 'fr+f3': N_('Higher'), 'fr+croak': N_('Raspy')}

# Preset: (pitch ratio, timbre ratio). Timbre represents apparent mouth size:
# above 1, the voice sounds smaller, without changing its duration.
PRESETS = {
    'naturelle': (N_('Natural'), 1.0, 1.0),
    'clair': (N_('Bright, slightly raised'), 1.35, 1.10),
    'aigu': (N_('High-pitched, little character'), 1.65, 1.18),
}

# Pinned revision: every file it serves must match PINS.
REVISION = '3aa81dc90fa03bbac332095ba85e1f705d495d13'
BASE_URL = f'https://huggingface.co/rhasspy/piper-voices/resolve/{REVISION}/fr/fr_FR/'
# Closed list: the interface cannot supply an address.
CATALOG = {
    'siwis': {'name': 'Siwis', 'detail': N_('female voice'), 'folder': 'siwis/medium', 'model': 'fr_FR-siwis-medium', 'speaker': None},
    'tom': {'name': 'Tom', 'detail': N_('male voice, high fidelity'), 'folder': 'tom/medium', 'model': 'fr_FR-tom-medium', 'speaker': None},
    'pierre': {'name': 'Pierre', 'detail': N_('male voice'), 'folder': 'upmc/medium', 'model': 'fr_FR-upmc-medium', 'speaker': 1},
    'jessica': {'name': 'Jessica', 'detail': N_('female voice'), 'folder': 'upmc/medium', 'model': 'fr_FR-upmc-medium', 'speaker': 0},
    'gilles': {'name': 'Gilles', 'detail': N_('male voice, light'), 'folder': 'gilles/low', 'model': 'fr_FR-gilles-low', 'speaker': None},
}
# Model: {suffix: (SHA-256, size in bytes)}.
PINS = {
    'fr_FR-siwis-medium': {
        '.onnx': ('b1d946fd68d0347155fa59bce0a018924abbef3c1561181db45ca463d83963ef', 63221984),
        '.onnx.json': ('3b3efdbcdcae930c40d8255527170ec5c87bf05e510b67f53d75fd028df40f43', 6369)},
    'fr_FR-tom-medium': {
        '.onnx': ('bf65074ccdeeeeaa832e75edb1c0a513c01c9a972bdf085ff8a6e71ea234fd41', 63511038),
        '.onnx.json': ('2f7f885ad5a0aad802e3cc24e4f57239febdcb142b4876de5d238094674361cc', 4959)},
    'fr_FR-upmc-medium': {
        '.onnx': ('5fb1f33170653efe62f5d209d7c89743c5402e24e6010cb0b66cd39ec836e315', 76753841),
        '.onnx.json': ('ee6df9a4ee72b042c0f8dc666bf3045c8a0c126c71b7bc5e45d2c61bcbdf8954', 6307)},
    'fr_FR-gilles-low': {
        '.onnx': ('5cd711846720e261c2a176f6924c198a7424d0a75dd4b0a5357a5fb9cb739285', 63104526),
        '.onnx.json': ('5a47cc0789e91267d17666bbec842dd92950669271a09023eb6970ee364cf88a', 4158)},
}
MAX_DOWNLOAD = 200 * 1024 * 1024


def _piper():
    """The piper-tts package: `piper_tts` from 1.9, `piper` before."""
    try:
        import piper_tts as piper
    except ModuleNotFoundError:
        import piper
    return piper


def piper_available():
    try:
        _piper()
        return True
    except ImportError:
        return False


# --- Pitch and timbre -------------------------------------------------------

def _pitch_track(x, rate, lo=70.0, hi=450.0, hop=0.005, frame=0.04):
    """Pitch per frame (Hz, 0 if unvoiced) from normalized autocorrelation.

    Keep the smallest lag whose peak reaches 85% of the maximum, avoiding a doubled
    period (which would cause overly long grains and crackling).
    """
    step, size = int(rate * hop), int(rate * frame)
    min_lag, max_lag = int(rate / hi), min(int(rate / lo), size - 1)
    count = max(0, (len(x) - size) // step)
    track = np.zeros(count)
    for i in range(count):
        window = x[i * step:i * step + size]
        window = window - window.mean()
        if float(window @ window) < 1e-6 * size:
            continue
        spectrum = np.fft.rfft(window, 2 * size)
        corr = np.fft.irfft(spectrum * np.conj(spectrum))[:max_lag + 1]
        segment = corr[min_lag:max_lag + 1] / corr[0]
        best = segment.max()
        if best < 0.5:
            continue
        peaks = np.flatnonzero((segment[1:-1] >= segment[:-2]) & (segment[1:-1] >= segment[2:])
                               & (segment[1:-1] >= 0.85 * best)) + 1
        k = int(peaks[0]) if len(peaks) else int(np.argmax(segment))
        offset = 0.0
        if 0 < k < len(segment) - 1:                       # interpolation parabolique du pic
            denominator = segment[k - 1] - 2 * segment[k] + segment[k + 1]
            offset = 0.5 * (segment[k - 1] - segment[k + 1]) / denominator if denominator else 0.0
        track[i] = rate / (min_lag + k + offset)
    return track, step, size


def _low_pass(x, rate, hz, taps=161):
    n = np.arange(taps) - (taps - 1) / 2
    cutoff = hz / rate
    kernel = 2 * cutoff * np.sinc(2 * cutoff * n) * np.hamming(taps)
    return np.convolve(x, kernel / kernel.sum(), mode='same')


def shift_voice(samples, rate, pitch=1.0, formant=1.0):
    """Raise the pitch and narrow the timbre (``formant``) without changing duration.

    Pitch-synchronous overlap-add (TD-PSOLA): extract each voiced period over two
    periods, resample by the timbre ratio, then replace it at an interval divided
    by the pitch ratio. Copy unvoiced regions with a smoothed overlap. An 8 kHz
    low-pass filter removes resampling noise.
    """
    x = np.asarray(samples, dtype=np.float64)
    if len(x) < rate // 20 or (pitch == 1.0 and formant == 1.0):
        return x
    track, step, size = _pitch_track(x, rate)
    if not track.any():
        return x

    def period_at(position):
        """Local period in samples (0 for an unvoiced region)."""
        i = int(np.clip((position - size // 2) // step, 0, len(track) - 1))
        near = track[max(0, i - 2):i + 3]
        voiced = near[near > 0]
        return rate / float(np.median(voiced)) if track[i] > 0 and len(voiced) >= 3 else 0.0

    # Analysis marks: one per period, at the largest peak of the dominant polarity.
    sign = 1.0 if np.sum(np.maximum(x, 0) ** 3) >= np.sum(np.maximum(-x, 0) ** 3) else -1.0
    marks, position = [], 0.0
    while position < len(x):
        period = period_at(position)
        if period <= 0:
            position += step
            continue
        lo, hi = int(max(0, position - period / 2)), int(min(len(x), position + period / 2))
        peak = lo + int(np.argmax(sign * x[lo:hi])) if hi > lo else int(position)
        marks.append(peak)
        position = peak + period
    if len(marks) < 3:
        return x
    marks = np.unique(marks)

    out = np.zeros(len(x))
    weight = np.zeros(len(x))
    t = 0.0
    while t < len(x):
        period = period_at(t)
        if period <= 0:                                   # unvoiced: cross-faded copy
            start = int(t)
            end = min(len(x), start + 2 * step)
            window = np.hanning(end - start + 2)[1:-1]
            out[start:end] += x[start:end] * window
            weight[start:end] += window
            t += step
            continue
        center = int(marks[int(np.argmin(np.abs(marks - t)))])
        lo, hi = center - int(round(period)), center + int(round(period))
        if lo >= 0 and hi <= len(x):
            window = np.hanning(hi - lo)
            grain = x[lo:hi] * window
            if formant != 1.0:
                width = max(4, int(round((hi - lo) / formant)))
                positions = np.linspace(0, hi - lo - 1, width)
                grain = np.interp(positions, np.arange(hi - lo), grain)
                window = np.interp(positions, np.arange(hi - lo), window)
            start = int(round(t)) - len(grain) // 2
            a, b = max(0, start), min(len(x), start + len(grain))
            if b > a:
                out[a:b] += grain[a - start:b - start]
                weight[a:b] += window[a - start:b - start]
        t += period / pitch
    return _low_pass(out / np.maximum(weight, 0.3), rate, min(8000.0, rate * 0.45))


def _choice_path():
    return Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'cozmonaute' / 'voice.json'


def load_choice(default='fr'):
    """Last selected voice (or ``default`` if missing or invalid)."""
    try:
        voice = json.loads(_choice_path().read_text()).get('voice')
        Voices.parse(voice)
        return voice
    except (OSError, ValueError, AttributeError, TypeError):
        return default


def save_choice(voice):
    try:
        path = _choice_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({'voice': voice}))
    except OSError:
        pass                                       # the selection remains valid for this session


# --- Voix Piper installables --------------------------------------------------

def data_dir():
    root = Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local/share')
    return root / 'cozmonaute' / 'voices'


def _files(ident):
    info = CATALOG[ident]
    return data_dir() / (info['model'] + '.onnx'), data_dir() / (info['model'] + '.onnx.json')


def installed(ident):
    model, config = _files(ident)
    return model.is_file() and config.is_file()


class Downloads:
    """Background downloads, one at a time, with progress."""

    def __init__(self):
        self.lock = threading.Lock()
        self.state = {}

    def snapshot(self, ident):
        with self.lock:
            return dict(self.state.get(ident) or {})

    def busy(self):
        with self.lock:
            return any(s.get('state') == 'downloading' for s in self.state.values())

    def start(self, ident, opener=urllib.request.urlopen):
        if ident not in CATALOG:
            raise ValueError(_('Unknown voice.'))
        with self.lock:
            if any(s.get('state') == 'downloading' for s in self.state.values()):
                raise ValueError(_('A voice download is already in progress.'))
            self.state[ident] = {'state': 'downloading', 'done': 0, 'total': 0, 'error': None}
        threading.Thread(target=self._run, args=(ident, opener), daemon=True).start()

    def _set(self, ident, **values):
        with self.lock:
            self.state[ident].update(values)

    def _run(self, ident, opener):
        info = CATALOG[ident]
        parts = []                                            # (temporary, target), all verified
        try:
            data_dir().mkdir(parents=True, exist_ok=True)
            for suffix in ('.onnx.json', '.onnx'):            # le petit fichier d'abord
                url = BASE_URL + info['folder'] + '/' + info['model'] + suffix
                target = data_dir() / (info['model'] + suffix)
                with opener(url, timeout=30) as response, tempfile.NamedTemporaryFile(
                        dir=data_dir(), prefix=target.name, suffix='.part', delete=False) as part:
                    total = int(response.headers.get('Content-Length') or 0)
                    if total > MAX_DOWNLOAD:
                        raise ValueError(_('Voice file too large.'))
                    if suffix == '.onnx':
                        self._set(ident, total=total, done=0)
                    done = 0
                    digest = hashlib.sha256()
                    while True:
                        block = response.read(1 << 16)
                        if not block:
                            break
                        done += len(block)
                        if done > MAX_DOWNLOAD:
                            raise ValueError(_('Voice file too large.'))
                        digest.update(block)
                        part.write(block)
                        if suffix == '.onnx':
                            self._set(ident, done=done)
                    name = part.name
                if (digest.hexdigest(), done) != PINS[info['model']][suffix]:
                    raise ValueError(_('Incorrect SHA-256 digest or size: {file}. File rejected.', file=target.name))
                if suffix == '.onnx.json':
                    json.loads(Path(name).read_text())
                parts.append((name, target))
            # Install only once both files are verified.
            for name, target in parts:
                os.replace(name, target)
            self._set(ident, state='done')
        except Exception as exc:
            for leftover in data_dir().glob('*.part'):
                leftover.unlink(missing_ok=True)
            self._set(ident, state='error', error=str(exc) or _('Download failed.'))


class Voices:
    """Available engines, installed voices and synthesis."""

    def __init__(self):
        self.downloads = Downloads()
        self._loaded = {}
        self._lock = threading.Lock()

    @staticmethod
    def parse(voice):
        """Full identifier → (engine, voice, preset)."""
        if voice in ESPEAK_VARIANTS:
            return 'espeak', voice, None
        if isinstance(voice, str) and voice.startswith('espeak:') and voice[7:] in ESPEAK_VARIANTS:
            return 'espeak', voice[7:], None
        match = re.fullmatch(r'piper:([a-z]+):([a-z]+)', voice) if isinstance(voice, str) else None
        if match and match[1] in CATALOG and match[2] in PRESETS:
            return 'piper', match[1], match[2]
        raise ValueError(_('Unknown voice.'))

    def remove(self, ident):
        """Remove the downloaded model (voices sharing a file disappear together)."""
        if ident not in CATALOG:
            raise ValueError(_('Unknown voice.'))
        if self.downloads.busy():
            raise ValueError(_('Wait for the current download to finish.'))
        model = CATALOG[ident]['model']
        same = [key for key, info in CATALOG.items() if info['model'] == model]
        for suffix in ('.onnx', '.onnx.json'):
            (data_dir() / (model + suffix)).unlink(missing_ok=True)
        with self._lock:
            for key in same:
                self._loaded.pop(key, None)
        with self.downloads.lock:
            for key in same:
                self.downloads.state.pop(key, None)

    def usable(self, voice):
        engine, name, _preset = self.parse(voice)
        return True if engine == 'espeak' else piper_available() and installed(name)

    def snapshot(self, espeak_available):
        return {
            'engines': {'espeak': {'available': espeak_available}, 'piper': {'available': piper_available()}},
            'espeak': [{'id': 'espeak:' + key, 'name': translate(label)} for key, label in ESPEAK_VARIANTS.items()],
            'presets': [{'id': key, 'name': translate(label)} for key, (label, _pitch, _formant) in PRESETS.items()],
            'catalog': [{'id': key, 'name': info['name'], 'detail': translate(info['detail']), 'installed': installed(key),
                         'download': self.downloads.snapshot(key),
                         'shared_with': [CATALOG[o]['name'] for o in CATALOG
                                         if o != key and CATALOG[o]['model'] == info['model']]}
                        for key, info in CATALOG.items()],
        }

    def _voice(self, ident):
        PiperVoice = _piper().PiperVoice
        with self._lock:
            if ident not in self._loaded:
                model, config = _files(ident)
                self._loaded[ident] = PiperVoice.load(str(model), config_path=str(config))
            return self._loaded[ident]

    def synthesize(self, text, voice):
        """Text → (mono float samples, sample rate) for a Piper voice."""
        _engine, name, preset = self.parse(voice)
        if not piper_available():
            raise ValueError(_('Piper is not installed.'))
        if not installed(name):
            raise ValueError(_('This voice is not installed: download it in Settings.'))
        SynthesisConfig = _piper().SynthesisConfig
        piper_voice = self._voice(name)
        speaker = CATALOG[name]['speaker']
        config = SynthesisConfig(speaker_id=speaker) if speaker is not None else None
        chunks = [c.audio_int16_array for c in piper_voice.synthesize(text, config)]
        if not chunks:
            raise ValueError(_('Speech synthesis failed.'))
        samples = np.concatenate(chunks).astype(np.float64) / 32768
        rate = piper_voice.config.sample_rate
        _label, pitch, formant = PRESETS[preset]
        return shift_voice(samples, rate, pitch, formant), rate
