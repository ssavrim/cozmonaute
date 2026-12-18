"""Pure, provisional 3D cube geometry and visual support hypotheses.

Coordinates are mm: x forward, y left, z up. As in perception.py, the
camera rotates about the origin with the head; no measured camera extrinsics
are available. ``camera_origin_mm`` may supply that offset (already expressed
in the robot frame). Without it, z is relative to the camera pivot, not the
floor. Relative cube heights are unaffected for simultaneous observations.

Callers must re-express observations in ONE stationary robot frame before
fusion, and change frame_id after a frame loss or unaccounted robot motion.
Times are caller-supplied monotonic seconds. A support result is a hypothesis:
a motionless hand holding a cube exactly at contact cannot be distinguished
from support by geometry alone. Pass movement/accelerometer evidence when known.
"""
from cozmonaute.i18n import _
from dataclasses import dataclass
import math

import numpy as np

from .world_model import CUBES
from .perception import CUBE_MARKER_MM, DEFAULT_CALIBRATION

CUBE_SIZE_MM = 44.0
# Provisional measurement, fusion and relation thresholds; require robot trials.
POSITION_FLOOR_MM = 2.0
DISTANCE_ERROR_RATE = 0.008
REPROJECTION_NOISE_PX = 0.25
GRAZING_COS_FLOOR = 0.12
FUSION_WINDOW_S = 0.8
RECENT_S = 3.0
MAX_UNCERTAINTY_MM = 12.0
HORIZONTAL_BASE_MM = 8.0
HORIZONTAL_UNCERTAINTY_CAP_MM = 6.0
CONTACT_BASE_MM = 6.0
CONTACT_UNCERTAINTY_CAP_MM = 4.0
LEVEL_TOLERANCE_RAD = math.radians(15)
MOVING_SPEED_MM_S = 25.0
MIN_MOTION_INTERVAL_S = 0.1


def _vector(values, size, label):
    array = np.asarray(values, dtype=float)
    if array.shape != (size,) or not np.isfinite(array).all():
        raise ValueError(f'{label} must contain {size} finite numbers')
    return array


def _finite(value, label):
    if not math.isfinite(value):
        raise ValueError(f'{label} must be finite')


@dataclass(frozen=True)
class MarkerSighting:
    """One 25 mm face pose, using markers.rectangle_pose_candidates conventions.

    Rotation vector and translation are in camera optical coordinates. Identity
    is explicitly supplied by the caller (marker family/radio association).
    """
    cube: str
    translation_mm: tuple
    rotation_vector_rad: tuple
    head_deg: float
    at: float
    frame_id: object = 0
    moving: bool = False
    accelerometer_moving: bool = False


@dataclass(frozen=True)
class CubePosition:
    cube: str
    center_mm: tuple
    uncertainty_mm: float             # conservative isotropic one-sigma radius
    level_error_rad: float           # nearest cube axis to vertical, unsigned
    at: float
    frame_id: object = 0
    moving: bool = False
    samples: int = 1

    def __post_init__(self):
        center = _vector(self.center_mm, 3, 'center')
        object.__setattr__(self, 'center_mm', tuple(float(v) for v in center))
        for value in (self.uncertainty_mm, self.level_error_rad, self.at):
            _finite(value, 'position field')
        if self.uncertainty_mm <= 0 or not 0 <= self.level_error_rad <= math.pi / 2 or self.samples < 1:
            raise ValueError('invalid uncertainty, level angle or sample count')


@dataclass(frozen=True)
class SupportRelation:
    top: str | None
    bottom: str | None
    on_top: bool
    confidence: float                # support score, zero for rejected hypotheses
    explanation: str


def estimate_position(sighting, camera_origin_mm=(0.0, 0.0, 0.0)):
    """Estimate a cube centre from a full marker pose (never from a 2D Sighting)."""
    import cv2
    translation = _vector(sighting.translation_mm, 3, 'translation')
    rotation_vector = _vector(sighting.rotation_vector_rad, 3, 'rotation')
    origin = _vector(camera_origin_mm, 3, 'camera origin')
    _finite(sighting.head_deg, 'head angle')
    _finite(sighting.at, 'time')
    if translation[2] <= 0:
        raise ValueError('marker must be in front of the camera')
    head = math.radians(sighting.head_deg)
    c, s = math.cos(head), math.sin(head)
    optical_to_robot = np.array([[0, s, c], [-1, 0, 0], [0, -c, s]])
    axes = optical_to_robot @ cv2.Rodrigues(rotation_vector)[0]
    marker = optical_to_robot @ translation
    normal = axes[:, 2]
    # The visible face normal points back towards the camera, regardless of
    # corner winding or which of the planar pose conventions was supplied.
    if np.dot(normal, marker) > 0:
        normal = -normal
    center = origin + marker - CUBE_SIZE_MM / 2 * normal
    distance = float(np.linalg.norm(translation))
    incidence = abs(float(np.dot(normal, marker / distance)))
    uncertainty = POSITION_FLOOR_MM + DISTANCE_ERROR_RATE * distance / max(GRAZING_COS_FLOOR, incidence)
    level = math.acos(float(np.clip(np.max(np.abs(axes[2, :])), 0, 1)))
    return CubePosition(sighting.cube, tuple(center), uncertainty, level, sighting.at,
                        sighting.frame_id, sighting.moving or sighting.accelerometer_moving)


def positions_from_detection(detection, head_deg, at, cube_by_marker, *,
                             calibration=DEFAULT_CALIBRATION, frame_id=0,
                             camera_origin_mm=(0.0, 0.0, 0.0), moving_cubes=()):
    """Convert accepted detector rows using the same intrinsics/solver as perception.

    ``cube_by_marker`` maps exact marker names to known LIGHTCUBE identifiers;
    unassociated objects are never silently treated as supporting cubes.
    Reprojection-first pose selection follows perception.py; candidate centre
    disagreement adds uncertainty rather than averaging mirrored poses.
    """
    from .markers import rectangle_pose_candidates
    result = []
    for row in detection.get('observations', ()):
        match = row.get('match') or {}
        cube = cube_by_marker.get(match.get('name'))
        if not match.get('accepted') or cube not in CUBES:
            continue
        try:
            candidates = rectangle_pose_candidates(row['corners_xy'], CUBE_MARKER_MM, CUBE_MARKER_MM,
                                                   calibration, tuple(calibration['image_size']))['candidates']
        except (KeyError, ValueError):
            continue
        estimates = [estimate_position(MarkerSighting(
            cube, tuple(p['translation_mm']), tuple(p['rotation_vector_rad']), head_deg, at,
            frame_id, cube in moving_cubes), camera_origin_mm) for p in candidates]
        if not estimates:
            continue
        best = estimates[0]
        # A clearly worse mirrored solution must not count as equally likely.
        # Keep its contribution when the corner residual cannot disambiguate it.
        residuals = np.array([p['reprojection_rms_px'] for p in candidates])
        likelihoods = np.exp(-(residuals ** 2 - residuals[0] ** 2) / (2 * REPROJECTION_NOISE_PX ** 2))
        squared_offsets = [float(np.sum(np.subtract(e.center_mm, best.center_mm) ** 2)) for e in estimates]
        ambiguity = math.sqrt(float(np.average(squared_offsets, weights=likelihoods)))
        result.append(CubePosition(best.cube, best.center_mm, math.hypot(best.uncertainty_mm, ambiguity),
                                   best.level_error_rad, at, frame_id, best.moving))
    return result


def fuse_sightings(positions, now, window_s=FUSION_WINDOW_S):
    """Fuse one cube in a short window; None when nothing recent is available.

    Reject mixed identities/frames. Scatter and a systematic floor prevent
    repeated or inconsistent observations from creating false precision.
    """
    _finite(now, 'time')
    _finite(window_s, 'window')
    if window_s <= 0:
        raise ValueError('window must be positive')
    recent = [p for p in positions if now - window_s <= p.at <= now]
    if not recent:
        return None
    if any(p.cube != recent[0].cube or p.frame_id != recent[0].frame_id for p in recent):
        raise ValueError('fusion requires one cube in one stationary frame')
    recent.sort(key=lambda p: p.at)
    weights = np.array([1 / p.uncertainty_mm ** 2 for p in recent])
    centers = np.array([p.center_mm for p in recent])
    center = np.average(centers, axis=0, weights=weights)
    scatter = float(np.average(np.sum((centers - center) ** 2, axis=1), weights=weights))
    uncertainty = math.sqrt(POSITION_FLOOR_MM ** 2 + 1 / weights.sum() + scatter)
    moving = any(p.moving for p in recent)
    last = recent[-1]
    for first in recent[:-1]:
        dt = last.at - first.at
        if dt >= MIN_MOTION_INTERVAL_S:
            displacement = float(np.linalg.norm(np.subtract(last.center_mm, first.center_mm)))
            moving |= displacement > MOVING_SPEED_MM_S * dt + math.hypot(first.uncertainty_mm, last.uncertainty_mm)
    latest = recent[-1]
    return CubePosition(latest.cube, tuple(center), uncertainty,
                        max(p.level_error_rad for p in recent), latest.at, latest.frame_id,
                        bool(moving), sum(p.samples for p in recent))


def on_top_of(top, bottom, now, *, known_cubes=CUBES, moving=False, accelerometer_moving=False):
    """Test ordered support, with uncertainty-scaled but capped geometric gates."""
    _finite(now, 'time')
    def reject(reason):
        return SupportRelation(top.cube if top else None, bottom.cube if bottom else None, False, 0.0, reason)
    if top is None or bottom is None or top.cube not in known_cubes or bottom.cube not in known_cubes:
        return reject(_('The support is not a known cube or has not been seen.'))
    if top.cube == bottom.cube:
        return reject(_('A cube cannot be placed on itself.'))
    if top.frame_id != bottom.frame_id:
        return reject(_('Positions are in different reference frames.'))
    if any(not 0 <= now - p.at < RECENT_S for p in (top, bottom)):
        return reject(_('Both cubes must have been seen recently.'))
    if moving or accelerometer_moving or top.moving or bottom.moving:
        return reject(_('A cube is moving: contact is unconfirmed.'))
    if max(top.uncertainty_mm, bottom.uncertainty_mm) > MAX_UNCERTAINTY_MM:
        return reject(_('The 3D position is too uncertain to confirm a stack.'))
    if max(top.level_error_rad, bottom.level_error_rad) > LEVEL_TOLERANCE_RAD:
        return reject(_('A cube is not flat according to its face normals.'))
    dx, dy, dz = np.subtract(top.center_mm, bottom.center_mm)
    combined = math.hypot(top.uncertainty_mm, bottom.uncertainty_mm)
    horizontal_limit = HORIZONTAL_BASE_MM + min(HORIZONTAL_UNCERTAINTY_CAP_MM, combined)
    contact_limit = CONTACT_BASE_MM + min(CONTACT_UNCERTAINTY_CAP_MM, combined)
    horizontal = math.hypot(dx, dy)
    if horizontal > horizontal_limit:
        return reject(_('Centers are too far apart horizontally or in depth.'))
    gap_error = abs(dz - CUBE_SIZE_MM)
    if gap_error > contact_limit:
        return reject(_('The vertical gap does not match contact between two cubes.'))
    score = (1 - 0.3 * horizontal / horizontal_limit) * (1 - 0.3 * gap_error / contact_limit)
    score *= 1 / (1 + combined / MAX_UNCERTAINTY_MM)
    score *= 1 - 0.2 * max(top.level_error_rad, bottom.level_error_rad) / LEVEL_TOLERANCE_RAD
    label = lambda cube: 'cube ' + cube.removeprefix('LIGHTCUBE')
    return SupportRelation(top.cube, bottom.cube, True, float(score), _('{top} on {bottom}', top=label(top.cube), bottom=label(bottom.cube)))
