"""Compile the packaged sequence catalogue into PyCozmo clips.

Choreography and labels live in resources/sequences/*.json. The reader keeps
our public IDs, lifecycle-only clips and the still mode used near edges.
"""
from functools import partial, lru_cache
import math

from .audio import ROBOT_SAMPLE_RATE
from .sequence_catalog import CATALOG
from .sequence_render import face_image, eye, face_params, procedural_image, tone, packets_from
from .i18n import _

ANIMATIONS = CATALOG.labels('animation')
# Session-only reactions stay outside the manual animation catalogue.
COMPANION = CATALOG.labels('companion')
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
EXPRESSIVE = {name: partial(_script, name) for name in ANIMATIONS | LIFECYCLE | COMPANION
              if CATALOG.sequence(name)['face_renderer'] == 'procedural'}


def animation(name, still=False):
    """Build a public or companion clip, optionally leaving head and lift still."""
    if not isinstance(name, str) or name not in ANIMATIONS and name not in COMPANION:
        raise ValueError(_('Unknown animation.'))
    return _render(name, still)


def expressive(name, still=False):
    """Build a procedural clip, including lifecycle-only stories."""
    if not isinstance(name, str) or name not in EXPRESSIVE:
        raise ValueError(_('Unknown expressive animation.'))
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


MAX_VOICE_VISUAL_DELAY_MS = 100


def with_voice(clip, audio, timing=None, *, urgent=False):
    """Replace audio, aligning its envelope peak to a nearby visual keyframe.

    Choose among motor command onsets and changes of the displayed face. Prefer
    an accent reachable by delaying audio or shifting visuals at most 100 ms.
    Urgent visuals never shift; short clips without a reachable accent retain
    their timing even when the peak falls later than their last visual change.
    The shared controller queues a single clip, so Stop cancels every track.
    """
    from pycozmo.anim import PreprocessedClip
    from pycozmo.protocol_encoder import OutputAudio, OutputSilence, AnimHead, AnimLift, DisplayImage
    from pycozmo.robot import FRAME_RATE
    frame_ms = 1000 / FRAME_RATE
    def on_frame(ms):
        return round(round(ms / frame_ms) * frame_ms)
    frames = {at: [p for p in packets if not isinstance(p, (OutputAudio, OutputSilence))]
              for at, packets in clip.keyframes.items()}
    accents = {at for at, packets in frames.items()
               if any(isinstance(p, (AnimHead, AnimLift)) for p in packets)}
    previous_image = None
    first_face = None
    authored_accents = getattr(clip, 'voice_accents_ms', None)
    for at in sorted(frames):
        for packet in frames[at]:
            if isinstance(packet, DisplayImage):
                if first_face is None:
                    first_face = at
                elif packet.image != previous_image and (authored_accents is None or at in authored_accents):
                    accents.add(at)
                previous_image = packet.image
    if not accents:
        fallback = getattr(clip, 'voice_accent_ms', first_face)
        if fallback is not None:
            accents.add(fallback)
    peak_ms = timing.peak * 1000 if timing else 0
    reachable = [at for at in accents if at >= peak_ms - (0 if urgent else MAX_VOICE_VISUAL_DELAY_MS)]
    anchor = (min(reachable, key=lambda at: (abs(at - peak_ms), at)) if reachable
              else max(accents, default=None))
    shift = (min(MAX_VOICE_VISUAL_DELAY_MS, max(0, peak_ms - anchor))
             if timing and anchor is not None and not urgent else 0)
    start = max(0, anchor - peak_ms) if timing and anchor is not None else 0
    grid = {0: []}
    for at, packets in sorted(frames.items()):
        grid.setdefault(on_frame(at + shift), []).extend(packets)
    if audio:
        start = on_frame(start)
        for index, packet in enumerate(audio):
            grid.setdefault(on_frame(start + index * frame_ms), []).append(packet)
        last_audio = on_frame(start + (len(audio) - 1) * frame_ms)
        grid.setdefault(max(max(grid, default=0), on_frame(last_audio + 20 * frame_ms)), [])
    result = PreprocessedClip(grid)
    result.voice_timing = ({'onset_ms': start + timing.onset * 1000,
                            'peak_ms': start + peak_ms, 'end_ms': start + timing.end * 1000,
                            'visual_peak_ms': on_frame(anchor + shift) if anchor is not None else None} if timing else None)
    return result


def shake_reaction(kind, *, immediate=False, motors=True):
    """Copy a cached body-shake clip, or its motor-free eyes variant."""
    from copy import copy
    from pycozmo.anim import PreprocessedClip
    prepared = _prepared_shake_reaction(kind, motors)
    return PreprocessedClip({at: [copy(p) for p in packets]
                             for at, packets in prepared.keyframes.items()})


@lru_cache(maxsize=14)
def _prepared_shake_reaction(kind, motors=True):
    """Encode each fixed expression only once, keeping warm-up CPU bounded."""
    from pycozmo.anim import PreprocessedClip
    if not motors:
        # Reuse encoded eyes; the motor-free cache costs no second image render.
        prepared = _prepared_shake_reaction(kind, True)
        return PreprocessedClip({at: [p for p in packets if type(p).__name__ not in ('AnimHead', 'AnimLift')]
                                 for at, packets in prepared.keyframes.items()})
    from pycozmo.image_encoder import ImageEncoder
    from pycozmo.protocol_encoder import DisplayImage, AnimHead, AnimLift
    frames = {}
    end = {'dizzy': 1100, 'annoyed': 1300, 'groggy': 1500, 'groggy_strong': 3000}.get(kind, 800)
    # Leave three transport frames for the controller to drain before recovery.
    times = range(0, end if kind.startswith('groggy') else end + 1, 100)
    for at in times:
        if kind in ('dizzy', 'stunned', 'groggy', 'groggy_strong'):
            params = {'look': math.sin(at / 90), 'left': {'lid': .3},
                      'right': {'lid': .6}, 'shift_y': math.cos(at / 90) * 2}
        elif kind == 'recovery':
            params = ({'lid': 1.0} if 100 <= at <= 200 else
                      {'lid': .25 * (1 - at / 800)})
        elif kind == 'annoyed':
            params = {'lid': .5, 'droop': -.6, 'lower': .1, 'look': math.sin(at / 65)}
        else:
            params = {'height': 1.3 if at < 300 else 1.0, 'width': .8 if at < 300 else 1.0}
        if kind == 'groggy_strong':
            params.update(droop=-.5, lower=.1)
        if at == end and kind not in ('stunned', 'groggy', 'groggy_strong'):
            params = {}
        frames[at] = [DisplayImage(image=bytes(ImageEncoder(procedural_image(**params)).encode()))]
    tracks = {
        'startle': ((0, 350, 26, 44), (400, 350, 12, 34)),
        'dizzy': ((0, 350, 12, 34), (350, 300, 26, 42), (650, 300, 12, 34)),
        'annoyed': ((0, 350, 26, 44), (350, 300, 12, 34), (650, 300, 26, 44)),
        'recovery': ((0, 350, 24, 34), (350, 300, 14, 34), (650, 300, 18, 34)),
        'stunned': ((0, 500, 16, 34),),
        'groggy': ((0, 350, 14, 34), (350, 300, 23, 36), (650, 300, 16, 34)),
        'groggy_strong': ((0, 350, 12, 34), (350, 300, 26, 38), (650, 300, 14, 34)),
    }
    if kind.startswith('groggy'):
        peak = 34 if kind == 'groggy_strong' else 25
        tracks[kind] = tuple((at, 375, peak if i % 2 else 3, 37 if i % 2 else 32)
                             for i, at in enumerate(range(0, end, 375)))
    for at, duration, head, lift in tracks[kind]:
        frames.setdefault(at, []).extend((AnimHead(duration_ms=duration, angle_deg=head),
                                         AnimLift(duration_ms=duration, height_mm=lift)))
        if not kind.startswith('groggy'):
            frames.setdefault(at + duration, [])
    return PreprocessedClip(frames)
