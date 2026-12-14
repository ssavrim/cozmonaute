import base64
import io
import unittest

from cozmonaute.cube_symbols import GRID, SYMBOL_ROWS, SCALE, cube_symbol_png, cube_symbol_png_from_library


def catalog(pattern):
    """Synthetic catalog: one front-face variant per family, dark where pattern(row, col)."""
    points = [((c + .5) / GRID, (r + .5) / GRID) for r in range(GRID) for c in range(GRID)]
    variants, samples = [], []
    for index, family in enumerate('IJK'):
        variants.append({'variant': str(index * 2), 'name': f'MARKER_LIGHTCUBE{family}_FRONT',
                         'native_orientation_degrees': '90.0'})
        variants.append({'variant': str(index * 2 + 1), 'name': f'MARKER_LIGHTCUBE{family}_FRONT',
                         'native_orientation_degrees': '0.0'})
        for variant in (index * 2, index * 2 + 1):
            values = bytes(0 if pattern(int(y * GRID), int(x * GRID)) and variant % 2 else 255 for x, y in points)
            samples.append({'variant': str(variant), 'values_base64': base64.b64encode(values).decode()})
    return {'points_xy': points, 'variants': variants, 'samples': samples}


class CubeSymbolTests(unittest.TestCase):
    def test_upright_front_face_becomes_an_alpha_mask_without_the_code_bar(self):
        from PIL import Image
        data = cube_symbol_png(catalog(lambda r, c: c < 16), 2)
        image = Image.open(io.BytesIO(data))
        self.assertEqual((image.mode, image.size), ('RGBA', (GRID * SCALE, SYMBOL_ROWS * SCALE)))
        alpha = image.split()[3]
        self.assertGreater(alpha.getpixel((10, 10)), 200)        # dark half: opaque
        self.assertLess(alpha.getpixel((GRID * SCALE - 10, 10)), 30)   # light half: transparent

    def test_unknown_cube_or_missing_marker_is_refused(self):
        with self.assertRaises(ValueError):
            cube_symbol_png(catalog(lambda r, c: True), 4)
        with self.assertRaises(ValueError):
            cube_symbol_png({'variants': [], 'samples': [], 'points_xy': []}, 1)


def library(pattern):
    """A PyCozmo marker library with the front face of the cubes I, J, K (upright and turned by 90 degrees)."""
    import numpy as np
    from pycozmo.markers import MarkerLibrary, MarkerType
    centers = np.array([((c + .5) / GRID, (r + .5) / GRID) for c in range(GRID) for r in range(GRID)], dtype=np.float32)
    rows, labels, types, orientations = [], [], [], []
    for index, family in enumerate('IJK'):
        symbol = np.array([[0 if pattern(r, c) else 255 for c in range(GRID)] for r in range(GRID)], dtype=np.uint8)
        for turn in (1, 0):                         # the turned face comes first: it must be skipped
            rows.append(np.rot90(symbol, -turn).T.reshape(-1))
            labels.append(index * 2 + (1 - turn))
            types.append(int(MarkerType['LIGHTCUBE{}_FRONT'.format(family)]))
            orientations.append(90.0 * turn)
    return MarkerLibrary(
        probes=np.array(rows, dtype=np.uint8), labels=np.array(labels, dtype=np.int16),
        types=np.array([types[labels.index(i)] for i in range(len(rows))], dtype=np.int32),
        orientations=np.array([orientations[labels.index(i)] for i in range(len(rows))], dtype=np.float32),
        corner_orders=np.zeros((len(rows), 4), dtype=np.int32), centers_x=centers[:, 0], centers_y=centers[:, 1],
        offsets_x=np.zeros(1, dtype=np.float32), offsets_y=np.zeros(1, dtype=np.float32))


class LibrarySymbolTests(unittest.TestCase):
    def test_upright_front_face_from_the_library(self):
        from PIL import Image
        for cube in (1, 2, 3):
            data = cube_symbol_png_from_library(library(lambda r, c: c < 16), cube)
            image = Image.open(io.BytesIO(data))
            self.assertEqual((image.mode, image.size), ('RGBA', (GRID * SCALE, SYMBOL_ROWS * SCALE)))
            alpha = image.split()[3]
            self.assertGreater(alpha.getpixel((10, 10)), 200)              # dark half: opaque
            self.assertLess(alpha.getpixel((GRID * SCALE - 10, 10)), 30)   # light half: transparent

    def test_unknown_cube_is_refused(self):
        with self.assertRaises(ValueError):
            cube_symbol_png_from_library(library(lambda r, c: True), 4)


if __name__ == '__main__':
    unittest.main()
