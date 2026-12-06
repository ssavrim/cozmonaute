"""Pure landmark gesture recognition; no camera, clock, storage or robot access.

Hands are duck-typed observations or five-tuples ``(points, handedness, score,
box, captured_at)``. Points are 21 image-normalized xyz triples; boxes are
``(left, top, right, bottom)`` in the same image coordinates. Handedness is
``Left``/``Right`` (also ``gauche``/``droite``). Timestamps use caller-provided
monotonic seconds. A tracker belongs to one continuously associated hand;
the caller must reset it on a tracking identity change or camera motion.

All PROVISIONAL constants need independent camera/robot measurements. Scores
are geometric similarities, not probabilities. Enrollment requires explicit
consent; this module only holds landmarks in memory and offers erasure.
"""

from collections import deque
from dataclasses import dataclass
import math
from typing import NamedTuple

import numpy as np


PROVISIONAL_MIN_SCORE = 0.5
PROVISIONAL_STRAIGHT_ANGLE = 150.0
PROVISIONAL_FINGER_OUTWARD = 0.15
PROVISIONAL_V_SEPARATION = 0.35
PROVISIONAL_UP_SLOPE = 0.5
PROVISIONAL_WINDOW_S = 0.65
PROVISIONAL_MIN_WINDOW_S = 0.25
PROVISIONAL_MAX_GAP_S = 0.55
PROVISIONAL_STILL_DISTANCE = 0.025
PROVISIONAL_STILL_SCALE_CHANGE = 0.10
PROVISIONAL_APPROACH_GROWTH = 0.25
PROVISIONAL_APPROACH_STEP_TOLERANCE = 0.03
PROVISIONAL_LEAVING_SHRINK = 0.15
PROVISIONAL_FAST_SPEED = 0.9
PROVISIONAL_LATERAL_SPEED = 0.22
PROVISIONAL_EDGE_MARGIN = 0.025
PROVISIONAL_LIFT_REGION = (0.25, 0.50, 0.75, 0.90)
PROVISIONAL_HIGH_FIVE_HOLD_S = 0.45
PROVISIONAL_RELEASE_S = 0.20
PROVISIONAL_GESTURE_HOLD_S = 0.20
PROVISIONAL_GESTURE_RADIUS_MIN = 0.045
PROVISIONAL_GESTURE_RADIUS_MAX = 0.22
PROVISIONAL_MIN_MARGIN = 0.15
BACKGROUND = "__background__"
TEMPLATE_VERSION = 1


class HandData(NamedTuple):
    """Validated, detached observation accepted independently of any detector."""

    points: np.ndarray
    handedness: str
    score: float
    box: tuple
    captured_at: float


def read_hand(hand):
    """Validate and copy a duck-typed observation or five-tuple; raise ValueError.

    Coordinates may slightly exceed the image at its edges. A zero palm,
    nonfinite values, invalid handedness or an inverted box are invalid.
    Low scores are valid data but are rejected by recognizers.
    """
    try:
        values = ((hand.points, hand.handedness, hand.score, hand.box, hand.captured_at)
                  if hasattr(hand, "points") else hand)
        points, side, score, box, at = values
        points = np.array(points, dtype=float, copy=True)
        side = str(side).lower()
        if side not in ("left", "right", "gauche", "droite"):
            raise ValueError("unknown handedness")
        side = "left" if side in ("left", "gauche") else "right"
        box = tuple(float(v) for v in box)
        score, at = float(score), float(at)
        if (points.shape != (21, 3) or not np.isfinite(points).all()
                or len(box) != 4 or not np.isfinite((*box, score, at)).all()
                or not 0 <= score <= 1 or box[2] <= box[0] or box[3] <= box[1]
                or np.linalg.norm(points[9, :2] - points[0, :2]) < 1e-8):
            raise ValueError("invalid hand geometry")
        return HandData(points, side, score, box, at)
    except (TypeError, IndexError, OverflowError) as exc:
        raise ValueError("invalid hand observation") from exc


def normalize_hand(hand, *, align_palm=True):
    """Return wrist-centered, palm-scaled xyz points with the palm axis upward.

    Rotate in the image plane, then mirror left hands to a canonical right
    hand. Set ``align_palm=False`` to retain orientation for static letters.
    Depth is scaled by the same palm size. This preserves finger shape
    but deliberately removes translation, scale and image-plane orientation.
    The input is never mutated.
    """
    data = read_hand(hand)
    points = data.points - data.points[0]
    scale = np.linalg.norm(points[9, :2])
    angle = -math.pi / 2 - math.atan2(points[9, 1], points[9, 0]) if align_palm else 0.0
    c, s = math.cos(angle), math.sin(angle)
    points[:, :2] = points[:, :2] @ np.array([[c, s], [-s, c]])
    points /= scale
    if data.handedness == "left":
        points[:, 0] *= -1
    return points


def _angle(a, b, c):
    """Return the joint angle abc in degrees, zero for a degenerate segment."""
    u, v = a - b, c - b
    norm = np.linalg.norm(u) * np.linalg.norm(v)
    return math.degrees(math.acos(float(np.clip(np.dot(u, v) / norm, -1, 1)))) if norm > 1e-12 else 0.0


def finger_extensions(hand):
    """Return thumb/index/middle/ring/little extension flags from joint angles."""
    p = normalize_hand(hand)
    flags = []
    for base in (1, 5, 9, 13, 17):
        straight = min(_angle(p[base], p[base + 1], p[base + 2]),
                       _angle(p[base + 1], p[base + 2], p[base + 3]))
        outward = np.linalg.norm(p[base + 3]) > np.linalg.norm(p[base + 1]) + PROVISIONAL_FINGER_OUTWARD
        flags.append(bool(straight >= PROVISIONAL_STRAIGHT_ANGLE and outward))
    return tuple(flags)


def static_gesture(hand):
    """Return open_palm, fist, thumb_up, index_up, v, or None.

    Upward gestures additionally require an upward tip in image coordinates;
    rotation invariance of the shape must not turn a thumb down into thumb up.
    A V requires separated fingertips. Unknown combinations are rejected.
    """
    data = read_hand(hand)
    if data.score < PROVISIONAL_MIN_SCORE:
        return None
    thumb, index, middle, ring, little = finger_extensions(data)
    if all((thumb, index, middle, ring, little)):
        return "open_palm"
    if not any((thumb, index, middle, ring, little)):
        return "fist"
    if thumb and not any((index, middle, ring, little)):
        delta = data.points[4, :2] - data.points[2, :2]
        if delta[1] < -abs(delta[0]) * PROVISIONAL_UP_SLOPE:
            return "thumb_up"
    if index and not any((middle, ring, little)):
        if data.points[8, 1] < data.points[5, 1]:
            return "index_up"
    if index and middle and not ring and not little:
        p = normalize_hand(data)
        if np.linalg.norm(p[8] - p[12]) > PROVISIONAL_V_SEPARATION:
            return "v"
    return None


# Provisional deliberate Stop: four processed frames over at least 0.9 seconds.
PROVISIONAL_STOP_HOLD_S = 0.9
PROVISIONAL_STOP_MIN_FRAMES = 4
PROVISIONAL_STOP_MAX_Y = 0.5


class StillPalmStop:
    """Require a continuously raised, nearly motionless palm on either hand."""

    def __init__(self):
        self._holds = {}

    def update(self, hands, now, *, suppressed=False):
        if suppressed:
            self._holds.clear()
            return False
        visible = set()
        fired = False
        for observation in hands:
            hand = read_hand(observation)
            side = hand.handedness
            if (static_gesture(hand) != 'open_palm'
                    or (hand.box[1] + hand.box[3]) / 2 >= PROVISIONAL_STOP_MAX_Y):
                continue
            visible.add(side)
            hold = self._holds.get(side)
            size = math.sqrt((hand.box[2] - hand.box[0]) * (hand.box[3] - hand.box[1]))
            if (hold is None or now - hold['last'] > PROVISIONAL_MAX_GAP_S
                    or now <= hold['last']
                    or np.max(np.linalg.norm(hand.points - hold['points'], axis=1)) > PROVISIONAL_STILL_DISTANCE
                    or abs(size / hold['size'] - 1) >= PROVISIONAL_STILL_SCALE_CHANGE):
                hold = dict(since=now, last=now, count=0, points=hand.points, size=size)
                self._holds[side] = hold
            hold['last'] = now
            hold['count'] += 1
            fired |= (hold['count'] >= PROVISIONAL_STOP_MIN_FRAMES
                      and now - hold['since'] >= PROVISIONAL_STOP_HOLD_S)
        self._holds = {side: value for side, value in self._holds.items() if side in visible}
        return fired


class HoldDebouncer:
    """Emit a label once per continuous hold; short dropouts do not rearm it."""

    def __init__(self, hold_s=0.0, release_s=PROVISIONAL_RELEASE_S):
        """Set nonnegative hold and release durations in injected seconds."""
        if not np.isfinite((hold_s, release_s)).all() or min(hold_s, release_s) < 0:
            raise ValueError("invalid debounce duration")
        self.hold_s, self.release_s = hold_s, release_s
        self.reset()

    def reset(self):
        """Forget the current hold, including the last injected timestamp."""
        self.label = None
        self.since = self.missing_since = self.last_at = None
        self.fired = False

    def update(self, label, now):
        """Return one event or None; reject nonfinite or decreasing timestamps."""
        now = float(now)
        if not math.isfinite(now) or (self.last_at is not None and now < self.last_at):
            raise ValueError("timestamps must be finite and monotonic")
        if self.last_at is not None and now - self.last_at > PROVISIONAL_MAX_GAP_S:
            self.label, self.since, self.fired = None, None, False
        self.last_at = now
        if label is None:
            if self.missing_since is None:
                self.missing_since = now
            if now - self.missing_since >= self.release_s:
                self.label, self.since, self.fired = None, None, False
            return None
        if self.missing_since is not None:
            if now - self.missing_since >= self.release_s:
                self.label, self.fired = None, False
        self.missing_since = None
        if label != self.label:
            self.label, self.since, self.fired = label, now, False
        if not self.fired and now - self.since + 1e-9 >= self.hold_s:
            self.fired = True
            return label
        return None


@dataclass(frozen=True)
class GestureState:
    """Continuous evidence and one-shot events; never robot actions.

    ``lost`` reports disappearance of a tracked hand; ``leaving`` additionally
    requires recent outward motion at the image edge.
    """

    static: str | None = None
    gesture: str | None = None
    event: str | None = None
    still: bool = False
    approaching: bool = False
    moving_fast: bool = False
    leaving: bool = False
    high_five_ready: bool = False
    high_five_event: bool = False
    lost: bool = False


class GestureTracker:
    """Short temporal window for one associated hand, driven by explicit time."""

    def __init__(self):
        """Create empty temporal evidence and independent gesture/offer debounce."""
        self._events = HoldDebouncer(PROVISIONAL_GESTURE_HOLD_S)
        self._offers = HoldDebouncer(PROVISIONAL_HIGH_FIVE_HOLD_S)
        self.reset()

    def reset(self):
        """Discard history after a camera movement, identity change or opt-out."""
        self._history = deque()
        self._last_at = None
        self._events.reset()
        self._offers.reset()

    def _leaving_field(self):
        """Require a recent box at an image edge and motion toward that edge."""
        if len(self._history) < 2:
            return False
        first, last = self._history[0], self._history[-1]
        if last[0] - first[0] < PROVISIONAL_MIN_WINDOW_S:
            return False
        dx, dy = last[1] - first[1]
        left, top, right, bottom = last[4]
        margin, motion = PROVISIONAL_EDGE_MARGIN, PROVISIONAL_STILL_DISTANCE
        return bool((left < margin and dx < -motion)
                    or (right > 1 - margin and dx > motion)
                    or (top < margin and dy < -motion)
                    or (bottom > 1 - margin and dy > motion))

    def update(self, hand, now, *, camera_moving=False):
        """Return temporal evidence; ``hand=None`` explicitly reports a lost hand.

        Open palms default to stop until sustained, corroborated box/palm
        growth demonstrates approach. Sudden or lateral motion, missing data
        and contradictory scale cues never establish an approach. High five
        is only an offer, and never supersedes stop or releases a stop latch.
        Stop events are immediate; other gestures require GESTURE_HOLD_S.
        """
        now = float(now)
        if not math.isfinite(now) or (self._last_at is not None and now < self._last_at):
            raise ValueError("timestamps must be finite and monotonic")
        data = read_hand(hand) if hand is not None else None
        if camera_moving:
            self.reset()
            self._last_at = now
            return GestureState()
        if self._last_at is not None and now - self._last_at > PROVISIONAL_MAX_GAP_S:
            self.reset()
        self._last_at = now
        if data is None or data.score < PROVISIONAL_MIN_SCORE:
            leaving = self._leaving_field()
            lost = bool(self._history)
            self._history.clear()
            self._events.update(None, now)
            self._offers.update(None, now)
            return GestureState(leaving=leaving, lost=lost)
        box = data.box
        wrist = data.points[0, :2]
        palm = np.linalg.norm(data.points[9, :2] - wrist)
        size = math.sqrt((box[2] - box[0]) * (box[3] - box[1]))
        self._history.append((now, wrist, palm, size, box, data.points[:, :2]))
        while self._history and now - self._history[0][0] > PROVISIONAL_WINDOW_S:
            self._history.popleft()
        first = self._history[0]
        duration = now - first[0]
        enough = duration >= PROVISIONAL_MIN_WINDOW_S
        positions = np.array([entry[1] for entry in self._history])
        distances = np.linalg.norm(positions - positions[0], axis=1)
        speeds = [np.mean(np.linalg.norm(b[5] - a[5], axis=1)) / (b[0] - a[0])
                  for a, b in zip(self._history, list(self._history)[1:]) if b[0] > a[0]]
        fast = bool(speeds and max(speeds) > PROVISIONAL_FAST_SPEED)
        palm_growth, box_growth = palm / first[2] - 1, size / first[3] - 1
        point_motion = max(float(np.mean(np.linalg.norm(entry[5] - first[5], axis=1)))
                           for entry in self._history)
        still = bool(enough and max(max(distances), point_motion) <= PROVISIONAL_STILL_DISTANCE
                     and max(abs(palm_growth), abs(box_growth)) < PROVISIONAL_STILL_SCALE_CHANGE and not fast)
        monotonic = all(b[2] >= a[2] * (1 - PROVISIONAL_APPROACH_STEP_TOLERANCE)
                        and b[3] >= a[3] * (1 - PROVISIONAL_APPROACH_STEP_TOLERANCE)
                        for a, b in zip(self._history, list(self._history)[1:]))
        approaching = bool(enough and not fast and monotonic
                           and min(palm_growth, box_growth) >= PROVISIONAL_APPROACH_GROWTH
                           and max(distances) / duration < PROVISIONAL_LATERAL_SPEED)
        leaving = self._leaving_field()
        shape = static_gesture(data)
        gesture = ("main_tendue" if approaching and not leaving else "stop") if shape == "open_palm" else shape
        self._events.hold_s = 0.0 if gesture == "stop" else PROVISIONAL_GESTURE_HOLD_S
        event = self._events.update(gesture, now)
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        left, top, right, bottom = PROVISIONAL_LIFT_REGION
        offer = shape if (still and not leaving and shape in ("open_palm", "fist")
                          and left <= cx <= right and top <= cy <= bottom) else None
        offer_event = self._offers.update(offer, now)
        ready = bool(offer and self._offers.fired)
        return GestureState(shape, gesture, event, still, approaching, fast, leaving, ready, bool(offer_event))


def gesture_features(burst, *, orientation_sensitive=False):
    """Mean normalized landmarks for a nonempty burst of reliable observations.

    Each demonstration receives one vote regardless of its frame count. These
    learned gestures are static; sequences belong in the sign recognizer.
    """
    hands = [read_hand(hand) for hand in burst]
    if not hands or any(hand.score < PROVISIONAL_MIN_SCORE for hand in hands):
        raise ValueError("a reliable, nonempty burst is required")
    return np.mean([normalize_hand(hand, align_palm=not orientation_sensitive).ravel()
                    for hand in hands], axis=0)


def _distance(a, b):
    """Root mean square coordinate distance, independent of vector length."""
    return float(np.sqrt(np.mean((np.asarray(a) - np.asarray(b)) ** 2)))


def nearest_neighbor_radius(samples, distance=_distance, *, floor=PROVISIONAL_GESTURE_RADIUS_MIN,
                            ceiling=PROVISIONAL_GESTURE_RADIUS_MAX):
    """Bound twice the largest held-out nearest-neighbor distance.

    This measures within-class exemplar spread, not cross-class leave-one-out
    classification accuracy. Competing classes are checked at recognition.
    """
    loo = [min(distance(sample, other) for j, other in enumerate(samples) if i != j)
           for i, sample in enumerate(samples)]
    return float(min(ceiling, max(floor, 2.0 * max(loo))))


def calibrated_radius(samples, distance=_distance, **bounds):
    """Compatibility wrapper for :func:`nearest_neighbor_radius` spread bounds."""
    return nearest_neighbor_radius(samples, distance, **bounds)


class GestureClassifier:
    """Few-shot nearest-exemplar static gestures with background and rejection."""

    def __init__(self, *, orientation_sensitive=False):
        """Create a vocabulary, optionally retaining palm orientation for letters."""
        if not isinstance(orientation_sensitive, bool):
            raise ValueError("orientation_sensitive must be a boolean")
        self.orientation_sensitive = orientation_sensitive
        self._samples = {}
        self._radii = {}

    def enroll(self, label, demonstrations, *, consent=False):
        """Replace a label with 3–5 bursts after explicit consent; no I/O."""
        if consent is not True:
            raise ValueError("explicit consent is required")
        if not isinstance(label, str) or not label.strip():
            raise ValueError("a nonempty label is required")
        demonstrations = list(demonstrations)
        if not 3 <= len(demonstrations) <= 5:
            raise ValueError("provide 3 to 5 demonstrations")
        samples = [gesture_features(burst, orientation_sensitive=self.orientation_sensitive)
                   for burst in demonstrations]
        radius = nearest_neighbor_radius(samples)
        self._samples[label], self._radii[label] = samples, radius

    def enroll_background(self, demonstrations, *, consent=False):
        """Enroll 3–5 representative ordinary-hand bursts as the reject class."""
        self.enroll(BACKGROUND, demonstrations, consent=consent)

    def recognize(self, burst):
        """Return ``(label or None, similarity, margin)``; invalid bursts reject.

        Margin is separation from the closest different class, scaled to
        [0, 1]. Background, outside-radius and ambiguous samples return None.
        Neither confidence nor enrollment implies a robot action.
        """
        try:
            feature = gesture_features(burst, orientation_sensitive=self.orientation_sensitive)
        except ValueError:
            return None, 0.0, 0.0
        ranked = sorted((min(_distance(feature, sample) for sample in samples), label)
                        for label, samples in self._samples.items())
        if not ranked:
            return None, 0.0, 0.0
        distance, label = ranked[0]
        radius = self._radii[label]
        second = ranked[1][0] if len(ranked) > 1 else max(radius * 2, distance)
        margin = float(np.clip((second - distance) / max(second, radius, 1e-9), 0, 1))
        confidence = float(np.clip(1 - distance / (2 * radius), 0, 1))
        accepted = label != BACKGROUND and distance <= radius and margin >= PROVISIONAL_MIN_MARGIN
        return (label if accepted else None), confidence, margin

    def forget(self, label=None):
        """Erase one label or the entire enrolled vocabulary."""
        for key in list(self._samples) if label is None else (label,):
            self._samples.pop(key, None)
            self._radii.pop(key, None)

    def to_dict(self):
        """Return detached JSON-able normalized landmark prototypes, no images."""
        return {"version": TEMPLATE_VERSION, "kind": "gestures",
                "orientation_sensitive": self.orientation_sensitive,
                "templates": {label: [sample.reshape(21, 3).tolist() for sample in samples]
                              for label, samples in self._samples.items()}}

    @classmethod
    def from_dict(cls, data):
        """Restore validated landmark prototypes and recompute rejection radii."""
        if (not isinstance(data, dict) or data.get("version") != TEMPLATE_VERSION
                or data.get("kind") != "gestures" or not isinstance(data.get("templates"), dict)):
            raise ValueError("unsupported gesture template version or kind")
        model = cls(orientation_sensitive=data.get("orientation_sensitive", False))
        for label, prototypes in data["templates"].items():
            if not isinstance(label, str) or not label.strip() or not 3 <= len(prototypes) <= 5:
                raise ValueError("invalid gesture templates")
            samples = [np.array(prototype, dtype=float, copy=True) for prototype in prototypes]
            if any(sample.shape != (21, 3) or not np.isfinite(sample).all() for sample in samples):
                raise ValueError("invalid landmark prototype")
            samples = [sample.ravel() for sample in samples]
            model._samples[label] = samples
            model._radii[label] = nearest_neighbor_radius(samples)
        return model
