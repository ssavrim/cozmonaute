"""Voix de Cozmo : eSpeak NG ou Piper, voix Piper téléchargeables, hauteur et timbre réglables.

Identifiants de voix : ``espeak:fr`` (variantes ``fr+m3``, ``fr+f3``, ``fr+croak``) ou
``piper:<voix>:<réglage>`` avec un réglage parmi ``naturelle``, ``clair`` et ``aigu``.
Les anciens identifiants nus (``fr``, ``fr+m3``…) restent acceptés.
"""
import json
import os
import re
import tempfile
import threading
import urllib.request
from pathlib import Path

import numpy as np

ESPEAK_VARIANTS = {'fr': 'Voix par défaut', 'fr+m3': 'Plus grave', 'fr+f3': 'Plus aiguë', 'fr+croak': 'Rauque'}

# Réglage : (rapport de hauteur, rapport de timbre). Le timbre est la taille apparente de la
# bouche : au-dessus de 1, la voix paraît plus petite, sans changer la durée.
PRESETS = {
    'naturelle': ('Naturelle', 1.0, 1.0),
    'clair': ('Claire, légèrement remontée', 1.35, 1.10),
    'aigu': ('Aiguë, petit personnage', 1.65, 1.18),
}

BASE_URL = 'https://huggingface.co/rhasspy/piper-voices/resolve/main/fr/fr_FR/'
# Liste fermée : aucune adresse n'est acceptée depuis l'interface.
CATALOG = {
    'siwis': {'name': 'Siwis', 'detail': 'voix féminine', 'folder': 'siwis/medium', 'model': 'fr_FR-siwis-medium', 'speaker': None},
    'tom': {'name': 'Tom', 'detail': 'voix masculine, haute fidélité', 'folder': 'tom/medium', 'model': 'fr_FR-tom-medium', 'speaker': None},
    'pierre': {'name': 'Pierre', 'detail': 'voix masculine', 'folder': 'upmc/medium', 'model': 'fr_FR-upmc-medium', 'speaker': 1},
    'jessica': {'name': 'Jessica', 'detail': 'voix féminine', 'folder': 'upmc/medium', 'model': 'fr_FR-upmc-medium', 'speaker': 0},
    'gilles': {'name': 'Gilles', 'detail': 'voix masculine, légère', 'folder': 'gilles/low', 'model': 'fr_FR-gilles-low', 'speaker': None},
}
MAX_DOWNLOAD = 200 * 1024 * 1024


def piper_available():
    try:
        import piper  # noqa: F401
        return True
    except ImportError:
        return False


# --- Hauteur et timbre -------------------------------------------------------

def _pitch_track(x, rate, lo=70.0, hi=450.0, hop=0.005, frame=0.04):
    """Hauteur par trame (Hz, 0 si non voisée) par autocorrélation normalisée.

    On retient le plus petit retard dont le pic atteint 85 % du maximum, ce qui évite de
    prendre le double de la période (cause de grains trop longs et de craquements).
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
    """Remonte la hauteur (``pitch``) et rétrécit le timbre (``formant``) sans changer la durée.

    Superposition-addition synchrone de la période (TD-PSOLA) : chaque période voisée est
    extraite sur deux périodes, rééchantillonnée du rapport de timbre, puis replacée à un
    écart divisé par le rapport de hauteur. Les zones non voisées sont recopiées avec un
    recouvrement lissé. Un filtre passe-bas à 8 kHz retire le bruit du rééchantillonnage.
    """
    x = np.asarray(samples, dtype=np.float64)
    if len(x) < rate // 20 or (pitch == 1.0 and formant == 1.0):
        return x
    track, step, size = _pitch_track(x, rate)
    if not track.any():
        return x

    def period_at(position):
        """Période locale en échantillons (0 si la zone n'est pas voisée)."""
        i = int(np.clip((position - size // 2) // step, 0, len(track) - 1))
        near = track[max(0, i - 2):i + 3]
        voiced = near[near > 0]
        return rate / float(np.median(voiced)) if track[i] > 0 and len(voiced) >= 3 else 0.0

    # Marques d'analyse : une par période, sur le plus grand pic de la polarité dominante.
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
        if period <= 0:                                   # non voisé : recopie fondue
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
    """Voix choisie à la dernière utilisation (ou ``default`` si elle est absente ou invalide)."""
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
        pass                                       # le choix reste valable pour cette session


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
    """Téléchargements en arrière-plan, un à la fois, avec progression."""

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
            raise ValueError('Voix inconnue.')
        with self.lock:
            if any(s.get('state') == 'downloading' for s in self.state.values()):
                raise ValueError('Un téléchargement de voix est déjà en cours.')
            self.state[ident] = {'state': 'downloading', 'done': 0, 'total': 0, 'error': None}
        threading.Thread(target=self._run, args=(ident, opener), daemon=True).start()

    def _set(self, ident, **values):
        with self.lock:
            self.state[ident].update(values)

    def _run(self, ident, opener):
        info = CATALOG[ident]
        try:
            data_dir().mkdir(parents=True, exist_ok=True)
            for suffix in ('.onnx.json', '.onnx'):            # le petit fichier d'abord
                url = BASE_URL + info['folder'] + '/' + info['model'] + suffix
                target = data_dir() / (info['model'] + suffix)
                with opener(url, timeout=30) as response, tempfile.NamedTemporaryFile(
                        dir=data_dir(), prefix=target.name, suffix='.part', delete=False) as part:
                    total = int(response.headers.get('Content-Length') or 0)
                    if total > MAX_DOWNLOAD:
                        raise ValueError('Fichier de voix trop volumineux.')
                    if suffix == '.onnx':
                        self._set(ident, total=total, done=0)
                    done = 0
                    while True:
                        block = response.read(1 << 16)
                        if not block:
                            break
                        done += len(block)
                        if done > MAX_DOWNLOAD:
                            raise ValueError('Fichier de voix trop volumineux.')
                        part.write(block)
                        if suffix == '.onnx':
                            self._set(ident, done=done)
                    name = part.name
                if suffix == '.onnx.json':
                    json.loads(Path(name).read_text())
                os.replace(name, target)
            self._set(ident, state='done')
        except Exception as exc:
            for leftover in data_dir().glob('*.part'):
                leftover.unlink(missing_ok=True)
            self._set(ident, state='error', error=str(exc) or 'Téléchargement impossible.')


class Voices:
    """Moteurs disponibles, voix installées et synthèse."""

    def __init__(self):
        self.downloads = Downloads()
        self._loaded = {}
        self._lock = threading.Lock()

    @staticmethod
    def parse(voice):
        """Identifiant complet → (moteur, voix, réglage)."""
        if voice in ESPEAK_VARIANTS:
            return 'espeak', voice, None
        if isinstance(voice, str) and voice.startswith('espeak:') and voice[7:] in ESPEAK_VARIANTS:
            return 'espeak', voice[7:], None
        match = re.fullmatch(r'piper:([a-z]+):([a-z]+)', voice) if isinstance(voice, str) else None
        if match and match[1] in CATALOG and match[2] in PRESETS:
            return 'piper', match[1], match[2]
        raise ValueError('Voix inconnue.')

    def remove(self, ident):
        """Supprime le modèle téléchargé (les voix d'un même fichier disparaissent ensemble)."""
        if ident not in CATALOG:
            raise ValueError('Voix inconnue.')
        if self.downloads.busy():
            raise ValueError('Attends la fin du téléchargement en cours.')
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
        engine, name, _ = self.parse(voice)
        return True if engine == 'espeak' else piper_available() and installed(name)

    def snapshot(self, espeak_available):
        return {
            'engines': {'espeak': {'available': espeak_available}, 'piper': {'available': piper_available()}},
            'espeak': [{'id': 'espeak:' + key, 'name': label} for key, label in ESPEAK_VARIANTS.items()],
            'presets': [{'id': key, 'name': label} for key, (label, _, _) in PRESETS.items()],
            'catalog': [{'id': key, 'name': info['name'], 'detail': info['detail'], 'installed': installed(key),
                         'download': self.downloads.snapshot(key),
                         'shared_with': [CATALOG[o]['name'] for o in CATALOG
                                         if o != key and CATALOG[o]['model'] == info['model']]}
                        for key, info in CATALOG.items()],
        }

    def _voice(self, ident):
        from piper import PiperVoice
        with self._lock:
            if ident not in self._loaded:
                model, config = _files(ident)
                self._loaded[ident] = PiperVoice.load(str(model), config_path=str(config))
            return self._loaded[ident]

    def synthesize(self, text, voice):
        """Texte → (échantillons float mono, fréquence d'échantillonnage) pour une voix Piper."""
        _, name, preset = self.parse(voice)
        if not piper_available():
            raise ValueError('Piper n’est pas installé.')
        if not installed(name):
            raise ValueError('Cette voix n’est pas installée : télécharge-la dans les réglages.')
        from piper.config import SynthesisConfig
        piper_voice = self._voice(name)
        speaker = CATALOG[name]['speaker']
        config = SynthesisConfig(speaker_id=speaker) if speaker is not None else None
        chunks = [c.audio_int16_array for c in piper_voice.synthesize(text, config)]
        if not chunks:
            raise ValueError('Échec de la synthèse vocale.')
        samples = np.concatenate(chunks).astype(np.float64) / 32768
        rate = piper_voice.config.sample_rate
        _, pitch, formant = PRESETS[preset]
        return shift_voice(samples, rate, pitch, formant), rate
