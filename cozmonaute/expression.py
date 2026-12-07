"""Pure expression module: variety, mood and age modulation, smooth transitions.

This module determines HOW Cozmo expresses a reaction:
- Variant chooser (N2, N3): avoids repeating recent variants, weighted by mood and age/stage.
- Parameter modulation (N2, N3): subtle tempo, amplitude, pitch and pause variations.
- Transitions (N5): keyframe interpolation between face expressions with easing curves.
- Announce / Result (N6): intention anticipation and success/failure outcome mapping.
- Wordless voice (N4): data-only tone patterns (frequency factor, duration ms).

No I/O or robot interaction is performed here; randomness is injected via random.Random.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

# --- Constants & Safe Bounds -------------------------------------------------

AVOID_LAST_N = 3

STAGES = ('bebe', 'enfant', 'adulte')
DEFAULT_STAGE = 'adulte'

# Safe bounds for expression modulation
MIN_SPEED_FACTOR = 0.5
MAX_SPEED_FACTOR = 1.5

MIN_AMPLITUDE_FACTOR = 0.5
MAX_AMPLITUDE_FACTOR = 1.5

MIN_PITCH_OFFSET = -4.0   # semitones
MAX_PITCH_OFFSET = 5.0    # semitones

MIN_EYE_SCALE_OFFSET = -0.3
MAX_EYE_SCALE_OFFSET = 0.3

MIN_EYE_OPENNESS_OFFSET = -0.3
MAX_EYE_OPENNESS_OFFSET = 0.3

MIN_PAUSE_MS = 0
MAX_PAUSE_MS = 1500

# Safe bounds for tone patterns
MIN_FREQ_FACTOR = 0.2
MAX_FREQ_FACTOR = 4.0
MIN_TONE_DURATION_MS = 20
MAX_TONE_DURATION_MS = 1000

# Procedural face parameter defaults (from PyCozmo / sequences.py)
DEFAULT_FACE_PARAMS: dict[str, float] = {
    'lid': 0.0,
    'lower': 0.0,
    'droop': 0.0,
    'look': 0.0,
    'height': 1.0,
    'width': 1.0,
    'shift_x': 0.0,
    'shift_y': 0.0,
    'offset_y': 0.0,
}


# --- Variant Chooser (N2, N3) ------------------------------------------------

def _compute_variant_weight(
    variant: str,
    base_weight: float,
    moods: Mapping[str, float] | None,
    stage: str,
) -> float:
    """Modulate variant weight by moods and stage (bounded in [0.1 * base, 2.0 * base])."""
    weight = float(base_weight)
    v_lower = str(variant).lower()

    mood_mult = 1.0
    if moods:
        # Mood weights follow docs/specs/character-states.md (1 + 0.5 * mood)
        envie = moods.get('envie_de_jouer', 0.0)
        sociabilite = moods.get('sociabilite', 0.0)
        calme = moods.get('calme', 0.0)
        confiance = moods.get('confiance', 0.0)

        if any(k in v_lower for k in ('play', 'jouer', 'jeu', 'fistbump')):
            mood_mult *= max(0.1, min(2.0, 1.0 + 0.5 * envie))
        if any(k in v_lower for k in ('greet', 'salut', 'bonjour', 'coucou', 'social', 'nom')):
            mood_mult *= max(0.1, min(2.0, 1.0 + 0.5 * sociabilite))
        if any(k in v_lower for k in ('annoyed', 'agace', 'colere', 'furious')):
            mood_mult *= max(0.1, min(2.0, 1.0 - 0.5 * calme))
        if any(k in v_lower for k in ('calm', 'doux', 'tranquille')):
            mood_mult *= max(0.1, min(2.0, 1.0 + 0.5 * calme))
        if any(k in v_lower for k in ('wary', 'mefiant', 'hesite', 'shiver')):
            mood_mult *= max(0.1, min(2.0, 1.0 - 0.5 * confiance))
        if any(k in v_lower for k in ('scared', 'peur', 'shocked')):
            mood_mult *= max(0.1, min(2.0, 1.0 - 0.5 * confiance))
        if any(k in v_lower for k in ('win', 'gagne', 'majorwin', 'success', 'fier')):
            mood_mult *= max(0.1, min(2.0, 1.0 + 0.5 * confiance))

    stage_mult = 1.0
    if stage == 'bebe':
        if any(k in v_lower for k in ('bebe', 'baby', 'timide', 'shy', 'sursaut', 'curieux', 'soft')):
            stage_mult *= 1.4
        elif any(k in v_lower for k in ('danse', 'dance', 'win', 'fistbump', 'agace')):
            stage_mult *= 0.7
    elif stage == 'enfant':
        if any(k in v_lower for k in ('play', 'jouer', 'jeu', 'fun', 'danse', 'dance')):
            stage_mult *= 1.3
    elif stage == 'adulte':
        if any(k in v_lower for k in ('calm', 'bonjour', 'salut')):
            stage_mult *= 1.1

    final_weight = weight * mood_mult * stage_mult
    # Bound according to character specs: [0.1 * base, 2.0 * base]
    low_bound = 0.1 * weight
    high_bound = 2.0 * weight
    return max(low_bound, min(high_bound, final_weight))


class VariantChooser:
    """Selects variants ensuring no immediate repetition and avoiding the last N choices."""

    def __init__(self, rng: random.Random | None = None, avoid_n: int = AVOID_LAST_N):
        self.rng = rng if rng is not None else random.Random()
        self.avoid_n = avoid_n
        self.history: dict[str, list[str]] = {}

    def choose(
        self,
        situation: str,
        variants: Sequence[str] | Mapping[str, float],
        moods: Mapping[str, float] | None = None,
        stage: str = DEFAULT_STAGE,
    ) -> str:
        """Pick a variant for a situation, avoiding recent variants and weighted by moods/stage."""
        if not variants:
            raise ValueError("No variants provided.")

        if isinstance(variants, Mapping):
            variant_list = list(variants.keys())
            base_weights = {v: float(variants[v]) for v in variant_list}
        else:
            variant_list = list(variants)
            base_weights = {v: 1.0 for v in variant_list}

        if len(variant_list) == 1:
            chosen = variant_list[0]
            self.history.setdefault(situation, []).append(chosen)
            return chosen

        past = self.history.get(situation, [])
        last_choice = past[-1] if past else None

        # Rule 1: Never repeat the immediate last variant when multiple are available
        candidates = [v for v in variant_list if v != last_choice]

        # Rule 2: Avoid the last N choices via recency avoidance penalty
        # Variants not in the last N receive full weight (1.0).
        # Variants in the last N receive an avoidance factor scaled by how recently they were played.
        recent_n = past[-self.avoid_n:] if self.avoid_n > 0 else []
        recent_positions: dict[str, int] = {}
        for idx, item in enumerate(recent_n):
            # steps_ago: 1 for past[-1] (already excluded), 2 for past[-2], etc.
            steps_ago = len(recent_n) - idx
            recent_positions[item] = steps_ago

        weights: list[float] = []
        for c in candidates:
            w = _compute_variant_weight(c, base_weights[c], moods, stage)
            if c in recent_positions:
                steps_ago = recent_positions[c]
                # Avoidance factor: e.g. steps_ago 2 -> 0.2, steps_ago 3 -> 0.5
                avoidance_factor = max(0.05, min(1.0, ((steps_ago - 1) / self.avoid_n) ** 1.5))
                w *= avoidance_factor
            weights.append(max(0.001, w))

        chosen = self.rng.choices(candidates, weights=weights, k=1)[0]
        self.history.setdefault(situation, []).append(chosen)
        # Limit history storage to avoid unbounded growth
        if len(self.history[situation]) > 50:
            self.history[situation] = self.history[situation][-self.avoid_n * 2:]

        return chosen

    def reset(self, situation: str | None = None) -> None:
        """Reset history for a specific situation or all situations."""
        if situation is not None:
            self.history.pop(situation, None)
        else:
            self.history.clear()


def choose_variant(
    situation: str,
    variants: Sequence[str] | Mapping[str, float],
    history: dict[str, list[str]] | None = None,
    moods: Mapping[str, float] | None = None,
    stage: str = DEFAULT_STAGE,
    rng: random.Random | None = None,
    avoid_n: int = AVOID_LAST_N,
) -> str:
    """Functional convenience wrapper for choosing a variant."""
    chooser = VariantChooser(rng=rng, avoid_n=avoid_n)
    if history is not None:
        chooser.history = history
    return chooser.choose(situation, variants, moods=moods, stage=stage)


# --- Parameter Modulation (N2, N3) -------------------------------------------

def _clamp(val: float, low: float, high: float) -> float:
    return max(low, min(high, val))


def modulate_parameters(
    moods: Mapping[str, float] | None = None,
    stage: str = DEFAULT_STAGE,
    rng: random.Random | None = None,
    vary: bool = True,
) -> dict[str, float]:
    """Calculate expression modulation parameters bounded within safe limits.

    Returned parameters:
    - speed_factor: multiplier for animation playback speed
    - amplitude_factor: multiplier for head and lift motion amplitude
    - pitch_offset: semitone shift for sounds and voice
    - eye_scale_offset: scale offset for procedural eyes
    - eye_openness_offset: lid offset for procedural eyes
    - pause_ms: pause duration before acting
    """
    mood_dict = dict(moods or {})
    confiance = mood_dict.get('confiance', 0.0)
    envie = mood_dict.get('envie_de_jouer', 0.0)
    sociabilite = mood_dict.get('sociabilite', 0.0)
    calme = mood_dict.get('calme', 0.0)

    # Base modulation from moods (docs/specs/animations-sounds.md & character-states.md)
    # Joy / wish to play: tempo 1.0 to 1.2, amplitude 1.0 to 1.2, pitch +0 to +2
    # Fatigue / need for rest: tempo 0.7 to 1.0, amplitude 0.7 to 1.0, pitch -2 to 0
    if envie >= 0.0:
        speed = 1.0 + 0.2 * envie
        amplitude = 1.0 + 0.2 * envie
        pitch = 2.0 * envie
    else:
        speed = 1.0 + 0.3 * envie        # down to 0.7 when envie == -1.0
        amplitude = 1.0 + 0.3 * envie    # down to 0.7 when envie == -1.0
        pitch = 2.0 * envie              # down to -2.0 when envie == -1.0

    # Prudence / confidence: low confidence reduces speed, amplitude and introduces pause
    pause_ms = 0.0
    if confiance < 0.0:
        speed *= 1.0 + 0.1 * confiance      # ×0.9 at -1.0
        amplitude *= 1.0 + 0.2 * confiance  # ×0.8 at -1.0
        if confiance < -0.3:
            pause_ms += (-confiance - 0.3) * 600.0   # up to ~420ms hesitation

    # Calm / agitation
    if calme < 0.0:
        speed *= 1.0 - 0.08 * calme       # slightly agitated / fast
        amplitude *= 1.0 - 0.08 * calme
    else:
        speed *= 1.0 - 0.05 * calme       # relaxed, smooth
        amplitude *= 1.0 - 0.05 * calme

    # Sociability affects eye openness and eye scale
    eye_scale = 0.08 * sociabilite
    eye_openness = 0.10 * sociabilite

    # Stage modulation (VIE-04, N3)
    # Stage bebe: speed ×0.8, amplitude ×0.9, pitch +3 semitones, wider eyes, clumsy pause
    variation_scale = 1.0
    if stage == 'bebe':
        speed *= 0.8
        amplitude *= 0.9
        pitch += 3.0
        eye_scale += 0.10
        eye_openness += 0.05
        pause_ms += 150.0
        variation_scale = 1.5
    elif stage == 'enfant':
        speed *= 1.05
        amplitude *= 1.05
        pitch += 1.0
        eye_scale += 0.04
        variation_scale = 1.1

    # N2: Never twice the same - subtle micro-variation
    if vary and rng is not None:
        speed += rng.uniform(-0.08, 0.08) * variation_scale
        amplitude += rng.uniform(-0.10, 0.10) * variation_scale
        pitch += rng.uniform(-0.4, 0.4) * variation_scale
        eye_scale += rng.uniform(-0.02, 0.02) * variation_scale
        eye_openness += rng.uniform(-0.03, 0.03) * variation_scale
        pause_ms += rng.uniform(0.0, 40.0) * variation_scale

    return {
        'speed_factor': round(_clamp(speed, MIN_SPEED_FACTOR, MAX_SPEED_FACTOR), 4),
        'amplitude_factor': round(_clamp(amplitude, MIN_AMPLITUDE_FACTOR, MAX_AMPLITUDE_FACTOR), 4),
        'pitch_offset': round(_clamp(pitch, MIN_PITCH_OFFSET, MAX_PITCH_OFFSET), 3),
        'eye_scale_offset': round(_clamp(eye_scale, MIN_EYE_SCALE_OFFSET, MAX_EYE_SCALE_OFFSET), 4),
        'eye_openness_offset': round(_clamp(eye_openness, MIN_EYE_OPENNESS_OFFSET, MAX_EYE_OPENNESS_OFFSET), 4),
        'pause_ms': round(_clamp(pause_ms, MIN_PAUSE_MS, MAX_PAUSE_MS), 1),
    }


# --- Transitions (N5) --------------------------------------------------------

def ease(t: float, curve: str = 'in_out') -> float:
    """Calculate easing factor for t in [0.0, 1.0]."""
    t = _clamp(t, 0.0, 1.0)
    if curve == 'linear':
        return t
    if curve == 'in':
        return t * t
    if curve == 'out':
        return 1.0 - (1.0 - t) * (1.0 - t)
    if curve == 'in_out':
        return 0.5 * (1.0 - math.cos(math.pi * t))
    if curve == 'back_out':
        c1 = 1.70158
        c3 = c1 + 1.0
        return 1.0 + c3 * ((t - 1.0) ** 3) + c1 * ((t - 1.0) ** 2)
    if curve == 'elastic_out':
        if t == 0.0 or t == 1.0:
            return t
        c4 = (2.0 * math.pi) / 3.0
        return math.pow(2.0, -10.0 * t) * math.sin((t * 10.0 - 0.75) * c4) + 1.0
    if curve == 'step':
        return 0.0 if t < 1.0 else 1.0
    # Fallback to in_out
    return 0.5 * (1.0 - math.cos(math.pi * t))


def interpolate_face(
    prev_face: Mapping[str, Any],
    next_face: Mapping[str, Any],
    t: float,
    curve: str = 'in_out',
) -> dict[str, Any]:
    """Interpolate between two procedural face parameter dicts at progress t (0..1)."""
    eased_t = ease(t, curve=curve)
    all_keys = set(prev_face.keys()) | set(next_face.keys())
    result: dict[str, Any] = {}

    for key in all_keys:
        p_val = prev_face.get(key)
        n_val = next_face.get(key)

        # Sub-dictionaries (e.g. left / right eye specifics)
        if isinstance(p_val, Mapping) or isinstance(n_val, Mapping):
            p_sub = dict(p_val) if isinstance(p_val, Mapping) else {}
            n_sub = dict(n_val) if isinstance(n_val, Mapping) else {}
            result[key] = interpolate_face(p_sub, n_sub, t, curve=curve)
            continue

        # Boolean properties (e.g. dark, hide_left, hide_right)
        if isinstance(p_val, bool) or isinstance(n_val, bool):
            result[key] = p_val if eased_t < 0.5 else n_val
            continue

        # Numeric values
        p_num = float(p_val) if p_val is not None else DEFAULT_FACE_PARAMS.get(key, 0.0)
        n_num = float(n_val) if n_val is not None else DEFAULT_FACE_PARAMS.get(key, 0.0)
        interp_val = p_num + (n_num - p_num) * eased_t

        default_val = DEFAULT_FACE_PARAMS.get(key)
        if default_val is not None and abs(interp_val - default_val) < 1e-4 and key not in prev_face and key not in next_face:
            continue
        result[key] = round(interp_val, 4)

    return result


def transition_face(
    prev_face: Mapping[str, Any],
    next_face: Mapping[str, Any],
    duration_ms: int = 150,
    fps: int = 30,
    steps: int | None = None,
    curve: str = 'in_out',
) -> list[tuple[int, dict[str, Any]]]:
    """Generate intermediate keyframes (at_ms, face_dict) with easing between two expressions."""
    if steps is not None:
        frame_count = max(2, steps)
    else:
        frame_count = max(2, round(duration_ms * fps / 1000.0) + 1)

    keyframes: list[tuple[int, dict[str, Any]]] = []
    for i in range(frame_count):
        t = i / (frame_count - 1)
        at_ms = round(t * duration_ms)
        interp = interpolate_face(prev_face, next_face, t, curve=curve)
        keyframes.append((at_ms, interp))

    return keyframes


# --- Announce & Result Helpers (N6) ------------------------------------------

@dataclass(frozen=True)
class Anticipation:
    face: dict[str, Any]
    head_deg: float = 0.0
    duration_ms: int = 500
    phrase: str | None = None
    voice_emotion: str | None = None


@dataclass(frozen=True)
class Outcome:
    reaction: str
    mood_event: str

    def __iter__(self):
        yield self.reaction
        yield self.mood_event


INTENTION_ANTICIPATIONS: dict[str, Anticipation] = {
    'chercher_cube': Anticipation(
        face={'look': 0.6, 'height': 1.1},
        head_deg=15.0,
        duration_ms=450,
        phrase='Où est le cube ?',  # spoken (French voice)
        voice_emotion='curiosite',
    ),
    'aller_chargeur': Anticipation(
        face={'lid': 0.35, 'droop': -8.0},
        head_deg=5.0,
        duration_ms=500,
        phrase='Je vais recharger.',  # spoken (French voice)
        voice_emotion='fatigue',
    ),
    'jouer': Anticipation(
        face={'height': 1.2, 'lower': 0.3},
        head_deg=20.0,
        duration_ms=450,
        phrase='On joue ?',  # spoken (French voice)
        voice_emotion='joie',
    ),
    'chercher_visage': Anticipation(
        face={'height': 1.15, 'look': 0.0},
        head_deg=25.0,
        duration_ms=450,
        phrase='Tu es où ?',  # spoken (French voice)
        voice_emotion='curiosite',
    ),
    'explorer': Anticipation(
        face={'look': -0.4, 'height': 1.05},
        head_deg=10.0,
        duration_ms=400,
        phrase=None,
        voice_emotion='curiosite',
    ),
}

INTENTION_OUTCOMES: dict[str, dict[str, Outcome]] = {
    'chercher_cube': {
        'success': Outcome('cube_seen', 'cube_retrouve'),
        'failure': Outcome('cube_lost', 'cube_perdu'),
    },
    'aller_chargeur': {
        'success': Outcome('placed_on_charger', 'retour_chargeur_reussi'),
        'failure': Outcome('hesitate', 'retour_chargeur_rate'),
    },
    'jouer': {
        'success': Outcome('cube_win', 'jeu_gagne'),
        'failure': Outcome('cube_sad', 'jeu_perdu'),
    },
    'chercher_visage': {
        'success': Outcome('face_greet', 'visage_vu'),
        'failure': Outcome('attention', 'recherche_visage_vaine'),
    },
    'explorer': {
        'success': Outcome('explore_look', 'cube_retrouve'),
        'failure': Outcome('hesitate', 'cube_perdu'),
    },
}


def get_anticipation(intention: str) -> Anticipation:
    """Return anticipation expression parameters for an intention."""
    if intention not in INTENTION_ANTICIPATIONS:
        # Generic curiosity anticipation fallback
        return Anticipation(face={'look': 0.3, 'height': 1.1}, head_deg=10.0, duration_ms=400)
    return INTENTION_ANTICIPATIONS[intention]


def get_outcome(intention: str, success: bool | str) -> Outcome:
    """Return outcome reaction and mood event for an intention outcome."""
    key = 'success' if success is True or success == 'success' else 'failure'
    outcomes = INTENTION_OUTCOMES.get(intention)
    if not outcomes:
        # Generic fallback
        if key == 'success':
            return Outcome('fun', 'cube_retrouve')
        return Outcome('hesitate', 'cube_perdu')
    return outcomes[key]


# --- Wordless Voice (N4) ----------------------------------------------------

# Syllable-free tone contour descriptions: (frequency factor, duration ms)
EMOTION_PATTERNS: dict[str, list[tuple[float, int]]] = {
    'joie': [
        (1.1, 70), (1.3, 70), (1.6, 90), (1.4, 60), (1.8, 110),
    ],
    'curiosite': [
        (1.0, 100), (1.15, 120), (1.45, 160),
    ],
    'surprise': [
        (1.2, 50), (2.1, 80),
    ],
    'tristesse': [
        (0.9, 180), (0.75, 220), (0.6, 260),
    ],
    'colere': [
        (0.85, 65), (0.9, 65), (0.8, 70), (0.75, 90),
    ],
    'peur': [
        (1.4, 55), (1.25, 55), (1.5, 55), (1.3, 55), (1.45, 65),
    ],
    'fatigue': [
        (0.8, 220), (0.65, 280), (0.5, 340),
    ],
}

# English / synonym emotion aliases
EMOTION_ALIASES: dict[str, str] = {
    'joy': 'joie',
    'curiosity': 'curiosite',
    'sadness': 'tristesse',
    'anger': 'colere',
    'fear': 'peur',
    'tiredness': 'fatigue',
    'tired': 'fatigue',
    'sleepy': 'fatigue',
}

INTENTION_EMOTION_MAP: dict[str, str] = {
    'jouer': 'joie',
    'chercher_cube': 'curiosite',
    'aller_chargeur': 'fatigue',
    'chercher_visage': 'curiosite',
    'explorer': 'curiosite',
    'hesiter': 'curiosite',
    'hesitate': 'curiosite',
}


def _determine_emotion(mood_or_intention: str | Mapping[str, float]) -> str:
    """Resolve an emotion key from a mood name, intention, or mood dict."""
    if isinstance(mood_or_intention, Mapping):
        confiance = mood_or_intention.get('confiance', 0.0)
        envie = mood_or_intention.get('envie_de_jouer', 0.0)
        calme = mood_or_intention.get('calme', 0.0)
        sociabilite = mood_or_intention.get('sociabilite', 0.0)

        # Dominant state evaluation
        if confiance < -0.4:
            return 'peur'
        if calme < -0.5:
            return 'colere'
        if envie > 0.3:
            return 'joie'
        if envie < -0.4:
            return 'fatigue'
        if sociabilite > 0.3:
            return 'curiosite'
        return 'curiosite'

    key = str(mood_or_intention).strip().lower()
    if key in EMOTION_PATTERNS:
        return key
    if key in EMOTION_ALIASES:
        return EMOTION_ALIASES[key]
    if key in INTENTION_EMOTION_MAP:
        return INTENTION_EMOTION_MAP[key]
    return 'curiosite'


def wordless_voice_pattern(
    mood_or_intention: str | Mapping[str, float],
    stage: str = DEFAULT_STAGE,
) -> list[tuple[float, int]]:
    """Return a short syllable-free tone pattern description: list of (freq_factor, duration_ms).

    Pure data representation without audio synthesis.
    """
    emotion = _determine_emotion(mood_or_intention)
    base_pattern = EMOTION_PATTERNS.get(emotion, EMOTION_PATTERNS['curiosite'])

    # Stage pitch shift: baby is higher pitched (+3 semitones ~ 1.19), child slightly higher (+1 semitone ~ 1.06)
    if stage == 'bebe':
        freq_mult = 2.0 ** (3.0 / 12.0)
        dur_mult = 1.15
    elif stage == 'enfant':
        freq_mult = 2.0 ** (1.0 / 12.0)
        dur_mult = 1.0
    else:
        freq_mult = 1.0
        dur_mult = 1.0

    pattern: list[tuple[float, int]] = []
    for freq_factor, dur_ms in base_pattern:
        f = _clamp(freq_factor * freq_mult, MIN_FREQ_FACTOR, MAX_FREQ_FACTOR)
        d = int(round(_clamp(dur_ms * dur_mult, MIN_TONE_DURATION_MS, MAX_TONE_DURATION_MS)))
        pattern.append((round(f, 3), d))

    return pattern
