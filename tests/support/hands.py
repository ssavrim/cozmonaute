"""Test helpers shared by several test files (first written for test_hand_gestures)."""
from dataclasses import dataclass
import math
import numpy as np


@dataclass
class Observation:
    """Stand-in for the separate detector's duck-typed observation."""

    points: object
    handedness: str
    score: float
    box: tuple
    captured_at: float

def hand(shape="open_palm", *, center=(0.5, 0.7), scale=0.1, angle=0.0,
         side="Right", noise=0.0, seed=0, at=0.0, score=0.99):
    """Generate an anatomical 21-point hand with controllable rigid transforms."""
    extended = {
        "open_palm": (True, True, True, True, True),
        "fist": (False, False, False, False, False),
        "thumb_up": (True, False, False, False, False),
        "index_up": (False, True, False, False, False),
        "v": (False, True, True, False, False),
        "unknown": (False, False, True, False, True),
    }[shape]
    p = np.zeros((21, 3))
    for i, base in enumerate((1, 5, 9, 13, 17)):
        x = (-0.65, -0.40, 0.0, 0.36, 0.66)[i]
        y = -0.4 if i == 0 else -1.0
        if extended[i]:
            if i == 0:
                coords = [(x, y), (-0.85, -0.75), (-1.05, -1.1), (-1.25, -1.45)]
            else:
                spread = (-0.16, 0.0, 0.10, 0.20)[i - 1]
                coords = [(x + spread * step, y - 0.43 * step) for step in range(4)]
        else:
            coords = [(x, y), (x, y - 0.35), (x + 0.09, y - 0.12), (x + 0.05, y + 0.10)]
        p[base:base + 4, :2] = coords
    rotation = np.array([[math.cos(angle), -math.sin(angle)], [math.sin(angle), math.cos(angle)]])
    p[:, :2] = p[:, :2] @ rotation.T
    if side.lower() in ("left", "gauche"):
        p[:, 0] *= -1
    p *= scale
    p[:, :2] += center
    p += np.random.default_rng(seed).normal(0, noise, p.shape)
    lo, hi = p[:, :2].min(axis=0) - 0.005, p[:, :2].max(axis=0) + 0.005
    return Observation(p, side, score, (*lo, *hi), at)

def demonstrations(shape, *, noise=0.0004):
    """Three independent short bursts rather than three votes per noisy frame."""
    return [[hand(shape, noise=noise, seed=10 * demo + frame, at=frame * 0.1)
             for frame in range(5)] for demo in range(3)]
