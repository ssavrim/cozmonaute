"""Docking with the robot's own controller: the error signal it expects for each image.

The firmware drives to a marker while the computer reports, image after image, where
that marker is relative to the robot (DockingErrorSignal): distance ahead, lateral
offset, height and yaw error (0 when facing it squarely). Then it lifts, places or rolls
according to the DockWithObject action. Values sent by the original app for a pickup:
speed 60 mm/s, accel 200, decel 500, action PICKUP_LOW (PICKUP_HIGH above 33.85 mm),
hybrid docking.

Frames: camera optical (X right, Y down, Z forward) tilted by the head angle; robot
(x forward, y left, z up). Distances use the scale found when calibrating against the
charger (estimates 5.8 % long).
"""
import math
from dataclasses import dataclass

from .perception import CUBE_MARKER_MM, DEFAULT_CALIBRATION

DISTANCE_SCALE = 1 / 1.058
CUBE_MARKER_HEIGHT_MM = 22.0          # marker centre of a cube on the table
PICKUP_HIGH_ABOVE_MM = 33.85


@dataclass(frozen=True)
class ErrorSignal:
    x_mm: float          # marker ahead of the robot
    y_mm: float          # marker to the left
    z_mm: float          # marker height
    angle_rad: float     # 0 when the robot faces the marker squarely


def _wrap(a):
    return math.atan2(math.sin(a), math.cos(a))


def error_signal(corners, head_rad, marker_mm=CUBE_MARKER_MM, calibration=DEFAULT_CALIBRATION,
                 height_mm=CUBE_MARKER_HEIGHT_MM, previous_angle=None, scale=DISTANCE_SCALE, x_offset_mm=0.0):
    """ErrorSignal for one marker quadrilateral, or None when no pose fits.

    A small marker gives two poses mirrored about the line of sight, and which one fits
    best flips from image to image. Following a target, keep the one closest to the
    previous angle (the first time, the one closest to facing it).
    """
    import cv2
    import numpy as np
    from .markers import rectangle_pose_candidates
    size = tuple(calibration['image_size'])
    try:
        found = rectangle_pose_candidates(corners, marker_mm, marker_mm, calibration, size)['candidates']
    except ValueError:
        return None
    if not found:
        return None
    tx, ty, tz = found[0]['translation_mm']
    forward = (tz * math.cos(head_rad) + ty * math.sin(head_rad)) * scale + x_offset_mm
    left = -tx * scale
    angles = []
    for candidate in found[:2]:
        normal = cv2.Rodrigues(np.array(candidate['rotation_vector_rad'], dtype=float))[0][:, 2]
        n_forward = normal[2] * math.cos(head_rad) + normal[1] * math.sin(head_rad)
        n_left = -normal[0]
        facing = math.atan2(n_left, n_forward)
        # Make the normal point back toward the camera, then measure it from "straight back".
        if math.cos(facing - math.atan2(-left, -forward)) < 0:
            facing += math.pi
        angles.append(_wrap(facing - math.pi))
    reference = 0.0 if previous_angle is None else previous_angle
    angle = min(angles, key=lambda a: abs(_wrap(a - reference)))
    return ErrorSignal(forward, left, height_mm, angle)


def predict_corners(corners, distance_mm, travelled_mm, turned_rad, head_change_rad=0.0,
                    fx=DEFAULT_CALIBRATION['camera_matrix'][0][0], fy=DEFAULT_CALIBRATION['camera_matrix'][1][1]):
    """Where a tracked marker should appear after the robot moved: it grows as the robot
    comes closer, slides sideways as it turns (left turn: the image moves right) and up or
    down as the head tilts (head up: the image moves down)."""
    cx = sum(c[0] for c in corners) / 4
    cy = sum(c[1] for c in corners) / 4
    remaining = max(distance_mm - travelled_mm, 30.0)
    scale = min(max(distance_mm / remaining, 0.8), 1.4)
    shift_x = turned_rad * fx
    shift_y = head_change_rad * fy
    return [[cx + (x - cx) * scale + shift_x, cy + (y - cy) * scale + shift_y] for x, y in corners]
