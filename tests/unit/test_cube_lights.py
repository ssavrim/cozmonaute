import unittest

from pycozmo import lights as pycozmo_lights
from cozmonaute.pycozmo_ext import lights
from cozmonaute.cube_lights import COLORS, cube_blink_state, cube_light_state


class CubeLightTests(unittest.TestCase):
    def test_white_balance_is_applied(self):
        # Red kept, green and blue x 0.6 (validated on three cubes once the gamma is sent).
        white = lights.encode_color((255, 255, 255, 255), balance=True)
        self.assertEqual(cube_light_state('white').on_color, white)
        self.assertNotEqual(white, pycozmo_lights.white_light.on_color)

    def test_white_is_no_longer_sent_at_full_power(self):
        state = cube_light_state('white')
        self.assertNotEqual(state.on_color, pycozmo_lights.white_light.on_color)
        self.assertEqual(state.on_color, state.off_color)

    def test_every_console_colour_encodes_and_unknown_is_rejected(self):
        self.assertEqual(cube_light_state('off').on_color, 0)
        self.assertEqual(cube_light_state('red').on_color, lights.encode_color((255, 0, 0, 255)))
        for name in COLORS:
            cube_light_state(name)
        with self.assertRaises(KeyError):
            cube_light_state('purple')

    def test_solid_state_has_the_same_colour_on_and_off(self):
        for name in COLORS:
            state = cube_light_state(name)
            self.assertEqual(state.on_color, state.off_color, name)


class BlinkTests(unittest.TestCase):
    def test_blink_alternates_colour_and_dark_and_uses_white_when_off(self):
        state = cube_blink_state('green')
        self.assertEqual((state.on_color, state.off_color), (cube_light_state('green').on_color, 0))
        self.assertGreater(state.on_frames, 0)
        self.assertEqual(state.on_frames, state.off_frames)
        self.assertEqual(cube_blink_state('off').on_color, cube_light_state('white').on_color)


if __name__ == '__main__':
    unittest.main()
