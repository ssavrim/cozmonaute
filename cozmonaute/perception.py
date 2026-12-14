"""Where are the charger and the cubes? Marker detections turned into odometry poses.

Uses the marker detector (markers.py) with the user's local marker catalog.
Marker sizes come from the object geometry (localization.py): charger marker
27 × 20 mm, cube face markers 25 mm. Camera intrinsics default to the values
read from this robot (distortion ignored).

Robot frame: x forward, y left. Camera optical frame: X right, Y down, Z
forward, tilted by the head angle. A planar marker gives two pose candidates
whose normals can differ by ~20°; the yaw is therefore taken as a robust
median over several frames, which matched the robot's own heading to 0.2° on
the 2026-11-13 calibration run.
"""
import math
from dataclasses import dataclass

DEFAULT_CALIBRATION = {'image_size': [320, 240],
                       'camera_matrix': [[287.977, 0, 170.159], [0, 287.346, 125.120], [0, 0, 1]],
                       'distortion': []}
# Effective charger marker size: 27 × 20 mm declared, but distances came out
# 5.8 % long (straight-line calibration 2026-11-13, robot facing the charger
# from 90 to 250 mm, odometry on a straight line as reference). 25.5 × 18.9
# makes the marker estimate stable within ±2 mm over that range.
CHARGER_MARKER_MM = (25.5, 18.9)
CUBE_MARKER_MM = 25
CHARGER_NAMES = frozenset({'MARKER_CHARGER'})
# From the charger marker point (camera at head 0°/−5°, the camera's offset from
# the robot origin included) to the robot pose when docked, along the marker
# normal: 24.2 ± 1.9 mm; sideways 0.4 mm (same calibration).
MARKER_TO_DOCK_MM = 24.2
MARKER_TO_DOCK_SIDE_MM = 0.0     # docked pose offset to the left of the normal line


@dataclass(frozen=True)
class Sighting:
    kind: str            # 'charger' or 'cube'
    name: str            # marker name, e.g. MARKER_CHARGER, MARKER_LIGHTCUBEK_BACK
    x_mm: float          # marker position in the odometry frame
    y_mm: float
    normals: tuple       # 1–2 candidate directions the marker faces (toward the viewer), odometry frame
    distance_mm: float
    bearing_rad: float   # from the robot's heading, positive to the left
    at: float


def _normal_candidates(candidates, head_rad):
    import cv2
    import numpy as np
    normals = []
    for candidate in candidates:
        rotation = cv2.Rodrigues(np.array(candidate['rotation_vector_rad'], dtype=float))[0]
        n = rotation[:, 2]
        forward = n[2] * math.cos(head_rad) + n[1] * math.sin(head_rad)
        left = -n[0]
        normals.append(math.atan2(left, forward))
    return normals


def sightings(detection, pose, head_deg, at, calibration=DEFAULT_CALIBRATION):
    """Sightings from one detector result; ``pose`` = (x_mm, y_mm, heading_rad)."""
    from .markers import rectangle_pose_candidates
    result = []
    head = math.radians(head_deg)
    rx, ry, rh = pose
    size = tuple(calibration['image_size'])
    for observation in detection.get('observations', ()):
        match = observation.get('match') or {}
        name = match.get('name', '')
        if not match.get('accepted') or not (name == 'MARKER_CHARGER' or 'LIGHTCUBE' in name):
            continue
        width, height = CHARGER_MARKER_MM if name == 'MARKER_CHARGER' else (CUBE_MARKER_MM, CUBE_MARKER_MM)
        try:
            pose_result = rectangle_pose_candidates(observation['corners_xy'], width, height, calibration, size)
        except ValueError:
            continue
        candidates = pose_result['candidates']
        if not candidates:
            continue
        tx, ty, tz = candidates[0]['translation_mm']
        forward = tz * math.cos(head) + ty * math.sin(head)
        left = -tx
        normals = []
        for local in _normal_candidates(candidates, head):
            # Face the viewer: a visible marker's normal points back toward the camera.
            if math.cos(local - math.atan2(-left, -forward)) < 0:
                local += math.pi
            normals.append(math.atan2(math.sin(rh + local), math.cos(rh + local)))
        result.append(Sighting(
            kind='charger' if name == 'MARKER_CHARGER' else 'cube', name=name,
            x_mm=rx + forward * math.cos(rh) - left * math.sin(rh),
            y_mm=ry + forward * math.sin(rh) + left * math.cos(rh),
            normals=tuple(normals), distance_mm=math.hypot(forward, left),
            bearing_rad=math.atan2(left, forward), at=at))
    return result


def _angle_median(angles):
    if not angles:
        return None
    reference = angles[0]
    unwrapped = sorted(reference + math.atan2(math.sin(a - reference), math.cos(a - reference)) for a in angles)
    middle = unwrapped[len(unwrapped) // 2]
    return math.atan2(math.sin(middle), math.cos(middle))


def charger_dock_pose(charger_sightings, minimum=3):
    """(x, y, heading) the robot has when docked, from several charger sightings, or None.

    A planar marker gives two pose candidates, mirrored about the line of sight.
    Each sighting lists them best reprojection first: in simulation (0.3–0.6 px
    corner noise) that one is right 85–100 % of the time once the marker is
    turned 20° or more within 180 mm, and both are close when it is nearly
    frontal. Taking the median of the two together instead (earlier version)
    let a robot off the axis by α follow the mirror at 2α and spiral away from
    the charger (hardware 2026-11-13). The median of the best candidates wins.
    """
    if len(charger_sightings) < minimum:
        return None
    normal = _angle_median([s.normals[0] for s in charger_sightings if s.normals])
    if normal is None:
        return None
    xs = sorted(s.x_mm for s in charger_sightings)
    ys = sorted(s.y_mm for s in charger_sightings)
    mx, my = xs[len(xs) // 2], ys[len(ys) // 2]
    # Docked, the robot faces away from the charger: along the marker normal.
    c, s = math.cos(normal), math.sin(normal)
    return (mx + MARKER_TO_DOCK_MM * c - MARKER_TO_DOCK_SIDE_MM * s,
            my + MARKER_TO_DOCK_MM * s + MARKER_TO_DOCK_SIDE_MM * c, normal)


def _center(corners):
    return sum(c[0] for c in corners) / 4, sum(c[1] for c in corners) / 4


def _merge(observations, kept):
    """Append observations to ``kept`` unless the same marker already sits within 4 px."""
    for observation in observations:
        cx, cy = _center(observation['corners_xy'])
        name = observation['match'].get('name')
        if not any(other['match'].get('name') == name
                   and abs(_center(other['corners_xy'])[0] - cx) < 4 and abs(_center(other['corners_xy'])[1] - cy) < 4
                   for other in kept):
            kept.append(observation)
    return kept


def detect_markers(catalog, image):
    """Detector result over two scales: as captured, then upscaled ×2 for small markers.

    Measured 2026-11-13 on robot frames: the ×2 pass finds cube markers at
    ~35 cm that the single pass misses. The charger marker has rounded corners:
    its quad often lands a pixel inside and misses the template, so near misses
    for the charger get their corners refined (66 saved search frames: charger
    found in 11 instead of 5, no false detection, ~0.15 s per 320×240 frame).
    Corners are returned in the original image coordinates; one marker seen by
    several contours is reported once. The charger marker (27 mm) was not found
    at ~60 cm with either pass.
    """
    from PIL import Image
    gray = image.convert('L')
    observations = _merge(catalog.detect(gray, max_candidates=64, refine=True, refine_names=CHARGER_NAMES)['observations'], [])
    big = gray.resize((gray.width * 2, gray.height * 2), Image.BICUBIC)
    fine = catalog.detect(big, max_candidates=256, thresholds=((11, 3), (11, 7), (21, 3), (21, 7), (41, 3), (41, 7)),
                          min_area=100, epsilon=.04, both_polarities=True)
    scaled = [{**row, 'corners_xy': [[x / 2, y / 2] for x, y in row['corners_xy']]} for row in fine['observations']]
    return {'observations': _merge(scaled, observations)}
