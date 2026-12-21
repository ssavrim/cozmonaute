"""Helpers shared by the unit, integration and system parts of test_self_righting."""
from pycozmo.anim import PreprocessedClip
from pycozmo.protocol_encoder import AnimBody, AnimHead


def turtle_clip(duration=1200):
    return PreprocessedClip({0: [AnimHead(angle_deg=20, duration_ms=300),
                                AnimBody(speed=200, curvature_radius_mm=32767)],
                             duration: [AnimBody(speed=0, curvature_radius_mm=32767)]})
