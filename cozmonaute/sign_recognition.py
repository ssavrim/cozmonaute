"""Pure, personal recognition of isolated learned signs.

This is a small landmark vocabulary, not a language translator. The caller
associates hands with one signer and supplies face orientation and monotonic
time. No detector, robot, camera, file, network or wall clock is imported.
Only landmark-derived templates are exportable; consent is required before
enrollment, and ``forget`` erases them. All PROVISIONAL thresholds require
independent evaluation with signers; synthetic tests establish no LSF accuracy.
"""

from cozmonaute.i18n import _
from dataclasses import dataclass, replace
import math

import numpy as np

from .hand_gestures import (
    PROVISIONAL_MIN_SCORE,
    nearest_neighbor_radius, normalize_hand, read_hand,
)


TEMPLATE_VERSION = 1
PROVISIONAL_REST_S = 0.35
PROVISIONAL_MIN_BURST_S = 0.25
PROVISIONAL_MAX_BURST_S = 4.0
PROVISIONAL_MAX_FRAME_GAP_S = 0.55
PROVISIONAL_MOTION_SPEED = 0.18
PROVISIONAL_ATTENTION_MOTION_S = 0.6
PROVISIONAL_ATTENTION_MOTION_FRAMES = 3
PROVISIONAL_MIN_FRAMES = 3
PROVISIONAL_MAX_FRAMES = 32
MAX_BUFFER_FRAMES = 128
PROVISIONAL_DTW_BAND = 0.25
PROVISIONAL_SIGN_RADIUS_MIN = 0.055
PROVISIONAL_SIGN_RADIUS_MAX = 0.28
PROVISIONAL_UNCERTAIN_FACTOR = 1.5
PROVISIONAL_SIGN_MARGIN = 0.20
PROVISIONAL_LETTER_HOLD_S = 0.50
PROVISIONAL_LETTER_STILL_SPEED = 0.10
PROVISIONAL_FACE_HORIZONTAL_REACH = 2.5
# Two hands must both fit one body's tighter signing space, in face widths.
PROVISIONAL_TWO_HAND_HORIZONTAL_REACH = 1.25
PROVISIONAL_FACE_VERTICAL_REACH = 5.0
HAND_FEATURE_SIZE = 70
FRAME_FEATURE_SIZE = HAND_FEATURE_SIZE * 2


@dataclass(frozen=True)
class SignFrame:
    """One signer frame with injected time and explicit addressing evidence.

    ``hands`` contains zero to two detector-independent hand observations.
    ``face_box`` is normalized xyxy, ``frontal`` is supplied by the caller.
    Optional ``body_reference=(x, y, scale)`` comes from a body pose (e.g.
    shoulder midpoint and shoulder width); otherwise face center/width is
    used. ``people_count`` counts visible potential signers, conservatively
    rejecting multiple people even when their hand association is uncertain.
    ``hands_in_front`` lets the caller veto hands not belonging to this
    signer's forward signing space; 2-D geometry alone cannot prove gaze or
    depth. No face image or identity is retained in learned templates.
    """

    hands: tuple
    face_box: tuple | None
    frontal: bool
    captured_at: float
    body_reference: tuple | None = None
    people_count: int = 1
    hands_in_front: bool = True


def _face_reference(box):
    """Return center and width for a finite, nonempty normalized face box."""
    values = np.asarray(box, dtype=float)
    if (values.shape != (4,) or not np.isfinite(values).all()
            or values[2] <= values[0] or values[3] <= values[1]
            or np.any(values < 0) or np.any(values > 1)):
        raise ValueError("invalid face box")
    return (values[0] + values[2]) / 2, (values[1] + values[3]) / 2, values[2] - values[0]


def addressed_to_cozmo(frame):
    """Conservative gate: one frontal face, associated hands in signing space.

    A missing face, profile, second potential signer, duplicated handedness,
    low hand score or off-screen hand rejects. Two hands must both fit a
    tighter face-relative reach band, independently of caller association.
    This rejects distant extra hand clusters but cannot prove identity from
    overlapping 2-D hands. Frontal evidence must come from the caller.
    """
    if (frame.frontal is not True or frame.people_count != 1
            or frame.hands_in_front is not True or not 1 <= len(frame.hands) <= 2):
        return False
    try:
        x, y, width = _face_reference(frame.face_box)
        hands = [read_hand(hand) for hand in frame.hands]
        if len({hand.handedness for hand in hands}) != len(hands):
            return False
        horizontal_reach = (PROVISIONAL_TWO_HAND_HORIZONTAL_REACH if len(hands) == 2
                            else PROVISIONAL_FACE_HORIZONTAL_REACH)
        for hand in hands:
            cx, cy = np.mean(hand.points[:, :2], axis=0)
            if (hand.score < PROVISIONAL_MIN_SCORE
                    or np.any(hand.points[:, :2] < 0) or np.any(hand.points[:, :2] > 1)
                    or not 0 <= cx <= 1 or not 0 <= cy <= 1
                    or abs(cx - x) > horizontal_reach * width
                    or not y - width <= cy <= y + PROVISIONAL_FACE_VERTICAL_REACH * width):
                return False
        return True
    except (ValueError, TypeError):
        return False


def _score_dropout(frame):
    """Identify low-score-only failures without relaxing the addressing gate."""
    try:
        hands = tuple(read_hand(hand) for hand in frame.hands)
        return (any(hand.score < PROVISIONAL_MIN_SCORE for hand in hands)
                and addressed_to_cozmo(replace(frame, hands=tuple(
                    hand._replace(score=1.0) for hand in hands))))
    except (ValueError, TypeError):
        return False


def frame_features(frame):
    """Return fixed left/right handshape, body-relative trajectory and orientation.

    Each 70-value slot has presence, weighted body-relative wrist xyz,
    image-plane palm direction xy, palm/body size, then 21 canonical xyz
    points. Empty slots are zero; handedness fixes ordering across frames.
    Trajectory is retained relative to the body/face rather than normalizing
    each entire frame independently. Orientation is retained for signs and
    fingerspelling that share a handshape. No face descriptor is generated.
    """
    if frame.body_reference is None:
        x, y, scale = _face_reference(frame.face_box)
    else:
        ref = np.asarray(frame.body_reference, dtype=float)
        if ref.shape != (3,) or not np.isfinite(ref).all() or ref[2] <= 1e-8:
            raise ValueError("invalid body reference")
        x, y, scale = ref
    result = np.zeros((2, HAND_FEATURE_SIZE))
    occupied = set()
    for observation in frame.hands:
        hand = read_hand(observation)
        slot = 0 if hand.handedness == "left" else 1
        if slot in occupied or hand.score < PROVISIONAL_MIN_SCORE:
            raise ValueError("ambiguous or unreliable hand association")
        occupied.add(slot)
        wrist = hand.points[0]
        axis = hand.points[9, :2] - wrist[:2]
        palm = np.linalg.norm(axis)
        result[slot, 0] = 3.0
        result[slot, 1:4] = 4 * (wrist - np.array([x, y, 0.0])) / scale
        result[slot, 4:6] = axis / palm
        result[slot, 6] = palm / scale
        result[slot, 7:] = normalize_hand(hand).ravel() * 0.5
    return result.ravel()


def _bounded_sequence(sequence):
    """Validate landmark features and interpolate long sequences to bounded cost."""
    values = np.asarray(sequence, dtype=float)
    if (values.ndim != 2 or len(values) < PROVISIONAL_MIN_FRAMES
            or values.shape[1] != FRAME_FEATURE_SIZE or not np.isfinite(values).all()):
        raise ValueError("invalid sign feature sequence")
    if len(values) > PROVISIONAL_MAX_FRAMES:
        indices = np.linspace(0, len(values) - 1, PROVISIONAL_MAX_FRAMES)
        # Nearest frames preserve binary presence and avoid invented hand poses.
        values = values[np.rint(indices).astype(int)]
    return values.copy()


def dtw_distance(first, second, *, band=PROVISIONAL_DTW_BAND):
    """Mean landmark RMS distance along banded DTW; cost is bounded to 32 frames.

    ``band`` is a [0, 1] fraction of the longer sequence. The Sakoe-Chiba
    radius is at least the length difference so different signing speeds
    still admit an endpoint path. Templates and queries share the same
    bounded resampling; no unrestricted full-frame history is kept.
    """
    if not math.isfinite(band) or not 0 <= band <= 1:
        raise ValueError("invalid DTW band")
    a, b = _bounded_sequence(first), _bounded_sequence(second)
    n, m = len(a), len(b)
    radius = max(abs(n - m), math.ceil(max(n, m) * band))
    costs = np.sqrt(np.mean((a[:, None, :] - b[None, :, :]) ** 2, axis=2))
    previous = np.full(m + 1, np.inf)
    lengths = np.zeros(m + 1, dtype=int)
    previous[0] = 0.0
    for i in range(1, n + 1):
        current = np.full(m + 1, np.inf)
        current_lengths = np.zeros(m + 1, dtype=int)
        for j in range(max(1, i - radius), min(m, i + radius) + 1):
            choices = ((previous[j - 1], lengths[j - 1]),
                       (previous[j], lengths[j]), (current[j - 1], current_lengths[j - 1]))
            cost, length = min(choices, key=lambda value: value[0])
            current[j] = cost + costs[i - 1, j - 1]
            current_lengths[j] = length + 1
        previous, lengths = current, current_lengths
    return float(previous[m] / lengths[m])


def _sequence(frames):
    """Derive landmarks, skipping isolated internal low-score-only frames.

    Endpoints, consecutive dropouts, addressing failures and excessive gaps
    remain rejected. No unreliable landmarks enter templates.
    """
    frames = list(frames)
    times = [float(frame.captured_at) for frame in frames]
    if (not np.isfinite(times).all() or any(b <= a for a, b in zip(times, times[1:]))
            or any(b - a > PROVISIONAL_MAX_FRAME_GAP_S for a, b in zip(times, times[1:]))):
        raise ValueError("sign must be continuously addressed with monotonic time")
    if times and times[-1] - times[0] > PROVISIONAL_MAX_BURST_S:
        raise ValueError("sign burst is too long")
    reliable = []
    for i, frame in enumerate(frames):
        if addressed_to_cozmo(frame):
            reliable.append(frame)
        elif (0 < i < len(frames) - 1 and _score_dropout(frame)
              and addressed_to_cozmo(frames[i - 1]) and addressed_to_cozmo(frames[i + 1])
              and times[i + 1] - times[i - 1] <= PROVISIONAL_MAX_FRAME_GAP_S):
            continue
        else:
            raise ValueError("sign must remain addressed; only isolated score dropouts are tolerated")
    return _bounded_sequence([frame_features(frame) for frame in reliable])


def validate_demonstration(frames):
    """Reject an unusable demonstration before a caller retains it."""
    _sequence(frames)


class SigningSegmenter:
    """Segment hands entering, moving and resting into bounded signing bursts."""

    def __init__(self):
        """Start with no retained frames or motion evidence."""
        self.reset()

    def reset(self):
        """Discard transient landmarks, for example after camera motion/opt-out."""
        self._frames = []
        self._previous = self._last_at = self._last_motion = None
        self._waiting = False
        self._discarding = False
        self._score_dropout_at = None
        self._motion_since = None
        self._motion_frames = 0
        self.signing_active = False

    def _finish(self):
        """Detach a sufficiently long burst and clear the active buffer."""
        frames = tuple(self._frames)
        self._frames = []
        if (len(frames) >= PROVISIONAL_MIN_FRAMES
                and frames[-1].captured_at - frames[0].captured_at >= PROVISIONAL_MIN_BURST_S):
            return frames
        return None

    def update(self, frame, *, camera_moving=False):
        """Return one completed burst or None; time comes from ``frame``.

        Entry can start a static isolated sign; after rest, another burst
        requires fresh movement or reentry. Lost hands finish an active
        burst, but lost frontal addressing or extra people discard it.
        Gaps/camera motion discard partial sequences instead of joining them.
        One isolated low-score-only frame is skipped within the frame-gap bound.
        """
        now = float(frame.captured_at)
        self.signing_active = False
        if not math.isfinite(now) or (self._last_at is not None and now <= self._last_at):
            raise ValueError("timestamps must strictly increase")
        if camera_moving:
            self.reset()
            self._last_at = now
            return None
        if self._last_at is not None and now - self._last_at > PROVISIONAL_MAX_FRAME_GAP_S:
            self.reset()
        self._last_at = now
        # An empty hand set is an exit only while the same frontal signer remains.
        if not frame.hands:
            trusted_exit = (frame.frontal is True and frame.people_count == 1
                            and frame.hands_in_front is True)
            try:
                _face_reference(frame.face_box)
            except (ValueError, TypeError):
                trusted_exit = False
            result = self._finish() if trusted_exit else None
            self._frames = []
            self._previous = None
            self._motion_since, self._motion_frames = None, 0
            self._waiting = False
            self._discarding = False
            return result
        if not addressed_to_cozmo(frame):
            self._motion_since, self._motion_frames = None, 0
            if (_score_dropout(frame) and self._frames and self._score_dropout_at is None
                    and now - self._frames[-1].captured_at <= PROVISIONAL_MAX_FRAME_GAP_S):
                self._score_dropout_at = now
                return None
            self._score_dropout_at = None
            self._frames = []
            self._previous = None
            self._motion_since, self._motion_frames = None, 0
            self._waiting = False
            self._discarding = False
            return None
        if (self._score_dropout_at is not None and self._frames
                and now - self._frames[-1].captured_at > PROVISIONAL_MAX_FRAME_GAP_S):
            self._frames = []
            self._previous = None
            self._motion_since, self._motion_frames = None, 0
        self._score_dropout_at = None
        features = frame_features(frame)
        speed = (float(np.sqrt(np.mean((features - self._previous[1]) ** 2)))
                 / (now - self._previous[0])) if self._previous is not None else math.inf
        moving = speed >= PROVISIONAL_MOTION_SPEED
        # Entry alone is not evidence of signing: require actual consecutive motion.
        if self._previous is not None and moving:
            if self._motion_since is None:
                self._motion_since = self._previous[0]
            self._motion_frames += 1
            self.signing_active = (self._motion_frames >= PROVISIONAL_ATTENTION_MOTION_FRAMES
                                   and now - self._motion_since >= PROVISIONAL_ATTENTION_MOTION_S)
        else:
            self._motion_since, self._motion_frames = None, 0
        self._previous = now, features
        if moving:
            self._last_motion = now
            self._waiting = False
        if self._discarding:
            # A conversation/overlong motion must not become a valid tail sign.
            if not moving and now - self._last_motion >= PROVISIONAL_REST_S:
                self._discarding = False
                self._waiting = True
            return None
        if self._waiting:
            return None
        # Keep only landmark observations, detached from mutable detector arrays.
        detached = SignFrame(tuple(read_hand(hand) for hand in frame.hands),
                             tuple(frame.face_box), frame.frontal, now,
                             tuple(frame.body_reference) if frame.body_reference is not None else None,
                             frame.people_count, frame.hands_in_front)
        self._frames.append(detached)
        if now - self._frames[0].captured_at > PROVISIONAL_MAX_BURST_S:
            self._frames = []
            self._waiting = True
            self._discarding = True
            return None
        if len(self._frames) > MAX_BUFFER_FRAMES:
            self._frames = []
            self._waiting = True
            self._discarding = True
            return None
        if self._last_motion is not None and now - self._last_motion >= PROVISIONAL_REST_S:
            result = self._finish()
            self._waiting = True
            return result
        return None


@dataclass(frozen=True)
class SignResult:
    """Decision separates a safe recognized label from an uncertain candidate."""

    label: str | None = None
    candidate: str | None = None
    status: str = "rejected"
    confidence: float = 0.0
    margin: float = 0.0

    @property
    def actionable(self):
        """Whether recognition passed; callers still apply all robot protections."""
        return self.status == "accepted" and self.label is not None

    @property
    def confirmation(self):
        """Localized confirmation prompt for uncertain candidates, otherwise None."""
        return _('Did you sign {sign}?', sign=self.candidate.upper()) if self.status == "uncertain" else None


class SignClassifier:
    """Few-shot DTW templates, exemplar-spread rejection and an uncertainty band."""

    def __init__(self):
        """Create an empty personal vocabulary."""
        self._templates = {}
        self._radii = {}

    def enroll(self, label, demonstrations, *, consent=False):
        """Replace a sign from 3–5 addressed sequences with explicit consent."""
        if consent is not True:
            raise ValueError("explicit consent is required")
        if not isinstance(label, str) or not label.strip():
            raise ValueError("a nonempty label is required")
        demonstrations = list(demonstrations)
        if not 3 <= len(demonstrations) <= 5:
            raise ValueError("provide 3 to 5 demonstrations")
        templates = [_sequence(frames) for frames in demonstrations]
        radius = nearest_neighbor_radius(templates, dtw_distance,
                                         floor=PROVISIONAL_SIGN_RADIUS_MIN,
                                         ceiling=PROVISIONAL_SIGN_RADIUS_MAX)
        self._templates[label], self._radii[label] = templates, radius

    def recognize(self, frames):
        """Recognize one addressed burst, rejecting unknown and off-target signs.

        A distance within the enrollment radius and a clear competing-class
        margin accepts. A nearby or ambiguous match only returns a candidate
        for confirmation, with label=None and actionable=False.
        """
        try:
            sequence = _sequence(frames)
        except (ValueError, TypeError):
            return SignResult()
        ranked = sorted((min(dtw_distance(sequence, template) for template in templates), label)
                        for label, templates in self._templates.items())
        if not ranked:
            return SignResult()
        distance, label = ranked[0]
        radius = self._radii[label]
        second = ranked[1][0] if len(ranked) > 1 else max(radius * 2, distance)
        margin = float(np.clip((second - distance) / max(second, radius), 0, 1))
        confidence = float(np.clip(1 - distance / (radius * PROVISIONAL_UNCERTAIN_FACTOR), 0, 1))
        if distance <= radius and margin >= PROVISIONAL_SIGN_MARGIN:
            return SignResult(label, label, "accepted", confidence, margin)
        if distance <= radius * PROVISIONAL_UNCERTAIN_FACTOR:
            return SignResult(None, label, "uncertain", confidence, margin)
        return SignResult(confidence=confidence, margin=margin)

    def recognize_once(self, label, frames):
        """Enrollment self-check: a fresh burst must confidently match this label."""
        result = self.recognize(frames)
        return result.actionable and result.label == label

    def forget(self, label=None):
        """Erase one sign or every landmark template (e.g. person's opt-out)."""
        for key in list(self._templates) if label is None else (label,):
            self._templates.pop(key, None)
            self._radii.pop(key, None)

    def to_dict(self):
        """Export versioned JSON-able landmark-derived templates, never images.

        Only body-relative and normalized hand coordinates plus presence and
        orientation are stored, with labels. Face boxes, identity, timestamps
        and camera data are not retained. The caller handles local persistence.
        """
        return {"version": TEMPLATE_VERSION, "kind": "signs",
                "templates": {label: [template.tolist() for template in templates]
                              for label, templates in self._templates.items()}}

    @classmethod
    def from_dict(cls, data):
        """Restore validated template coordinates and recompute enrollment radii."""
        if (not isinstance(data, dict) or data.get("version") != TEMPLATE_VERSION
                or data.get("kind") != "signs" or not isinstance(data.get("templates"), dict)):
            raise ValueError("unsupported sign template version or kind")
        model = cls()
        for label, templates in data["templates"].items():
            if not isinstance(label, str) or not label.strip() or not 3 <= len(templates) <= 5:
                raise ValueError("invalid sign templates")
            values = [_bounded_sequence(template) for template in templates]
            model._templates[label] = values
            model._radii[label] = nearest_neighbor_radius(values, dtw_distance,
                                                         floor=PROVISIONAL_SIGN_RADIUS_MIN,
                                                         ceiling=PROVISIONAL_SIGN_RADIUS_MAX)
        return model
