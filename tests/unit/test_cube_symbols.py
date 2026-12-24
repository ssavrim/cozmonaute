import io
import unittest

from cozmonaute.cube_symbols import GRID, SYMBOL_ROWS, SCALE, cube_symbol_png_from_library
from support.cube_symbols import library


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
