"""Test helpers shared by several test files (first written for test_media)."""
from pathlib import Path
from cozmonaute.media import MediaLibrary


def fake_library(root, creations):
    """MediaLibrary whose local catalog is a fake (no real resources)."""
    import numpy as np
    from pycozmo import anim_encoder as enc
    from cozmonaute.original_media import OriginalCatalog

    class Fake(OriginalCatalog):
        def clip_names(self):
            return ('src',)

        def has(self, name):
            return name == 'src'

        def load(self, name):
            if name != 'src':
                raise ValueError('Unknown animation.')
            return enc.AnimClip('src', [enc.AnimHeadAngle(0, 100, 10, 0), enc.AnimHeadAngle(400, 100, -5, 0)])

        def media(self):
            return {'7': ('fixture', Path(root) / 'x.wem')}

        def event_ids(self):
            return {'Play__Fixture': 1234}

        def event_pcm(self, event_id):
            if event_id != 1234:
                raise ValueError('No media for this event.')
            return np.full(1500, 1000, dtype=np.int16)

    library = MediaLibrary(root, creations)
    library._originals = Fake(root, lambda path: np.full(1500, 1000, dtype=np.int16))
    return library

SOUND = {'version': 1, 'kind': 'sound', 'name': 'hello', 'variants': [{'media': '7', 'volume': 0.5}]}

ANIMATION = {'version': 1, 'kind': 'animation', 'name': 'combo', 'label': 'Combo', 'parts': [
    {'clip': 'src', 'tracks': ['head']}, {'sound': 'hello', 'at_ms': 100}, {'sound': 'evt', 'at_ms': 300}]}
