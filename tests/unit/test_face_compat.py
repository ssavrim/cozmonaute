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
        from pycozmo import anim, anim_encoder
        media = MediaLibrary(Path(__file__).resolve().parents[2] / 'resources')
        media.animation_names()
        meta = media.animations.get('anim_bored_02')
        if meta is None or not Path(meta.fspec).exists():
            self.skipTest('Original animation assets are unavailable')
        install()
        clips = anim_encoder.AnimClips.from_fb_file(meta.fspec)
        clip = next(c for c in clips.clips if c.name == 'anim_bored_02')
        self.assertTrue(anim.PreprocessedClip.from_anim_clip(clip).keyframes)


if __name__ == '__main__':
    unittest.main()
