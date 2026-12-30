"""Cube LED colours, encoded like the original application.

The white balance of the cubes (red kept, green and blue × 0.6) and the 5-bit encoding are done by
``pycozmo_ext.lights.make_light_state``, and the gamma of the LEDs is sent by ``ProtocolClient.set_cube_lights``; without the gamma
a full white showed as red and yellow on the cubes (hardware 2026-11-12). The backpack LEDs are not affected.
"""
from .pycozmo_ext import lights

COLORS = {'red': (255, 0, 0), 'green': (0, 255, 0), 'blue': (0, 0, 255),
          'white': (255, 255, 255), 'off': (0, 0, 0)}

BLINK_MS = 240             # on and off durations of a blink
SOLID_MS = 1000            # on period of a solid colour (its off period is 0)


def _rgba(color):
    r, g, b = COLORS[color]
    return r, g, b, 255 if color != 'off' else 0


def cube_light_state(color):
    """LightState for one cube LED; raises KeyError for an unknown colour name."""
    return lights.make_light_state(_rgba(color), (0, 0, 0, 0), SOLID_MS, 0)


def cube_blink_state(color):
    """Blinking LightState in ``color`` (white when the cube is off)."""
    return lights.make_light_state(_rgba('white' if color == 'off' else color), (0, 0, 0, 0), BLINK_MS, BLINK_MS)
