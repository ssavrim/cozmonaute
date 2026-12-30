"""

Colors and periods of the cube LEDs, encoded as the original application does, and shades of the backpack side LEDs.

"""

import numpy as np

from pycozmo import protocol_encoder
from pycozmo.lights import (
    LED_ENC_BLUE, LED_ENC_GREEN, LED_ENC_GREEN_SHIFT, LED_ENC_IR, LED_ENC_RED, LED_ENC_RED_SHIFT, off_light)


#: Duration of a frame of the cube, in milliseconds.
FRAME_MS = 30
#: Period of the LEDs that never change.
SOLID_PERIOD = 0x7fffffff

RGBA = tuple[int, int, int, int]


def ms_to_frames(ms: int) -> int:
    """ Milliseconds to frames of the cube: rounded up, on 32 bits then kept on 8 bits; -1 gives 255. """
    if ms == -1:
        return 0xff
    return (((ms + FRAME_MS - 1) & 0xffffffff) // FRAME_MS) & 0xff


def offset_to_frames(ms: int) -> int:
    """ Same as ms_to_frames for the offset of a LED: signed, kept on 16 bits. """
    if ms == -1:
        return 0xff
    value = ms + FRAME_MS - 1
    frames = abs(value) // FRAME_MS * (1 if value >= 0 else -1)
    frames &= 0xffff
    return frames - 0x10000 if frames >= 0x8000 else frames


def white_balance(color: RGBA) -> RGBA:
    """ Green and blue are scaled down to 0.6 when the red value is not 0. """
    r, g, b, a = color
    if r > 0:
        inv = np.float32(0.003921569)
        scale = np.float32(0.6)
        full = np.float32(255.0)
        # np.multiply keeps float32 arithmetic, like the original application.
        g = int(np.multiply(np.multiply(np.multiply(np.float32(g), inv), scale), full))
        b = int(np.multiply(np.multiply(np.multiply(np.float32(b), inv), scale), full))
    return r, g, b, a


def encode_color(color: RGBA, balance: bool = False) -> int:
    """
    16-bit color of a LED, as the original application encodes it: 5 bits per channel (the value divided by 8) and
    bit 15 set when the alpha is not 0. The cube lights also go through the white balance (``balance``); the backpack
    lights do not.
    """
    r, g, b, a = white_balance(color) if balance else color
    value = ((r >> 3) << LED_ENC_RED_SHIFT) | ((g >> 3) << LED_ENC_GREEN_SHIFT) | (b >> 3)
    if a != 0:
        value |= LED_ENC_IR
    return value


def make_light_state(
        on_color: RGBA, off_color: RGBA, on_period_ms: int, off_period_ms: int,
        transition_on_ms: int = 0, transition_off_ms: int = 0, offset_ms: int = 0) -> protocol_encoder.LightState:
    """
    A LightState of a cube LED from colors and durations in milliseconds.

    A LED whose on period is 0 is solid in its off color (black when the off period is also 0), and a LED whose off
    period is 0 is solid in its on color; a solid LED gets both colors equal and the period SOLID_PERIOD.
    """
    if on_period_ms == 0:
        if off_period_ms == 0:
            on_color = off_color = (0, 0, 0, 0)
            off_period_ms = SOLID_PERIOD
        else:
            on_color = off_color
        on_period_ms = SOLID_PERIOD
    elif off_period_ms == 0:
        off_color = on_color
        off_period_ms = SOLID_PERIOD
    return protocol_encoder.LightState(
        on_color=encode_color(on_color, balance=True),
        off_color=encode_color(off_color, balance=True),
        on_frames=ms_to_frames(on_period_ms),
        off_frames=ms_to_frames(off_period_ms),
        transition_on_frames=ms_to_frames(transition_on_ms),
        transition_off_frames=ms_to_frames(transition_off_ms),
        offset=offset_to_frames(offset_ms))


def is_white_shade(color: int) -> bool:
    """ Whether a 16-bit LED color is white or grey: the three channels are equal, give or take two steps. """
    r = (color & LED_ENC_RED) >> LED_ENC_RED_SHIFT
    g = (color & LED_ENC_GREEN) >> LED_ENC_GREEN_SHIFT
    b = (color & LED_ENC_BLUE)
    return max(r, g, b) > 0 and max(r, g, b) - min(r, g, b) <= 2


def side_light(light: protocol_encoder.LightState) -> protocol_encoder.LightState:
    """
    The light for the left and right LEDs of the backpack, which are red only: off when the light is a shade of
    white (they would show red next to a white line), the light itself otherwise.
    """
    if is_white_shade(light.on_color) or is_white_shade(light.off_color):
        return off_light
    return light
