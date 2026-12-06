"""Pure, local colour learning from RGB frames; no camera, storage or robot access.

Frames are uint8 RGB (0..255), or floating RGB (0..1), including decoded
320x240 camera frames. Boxes are (left, top, right, bottom), exclusive at the
right/bottom. Chroma subsampling must already have been decoded by the caller.
Call ``sample_region`` once per observation, then ``learn`` / ``recognize``.
``find_again`` corrects the frame once and scans overlapping coarse windows.

All decision thresholds are provisional until the three-lighting robot protocol
has passed. Scores express prototype agreement, not calibrated probabilities.
Uniform scenes cannot disambiguate object colour from illumination; correction
therefore falls back to identity when the scene provides insufficient evidence.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import math
import unicodedata

import numpy as np

VERSION = 1
# Provisional: measured camera/lighting thresholds still need robot validation.
PROVISIONAL_CHROMA_MIN = 12.0
PROVISIONAL_BLACK_L = 23.0
PROVISIONAL_WHITE_L = 80.0
PROVISIONAL_MAX_DISTANCE = 24.0
PROVISIONAL_NAME_SEPARATION = 16.0
PROVISIONAL_AMBIGUITY_MARGIN = 5.0
PROVISIONAL_MAX_DISPERSION = 18.0
PROVISIONAL_MIN_PURITY = 0.65
PROVISIONAL_GAIN_LIMIT = 2.0
PROVISIONAL_ESTIMATE_AGREEMENT = 0.18
PROVISIONAL_VALID_RGB_MIN = .02
PROVISIONAL_VALID_RGB_MAX = .98
PROVISIONAL_SCENE_DIVERSITY = .035
PROVISIONAL_WHITE_GAIN_RATIO = 1.8
PROVISIONAL_BRIGHT_PERCENTILE = 80
PROVISIONAL_WHITE_PERCENTILE = 95
PROVISIONAL_GRID_STEP = 16
PROVISIONAL_WINDOW = 32
PROVISIONAL_MIN_PIXELS = 16
PROVISIONAL_MAX_SAMPLES = 10000
ACHROMATIC_NAMES = {'gris': 'gris', 'grise': 'gris', 'noir': 'noir',
                    'noire': 'noir', 'blanc': 'blanc', 'blanche': 'blanc'}


def _rgb(frame):
    array = np.asarray(frame)
    if array.ndim != 3 or array.shape[2] != 3 or min(array.shape[:2]) < 1:
        raise ValueError('Une image RGB non vide est nécessaire.')
    if array.dtype == np.uint8:
        return array.astype(np.float64) / 255.0
    if not np.issubdtype(array.dtype, np.floating):
        raise ValueError('L’image doit être uint8 ou flottante entre 0 et 1.')
    if not np.all(np.isfinite(array)) or np.any(array < 0) or np.any(array > 1):
        raise ValueError('Les composantes RGB doivent être finies entre 0 et 1.')
    return array.astype(np.float64, copy=True)


def _gains(estimate):
    estimate = np.maximum(estimate, 1e-6)
    return np.clip(np.exp(np.mean(np.log(estimate))) / estimate,
                   1 / PROVISIONAL_GAIN_LIMIT, PROVISIONAL_GAIN_LIMIT)


@dataclass(frozen=True)
class ConstancyEstimate:
    gray_world: tuple[float, float, float]
    white_patch: tuple[float, float, float]
    gains: tuple[float, float, float]
    method: str


def estimate_constancy(frame) -> ConstancyEstimate:
    """Estimate bounded channel gains without changing overall exposure.

    Use a subsampled frame, excluding clipped and near-black pixels. White patch
    uses channel-wise 95th percentiles of pixels bright in all three channels,
    not a single specular maximum or maxima from separate coloured objects. Agreeing
    estimates are blended; otherwise only a spatially supported, balanced bright
    patch is trusted. A nearly uniform chromatic scene is left unchanged.
    """
    rgb = _rgb(frame)[::4, ::4].reshape(-1, 3)
    valid = rgb[(rgb.min(axis=1) > PROVISIONAL_VALID_RGB_MIN)
                & (rgb.max(axis=1) < PROVISIONAL_VALID_RGB_MAX)]
    identity = (1., 1., 1.)
    if len(valid) < PROVISIONAL_MIN_PIXELS:
        return ConstancyEstimate(identity, identity, identity, 'identity')
    gray = _gains(np.mean(valid, axis=0))
    # Diversity prevents whitening a frame filled with one coloured object.
    diverse = float(np.max(np.std(valid, axis=0))) > PROVISIONAL_SCENE_DIVERSITY
    bright = valid[np.min(valid, axis=1) >= np.percentile(
        valid.min(axis=1), PROVISIONAL_BRIGHT_PERCENTILE)]
    white = _gains(np.percentile(bright, PROVISIONAL_WHITE_PERCENTILE, axis=0))
    balanced = float(np.max(white) / np.min(white)) <= PROVISIONAL_WHITE_GAIN_RATIO
    supported = len(bright) >= PROVISIONAL_MIN_PIXELS
    agreement = float(np.max(np.abs(np.log(gray / white))))
    if diverse and balanced and agreement <= PROVISIONAL_ESTIMATE_AGREEMENT:
        gains, method = np.sqrt(gray * white), 'gray_world_white_patch'
    elif diverse and balanced and supported:
        gains, method = white, 'white_patch'
    else:
        gains, method = np.ones(3), 'identity'
    return ConstancyEstimate(tuple(gray), tuple(white), tuple(gains), method)


def correct_frame(frame, estimate: ConstancyEstimate | None = None):
    """Return a new float RGB frame in 0..1; never mutate the source."""
    rgb = _rgb(frame)
    estimate = estimate or estimate_constancy(rgb)
    gains = np.asarray(estimate.gains)
    if gains.shape != (3,) or not np.all(np.isfinite(gains)) or np.any(gains <= 0):
        raise ValueError('Les gains de correction sont invalides.')
    return np.clip(rgb * gains, 0, 1)


def rgb_to_lab(frame):
    """sRGB to D65 CIELab, L* 0..100 and signed a*, b* (NumPy only)."""
    rgb = _rgb(frame)
    linear = np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4)
    xyz = linear @ np.array([[.4124564, .3575761, .1804375],
                             [.2126729, .7151522, .0721750],
                             [.0193339, .1191920, .9503041]]).T
    xyz /= np.array([.95047, 1., 1.08883])
    delta = 6 / 29
    f = np.where(xyz > delta ** 3, np.cbrt(xyz), xyz / (3 * delta ** 2) + 4 / 29)
    return np.stack((116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]),
                     200 * (f[..., 1] - f[..., 2])), axis=-1)


def _box(shape, box):
    h, w = shape[:2]
    if box is None:
        box = (w // 3, h // 3, w - w // 3, h - h // 3)
    if len(box) != 4 or any(isinstance(v, bool) or not isinstance(v, (int, np.integer)) for v in box):
        raise ValueError('La région doit contenir quatre coordonnées entières.')
    x1, y1, x2, y2 = map(int, box)
    if not (0 <= x1 < x2 <= w and 0 <= y1 < y2 <= h):
        raise ValueError('La région doit être dans l’image et non vide.')
    if (x2 - x1) * (y2 - y1) < PROVISIONAL_MIN_PIXELS:
        raise ValueError('La région est trop petite.')
    return x1, y1, x2, y2


@dataclass(frozen=True)
class ColourSample:
    lab: tuple[float, float, float]
    chroma: float
    kind: str
    dispersion: float
    purity: float
    pixels: int
    lighting: tuple[float, float, float] = (1., 1., 1.)

    def __post_init__(self):
        values = (*self.lab, self.chroma, self.dispersion, self.purity, *self.lighting)
        if (len(self.lab) != 3 or len(self.lighting) != 3
                or not all(math.isfinite(v) for v in values)
                or not 0 <= self.lab[0] <= 100.001
                or any(abs(v) > 160 for v in self.lab[1:])
                or self.chroma < 0 or self.dispersion < 0
                or not 0 <= self.purity <= 1 or self.pixels < PROVISIONAL_MIN_PIXELS
                or self.kind not in ('chromatic', 'gris', 'noir', 'blanc')
                or any(not 1 / PROVISIONAL_GAIN_LIMIT <= v <= PROVISIONAL_GAIN_LIMIT
                       for v in self.lighting)):
            raise ValueError('Les statistiques de couleur sont invalides.')


def _sample(lab, box, lighting):
    x1, y1, x2, y2 = _box(lab.shape, box)
    pixels = lab[y1:y2, x1:x2].reshape(-1, 3)
    median = np.median(pixels, axis=0)
    residual = np.linalg.norm(pixels - median, axis=1)
    inliers = residual <= PROVISIONAL_MAX_DISPERSION
    # Median resists a minority background, unlike averaging RGB channels.
    chroma = float(np.hypot(median[1], median[2]))
    kind = 'chromatic'
    if chroma < PROVISIONAL_CHROMA_MIN:
        kind = ('noir' if median[0] < PROVISIONAL_BLACK_L else
                'blanc' if median[0] >= PROVISIONAL_WHITE_L else 'gris')
    return ColourSample(tuple(map(float, median)), chroma, kind,
                        float(np.median(residual)), float(np.mean(inliers)),
                        len(pixels), tuple(map(float, lighting)))


def sample_region(frame, box=None, *, constancy=True) -> ColourSample:
    """Sample a caller box, or the central third; retain statistics only."""
    rgb = _rgb(frame)
    estimate = estimate_constancy(rgb) if constancy else None
    corrected = correct_frame(rgb, estimate) if constancy else rgb
    return _sample(rgb_to_lab(corrected), box, estimate.gains if estimate else (1., 1., 1.))


def _feature(sample):
    l, a, b = sample.lab
    if sample.kind != 'chromatic':
        return np.array([l, a, b])
    # Hue dominates; reduced chroma/lightness weights tolerate dim illumination.
    return np.array([l * .12, a / sample.chroma * 40,
                     b / sample.chroma * 40, sample.chroma * .15])


def _name(name):
    if not isinstance(name, str):
        raise ValueError('Un nom de couleur est nécessaire.')
    name = unicodedata.normalize('NFC', ' '.join(name.strip().lower().split()))
    if not name or len(name) > 60 or any(not (c.isalpha() or c in " -’'") for c in name):
        raise ValueError('Le nom de couleur est invalide.')
    return ACHROMATIC_NAMES.get(name, name)


@dataclass(frozen=True)
class ColourResult:
    name: str | None
    confidence: float
    reason: str = ''

    @property
    def accepted(self):
        return self.name is not None


@dataclass(frozen=True)
class ColourMatch:
    box: tuple[int, int, int, int] | None
    score: float
    reason: str = ''


@dataclass
class _Prototype:
    kind: str
    count: int
    mean: np.ndarray
    m2: np.ndarray
    sessions: set[str] = field(default_factory=set)
    lightings: set[tuple[int, int, int]] = field(default_factory=set)
    found_elsewhere: bool = False

    @property
    def confidence(self):
        spread = float(np.sqrt(np.mean(self.m2 / max(1, self.count - 1))))
        evidence = .4 + .3 * (1 - math.exp(-(self.count - 1) / 3))
        evidence += .15 * (1 - math.exp(-max(0, len(self.sessions) - 1)))
        evidence += .1 * (1 - math.exp(-max(0, len(self.lightings) - 1)))
        return min(.95, evidence) * math.exp(-spread / PROVISIONAL_MAX_DISTANCE)


class ColourVocabulary:
    """Mutable statistics, deterministic computations; caller owns consent/storage.

    ``session_id`` is optional evidence of independent teaching sessions; only a
    digest is retained. ``confirm_found_elsewhere`` is explicit because a scan
    alone cannot prove the colour was seen on another object or in another place.
    Use ``forget`` or discard this instance to erase its learning.
    """

    def __init__(self):
        self._colours: dict[str, _Prototype] = {}

    @property
    def names(self):
        return tuple(sorted(self._colours))

    @property
    def stage(self):
        if any(p.found_elsewhere for p in self._colours.values()):
            return 'couleur_retrouvee_ailleurs'
        return 'premiere_couleur_reconnue' if self._colours else 'aucune_couleur'

    def confidence(self, name):
        return self._colours[_name(name)].confidence

    def forget(self, name):
        return self._colours.pop(_name(name), None) is not None

    def confirm_found_elsewhere(self, name):
        self._colours[_name(name)].found_elsewhere = True

    @staticmethod
    def _quality(sample):
        if sample.purity < PROVISIONAL_MIN_PURITY or sample.dispersion > PROVISIONAL_MAX_DISPERSION:
            return 'La région contient plusieurs couleurs ; montrez une zone plus uniforme.'
        return ''

    def learn(self, name, samples, *, session_id=None) -> ColourResult:
        """Atomically learn one sample or an iterable; reject without any mutation."""
        name = _name(name)
        if session_id is not None and (not isinstance(session_id, str) or not session_id):
            raise ValueError('L’identifiant de session doit être un texte non vide.')
        samples = [samples] if isinstance(samples, ColourSample) else list(samples)
        if not samples:
            raise ValueError('Au moins un échantillon est nécessaire.')
        # Work on a detached copy so a rejected batch cannot partially teach.
        working = ColourVocabulary.from_dict(self.to_dict())
        for sample in samples:
            if not isinstance(sample, ColourSample):
                raise ValueError('Un échantillon de couleur est nécessaire.')
            reason = self._quality(sample)
            if not reason and name not in ACHROMATIC_NAMES.values() and sample.kind != 'chromatic':
                reason = 'La couleur est trop peu saturée pour ce nom chromatique.'
            if not reason and name in ACHROMATIC_NAMES.values() and sample.kind != name:
                reason = 'La luminosité ou la saturation ne correspond pas à ce nom.'
            if reason:
                return ColourResult(None, 0., reason)
            feature = _feature(sample)
            for other, prototype in working._colours.items():
                if other != name and prototype.kind == sample.kind:
                    if np.linalg.norm(feature - prototype.mean) < PROVISIONAL_NAME_SEPARATION:
                        return ColourResult(None, 0., f'Cette couleur est trop proche de « {other} » déjà apprise.')
            prototype = working._colours.get(name)
            if prototype is None:
                prototype = _Prototype(sample.kind, 0, feature.copy(), np.zeros_like(feature))
                working._colours[name] = prototype
            if (prototype.kind != sample.kind or
                    np.linalg.norm(feature - prototype.mean) > PROVISIONAL_MAX_DISTANCE):
                return ColourResult(None, 0., 'Cet échantillon diffère trop des précédents pour ce nom.')
            if prototype.count >= PROVISIONAL_MAX_SAMPLES:
                return ColourResult(None, 0., 'Le nombre maximal d’échantillons est atteint.')
            prototype.count += 1
            delta = feature - prototype.mean
            prototype.mean += delta / prototype.count
            prototype.m2 += delta * (feature - prototype.mean)
            if session_id is not None:
                prototype.sessions.add(hashlib.sha256(session_id.encode('utf-8')).hexdigest())
            prototype.lightings.add(tuple(round(v * 10) for v in sample.lighting))
        self._colours = working._colours
        return ColourResult(name, self.confidence(name))

    def recognize(self, sample: ColourSample) -> ColourResult:
        reason = self._quality(sample)
        if reason:
            return ColourResult(None, 0., reason)
        feature = _feature(sample)
        candidates = sorted((float(np.linalg.norm(feature - p.mean)), name)
                            for name, p in self._colours.items() if p.kind == sample.kind)
        if not candidates or candidates[0][0] > PROVISIONAL_MAX_DISTANCE:
            return ColourResult(None, 0., 'Cette couleur n’est pas encore reconnue.')
        distance, name = candidates[0]
        if len(candidates) > 1 and candidates[1][0] - distance < PROVISIONAL_AMBIGUITY_MARGIN:
            return ColourResult(None, 0., 'J’hésite entre deux couleurs apprises.')
        return ColourResult(name, self.confidence(name) * math.exp(-(distance / PROVISIONAL_MAX_DISTANCE) ** 2))

    def find_again(self, frame, name, *, window=PROVISIONAL_WINDOW, step=PROVISIONAL_GRID_STEP) -> ColourMatch:
        """Find the best overlapping square window; no match gives box=None.

        The caller rate-limits this optional scan, outside the robot lock. The
        scan does not mutate progression. Only statistics escape this function.
        """
        name = _name(name)
        if name not in self._colours:
            return ColourMatch(None, 0., 'Cette couleur n’est pas encore apprise.')
        if (isinstance(window, bool) or isinstance(step, bool)
                or not isinstance(window, int) or not isinstance(step, int)
                or window < 4 or step < 1):
            raise ValueError('La fenêtre et le pas doivent être des entiers positifs (fenêtre ≥ 4).')
        rgb = _rgb(frame)
        h, w = rgb.shape[:2]
        if window > min(h, w):
            raise ValueError('La fenêtre dépasse l’image.')
        estimate = estimate_constancy(rgb)
        lab = rgb_to_lab(correct_frame(rgb, estimate))
        xs = sorted(set(range(0, w - window + 1, step)) | {w - window})
        ys = sorted(set(range(0, h - window + 1, step)) | {h - window})
        best = ColourMatch(None, 0., 'La couleur n’a pas été retrouvée dans l’image.')
        for y in ys:
            for x in xs:
                box = (x, y, x + window, y + window)
                sample = _sample(lab, box, estimate.gains)
                result = self.recognize(sample)
                if result.name == name:
                    score = result.confidence * sample.purity
                    if score > best.score:
                        best = ColourMatch(box, score)
        return best

    def to_dict(self):
        """Detached JSON-able statistics only; no RGB arrays or image crops."""
        return {'version': VERSION, 'colours': {
            name: {'kind': p.kind, 'count': p.count, 'mean': p.mean.tolist(),
                   'm2': p.m2.tolist(), 'sessions': sorted(p.sessions),
                   'lightings': [list(v) for v in sorted(p.lightings)],
                   'found_elsewhere': p.found_elsewhere}
            for name, p in sorted(self._colours.items())}}

    @classmethod
    def from_dict(cls, data):
        """Load validated v1 statistics; malformed or future versions are rejected."""
        try:
            if (not isinstance(data, dict) or type(data.get('version')) is not int
                    or data['version'] != VERSION or not isinstance(data.get('colours'), dict)):
                raise ValueError
            result = cls()
            for name, item in data['colours'].items():
                if _name(name) != name or not isinstance(item, dict):
                    raise ValueError
                kind, count = item['kind'], item['count']
                if kind not in ('chromatic', 'gris', 'noir', 'blanc'):
                    raise ValueError
                if (name in ACHROMATIC_NAMES.values()) != (kind != 'chromatic') or (kind != 'chromatic' and name != kind):
                    raise ValueError
                size = 4 if kind == 'chromatic' else 3
                mean, m2 = np.array(item['mean'], dtype=float), np.array(item['m2'], dtype=float)
                if (type(count) is not int or not 1 <= count <= PROVISIONAL_MAX_SAMPLES
                        or mean.shape != (size,) or m2.shape != (size,)
                        or not np.all(np.isfinite(mean)) or not np.all(np.isfinite(m2))
                        or np.any(m2 < -1e-8) or np.any(np.abs(mean) > 200)):
                    raise ValueError
                sessions, lightings = item['sessions'], item['lightings']
                if (not isinstance(sessions, list) or len(sessions) > count
                        or any(not isinstance(s, str) or len(s) != 64
                               or any(c not in '0123456789abcdef' for c in s) for s in sessions)
                        or not isinstance(lightings, list) or len(lightings) > count
                        or any(not isinstance(v, list) or len(v) != 3
                               or any(type(x) is not int or not 1 <= x <= 100 for x in v) for v in lightings)
                        or type(item['found_elsewhere']) is not bool):
                    raise ValueError
                result._colours[name] = _Prototype(kind, count, mean.copy(), np.maximum(m2, 0),
                                                 set(sessions), set(map(tuple, lightings)),
                                                 item['found_elsewhere'])
            return result
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError('Les statistiques de couleurs ou leur version sont invalides.') from exc
