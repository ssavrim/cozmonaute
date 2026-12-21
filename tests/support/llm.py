"""Test helpers shared by several test files (first written for test_llm)."""


def document(steps=None):
    return {'format': 'cozmo-rea.program', 'version': 1, 'name': 'Coucou',
            'steps': steps or [{'op': 'drive', 'left': 20, 'right': 20, 'ms': 500},
                               {'op': 'drive', 'left': -20, 'right': 20, 'ms': 500},
                               {'op': 'search_face', 'ms': 8000},
                               {'op': 'speech', 'text': 'Coucou ça va ?'}]}
