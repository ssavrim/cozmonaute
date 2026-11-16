import unittest

from pycozmo import lights
from cozmonaute.cube_lights import COLORS, cube_blink_state, cube_light_state, white_balance


class CubeLightTests(unittest.TestCase):
    def test_engine_white_balance_scales_green_and_blue_only(self):
        # CubeLightComponent::WhiteBalanceColor: red kept, green/blue × 0.6.
        self.assertEqual(white_balance((255, 255, 255)), (255, 153, 153))
        self.assertEqual(white_balance((255, 0, 0)), (255, 0, 0))

    def test_white_is_no_longer_sent_at_full_power(self):
        # Hardware 2026-11-12: raw 0x7fff white showed red and yellow on a cube.
        state = cube_light_state('white')
        self.assertNotEqual(state.on_color, lights.white_light.on_color)
        rgb = lights.Color.from_int16(state.on_color).int_color
        self.assertEqual(((rgb >> 24) & 0xff, (rgb >> 16) & 0xff, (rgb >> 8) & 0xff), (255, 148, 148))
        self.assertEqual(state.on_color, state.off_color)

    def test_every_console_colour_encodes_and_unknown_is_rejected(self):
        self.assertEqual(cube_light_state('off').on_color, 0)
        self.assertEqual(cube_light_state('red').on_color, lights.red_light.on_color)
        for name in COLORS:
            cube_light_state(name)
        with self.assertRaises(KeyError):
            cube_light_state('purple')


class BlinkTests(unittest.TestCase):
    def test_blink_alternates_colour_and_dark_and_uses_white_when_off(self):
        state = cube_blink_state('green')
        self.assertEqual((state.on_color, state.off_color), (cube_light_state('green').on_color, 0))
        self.assertGreater(state.on_frames, 0)
        self.assertEqual(state.on_frames, state.off_frames)
        self.assertEqual(cube_blink_state('off').on_color, cube_light_state('white').on_color)


if __name__ == '__main__':
    unittest.main()
