"""Helpers shared by the unit, integration and system parts of test_studio_creations."""


def document(name='Bonjour'):
    return {'format': 'cozmo-rea.program', 'version': 1, 'name': name,
            'steps': [{'op': 'cube', 'cube': 2, 'color': 'blue'}, {'op': 'wait_tap', 'cube': 2, 'ms': 1000}]}
