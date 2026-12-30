"""Each light cube's symbol, drawn from PyCozmo's marker library.

The library (``markers.npz``, which ``cozmonaute-resources prepare`` and Settings
installations extract from the APK) holds, for every marker face, 32 × 32
brightness probes on a regular grid inside the marker. The front face of each
cube family, in its upright orientation, gives the symbol printed on the cube;
the bottom rows (the face code bar) are cut off. The result is a PNG mask:
opaque where the symbol is dark, transparent elsewhere, so the interface can
colour it.

Families I, J and K are cubes 1, 2 and 3 (paperclip, lamp or heart, "ab"
over "T").
"""
import io

CUBE_FAMILIES = {1: 'I', 2: 'J', 3: 'K'}
GRID = 32
SYMBOL_ROWS = 26          # rows above the face code bar
SCALE = 4


def _symbol_png(image):
    """PNG mask of a 32 x 32 brightness image (row, column): dark ink opaque, the code bar cut off."""
    import numpy as np
    from PIL import Image
    symbol = image[:SYMBOL_ROWS]
    # Dark ink → opaque; a soft threshold keeps the anti-aliased edges.
    alpha = np.clip((200.0 - symbol.astype(float)) * (255.0 / 140.0), 0, 255).astype(np.uint8)
    rgba = np.zeros(symbol.shape + (4,), dtype=np.uint8)
    rgba[..., 3] = alpha
    out = Image.fromarray(rgba, 'RGBA').resize((GRID * SCALE, SYMBOL_ROWS * SCALE), Image.LANCZOS)
    buffer = io.BytesIO()
    out.save(buffer, format='PNG')
    return buffer.getvalue()


def cube_symbol_png_from_library(library, cube):
    """
    PNG mask of cube ``cube`` (1, 2 or 3) from the marker library of PyCozmo (``cozmonaute.pycozmo_ext.markers.MarkerLibrary``,
    prepared from the application by ``cozmonaute-resources prepare``); ValueError if it lacks the symbol.
    The probes of a symbol are ordered with x changing slowest.
    """
    import numpy as np
    from cozmonaute.pycozmo_ext import markers
    family = CUBE_FAMILIES.get(cube)
    if family is None:
        raise ValueError('Cube inconnu.')
    wanted = int(markers.MarkerType['LIGHTCUBE{}_FRONT'.format(family)])
    rows = [row for row, label in enumerate(library.labels)
            if int(library.types[label]) == wanted and float(library.orientations[label]) == 0.0]
    if not rows or library.probes.shape[1] != GRID * GRID:
        raise ValueError('Symbole absent du catalogue.')
    image = np.asarray(library.probes[rows[0]], dtype=np.uint8).reshape(GRID, GRID).T
    return _symbol_png(image)
