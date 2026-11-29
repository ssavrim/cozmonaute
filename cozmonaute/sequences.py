"""Compile the packaged sequence catalogue into PyCozmo clips.

Choreography and labels live in resources/sequences/*.json. The reader keeps
our public IDs, lifecycle-only clips and the still mode used near edges.
"""
from functools import partial
import math

from .audio import ROBOT_SAMPLE_RATE
from .sequence_catalog import CATALOG
from .sequence_render import face_image, eye, face_params, procedural_image, tone, packets_from

ANIMATIONS = CATALOG.labels('animation')
SOUNDS = CATALOG.labels('sound')
LIFECYCLE = CATALOG.labels('lifecycle')
BIRTH_VARIANTS = CATALOG.birth_variants
LIFECYCLE_NAMES = CATALOG.lifecycle_names


def _script(name):
    tracks = CATALOG.sequence(name)['tracks']
    return ([(f['at_ms'], f['params']) for f in tracks['face']],
            [(f['at_ms'], f['duration_ms'], f['angle_deg']) for f in tracks.get('head', [])],
            [(f['at_ms'], f['duration_ms'], f['height_mm']) for f in tracks.get('lift', [])],
            [(f['at_ms'], tone(**f['tone'])) for f in tracks.get('sound', [])],
            [(f['at_ms'], f['level']) for f in tracks.get('lights', [])])


# Retain the callable script interface used by offline previews.
EXPRESSIVE = {name: partial(_script, name) for name in ANIMATIONS | LIFECYCLE
              if CATALOG.sequence(name)['face_renderer'] == 'procedural'}


def animation(name, still=False):
    """Build a public clip, optionally leaving head and lift still."""
    if not isinstance(name, str) or name not in ANIMATIONS:
        raise ValueError('Animation inconnue.')
    return _render(name, still)


def expressive(name, still=False):
    """Build a procedural clip, including lifecycle-only stories."""
    if not isinstance(name, str) or name not in EXPRESSIVE:
        raise ValueError('Animation expressive inconnue.')
    return _render(name, still)


def _render(name, still):
    from pycozmo.anim import PreprocessedClip
    from pycozmo.image_encoder import ImageEncoder
    from pycozmo.protocol_encoder import AnimBackpackLights, AnimHead, AnimLift, DisplayImage
    from .original_media import add_audio, on_grid
    document = CATALOG.sequence(name)
    faces, head, lift, sounds, lights = _script(name)
    render_face = procedural_image if document['face_renderer'] == 'procedural' else face_image
    keyframes = {}
    for at, params in faces:
        image = bytes(ImageEncoder(render_face(**params)).encode())
        keyframes.setdefault(at, []).append(DisplayImage(image=image))
    if not still:
        for at, duration, degrees in head:
            keyframes.setdefault(at, []).append(AnimHead(duration_ms=duration, angle_deg=degrees))
        for at, duration, mm in lift:
            keyframes.setdefault(at, []).append(AnimLift(duration_ms=duration, height_mm=mm))
    for at, level in lights:
        keyframes.setdefault(at, []).append(AnimBackpackLights(colors=(level,) * 5))
    # Keep the timing of the older rectangle clips as well as the 33 ms
    # procedural grid. The transport itself plays every clip at 30 fps.
    grid = on_grid(keyframes) if document['face_renderer'] == 'procedural' else keyframes
    for at, samples in sounds:
        add_audio(grid, at, packets_from(samples))
    return PreprocessedClip(grid)


def expressive_ms(name):
    """Duration from face keyframes, without synthesizing audio or images."""
    return max(f['at_ms'] for f in CATALOG.sequence(name)['tracks']['face'])


def sound(name):
    """Synthesize a standalone signal described by the catalogue."""
    document = CATALOG.sound(name)
    samples = []
    count = document['tone_samples']
    for frequency in document['frequencies']:
        for i in range(count):
            envelope = min(1.0, i / document['attack_samples'],
                           (count - 1 - i) / document['release_samples'])
            samples.append(round(document['level'] * envelope * math.sin(2 * math.pi * frequency * i / ROBOT_SAMPLE_RATE)))
        samples.extend([0] * document['silence_samples'])
    return packets_from(samples)
