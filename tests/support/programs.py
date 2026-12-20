"""Shared test helpers, moved from tests/test_programs.py."""


def document(steps):
    return {'format': 'cozmo-rea.program', 'version': 1, 'name': 'Test', 'steps': steps}
