"""Each light cube's symbol, drawn from the local marker catalog.

The catalog holds, for every marker face, 32 × 32 brightness samples taken on
a regular grid inside the marker. The front face of each cube family, in its
upright orientation, gives the symbol printed on the cube; the bottom rows
(the face code bar) are cut off. The result is a PNG mask: opaque where the
symbol is dark, transparent elsewhere, so the interface can colour it.

Families I, J and K are cubes 1, 2 and 3 (paperclip, lamp or heart, "ab"
over "T").
"""
import base64
import io

CUBE_FAMILIES = {1: 'I', 2: 'J', 3: 'K'}
GRID = 32
SYMBOL_ROWS = 26          # rows above the face code bar
SCALE = 4


def cube_symbol_png(catalog, cube):
    """PNG mask of cube ``cube`` (1, 2 or 3); ValueError if the catalog lacks it."""
    import numpy as np
    from PIL import Image
    family = CUBE_FAMILIES.get(cube)
    if family is None:
        raise ValueError('Cube inconnu.')
    name = f'MARKER_LIGHTCUBE{family}_FRONT'
    variants = sorted((v for v in catalog.get('variants', ()) if v.get('name') == name),
                      key=lambda v: abs(float(v.get('native_orientation_degrees', 0))))
    if not variants:
        raise ValueError('Symbole absent du catalogue.')
    wanted = str(variants[0]['variant'])
    sample = next((s for s in catalog.get('samples', ()) if str(s.get('variant')) == wanted), None)
    points = catalog.get('points_xy') or ()
    if sample is None or len(points) != GRID * GRID:
        raise ValueError('Symbole absent du catalogue.')
    values = np.frombuffer(base64.b64decode(sample['values_base64']), dtype=np.uint8)
    if values.size != GRID * GRID:
        raise ValueError('Symbole illisible.')
    pts = np.asarray(points, dtype=float)
    cols, rows = np.unique(pts[:, 0]), np.unique(pts[:, 1])
    if cols.size != GRID or rows.size != GRID:
        raise ValueError('Symbole illisible.')
    image = np.zeros((GRID, GRID), dtype=np.uint8)
    image[np.searchsorted(rows, pts[:, 1]), np.searchsorted(cols, pts[:, 0])] = values
    return _symbol_png(image)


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
    PNG mask of cube ``cube`` (1, 2 or 3) from the marker library of PyCozmo (``pycozmo.markers.MarkerLibrary``,
    prepared from the application by ``pycozmo_resources.py prepare``); ValueError if it lacks the symbol.
    The probes of a symbol are ordered with x changing slowest.
    """
    import numpy as np
    from pycozmo import markers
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
