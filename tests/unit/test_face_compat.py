import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from cozmonaute.face_compat import _SafeDraw, install
from cozmonaute.media import MediaLibrary


class FaceCompatibilityTests(unittest.TestCase):
    def test_invalid_shapes_are_empty_and_valid_shapes_are_unchanged(self):
        for shape in ('rectangle', 'chord', 'pieslice'):
            with self.subTest(shape=shape):
                image = Image.new('1', (12, 12))
                actual = _SafeDraw(ImageDraw.Draw(image))
                args = () if shape == 'rectangle' else (0, 180)
                getattr(actual, shape)(((2, 8), (8, 2)), *args, fill=1)
                getattr(actual, shape)(((8, 2), (2, 8)), *args, fill=1)
                self.assertIsNone(image.getbbox())
                getattr(actual, shape)(((2, 2), (8, 8)), *args, fill=1)
                expected = Image.new('1', (12, 12))
                getattr(ImageDraw.Draw(expected), shape)(((2, 2), (8, 8)), *args, fill=1)
                self.assertEqual(image.tobytes(), expected.tobytes())

    def test_install_is_scoped_and_idempotent(self):
        from pycozmo import procedural_face
        original_draw = ImageDraw.Draw
        install()
        wrapped = procedural_face.ImageDraw
        install()
        self.assertIs(procedural_face.ImageDraw, wrapped)
        self.assertIs(ImageDraw.Draw, original_draw)

    def test_original_bored_animation_preprocesses(self):
        from pycozmo import anim
        catalog = MediaLibrary(Path(__file__).resolve().parents[2] / 'resources').originals()
        if not catalog.has('anim_bored_02'):
            self.skipTest('Original animation assets are unavailable')
        install()
        self.assertTrue(anim.PreprocessedClip.from_anim_clip(catalog.load('anim_bored_02')).keyframes)


if __name__ == '__main__':
    unittest.main()
