"""Independently authored face/light sequences and synthesized signals.

No original data, extracted keyframes, recorded voices or vendor renderer are
used here. ``rea:bonjour`` and ``rea:curieux`` draw two rectangles.
``rea:reveil`` and ``rea:sommeil`` follow the *structure* of the original
transitions (heavy lids and a dropping head, a start, a yawn; a flicker, a
look around, a stretch) with our own timings, angles and eye shapes, drawn by
PyCozmo's independent procedural-face renderer, and synthesized sounds.
They may move the head and lift; no sequence ever sends a tread command.

The birth stories (``rea:naissance_*``) and the slow wake of a reunion (``rea:reveil_lent``) are lifecycle
transitions only: they are not listed among the animations a program or the studio can play.
"""
import math
import struct

from .audio import ROBOT_SAMPLE_RATE


ANIMATIONS = {'rea:bonjour': 'Bonjour · yeux et lumières',
              'rea:curieux': 'Regard curieux · yeux et lumières',
              'rea:reveil': 'Réveil · visage, tête et son',
              'rea:sommeil': 'Endormissement · visage, tête et son',
              'rea:sursaut': 'Sursaut puis regard curieux · visage, bras et son',
              'rea:joie': 'Joie · visage, bras et son',
              'rea:joie_forte': 'Grande joie · visage, bras et son',
              'rea:ravi': 'Ravi de te voir · visage, bras et son',
              'rea:timide': 'Regard timide · visage et son',
              'rea:etude': 'Regard attentif · visage et son'}
# Stable story IDs, also kept in the completed birth event. They are not studio animations.
BIRTH_VARIANTS = {
    'yeux': ('rea:naissance_yeux', 'Un œil réveille l’autre'),
    'etincelle': ('rea:naissance_etincelle', 'La petite étincelle'),
    'voix': ('rea:naissance_voix', 'Il découvre sa voix'),
    'explorateur': ('rea:naissance_explorateur', 'Le petit explorateur prudent'),
}
# Lifecycle transitions built the same way, played only by RobotSession.
LIFECYCLE = {'rea:naissance': 'Naissance · visage, tête, bras et son',
             'rea:reveil_lent': 'Réveil lent · visage, tête et son',
             **{name: label for name, label in BIRTH_VARIANTS.values()}}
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


def animation(name, still=False):
    """Return a fresh PyCozmo clip; wake/sleep use the expressive versions below.
    ``still`` leaves out head and lift moves (face, lights and sound only)."""
    from pycozmo.anim import PreprocessedClip
    from pycozmo.image_encoder import ImageEncoder
    from pycozmo.protocol_encoder import AnimBackpackLights, DisplayImage
    if name not in ANIMATIONS:
        raise ValueError('Animation inconnue.')
    if name in EXPRESSIVE:
        return expressive(name, still=still)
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

def eye(lid=0.0, lower=0.0, droop=0.0, look=0.0, height=1.0, width=1.0, side=1):
    """One eye: lid/lower in 0..1 cover the eye from above/below; droop tilts the lid."""
    return [look * 12, 0.0, width, height, 0.0,
            .5, .5, .5, .5, .5, .5, .5, .5,
            lid, droop * side, .2 * lid, lower, 0.0, .3 * lower]


def face_params(shift_x=0.0, shift_y=0.0, left=None, right=None, **kwargs):
    """Both eyes; shift_x/shift_y move the whole face right/down (PyCozmo face units) to glance away."""
    return [shift_x, shift_y, 1.0, 1.0, 0.0] + eye(side=1, **(kwargs | (left or {}))) \
        + eye(side=-1, **(kwargs | (right or {})))


def procedural_image(dark=False, sparks=None, offset_y=0, hide_left=False, hide_right=False, **kwargs):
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
    rendered = np.array(ProceduralFace(face_params(**kwargs)).render())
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


def _slow_wake_script():
    """The wake after a long absence: heavier lids that flicker twice, then the usual wake, slower."""
    slow = 1.6
    faces, head, lift, sounds, lights = _wake_script()
    lead = 1400
    faces = [(0, {'lid': .97, 'lower': .05, 'height': .8}), (500, {'lid': .75}),
             (700, {'lid': .97, 'lower': .05, 'height': .8}), (1100, {'lid': .8}),
             (1250, {'lid': .97, 'lower': .05, 'height': .8})] + \
        [(lead + round(at * slow), shape) for at, shape in faces[1:]]
    head = [(lead + round(at * slow), round(duration * slow), degrees) for at, duration, degrees in head]
    lift = [(lead + round(at * slow), round(duration * slow), mm) for at, duration, mm in lift]
    sounds = [(lead + round(at * slow), samples) for at, samples in sounds]
    lights = [(0, 1)] + [(lead + round(at * slow), level) for at, level in lights[1:]]
    return faces, head, lift, sounds, lights


def _birth_script():
    """One eye wakes the other, then they discover the lift together. Also the legacy birth alias."""
    closed = {'lid': .97, 'lower': .05, 'height': .8}
    alone = lambda **shape: dict(shape, hide_right=True)
    faces = [(0, {'dark': True}), (600, alone(lid=.8)), (1200, alone(lid=.35)), (1900, alone()),
             (2600, alone(look=.75)), (3400, alone(**closed)), (3600, alone(look=.75)),
             (4700, {'look': .7, 'right': closed}),
             (5300, {'look': .7, 'right': {'lid': .7, 'height': .65}}),
             (5900, {'look': .7, 'right': closed}), (6500, {'look': .85, 'height': 1.2, 'right': closed}),
             (7500, {'left': closed, 'right': closed}),
             (7700, {'look': .8, 'right': closed}), (8100, {'left': closed, 'right': closed}),
             (8300, {'look': .8, 'right': closed}),
             (8700, {'left': {'height': .7}, 'right': {'height': 1.4, 'width': 1.1}}),
             (9400, {'height': 1.15}), (10400, {'left': closed}), (10600, {'right': closed}),
             (10800, {}), (11800, {'look': -.3}), (12500, {'look': .3}),
             (13400, {'lower': .4}), (14400, {'height': .9}), (15200, {'height': 1.25}),
             (16400, {}), (17500, {'lower': .45}), (18000, {'left': closed}), (18200, {}), (19000, {})]
    head = [(2600, 600, 6), (8700, 450, 18), (9800, 700, 8),
            (14400, 900, -10), (16400, 900, 8)]
    lift = [(14600, 900, 48), (15800, 900, 32)]
    sounds = [(2600, tone(360, 490, 180, level=1800, seed=31)),
              (6500, tone(460, 640, 240, seed=32)), (8700, tone(1050, 720, 150, seed=33)),
              (15200, tone(480, 760, 260, level=2000, seed=34)),
              (17500, tone(720, 980, 180, seed=35)), (17800, tone(850, 1120, 160, seed=36))]
    lights = [(0, 0), (2600, 1), (8700, 3), (14400, 1), (17500, 3), (19000, 0)]
    return faces, head, lift, sounds, lights


def _birth_spark_script():
    """A wandering spark becomes two points, then two eyes; they discover their body."""
    dot = lambda x, y, r=1: {'sparks': ((x, y, r),)}
    pair = lambda r: {'sparks': ((43, 16, r), (85, 16, r))}
    faces = [(0, {'dark': True}), (650, dot(60, 18, 0)), (1000, {'dark': True}),
             (1500, dot(60, 18)), (2100, dot(48, 12)), (2650, dot(77, 20)),
             (3200, dot(92, 10)), (3800, dot(68, 16)), (4300, dot(64, 16, 2)),
             (4900, {'sparks': ((57, 16, 1), (71, 16, 1))}),
             (5500, pair(1)), (6100, pair(2)), (6700, pair(3)),
             (7300, {'height': .2, 'width': .3}), (8000, {'height': .45, 'width': .6}),
             (8800, {'height': .8, 'width': .85}), (9600, {}),
             (10600, {'height': 1.2}), (11700, {'look': -.7}), (12500, {'look': .7}),
             (13300, {}), (14100, {'height': .9}), (15100, {'height': 1.2}),
             (16600, {}), (17800, {'lower': .4}), (18800, {'lid': .9}),
             (19000, {'lower': .45}), (20500, {})]
    head = [(9800, 1200, 15), (11700, 650, 10), (14100, 900, -10), (16600, 1100, 8)]
    lift = [(14300, 1000, 46), (15700, 900, 32)]
    sounds = [(1500, tone(680, 700, 100, level=1100, seed=41)),
              (3200, tone(820, 760, 140, level=1300, seed=42)),
              (5500, tone(400, 620, 350, level=1800, seed=43)),
              (8000, tone(380, 750, 600, level=2000, vibrato=.025, seed=44)),
              (15100, tone(520, 760, 260, seed=45)),
              (19000, tone(780, 1040, 250, vibrato=.025, seed=46))]
    lights = [(0, 0), (5500, 1), (9600, 2), (19000, 3), (20500, 0)]
    return faces, head, lift, sounds, lights


def _birth_voice_script():
    """An accidental chirp, a surprised silence, experiments, then a proud three-note signature."""
    closed = {'lid': .97, 'lower': .05, 'height': .8}
    faces = [(0, {'dark': True}), (700, closed), (1400, {'lid': .4}), (2200, {}),
             (3000, {'height': 1.35}), (4100, {'look': -.65}), (4900, {'look': .65}),
             (5700, {}), (6500, {'height': 1.2}), (7200, {'height': .75, 'width': 1.05}),
             (8200, {'height': 1.25, 'width': .9}), (9300, {'height': .8, 'droop': -10}),
             (10400, {'lower': .3}), (11200, {'height': 1.1}), (11500, {'lower': .45}),
             (11800, {'height': 1.15}), (13000, {'lower': .45}), (14500, {'height': 1.35}),
             (15200, {'look': -.25, 'droop': 8}), (16200, {'look': .25}),
             (17400, {'lower': .45}), (19000, {})]
    head = [(2800, 400, 15), (4100, 600, 10), (7200, 700, 2), (8200, 650, 14),
            (10400, 800, 8), (14500, 450, 16), (16000, 750, 8)]
    lift = [(13700, 600, 48), (14600, 650, 32)]
    sounds = [(2800, tone(640, 660, 85, level=1800, seed=51)),
              (6400, tone(640, 680, 140, level=2000, seed=52)),
              (7200, tone(360, 270, 380, vibrato=.03, seed=53)),
              (8200, tone(900, 1200, 240, seed=54)), (9300, tone(410, 300, 280, noise=.08, seed=55)),
              (11200, tone(660, 660, 150, seed=56)), (11500, tone(830, 830, 150, seed=57)),
              (11800, tone(990, 1100, 280, seed=58)),
              (14500, tone(1150, 780, 120, level=2000, seed=59)),
              (17400, tone(660, 660, 130, seed=60)), (17700, tone(830, 830, 130, seed=61)),
              (18000, tone(990, 1100, 260, seed=62))]
    lights = [(0, 0), (2800, 1), (6400, 2), (11200, 3), (14500, 1), (17400, 3), (19000, 0)]
    return faces, head, lift, sounds, lights


def _birth_explorer_script():
    """Eyes peek over the bottom of the screen, retreat, dare to look, then lose and find the lift."""
    peek = lambda y, **shape: dict(shape, offset_y=y)
    faces = [(0, {'dark': True}), (800, peek(15, height=.65)), (1400, peek(12, height=.7, look=-.4)),
             (2100, peek(12, height=.7, look=.4)), (2700, {'dark': True}),
             (3600, peek(14, height=.7)), (4300, peek(8, height=.85)), (5200, peek(3)),
             (6000, {}), (6900, {'look': -.8}), (8000, {'look': .8}), (9100, {}),
             (10100, {'height': 1.15}), (11200, {'height': .85}), (12200, {'height': 1.3}),
             (13200, {'look': -.8}), (14100, {'look': .8}), (15100, {'height': 1.15}),
             (16400, {'lower': .45}), (17300, {'lid': .9}), (17500, {'lower': .4}), (19000, {})]
    head = [(4300, 1000, -10), (5400, 1100, 12), (9100, 650, -12),
            (12200, 600, 6), (15100, 700, -8), (16400, 900, 8)]
    lift = [(10300, 900, 43), (11600, 800, 32), (14300, 700, 48), (15400, 850, 32)]
    sounds = [(3600, tone(330, 460, 200, level=1600, seed=71)),
              (6900, tone(520, 650, 160, level=1700, seed=72)),
              (10300, tone(430, 650, 240, seed=73)), (12200, tone(850, 1100, 160, seed=74)),
              (15100, tone(560, 820, 220, seed=75)), (16400, tone(760, 1050, 240, seed=76))]
    lights = [(0, 0), (3600, 1), (6000, 2), (12200, 3), (13200, 1), (16400, 3), (19000, 0)]
    return faces, head, lift, sounds, lights


def _startle_script():
    """The very first face: a start (wide eyes, a jolt of the lift, a squeak), then a long curious stare."""
    wide = {'height': 1.35, 'width': 1.05}
    faces = [(0, {}), (100, wide), (700, {'height': 1.2}), (1300, {'height': 1.2, 'look': .15}),
             (1900, {'height': 1.2, 'look': -.15}), (2500, {'height': 1.2}), (2900, {'lid': .9, 'height': 1.1}),
             (3050, {'height': 1.2}), (3400, {'height': 1.15, 'droop': 8}), (4300, {'height': 1.1}), (4700, {})]
    head = []
    lift = [(100, 120, 44), (400, 350, 32)]
    sounds = [(100, tone(900, 1350, 120, seed=13)), (3400, tone(480, 760, 320, level=2200, seed=14))]
    lights = [(0, 3), (700, 1), (4700, 0)]
    return faces, head, lift, sounds, lights


def _joy_script(strong=False):
    """Marked joy: happy squinting eyes, the lift bouncing, rising chirps; stronger for someone known."""
    happy = {'lower': .45, 'height': 1.2 if strong else 1.1}
    bounces = 3 if strong else 2
    top = 70 if strong else 55
    faces, lift, sounds = [(0, happy)], [], []
    for i in range(bounces):
        at = 150 + i * 520
        lift += [(at, 220, top), (at + 260, 220, 34)]
        faces += [(at, dict(happy, look=-.25 if i % 2 else .25)), (at + 260, happy)]
        sounds.append((at, tone(620 + 120 * i, 900 + 150 * i, 150, seed=15 + i)))
    end = 150 + bounces * 520
    faces += [(end + 300, {'lower': .35}), (end + 900, {'lower': .45}), (end + 1500, {})]
    sounds.append((end + 200, tone(800, 1300 if strong else 1150, 240, vibrato=.03, seed=20)))
    lights = [(0, 3), (end + 1500, 0)]
    return faces, [], lift, sounds, lights


def _delighted_script():
    """Someone it knows (B1): the eyes widen, then a happy squint, one small bounce of the lift and a chirp."""
    wide = {'height': 1.3, 'width': 1.05}
    happy = {'lower': .45, 'height': 1.1}
    faces = [(0, {}), (120, wide), (600, wide), (750, happy), (1100, dict(happy, look=.2)),
             (1450, dict(happy, look=-.2)), (1800, happy), (2300, {})]
    lift = [(750, 220, 48), (1000, 260, 32)]
    sounds = [(120, tone(560, 980, 180, seed=21)), (750, tone(760, 1150, 200, vibrato=.03, seed=22))]
    lights = [(0, 2), (750, 3), (2300, 0)]
    return faces, [], lift, sounds, lights


def _shy_script():
    """A face it does not know (B2): it looks from under heavy lids, glances down and away, then back, twice.
    Eyes only: the head and the body stay where they are."""
    shy = {'lid': .4, 'height': .9, 'width': .9}
    away = lambda side: dict(shy, shift_x=36 * side, shift_y=24, lid=.5)
    faces = [(0, {}), (200, shy), (450, away(-1)), (1000, away(-1)),
             (1300, dict(shy, shift_y=-8)), (1800, dict(shy, shift_y=-8)),                  # a peek at the person
             (2050, away(1)), (2550, away(1)),
             (2850, dict(shy, lid=.3)), (3300, {'lid': .25, 'height': .95}), (3600, {})]
    sounds = [(450, tone(420, 330, 260, level=1500, vibrato=.03, seed=23))]
    lights = [(0, 1), (3600, 0)]
    return faces, [], [], sounds, lights


def _study_script():
    """Learning a face (B3): wide, attentive eyes that scan the face, a blink, a little thinking tone.
    RobotSession adds small head movements around the current angle while it takes the samples."""
    keen = {'height': 1.2, 'width': 1.05, 'lower': .15}
    faces = [(0, {}), (150, keen), (600, dict(keen, shift_x=10, shift_y=-6)),
             (1000, dict(keen, shift_x=-10, shift_y=-6)),
             (1400, dict(keen, shift_y=6)), (1700, dict(keen, lid=.9)), (1820, keen),
             (2200, dict(keen, look=.1)), (2600, dict(keen, look=-.1)), (3000, keen)]
    sounds = [(150, tone(380, 520, 260, level=1600, seed=24)), (2200, tone(460, 560, 200, level=1400, seed=25))]
    lights = [(0, 2), (3000, 0)]
    return faces, [], [], sounds, lights


EXPRESSIVE = {'rea:reveil': _wake_script, 'rea:sommeil': _sleep_script, 'rea:sursaut': _startle_script,
              'rea:joie': _joy_script, 'rea:joie_forte': lambda: _joy_script(strong=True),
              'rea:naissance': _birth_script, 'rea:reveil_lent': _slow_wake_script,
              'rea:ravi': _delighted_script, 'rea:timide': _shy_script, 'rea:etude': _study_script,
              'rea:naissance_yeux': _birth_script, 'rea:naissance_etincelle': _birth_spark_script,
              'rea:naissance_voix': _birth_voice_script, 'rea:naissance_explorateur': _birth_explorer_script}


def expressive(name, still=False):
    """Build the clip on PyCozmo's 33 ms grid: face, head, lift, lights and sound.
    ``still`` leaves out head and lift moves."""
    from pycozmo.anim import PreprocessedClip
    from pycozmo.image_encoder import ImageEncoder
    from pycozmo.protocol_encoder import AnimBackpackLights, AnimHead, AnimLift, DisplayImage
    from .original_media import add_audio, on_grid
    faces, head, lift, sounds, lights = EXPRESSIVE[name]()
    if still:
        head, lift = [], []
    keyframes = {}
    for at, shape in faces:
        image = bytes(ImageEncoder(procedural_image(**shape)).encode())
        keyframes.setdefault(at, []).append(DisplayImage(image=image))
    for at, duration, degrees in head:
        keyframes.setdefault(at, []).append(AnimHead(duration_ms=duration, angle_deg=degrees))
    for at, duration, mm in lift:
        keyframes.setdefault(at, []).append(AnimLift(duration_ms=duration, height_mm=mm))
    for at, level in lights:
        keyframes.setdefault(at, []).append(AnimBackpackLights(colors=(level,) * 5))
    grid = on_grid(keyframes)
    for at, samples in sounds:
        add_audio(grid, at, packets_from(samples))
    return PreprocessedClip(grid)


def expressive_ms(name):
    """How long an expressive clip lasts, from its last face (for the catalog)."""
    return max(at for at, _ in EXPRESSIVE[name]()[0])
