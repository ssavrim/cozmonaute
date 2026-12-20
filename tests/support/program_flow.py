"""Helpers shared by the unit, integration and system parts of test_program_flow."""


def document(steps, variables=None):
    return {'format': 'cozmo-rea.program', 'version': 2, 'name': 'Branches',
            'variables': variables if variables is not None else {'compteur': 0}, 'steps': steps}

def branch(left, test='ge', right=1, yes=None, no=None):
    return {'op': 'if', 'condition': {'left': left, 'test': test, 'right': right},
            'then': yes or [], 'else': no or []}
