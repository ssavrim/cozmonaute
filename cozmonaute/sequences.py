"""Independently authored face/light sequences and synthesized signals.

No original data, extracted keyframes, recorded voices or vendor renderer are
used here. ``rea:bonjour`` and ``rea:curieux`` draw two rectangles.
``rea:reveil`` and ``rea:sommeil`` follow the *structure* of the original
transitions (heavy lids and a dropping head, a start, a yawn; a flicker, a
look around, a stretch) with our own timings, angles and eye shapes, drawn by
PyCozmo's independent procedural-face renderer, and synthesized sounds.
They may move the head and lift; no sequence ever sends a tread command.
"""
import math
import struct

from .audio import ROBOT_SAMPLE_RATE


ANIMATIONS = {'rea:bonjour': 'Bonjour · yeux et lumières',
              'rea:curieux': 'Regard curieux · yeux et lumières',
              'rea:reveil': 'Réveil · visage, tête et son',
              'rea:sommeil': 'Endormissement · visage, tête et son'}
SOUNDS = {'rea:bonjour': 'Signal · Bonjour', 'rea:reveil': 'Signal · Réveil',
          'rea:sommeil': 'Signal · Sommeil'}


def face_image(openness=1.0, offset=0):
    from PIL import Image, ImageDraw
    image = Image.new('1', (128, 32))
    draw = ImageDraw.Draw(image)
    height = max(1, round(18 * openness))
    top = (32 - height) // 2
    for center in (43, 85):
        draw.rectangle((center - 9 + offset, top, center + 9 + offset, top + height - 1), fill=1)
    return image


def animation(name):
    """Return a fresh PyCozmo clip; wake/sleep use the expressive versions below."""
    from pycozmo.anim import PreprocessedClip
    from pycozmo.image_encoder import ImageEncoder
    from pycozmo.protocol_encoder import AnimBackpackLights, DisplayImage
    if name not in ANIMATIONS:
        raise ValueError('Animation inconnue.')
    if name in EXPRESSIVE:
        return expressive(name)
    if name == 'rea:reveil':
        frames = [(0, .05, 0), (240, .3, 0), (480, .65, 0), (720, 1, 0), (1000, 1, 0)]
    elif name == 'rea:sommeil':
        frames = [(0, 1, 0), (300, .65, 0), (600, .3, 0), (900, .05, 0), (1200, .05, 0)]
    elif name == 'rea:bonjour':
        frames = [(0, 1, 0), (200, .05, 0), (320, 1, 0), (540, .05, 0), (660, 1, 0), (1000, 1, 0)]
    else:
        frames = [(0, 1, 0), (250, 1, -8), (650, 1, 8), (1050, 1, 0), (1300, 1, 0)]
    keyframes = {}
    for at, openness, offset in frames:
        packets = [DisplayImage(image=bytes(ImageEncoder(face_image(openness, offset)).encode()))]
        if at == 0 or at == frames[-1][0]:
            # A low-intensity blue signal, cleared at the end of every clip.
            color = 0 if at == frames[-1][0] else 3
            packets.append(AnimBackpackLights(colors=(color,) * 5))
        keyframes[at] = packets
    return PreprocessedClip(keyframes)


def sound(name):
    """Two quiet sine tones with short attack/release envelopes, encoded in memory."""
    from pycozmo.protocol_encoder import OutputAudio
    from .audio import FRAME_SAMPLES, encode_samples
    frequencies = {'rea:bonjour': (520, 780), 'rea:reveil': (440, 660),
                   'rea:sommeil': (660, 330)}
    if name not in frequencies:
        raise ValueError('Son inconnu.')
    rate, tone_samples, silence_samples = ROBOT_SAMPLE_RATE, 3347, 1116
    samples = []
    for frequency in frequencies[name]:
        for i in range(tone_samples):
            envelope = min(1.0, i / 220, (tone_samples - 1 - i) / 440)
            samples.append(round(2400 * envelope * math.sin(2 * math.pi * frequency * i / rate)))
        samples.extend([0] * silence_samples)
    packets = []
    for start in range(0, len(samples), FRAME_SAMPLES):
        chunk = samples[start:start + FRAME_SAMPLES]
        packets.append(OutputAudio(samples=encode_samples(struct.pack('<{}h'.format(len(chunk)), *chunk))))
    return packets


# --- Expressive wake and sleep ---------------------------------------------
# Eye parameters for PyCozmo's ProceduralFace: centre (2), scale (2), angle,
# 8 corner radii, upper lid (y, angle, bend), lower lid (y, angle, bend).

def eye(lid=0.0, lower=0.0, droop=0.0, look=0.0, height=1.0, side=1):
    """One eye: lid/lower in 0..1 cover the eye from above/below; droop tilts the lid."""
    return [look * 12, 0.0, 1.0, height, 0.0,
            .5, .5, .5, .5, .5, .5, .5, .5,
            lid, droop * side, .2 * lid, lower, 0.0, .3 * lower]


def face_params(**kwargs):
    return [0.0, 0.0, 1.0, 1.0, 0.0] + eye(side=1, **kwargs) + eye(side=-1, **kwargs)


def procedural_image(**kwargs):
    import numpy as np
    from PIL import Image
    from pycozmo.procedural_face import ProceduralFace
    rendered = np.array(ProceduralFace(face_params(**kwargs)).render())
    # The display takes 128x32: keep even lines as PyCozmo's clip renderer does.
    return Image.fromarray(rendered[::2])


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


def _sleep_script():
    faces = [(0, {}), (330, {'lid': .5}), (430, {}),                      # one slow blink
             (900, {'lid': .35, 'droop': -8}), (1500, {'lid': .55, 'droop': -12}),
             (2200, {'lid': .75, 'droop': -14}),
             (2600, {'lid': .1, 'height': 1.1}),                          # a little start
             (3000, {'lid': .6, 'droop': -12}), (3500, {'lid': .85, 'lower': .1, 'droop': -10}),
             (4000, {'lid': .95, 'lower': .05, 'height': .8}), (4600, {'lid': .97, 'lower': .05, 'height': .8})]
    head = [(1200, 255, -6), (1600, 255, -10), (2600, 200, -4), (3100, 255, -12), (3600, 255, -17)]
    lift = []
    sounds = [(1300, tone(330, 190, 900, vibrato=.04, noise=.15, seed=2)),  # yawn
              (3900, tone(110, 90, 650, level=1500, noise=.7, seed=3))]     # soft snore
    lights = [(0, 2), (2200, 1), (4600, 0)]
    return faces, head, lift, sounds, lights


def _wake_script():
    faces = [(0, {'lid': .97, 'lower': .05, 'height': .8}), (300, {'lid': .6}),
             (420, {'lid': .97, 'lower': .05, 'height': .8}),              # flicker
             (900, {'lid': .3}), (1100, {'height': 1.15}), (1300, {}),
             (1700, {'look': -.7}), (2100, {'look': .7}), (2500, {}),
             (2900, {'lower': .45}), (3300, {'lower': .45}), (3600, {})]   # happy squint
    head = [(900, 255, -8), (1150, 255, 4), (1400, 255, 10), (2500, 200, 6)]
    lift = [(2600, 200, 42), (2900, 250, 32)]                             # small stretch
    sounds = [(900, tone(260, 620, 420, vibrato=.03, seed=4)),
              (2900, tone(700, 900, 130, seed=5)), (3100, tone(800, 1050, 150, seed=6))]
    lights = [(0, 1), (1100, 3), (3600, 0)]
    return faces, head, lift, sounds, lights


EXPRESSIVE = {'rea:reveil': _wake_script, 'rea:sommeil': _sleep_script}


def expressive(name):
    """Build the clip on PyCozmo's 33 ms grid: face, head, lift, lights and sound."""
    from pycozmo.anim import PreprocessedClip
    from pycozmo.image_encoder import ImageEncoder
    from pycozmo.protocol_encoder import AnimBackpackLights, AnimHead, AnimLift, DisplayImage
    from .original_media import add_audio, on_grid
    faces, head, lift, sounds, lights = EXPRESSIVE[name]()
    keyframes = {}
    for at, shape in faces:
        image = bytes(ImageEncoder(procedural_image(**shape)).encode())
        keyframes.setdefault(at, []).append(DisplayImage(image=image))
    for at, duration, degrees in head:
        keyframes.setdefault(at, []).append(AnimHead(duration_ms=duration, variability_deg=0, angle_deg=degrees))
    for at, duration, mm in lift:
        keyframes.setdefault(at, []).append(AnimLift(duration_ms=duration, variability_mm=0, height_mm=mm))
    for at, level in lights:
        keyframes.setdefault(at, []).append(AnimBackpackLights(colors=(level,) * 5))
    grid = on_grid(keyframes)
    for at, samples in sounds:
        add_audio(grid, at, packets_from(samples))
    return PreprocessedClip(grid)
