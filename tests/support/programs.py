"""Test helpers shared by several test files (first written for test_programs)."""


def document(steps):
    return {'format': 'cozmo-rea.program', 'version': 1, 'name': 'Test', 'steps': steps}
