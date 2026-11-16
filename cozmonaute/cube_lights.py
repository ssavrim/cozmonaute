"""Cube LED colours with a white-balance correction.

Red is kept and green and blue are multiplied by 0.6 before the 16-bit
encoding. Without it a full white (31, 31, 31) was seen on the cubes as
red and yellow (hardware 2026-11-12); the cube coin cell is a likely cause.
The backpack LEDs are not affected by this correction.
"""
from pycozmo import lights
from pycozmo.protocol_encoder import LightState

WHITE_BALANCE_GREEN = WHITE_BALANCE_BLUE = 0.6
COLORS = {'red': (255, 0, 0), 'green': (0, 255, 0), 'blue': (0, 0, 255),
          'white': (255, 255, 255), 'off': (0, 0, 0)}


def white_balance(rgb):
    r, g, b = rgb
    return r, int(g * WHITE_BALANCE_GREEN), int(b * WHITE_BALANCE_BLUE)


def cube_light_state(color):
    """LightState for one cube LED; raises KeyError for an unknown colour name."""
    value = lights.Color(rgb=white_balance(COLORS[color])).to_int16()
    return LightState(on_color=value, off_color=value)


BLINK_FRAMES = 8           # on and off durations, in cube light frames


def cube_blink_state(color):
    """Blinking LightState in ``color`` (white when the cube is off)."""
    value = lights.Color(rgb=white_balance(COLORS['white' if color == 'off' else color])).to_int16()
    return LightState(on_color=value, off_color=0, on_frames=BLINK_FRAMES, off_frames=BLINK_FRAMES)
