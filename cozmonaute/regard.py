"""Pure gaze decisions (D1, D2, B6), with caller-owned state and monotonic seconds.

Image points use [0, 1], x right and y down; values outside that range mean a
target has left the field. IDs must persist across frames (including anonymous
faces); names are optional, familiarity is the number of past visits. No greeting
is emitted here: the existing greeting order belongs to the brain.

Motion needs consecutive grayscale frames, not the slower face detection stream.
The session must discard stale observations and suppress motion caused by the
robot's own camera movement. Head/body outputs are relative requests in degrees,
positive up/left. They MUST pass the session's movement protections, Stop,
picked-up checks, wheels setting and _turn_safe before execution. No driving is
requested. This module cannot establish camera/display latency on hardware.
"""

from dataclasses import dataclass, replace
import math
from typing import Sequence

import numpy as np


# Provisional: tune all detection/behaviour limits on the robot.
MOTION_THRESHOLD = 24
MOTION_MIN_PIXELS = 20
MOTION_GLOBAL_FRACTION = .60
# Cozmo's camera flickers in its leftmost columns even when nothing moves.
MOTION_NOISY_LEFT_COLUMNS = 8
SWITCH_MARGIN = .25
SWITCH_CONFIRM_S = .20
MIN_DWELL_S = .60
LOST_GRACE_S = .25
FACE_DWELL_S = 1.5
FACE_EXTRA_DWELL_S = 2.5
FAMILIARITY_SCALE = 5.0
SMOOTH_TAU_S = .10
WARY_PERIOD_S = 3.0
WARY_GLANCE_S = .65
EDGE_MARGIN = .25
HEAD_DELAY_S = .20
BODY_DELAY_S = .35
HANDOFF_COOLDOWN_S = .50
MAX_HEAD_DEG = 15.0
MAX_BODY_DEG = 24.0
SEARCH_GLANCE_S = .65
FACE_X_UNITS = 24.0
FACE_Y_UNITS = 36.0
EYE_X_UNITS = 8.0
EYE_Y_UNITS = 12.0
# Renderer conversion factors, not tunable thresholds (procedural_face.py).
PROCEDURAL_X_FACTOR = .55
PROCEDURAL_Y_FACTOR = .25


@dataclass(frozen=True)
class MotionBlob:
    """Largest 4-connected changed region; bbox is pixel (x, y, width, height).

    Centroid is in pixels; point is its normalized image coordinate. Differencing
    detects both vacated and newly occupied pixels, not an object's identity.
    """

    bbox: tuple[int, int, int, int]
    centroid: tuple[float, float]
    area: int
    point: tuple[float, float]


def detect_motion(previous: np.ndarray | None, current: np.ndarray) -> MotionBlob | None:
    """Find the largest changed blob without morphology or modifying either frame.

    Accept finite 2-D grayscale intensities in [0, 255], normally 240x320.
    First frames return None; shape changes raise ValueError (caller resets the
    baseline). Reject widespread raw changes before subtracting median brightness
    drift. Row runs and union-find avoid a Python visit for every changed pixel.
    Ties go to the topmost, then leftmost component. Always advance the baseline
    to current, even after a rejected lighting frame.
    """
    current = np.asarray(current)
    if current.ndim != 2 or not current.size or not np.isfinite(current).all():
        raise ValueError('Expected a nonempty finite grayscale frame')
    if current.min() < 0 or current.max() > 255:
        raise ValueError('Grayscale intensities must be in [0, 255]')
    if previous is None:
        return None
    previous = np.asarray(previous)
    if previous.shape != current.shape or not np.isfinite(previous).all():
        raise ValueError('Consecutive frames must have the same finite shape')
    if previous.min() < 0 or previous.max() > 255:
        raise ValueError('Grayscale intensities must be in [0, 255]')
    diff = current.astype(np.float32) - previous.astype(np.float32)
    if np.mean(np.abs(diff) > MOTION_THRESHOLD) >= MOTION_GLOBAL_FRACTION:
        return None
    mask = np.abs(diff - np.median(diff)) > MOTION_THRESHOLD
    if current.shape[1] >= 160:      # camera frames; the flicker would read as motion on the left
        mask[:, :MOTION_NOISY_LEFT_COLUMNS] = False
    # A run is (y, inclusive x0, exclusive x1); only overlapping adjacent runs join.
    edges = np.diff(np.pad(mask.astype(np.int8), ((0, 0), (1, 1))), axis=1)
    ys, starts = np.nonzero(edges == 1)
    _, ends = np.nonzero(edges == -1)
    runs = list(zip(ys.tolist(), starts.tolist(), ends.tolist()))
    parents = list(range(len(runs)))

    def root(i):
        """Find and compress the component representative of a row run."""
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    prior = []
    row = []
    last_y = -2
    cursor = 0
    for i, (y, x0, x1) in enumerate(runs):
        if y != last_y:
            prior = row if y == last_y + 1 else []
            row, cursor, last_y = [], 0, y
        while cursor < len(prior) and runs[prior[cursor]][2] <= x0:
            cursor += 1
        j = cursor
        while j < len(prior) and runs[prior[j]][1] < x1:
            parents[root(i)] = root(prior[j])
            j += 1
        row.append(i)
    groups = {}
    for i, (y, x0, x1) in enumerate(runs):
        n = x1 - x0
        key = root(i)
        if key not in groups:
            groups[key] = [0, 0., 0., x0, y, x1, y + 1]
        g = groups[key]
        g[0] += n
        g[1] += n * (x0 + x1 - 1) / 2
        g[2] += n * y
        g[3], g[4] = min(g[3], x0), min(g[4], y)
        g[5], g[6] = max(g[5], x1), max(g[6], y + 1)
    if not groups:
        return None
    area, sx, sy, x0, y0, x1, y1 = max(
        groups.values(), key=lambda g: (g[0], -g[4], -g[3]))
    if area < MOTION_MIN_PIXELS:
        return None
    x, y = sx / area, sy / area
    height, width = current.shape
    return MotionBlob((x0, y0, x1 - x0, y1 - y0), (x, y), area,
                      (x / max(1, width - 1), y / max(1, height - 1)))


@dataclass(frozen=True)
class Target:
    """One fresh candidate; id is stable and unique across all candidate kinds."""

    id: str
    kind: str
    point: tuple[float, float]
    name: str | None = None
    familiarity: float = 0.

    def __post_init__(self):
        """Reject ambiguous identities, invalid kinds and nonfinite observations."""
        if not self.id or self.kind not in ('face', 'motion', 'cube'):
            raise ValueError('Expected an id and a face, motion or cube kind')
        if (len(self.point) != 2 or not all(math.isfinite(v) for v in self.point)
                or not math.isfinite(self.familiarity) or self.familiarity < 0):
            raise ValueError('Expected finite coordinates and nonnegative familiarity')


def _familiarity(target: Target) -> float:
    """Bound the influence of visit counts; unknown faces have no familiarity."""
    n = target.familiarity if target.name else 0.
    return n / (FAMILIARITY_SCALE + n)


def face_dwell(target: Target) -> float:
    """Seconds spent on a face, longer for a better-known person, with a cap."""
    return FACE_DWELL_S + FACE_EXTRA_DWELL_S * _familiarity(target)


def _score(target: Target, mood: str) -> float:
    """Rank faces, cube and motion; curiosity promotes motion above faces."""
    return {'face': 3. + .1 * bool(target.name) + .5 * _familiarity(target), 'cube': 2.,
            'motion': 4. if mood == 'curious' else 1.}[target.kind]


def _check_time(now: float, previous: float | None) -> None:
    """Require finite monotonic seconds, allowing repeated timestamps."""
    if not math.isfinite(now) or (previous is not None and now < previous):
        raise ValueError('Expected finite monotonic seconds')


@dataclass(frozen=True)
class SelectionState:
    """Caller-owned selection memory; absence grace never counts as a fresh sighting."""

    target: Target | None = None
    since: float = 0.
    seen_at: float = 0.
    challenger: str | None = None
    challenge_since: float = 0.
    now: float | None = None


def select_target(candidates: Sequence[Target], now: float,
                  state: SelectionState = SelectionState(), mood: str = 'neutral'
                  ) -> tuple[Target | None, SelectionState]:
    """Select fresh candidates with sustained-challenger hysteresis and face rotation.

    Moods are neutral, curious or wary (the session translates its mood values).
    Initial priority: familiar faces, other faces, cube, motion; curious motion
    wins. A missing target briefly holds its place in state but is returned as
    None. Multiple faces rotate in deterministic familiarity/id order after their
    dwell, independently of greeting order. Input ordering is never modified.
    """
    _check_time(now, state.now)
    if mood not in ('neutral', 'curious', 'wary'):
        raise ValueError('Unknown gaze mood')
    by_id = {t.id: t for t in candidates}
    if len(by_id) != len(candidates):
        raise ValueError('Candidate ids must be unique')
    visible = [t for t in candidates if all(0. <= v <= 1. for v in t.point)]
    current = next((t for t in visible if state.target and t.id == state.target.id), None)
    state = replace(state, now=now)
    if current is None and state.target and now - state.seen_at < LOST_GRACE_S:
        return None, replace(state, challenger=None)
    if not visible:
        return None, SelectionState(now=now)
    best = min(visible, key=lambda t: (-_score(t, mood), t.id))
    if current is None:
        return best, SelectionState(best, now, now, now=now)
    state = replace(state, target=current, seen_at=now)
    # A face-to-face score difference must not undo an intentional alternation.
    challenging = best.kind != current.kind and _score(best, mood) > _score(current, mood) + SWITCH_MARGIN
    if challenging:
        if state.challenger != best.id:
            state = replace(state, challenger=best.id, challenge_since=now)
        if now - state.since >= MIN_DWELL_S and now - state.challenge_since >= SWITCH_CONFIRM_S:
            return best, SelectionState(best, now, now, now=now)
        return current, state
    state = replace(state, challenger=None)
    faces = sorted((t for t in visible if t.kind == 'face'),
                   key=lambda t: (-_familiarity(t), not bool(t.name), t.id))
    if current.kind == 'face' and len(faces) > 1 and now - state.since >= face_dwell(current):
        index = next(i for i, t in enumerate(faces) if t.id == current.id)
        other = faces[(index + 1) % len(faces)]
        return other, SelectionState(other, now, now, now=now)
    return current, state


def _clamp(value: float, low: float = 0., high: float = 1.) -> float:
    """Clamp a finite scalar to an inclusive range."""
    if not math.isfinite(value):
        raise ValueError('Expected a finite value')
    return max(low, min(high, value))


def attention_point(target: Target, now: float, since: float, mood: str = 'neutral'
                    ) -> tuple[float, float]:
    """Return the target point, or periodic eye-only avoidance when wary.

    Each wary cycle starts with a brief look at the person/object, then looks to
    the opposite side and slightly down. Handoff always uses the actual target,
    and is suppressed during avoidance by step().
    """
    _check_time(now, since)
    if mood not in ('neutral', 'curious', 'wary'):
        raise ValueError('Unknown gaze mood')
    if mood == 'wary' and (now - since) % WARY_PERIOD_S >= WARY_GLANCE_S:
        return (.2 if target.point[0] >= .5 else .8, .65)
    return target.point


@dataclass(frozen=True)
class SmoothState:
    """Last filtered point and timestamp, initially looking straight ahead."""

    point: tuple[float, float] = (.5, .5)
    now: float | None = None


def smooth_gaze(point: tuple[float, float], now: float,
                state: SmoothState = SmoothState(), tau: float = SMOOTH_TAU_S
                ) -> SmoothState:
    """Exponential, frame-rate independent smoothing with no overshoot.

    First call establishes time at the central/default state; subsequent calls
    integrate elapsed seconds. Inputs are clamped; tau must be finite and > 0.
    """
    _check_time(now, state.now)
    if not math.isfinite(tau) or tau <= 0:
        raise ValueError('Expected a positive finite time constant')
    target = tuple(_clamp(v) for v in point)
    if len(target) != 2:
        raise ValueError('Expected an image point')
    alpha = 0. if state.now is None else -math.expm1(-(now - state.now) / tau)
    return SmoothState(tuple(_clamp(a + alpha * (b - a)) for a, b in zip(state.point, target)), now)


def face_parameters(point: tuple[float, float], base: Sequence[float] | None = None) -> list[float]:
    """Return a 43-value PyCozmo face with bounded gaze displacements.

    Indices 0/1 set the face position; gaze is added to base eye centres at
    5/6 and 24/25, preserving expression geometry (including +12/-12 convergence).
    Other parameters survive; base is copied and must be the original expression,
    not a previous gaze result. Positive x/y means right/down in the renderer.
    Combined gaze displacements are at most 32 horizontal units (17.6 canvas
    pixels) and 48 vertical units (12 canvas pixels) on the 128x64 canvas, wider
    than PyCozmo's idle glances so that following is visible. Bounds apply to
    added gaze at default scales, not arbitrary base geometry or extreme scales.
    No import of PyCozmo or alteration of the animation queue.
    """
    x, y = (2 * _clamp(v) - 1 for v in point)
    if base is None:
        eye = [0., 0., 1., 1., 0.] + [.5] * 8 + [0.] * 6
        params = [0., 0., 1., 1., 0.] + eye + eye
    else:
        if len(base) != 43 or not all(math.isfinite(v) for v in base):
            raise ValueError('Expected 43 finite procedural face parameters')
        params = list(base)
    params[0], params[1] = x * FACE_X_UNITS, y * FACE_Y_UNITS
    for offset in (5, 24):
        params[offset] += x * EYE_X_UNITS
        params[offset + 1] += y * EYE_Y_UNITS
    return params


@dataclass(frozen=True)
class HandoffState:
    """Independent edge timers/cooldowns and a bounded lost-target search."""

    target: Target | None = None
    x_since: float | None = None
    y_since: float | None = None
    body_at: float | None = None
    head_at: float | None = None
    lost_since: float | None = None
    now: float | None = None


@dataclass(frozen=True)
class Handoff:
    """Relative requests in degrees and an optional search point."""

    head_deg: float = 0.
    body_deg: float = 0.
    search_point: tuple[float, float] | None = None


def _edge(value: float) -> int:
    """Return -1/0/+1 for the low edge, centre, or high edge of the image."""
    return -1 if value <= EDGE_MARGIN else (1 if value >= 1 - EDGE_MARGIN else 0)


def handoff(target: Target | None, now: float, state: HandoffState = HandoffState()
            ) -> tuple[Handoff, HandoffState]:
    """Request head before body after sustained edge residence; cooldown each axis.

    Timers reset on target/edge-direction changes or loss. Loss produces a short
    search glance and, once per loss, a bounded side pivot (REG-06) and head tilt
    towards the side where the same target explicitly exited or was last seen at
    an edge. No movement is inferred from a central disappearance or an unseen
    target. The usual cooldowns apply.
    Reacquisition starts fresh edge timers. All requests need session protections.
    """
    _check_time(now, state.now)
    visible = target is not None and all(0. <= v <= 1. for v in target.point)
    if not visible:
        last = target or state.target
        lost = state.lost_since if state.lost_since is not None else now
        search = None
        if last is not None and now - lost < SEARCH_GLANCE_S:
            search = tuple(_clamp(v + (.1 if v >= .5 else -.1)) for v in last.point)
        head, head_at = 0., state.head_at
        body, body_at = 0., state.body_at
        if (state.target is not None and state.lost_since is None
                and (target is None or target.id == state.target.id)):
            explicit_side_exit = target is not None and not 0. <= target.point[0] <= 1.
            side = _edge(last.point[0]) if explicit_side_exit else _edge(state.target.point[0])
            if side and (body_at is None or now - body_at >= HANDOFF_COOLDOWN_S):
                body, body_at = -side * MAX_BODY_DEG, now
            explicit_height_exit = target is not None and not 0. <= target.point[1] <= 1.
            height = _edge(last.point[1]) if explicit_height_exit else _edge(state.target.point[1])
            if height and (head_at is None or now - head_at >= HANDOFF_COOLDOWN_S):
                head, head_at = -height * MAX_HEAD_DEG, now
        return Handoff(head, body, search), replace(
            state, target=last, x_since=None, y_since=None, body_at=body_at,
            head_at=head_at, lost_since=lost, now=now)
    same = state.target is not None and target.id == state.target.id and state.lost_since is None
    old_point = state.target.point if same else (.5, .5)
    x, y = target.point
    xs = (state.x_since if same and _edge(x) == _edge(old_point[0]) else None) if _edge(x) else None
    ys = (state.y_since if same and _edge(y) == _edge(old_point[1]) else None) if _edge(y) else None
    xs = now if _edge(x) and xs is None else xs
    ys = now if _edge(y) and ys is None else ys
    head, body = 0., 0.
    head_at, body_at = state.head_at, state.body_at
    if (ys is not None and now - ys >= HEAD_DELAY_S
            and (head_at is None or now - head_at >= HANDOFF_COOLDOWN_S)):
        head, head_at = (1 - 2 * y) * MAX_HEAD_DEG, now
    if (xs is not None and now - xs >= BODY_DELAY_S
            and (body_at is None or now - body_at >= HANDOFF_COOLDOWN_S)):
        body, body_at = (1 - 2 * x) * MAX_BODY_DEG, now
    return Handoff(head, body), HandoffState(target, xs, ys, body_at, head_at, now=now)


@dataclass(frozen=True)
class GazeState:
    """Complete immutable gaze state; create a fresh instance on session start."""

    selection: SelectionState = SelectionState()
    smoothing: SmoothState = SmoothState()
    handoff: HandoffState = HandoffState()


@dataclass(frozen=True)
class GazeDecision:
    """Fresh selected target, smoothed eye point and unexecuted movement requests."""

    target: Target | None
    point: tuple[float, float]
    movement: Handoff


def step(candidates: Sequence[Target], now: float, state: GazeState = GazeState(),
         mood: str = 'neutral', stopped: bool = False) -> tuple[GazeDecision, GazeState]:
    """Compose selection, mood, loss search, smoothing and handoff without I/O.

    Stop immediately centres gaze and resets all memory, regardless of candidates;
    a later restart must earn dwell again. It does not execute the hardware stop.
    Callers map decision.point with face_parameters onto their current expression.
    """
    _check_time(now, state.smoothing.now)
    if stopped:
        return GazeDecision(None, (.5, .5), Handoff()), GazeState(
            smoothing=SmoothState(now=now))
    target, selection = select_target(candidates, now, state.selection, mood)
    point = attention_point(target, now, selection.since, mood) if target else (.5, .5)
    avoiding = target is not None and point != target.point
    if avoiding:
        movement, handoff_state = Handoff(), replace(state.handoff, now=now)
    else:
        # Selection returns only visible targets; retain an explicit exit of the
        # tracked target for the side-loss decision before discarding it.
        observed = target
        if observed is None and state.handoff.target is not None:
            observed = next((t for t in candidates if t.id == state.handoff.target.id), None)
        movement, handoff_state = handoff(observed, now, state.handoff)
    if movement.search_point is not None:
        point = movement.search_point
    smoothing = smooth_gaze(point, now, state.smoothing)
    return (GazeDecision(target, smoothing.point, movement),
            GazeState(selection, smoothing, handoff_state))
