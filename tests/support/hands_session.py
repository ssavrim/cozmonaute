"""Helpers shared by the unit, integration and system parts of test_hands_session."""
from cozmonaute.hand_landmarks import HandObservation
from support.hands import hand as geometry_hand


def hand(shape='fist', at=100., **kwargs):
    value = geometry_hand(shape, at=at, **kwargs)
    return HandObservation(tuple(tuple(p) for p in value.points), value.handedness.lower(),
                           value.score, value.box, at)
