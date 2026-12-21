"""Helpers shared by the unit, integration and system parts of test_voice_session."""
from cozmonaute import speech_development as p, vocalizations as v


def timeline(sound=True):
    tracks = {'head': [{'at_ms': 0, 'deg': -20}, {'at_ms': 500, 'deg': 20}],
              'face': [{'at_ms': 0, 'params': {'look': .2}}]}
    if sound:
        tracks['sound'] = [{'at_ms': 0, 'voice': {'emotion': 'joie'}}]
    return {'version': 2, 'kind': 'animation', 'name': 'voix', 'duration_ms': 1000, 'tracks': tracks}
