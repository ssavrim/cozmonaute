"""Pure, seeded wordless voice; no playback, assets, TTS or robot connection.

``synthesize('joie', seed=12)`` returns mono int16 PCM at the robot rate.
Pass ``clip.samples`` to ``audio.pcm_to_packets`` at the playback boundary;
that module owns the robot's companding. All times are seconds from sample 0,
not wall-clock times. ``timing.end`` is exclusive, including the quiet tail.
``envelope`` is the actual final amplitude gate (0..1); ``pitch_hz`` is the
oscillator's instantaneous fundamental, including vibrato, or 0 in gaps.
The peak cue is the maximum of that gate, not an individual waveform crest.

Contours are deliberately categorical: joie rises in bounces, tristesse
falls slowly, surprise jumps up quickly, colere is low and rough in bursts,
peur is high and trembling, fatigue falls with a breathy tail, curiosite
rises late like a question. No recordings or recognisable words are used.
Babbling assembles isolated CV-like gestures, never a vocabulary or text;
accidental resemblance to a syllable in a human language is unavoidable.
"""

from dataclasses import dataclass
from types import MappingProxyType

import numpy as np

from .audio import ROBOT_SAMPLE_RATE, compress, one_pole
from .i18n import _


# Provisional: useful acoustic band and listening levels need robot measurements.
SPEAKER_LOW_HZ = 180.0
SPEAKER_HIGH_HZ = 4000.0
PROVISIONAL_PITCH_MIN_HZ = 230.0
PROVISIONAL_PITCH_MAX_HZ = 1600.0
PROVISIONAL_COMPRESSOR_DB = -18.0
PROVISIONAL_SOURCE_GAIN = 10000.0
TARGET_RMS_DBFS = -23.0
MAX_PEAK_DBFS = -9.0
MAX_DURATION_S = 2.7
MAX_SYLLABLES = 6
MIN_SYLLABLE_S = .060
MAX_SYLLABLE_S = .400


def _bounded(value, low, high, label):
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(_('{label} is invalid.', label=label)) from exc
    if not np.isfinite(value) or not low <= value <= high:
        raise ValueError(_('{label} must be between {low} and {high}.', low=low, high=high, label=label))
    return value


@dataclass(frozen=True)
class Personality:
    """Persistent identity: base pitch in Hz and formant-size multiplier.

    Timbre moves the spectral envelope independently of pitch, as in voice.py.
    The constrained range keeps every emotion in the provisional speaker band.
    """

    base_pitch: float = 430.0
    timbre: float = 1.0

    def __post_init__(self):
        object.__setattr__(self, 'base_pitch', _bounded(self.base_pitch, 260, 650, _('Pitch')))
        object.__setattr__(self, 'timbre', _bounded(self.timbre, .75, 1.35, _('Timbre')))


@dataclass(frozen=True)
class Timing:
    """Envelope onset (first nonzero gate), maximum, and exclusive clip end."""

    onset: float
    peak: float
    end: float


@dataclass(frozen=True)
class Syllable:
    """A gesture, not a word; its interval includes its zero-valued edges."""

    consonant: str
    vowel: str
    onset: float
    peak: float
    end: float


@dataclass(frozen=True)
class Vocalisation:
    samples: np.ndarray
    envelope: np.ndarray
    pitch_hz: np.ndarray
    timing: Timing
    syllables: tuple[Syllable, ...]
    sample_rate: int = ROBOT_SAMPLE_RATE

    @property
    def duration(self):
        return len(self.samples) / self.sample_rate


@dataclass(frozen=True)
class Recipe:
    """Unit count/seconds, pitch ratios at evenly spaced times, and texture."""

    units: int
    unit_s: float
    contour: tuple[float, ...]
    vibrato: float
    vibrato_hz: float
    noise: float
    attack: float
    roughness: float = 0.0


# Pitch points are documented ratios of Personality.base_pitch, not MIDI notes.
RECIPES = MappingProxyType({
    'joie': Recipe(3, .19, (.95, 1.13, 1.23, 1.65), .035, 8, .025, .16),
    'tristesse': Recipe(2, .36, (1.02, .91, .78, .65), .025, 4, .09, .25),
    'surprise': Recipe(1, .20, (1.0, 1.72, 1.8, 1.85), .012, 9, .045, .08),
    'colere': Recipe(3, .14, (.91, .8, .92, .78), .025, 12, .22, .10, .25),
    'peur': Recipe(3, .17, (1.32, 1.65, 1.45, 1.7), .085, 17, .13, .12),
    'fatigue': Recipe(3, .39, (.94, .83, .71, .60), .012, 3, .30, .30),
    'curiosite': Recipe(2, .27, (.94, .96, 1.13, 1.55), .018, 5, .035, .20),
})
EMOTIONS = tuple(RECIPES)

# Consonants only shape amplitude/breath gestures; they are not phonetic speech.
# These are synthesis gestures only; stages never unlock real words here.
STAGES = ('bebe', 'enfant', 'adulte')
_VOWELS = {'a': (800, 1500, 2700), 'i': (420, 2100, 3100), 'u': (480, 1050, 2400)}
_BABBLE = Recipe(3, .25, (1.18, 1.35, 1.05, 1.45), .035, 7, .08, .18)


def _gate(count, attack):
    """Raised-cosine attack/release with an exact zero at each boundary."""
    x = np.linspace(0, 1, count)
    rise = .5 - .5 * np.cos(np.pi * np.minimum(x / attack, 1))
    fall = .5 - .5 * np.cos(np.pi * np.minimum((1 - x) / (1 - attack), 1))
    return rise * fall


def _source(pitch, vowel, consonant, personality, recipe, intensity, rng):
    """Band-limited glottal-like harmonic bank shaped by three formants."""
    rate = ROBOT_SAMPLE_RATE
    phase = 2 * np.pi * np.cumsum(pitch) / rate
    x = np.linspace(0, 1, len(pitch))
    # Smooth harmonic weights prevent aliasing even during rapid pitch jumps.
    centers = np.array(_VOWELS[vowel]) * personality.timbre
    voice = np.zeros(len(pitch))
    for harmonic in range(1, int(SPEAKER_HIGH_HZ / pitch.min()) + 1):
        hz = harmonic * pitch
        formants = sum(np.exp(-.5 * ((hz - center) / width) ** 2)
                       for center, width in zip(centers, (230, 320, 420)))
        weight = (.85 + 1.6 * formants) / harmonic ** 1.6
        taper = np.clip((SPEAKER_HIGH_HZ - hz) / 700, 0, 1)
        voice += weight * taper * np.sin(harmonic * phase)
    # Fast flutter gives roughness without subharmonics below the speaker band.
    voice *= 1 + recipe.roughness * intensity * np.sin(2 * np.pi * 37 * np.arange(len(pitch)) / rate)
    # Shape only the short consonant gesture; no speech engine is involved.
    if consonant == 'm':
        voice *= .4 + .6 * np.minimum(x / .30, 1)
    elif consonant == 'b':
        voice *= np.minimum(x / .16, 1) ** 2
    elif consonant == 'w':
        voice *= .2 + .8 * np.minimum(x / .4, 1)
    noise = rng.standard_normal(len(pitch))
    for _round in range(4):
        noise = one_pole(noise, 2600, rate)
    noise = one_pole(noise, 450, rate, high_pass=True)
    noise /= max(float(np.sqrt(np.mean(noise ** 2))), 1e-12)
    breath = recipe.noise * (.65 + .35 * intensity)
    if consonant == 'h':
        breath = breath + .18 * np.exp(-x * 12)
    return voice + breath * noise


def synthesize(emotion, *, intensity=.6, personality=None, seed=0,
               syllables=None, stage='bebe', babbling=False):
    """Return a fresh deterministic vocalisation for seven emotions or ``babil``.

    ``babbling=True`` adds CV-like gestures to an emotional contour without words.
    ``intensity`` is strictly 0..1; 0 gives digital silence with the same
    bounded duration, but no onset/peak (both 0), syllable cues or nonzero
    envelope/pitch.
    Positive intensity raises RMS monotonically, with peak limiting, and
    broadens pitch excursions. ``seed`` must be a nonnegative integer;
    callers advance it for fresh takes. There is no global random state.
    ``syllables`` overrides the recipe count (1..6); each unit is 60..400 ms.
    ``stage`` is used only by babil: bebe uses simple rounded gestures,
    enfant adds articulations, adulte has more varied gestures at lower pitch.
    """
    if not isinstance(emotion, str) or emotion not in (*EMOTIONS, 'babil'):
        raise ValueError(_('Unknown emotion.'))
    intensity = _bounded(intensity, 0, 1, _('Intensity'))
    if personality is None:
        personality = Personality()
    if not isinstance(personality, Personality):
        raise ValueError(_('Invalid vocal personality.'))
    if isinstance(seed, (bool, np.bool_)) or not isinstance(seed, (int, np.integer)) or seed < 0:
        raise ValueError(_('Invalid seed: a non-negative integer is required.'))
    if not isinstance(stage, str) or stage not in STAGES:
        raise ValueError(_('Unknown stage.'))
    if type(babbling) is not bool:
        raise ValueError(_('Invalid babbling setting.'))
    babbling = babbling or emotion == 'babil'
    recipe = _BABBLE if emotion == 'babil' else RECIPES[emotion]
    units = recipe.units if syllables is None else syllables
    if isinstance(units, (bool, np.bool_)) or not isinstance(units, (int, np.integer)) or not 1 <= units <= MAX_SYLLABLES:
        raise ValueError(_('Invalid syllable count: 1 to 6.'))
    rng = np.random.default_rng(seed)
    baby_pitch = {'bebe': 1.16, 'enfant': 1.04, 'adulte': 1.0}[stage] if babbling else 1.0
    duration = np.clip(recipe.unit_s * rng.uniform(.92, 1.08), MIN_SYLLABLE_S, MAX_SYLLABLE_S)
    count = round(float(duration) * ROBOT_SAMPLE_RATE)
    gap = round(rng.uniform(.022, .038) * ROBOT_SAMPLE_RATE)
    lead, tail = round(.02 * ROBOT_SAMPLE_RATE), round(.03 * ROBOT_SAMPLE_RATE)
    count = min(count, (int(MAX_DURATION_S * ROBOT_SAMPLE_RATE) - lead - tail
                        - (units - 1) * gap) // units)
    length = lead + units * count + (units - 1) * gap + tail
    envelope, pitch_hz, signal = (np.zeros(length) for _ in range(3))
    pitch_scale = personality.base_pitch * baby_pitch * rng.uniform(.97, 1.03)
    # Lift the entire falling contour, avoiding a flattened low-register tail.
    if emotion in ('tristesse', 'fatigue'):
        lowest = 1 + (min(recipe.contour) - 1) * (.65 + .35 * intensity)
        pitch_scale = max(pitch_scale, PROVISIONAL_PITCH_MIN_HZ / (lowest * (1 - recipe.vibrato)))
    phase_offset = rng.uniform(0, 2 * np.pi)
    cues = []
    for index in range(units):
        start = lead + index * (count + gap)
        stop = start + count
        progress = (index + np.linspace(0, 1, count)) / units
        contour = np.interp(progress, np.linspace(0, 1, len(recipe.contour)), recipe.contour)
        contour = 1 + (contour - 1) * (.65 + .35 * intensity)
        t = np.arange(start, stop) / ROBOT_SAMPLE_RATE
        pitch = pitch_scale * contour * (1 + recipe.vibrato * np.sin(
            2 * np.pi * recipe.vibrato_hz * t + phase_offset))
        if emotion == 'joie':
            pitch *= 1 + .065 * np.sin(2 * np.pi * np.linspace(0, 1, count))
        # A floor preserves the low-register voice on a tiny speaker.
        pitch = np.clip(pitch, PROVISIONAL_PITCH_MIN_HZ, PROVISIONAL_PITCH_MAX_HZ)
        vowel = str(rng.choice(tuple(_VOWELS)))
        consonant = ''
        if babbling:
            consonant = str(rng.choice({'bebe': ('m', 'w'), 'enfant': ('m', 'w', 'b'),
                                       'adulte': ('m', 'w', 'b', 'h')}[stage]))
        gate = _gate(count, recipe.attack)
        # Seeded accents favor later bounces; the measured gate determines the peak.
        accent = rng.uniform(.88, 1.0) * (.8 + .2 * (index + 1) / units)
        gate *= accent
        envelope[start:stop] = gate
        pitch_hz[start:stop] = pitch
        signal[start:stop] = _source(pitch, vowel, consonant, personality, recipe, intensity, rng)
        cues.append(Syllable(consonant, vowel, start / ROBOT_SAMPLE_RATE,
                             (start + int(np.argmax(gate))) / ROBOT_SAMPLE_RATE,
                             stop / ROBOT_SAMPLE_RATE))
    # Reuse the audio chain; a final gate removes filter tails into silent gaps.
    signal = one_pole(signal, SPEAKER_LOW_HZ, ROBOT_SAMPLE_RATE, high_pass=True)
    for _round in range(2):
        signal = one_pole(signal, SPEAKER_HIGH_HZ, ROBOT_SAMPLE_RATE)
    signal = compress(signal * PROVISIONAL_SOURCE_GAIN, threshold_db=PROVISIONAL_COMPRESSOR_DB, ratio=2.5,
                      attack_s=.004, release_s=.050, output_db=0)
    signal *= envelope
    # Gating an asymmetric waveform can reintroduce DC. Remove its weighted
    # mean while keeping exact silence and smooth edges outside each gesture.
    signal -= envelope * (signal.sum() / envelope.sum())
    envelope /= envelope.max()
    active = envelope > .01
    rms = float(np.sqrt(np.mean(signal[active] ** 2)))
    target = 32768 * 10 ** (TARGET_RMS_DBFS / 20) * intensity
    gain = min(target / max(rms, 1e-12),
               32768 * 10 ** (MAX_PEAK_DBFS / 20) / max(float(np.max(np.abs(signal))), 1e-12))
    samples = np.rint(signal * gain).astype(np.int16)
    pitch_hz[envelope == 0] = 0
    if intensity == 0:
        envelope.fill(0)
        pitch_hz.fill(0)
        onset = peak = 0.0
        cues = []
    else:
        onset = int(np.flatnonzero(envelope)[0]) / ROBOT_SAMPLE_RATE
        peak = int(np.argmax(envelope)) / ROBOT_SAMPLE_RATE
    return Vocalisation(samples, envelope, pitch_hz,
                        Timing(onset, peak, length / ROBOT_SAMPLE_RATE), tuple(cues))


def babil(*, stage='bebe', intensity=.6, personality=None, seed=0, syllables=3):
    """Synthesize CV-like babbling only, even for the adult stage."""
    return synthesize('babil', stage=stage, intensity=intensity,
                      personality=personality, seed=seed, syllables=syllables)
