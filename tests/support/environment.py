"""Keep the tests away from the user's own resources.

Imported by the ``__init__`` of each test level. PyCozmo's directory (``PYCOZMO_DIR``: resources, Vorbis codebooks)
and the data directory (``XDG_DATA_HOME``: Cozmonaute's former resource location, creations, voices) point to an
empty temporary directory, so results are the same on a machine with or without ``~/.pycozmo`` or earlier
installations, and no test can move or delete them. Tests that need these directories set their own.
"""
import atexit
import os
import shutil
import tempfile


def isolate_user_directories():
    if os.environ.get('COZMONAUTE_TEST_HOME'):
        return
    root = tempfile.mkdtemp(prefix='cozmonaute-tests-')
    atexit.register(shutil.rmtree, root, ignore_errors=True)
    os.environ['COZMONAUTE_TEST_HOME'] = root
    os.environ['PYCOZMO_DIR'] = os.path.join(root, 'pycozmo')
    os.environ['XDG_DATA_HOME'] = os.path.join(root, 'data')
