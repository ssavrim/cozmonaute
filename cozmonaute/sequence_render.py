"""Generic face rendering and tone synthesis; no sequence choreography."""
import math
import struct
from .audio import ROBOT_SAMPLE_RATE


def face_image(openness=1.0, offset=0):
    from PIL import Image, ImageDraw
    image = Image.new('1', (128, 32))
    draw = ImageDraw.Draw(image)
    height = max(1, round(18 * openness))
    top = (32 - height) // 2
    for center in (43, 85):
        draw.rectangle((center - 9 + offset, top, center + 9 + offset, top + height - 1), fill=1)
    return image

def eye(lid=0.0, lower=0.0, droop=0.0, look=0.0, height=1.0, width=1.0, side=1):
    """One eye: lid/lower in 0..1 cover the eye from above/below; droop tilts the lid."""
    return [look * 12, 0.0, width, height, 0.0,
            .5, .5, .5, .5, .5, .5, .5, .5,
            lid, droop * side, .2 * lid, lower, 0.0, .3 * lower]

def face_params(shift_x=0.0, shift_y=0.0, left=None, right=None, **kwargs):
    """Both eyes; shift_x/shift_y move the whole face right/down (PyCozmo face units) to glance away."""
    return [shift_x, shift_y, 1.0, 1.0, 0.0] + eye(side=1, **(kwargs | (left or {}))) \
        + eye(side=-1, **(kwargs | (right or {})))

def procedural_image(dark=False, sparks=None, offset_y=0, hide_left=False, hide_right=False,
                     parameters=None, **kwargs):
    import numpy as np
    from PIL import Image, ImageDraw
    from pycozmo.procedural_face import ProceduralFace
    if dark:
        return Image.new('1', (128, 32))                                 # screen off
    if sparks is not None:
        image = Image.new('1', (128, 32))
        draw = ImageDraw.Draw(image)
        for x, y, radius in sparks:
            if radius == 0:
                draw.point((x, y), fill=1)
            else:
                draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=1)
        return image
    rendered = np.array(ProceduralFace(parameters if parameters is not None else face_params(**kwargs)).render())
    # The display takes 128x32: keep even lines as PyCozmo's clip renderer does.
    image = Image.fromarray(rendered[::2])
    if hide_left or hide_right:
        draw = ImageDraw.Draw(image)
        if hide_left:
            draw.rectangle((0, 0, 63, 31), fill=0)
        if hide_right:
            draw.rectangle((64, 0, 127, 31), fill=0)
    if offset_y:
        shifted = Image.new(image.mode, image.size)
        shifted.paste(image, (0, offset_y))
        image = shifted
    return image

def tone(start_hz, end_hz, ms, *, level=2600, vibrato=0.0, noise=0.0, seed=1):
    """A gliding tone with soft edges; optional vibrato and breathy noise."""
    import random
    rate = ROBOT_SAMPLE_RATE
    count = int(rate * ms / 1000)
    rng = random.Random(seed)
    phase, out = 0.0, []
    for i in range(count):
        t = i / count
        freq = start_hz + (end_hz - start_hz) * t
        freq *= 1 + vibrato * math.sin(2 * math.pi * 6 * i / rate)
        phase += 2 * math.pi * freq / rate
        envelope = min(1.0, i / 330, (count - 1 - i) / 660)
        value = (1 - noise) * math.sin(phase) + noise * (rng.random() * 2 - 1)
        out.append(round(level * envelope * value))
    return out

def packets_from(samples):
    from pycozmo.protocol_encoder import OutputAudio
    from .audio import FRAME_SAMPLES, encode_samples
    return [OutputAudio(samples=encode_samples(struct.pack('<{}h'.format(len(samples[i:i + FRAME_SAMPLES])),
                                                           *samples[i:i + FRAME_SAMPLES])))
            for i in range(0, len(samples), FRAME_SAMPLES)]
