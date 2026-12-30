"""Creations compiled to FlatBuffers animation clips, played like the original ones.

A creation is edited as JSON: a version 1 assembly recipe (``creations.py``) or a version 2 timeline
(``animation_editor.py``). The JSON stays the source: the editor, the preview and undo work on it. For playback
and exchange it is compiled into a ``pycozmo.anim_encoder.AnimClip`` made of PyCozmo's keyframe classes, the
format of the original ``.bin`` files, and stored as ``<name>.bin`` next to the JSON. Playback loads the ``.bin``
with PyCozmo and goes through the path of the original clips (``original_media.ClipPlayer``).

Track to keyframe:

- face: ``AnimProceduralFace`` (the 43 face parameters: centre, scale, angle, then 19 per eye);
- head and lift: ``AnimHeadAngle`` and ``AnimLiftHeight``, whose ``duration_ms`` is the time to reach the angle
  or height;
- lights: ``AnimBackpackLights``, the same colour on the five lights, lit for ``duration_ms``;
- v1 treads and events: the ``AnimBodyMotion``, ``AnimRecordHeading``, ``AnimTurnToRecordedHeading`` and
  ``AnimEvent`` keyframes copied from the source clip;
- sound: ``AnimRobotAudio``. An original sound event keeps its WWise id. Other sounds (synthesized voices, the
  console's signals, sound creations and media of the sound banks) take an id from ``SOUND_ID_BASE`` (2 ** 40),
  derived from what the sound is (``sound_id``), so a sound keeps its id across saves and creations. The
  ``.bin.json`` sidecar maps these ids to a WAV stored with the creation (voices, signals) or to what the
  console resolves at playback (a sound creation draws a variant; a media is decoded from the resources, which
  are never copied into the creations).

The format has no easing curves: PyCozmo shows a procedural face only at its keyframe's time and moves the motors
in straight lines. A timeline is therefore baked on PyCozmo's frame timing (``round(i * 1000 / 30)`` ms): a face
keyframe at each frame where the face changes, a lights keyframe at each change of colour, and a head or lift
keyframe every two frames (66 or 67 ms), as the editor's compiler did. Motor speeds stay limited at playback,
from the measured pose (``retarget_motion``); the ``.bin`` holds the curve itself.
"""
from dataclasses import dataclass, field
import hashlib
import io
import json
import math
import wave
import zipfile

import numpy as np

from .audio import FRAME_SAMPLES, ROBOT_SAMPLE_RATE
from .creations import SOUND_ID_BASE, CreationError, MAX_DURATION_MS
from .i18n import _
from .original_media import clip_to_bin, pcm_to_wav

#: Changes when the same JSON compiles to a different clip: stored clips are then compiled again.
COMPILER_VERSION = 1
MANIFEST_FORMAT = 1
#: A 30 s timeline with a face change at every frame weighs about 200 KiB.
MAX_BIN_BYTES = 4 << 20
#: Sound stored with one creation (WAV files), all sounds together: one minute at the robot's rate.
MAX_SOUND_SECONDS = 60
MAX_SOUND_SAMPLES = MAX_SOUND_SECONDS * ROBOT_SAMPLE_RATE
MAX_MANIFEST_BYTES = 64 * 1024
SOUND_ID_BITS = 40


def sound_id(key):
    """The audio id of a non-WWise sound named by ``key`` (for instance ``voice:{...}``): from 2 ** 40, stable."""
    digest = hashlib.sha256(key.encode('utf-8')).digest()
    return SOUND_ID_BASE + int.from_bytes(digest[:SOUND_ID_BITS // 8], 'big')


def recipe_key(recipe):
    """Fingerprint of a parsed creation: a stored clip compiled from another one is stale."""
    from .animation_editor import Timeline
    if isinstance(recipe, Timeline):
        content = recipe.to_document()
    else:
        content = {'version': 1, 'name': recipe.name, 'label': recipe.label, 'motion': recipe.motion,
                   'parts': list(recipe.parts)}
    payload = json.dumps(content, sort_keys=True, ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


@dataclass
class Compiled:
    """A compiled creation: FlatBuffers bytes of one clip, its sidecar and the PCM of its stored sounds."""
    data: bytes
    manifest: dict
    pcm: dict = field(default_factory=dict)     # audio id -> int16 PCM at the robot rate
    messages: tuple = ()

    def __post_init__(self):
        self.manifest.setdefault('data', hashlib.sha256(self.data).hexdigest())

    def clip(self):
        """A fresh ``AnimClip``, read back by PyCozmo from the FlatBuffers bytes."""
        return clip_from_bin(self.data)

    @property
    def timeline(self):
        return self.manifest.get('kind') == 'timeline'


def clip_from_bin(data):
    """The single clip of FlatBuffers bytes, read by PyCozmo."""
    from pycozmo.anim_encoder import AnimClips
    if len(data) > MAX_BIN_BYTES:
        raise CreationError(_('The compiled animation exceeds the maximum size.'))
    try:
        clips = AnimClips.from_fb_stream(io.BytesIO(data)).clips
    except Exception as exc:    # corrupt FlatBuffers can raise almost anything
        raise CreationError(_('The compiled animation cannot be read.')) from exc
    if len(clips) != 1:
        raise CreationError(_('The compiled animation cannot be read.'))
    return clips[0]


def _info(keyframes):
    from pycozmo import anim_encoder as enc
    return {'sound': any(isinstance(f, enc.AnimRobotAudio) for f in keyframes),
            'motion': any(isinstance(f, (enc.AnimBodyMotion, enc.AnimTurnToRecordedHeading)) for f in keyframes),
            'moves_head': any(isinstance(f, (enc.AnimHeadAngle, enc.AnimLiftHeight)) for f in keyframes)}


def _manifest(kind, recipe, keyframes, duration_ms, sounds, **extra):
    """The sidecar of a compiled clip. ``data`` (the SHA-256 of the .bin) is set by ``Compiled``."""
    return {'format': MANIFEST_FORMAT, 'compiler': COMPILER_VERSION, 'source': recipe_key(recipe), 'kind': kind,
            'name': recipe.name, 'duration_ms': int(duration_ms), 'info': _info(keyframes), 'sounds': sounds,
            **extra}


def compile_recipe(recipe, load_clip):
    """Compile a version 1 recipe: the composed clip, whose sound parts name their sound creation by id."""
    from .creations import compose
    names = []
    for part in recipe.parts:
        if 'sound' in part and part['sound'] not in names:
            names.append(part['sound'])
    ids = {name: sound_id('sound:' + name) for name in names}
    clip = compose(recipe, load_clip, ids.__getitem__)
    end = max((f.trigger_time_ms + getattr(f, 'duration_ms', 0) for f in clip.keyframes), default=0)
    sounds = [{'id': ids[name], 'sound': name, 'name': name} for name in names]
    manifest = _manifest('recipe', recipe, clip.keyframes, end, sounds)
    return Compiled(clip_to_bin(clip), manifest)


def _validated_pcm(raw, messages):
    """int16 PCM from a sound provider's mono samples, as the editor has always checked them."""
    if (not isinstance(raw, (list, tuple, np.ndarray))
            or isinstance(raw, np.ndarray) and raw.ndim != 1
            or len(raw) > ROBOT_SAMPLE_RATE * MAX_DURATION_MS // 1000):
        raise CreationError(_('Existing sound too long or invalid.'))
    try:
        source = np.asarray(raw)
    except (TypeError, ValueError) as exc:
        raise CreationError(_('The existing sound must be a finite mono PCM signal.')) from exc
    if source.ndim != 1 or source.dtype.kind not in 'iuf' or not np.isfinite(source).all():
        raise CreationError(_('The existing sound must be a finite mono PCM signal.'))
    pcm = source.astype(np.float64)
    if len(pcm) and np.max(np.abs(pcm)) > 32767:
        pcm = np.clip(pcm, -32768, 32767)
        messages[_('Existing sound: samples limited to the 16-bit PCM range.')] = None
    return np.rint(pcm).astype(np.int16)


def _timeline_sound(value, load_sound, messages):
    """(entry of the sidecar without id, key of its id or WWise event id, PCM or None, onset s, peak s)."""
    if 'voice' in value:
        from .vocalizations import Personality, synthesize
        voice = value['voice']
        vocal = synthesize(voice['emotion'], intensity=voice['intensity'],
                           personality=Personality(base_pitch=voice['pitch_hz']), seed=voice['seed'],
                           syllables=voice.get('syllables'))
        key = 'voice:' + json.dumps(voice, sort_keys=True)
        return ({'name': 'voice:' + voice['emotion']}, key, np.asarray(vocal.samples, dtype=np.int16),
                vocal.timing.onset, vocal.timing.peak)
    name = value['sound']
    if load_sound is None:
        raise CreationError(_('A PCM provider is required for existing sounds.'))
    try:
        source = load_sound(name)
    except (KeyError, OSError, ValueError) as exc:
        raise CreationError(_('Existing sound unavailable.')) from exc
    if isinstance(source, dict) and 'event' in source:
        return None, int(source['event']), None, 0., 0.
    if isinstance(source, dict) and 'media' in source:
        return {'media': str(source['media']), 'name': name}, 'media:' + str(source['media']), None, 0., 0.
    if isinstance(source, dict) and 'sound' in source:
        return {'sound': source['sound'], 'name': name}, 'sound:' + source['sound'], None, 0., 0.
    key = source.get('key') if isinstance(source, dict) else None
    pcm = _validated_pcm(source['pcm'] if isinstance(source, dict) else source, messages)
    if key is None:
        key = 'pcm:' + hashlib.sha256(pcm.tobytes()).hexdigest()
    peak = int(np.argmax(np.abs(pcm))) / ROBOT_SAMPLE_RATE if len(pcm) else 0.
    return {'name': name}, key, pcm, 0., peak


def compile_timeline(timeline, load_sound=None):
    """Compile a version 2 timeline: curves baked on PyCozmo's frames, sounds as ``AnimRobotAudio``.

    ``load_sound(name)`` gives a catalogue sound: mono numeric PCM at the robot rate, or ``{'pcm': samples,
    'key': text}`` (stored with the creation), ``{'event': id}`` (an original sound event), ``{'media': id}``
    or ``{'sound': name}`` (resolved at playback). Synthesized voices are rendered here.
    """
    from pycozmo import anim_encoder as enc
    from .animation_editor import (HEAD_MAX_DEG, HEAD_MIN_DEG, LIFT_MAX_MM, LIFT_MIN_MM, MAX_AUDIO_PEAK,
                                   MAX_HEAD_SPEED_DEG_S, MAX_LIFT_SPEED_MM_S, MAX_TIMELINE_MS, SOUND_TAIL_FRAMES,
                                   FRAME_MS, _clamp, _interpolate, _timeline, sample_timeline)
    timeline = _timeline(timeline)
    messages = dict.fromkeys(timeline.messages)
    sampled = sample_timeline(timeline)     # faces and lights do not depend on the starting pose
    frames = sampled.frames
    keyframes = []
    previous = None
    for frame in frames:
        if 'face' in frame and frame['face'] != previous:
            v = [float(x) for x in frame['face']]
            keyframes.append(enc.AnimProceduralFace(frame['at_ms'], angle=v[4], center_x=v[0], center_y=v[1],
                                                    scale_x=v[2], scale_y=v[3], left_eye=v[5:24],
                                                    right_eye=v[24:43]))
            previous = frame['face']
    if timeline.tracks.get('lights'):
        changes = []
        for frame in frames:
            rgb = tuple(round(v) for v in frame['lights'])
            if not changes or changes[-1][1] != rgb:
                changes.append((frame['at_ms'], rgb))
        for (at, rgb), (until, _next) in zip(changes, changes[1:] + [(timeline.duration_ms, None)]):
            light = [v / 255 for v in rgb]
            keyframes.append(enc.AnimBackpackLights(at, until - at, *(enc.AnimLight(*light) for _i in range(5))))
    motion = {}
    for track, kind, low, high, speed, neutral in (
            ('head', enc.AnimHeadAngle, HEAD_MIN_DEG, HEAD_MAX_DEG, MAX_HEAD_SPEED_DEG_S, 0),
            ('lift', enc.AnimLiftHeight, LIFT_MIN_MM, LIFT_MAX_MM, MAX_LIFT_SPEED_MM_S, 32)):
        authored = timeline.tracks.get(track)
        if not authored:
            continue
        for index in range(0, len(frames) - 2, 2):
            at, end = frames[index]['at_ms'], frames[index + 2]['at_ms']
            wanted = round(_clamp(_interpolate(authored, end, neutral), low, high,
                                  _('Head position limited after the curve.') if track == 'head'
                                  else _('Lift position limited after the curve.'), messages))
            keyframes.append(kind(at, end - at, wanted))
        first = authored[0]
        motion[track] = {'low': low, 'high': high, 'speed': speed,
                         'first': [first.at_ms, first.value, first.ease] if first.at_ms > 0 else None}
    audio_frames = min(round(timeline.duration_ms / FRAME_MS), round(MAX_TIMELINE_MS / FRAME_MS) - SOUND_TAIL_FRAMES)
    audio_end = audio_frames * FRAME_SAMPLES
    sounds, pcm_by_id, cues, earliest = {}, {}, [], {}
    for frame in timeline.tracks.get('sound', ()):
        entry, key, pcm, onset, peak = _timeline_sound(frame.value, load_sound, messages)
        audio_id = key if entry is None else sound_id(key)
        if entry is not None and audio_id not in sounds:
            sounds[audio_id] = {'id': audio_id, **entry}
        offset = round(frame.at_ms / FRAME_MS) * FRAME_SAMPLES
        if pcm is not None:
            pcm_by_id[audio_id] = pcm
            earliest[audio_id] = min(earliest.get(audio_id, offset), offset)
            count = max(0, min(len(pcm), audio_end - offset))
            if count < len(pcm):
                messages[_('Sound shortened to respect the maximum animation duration.')] = None
            if count:
                end_ms = frame.at_ms + count / ROBOT_SAMPLE_RATE * 1000
                cues.append({'at_ms': frame.at_ms, 'onset_ms': min(end_ms, frame.at_ms + onset * 1000),
                             'peak_ms': min(end_ms, frame.at_ms + peak * 1000), 'end_ms': end_ms})
        keyframes.append(enc.AnimRobotAudio(frame.at_ms, [audio_id], frame.value['volume'], [1.0], False))
    # A sound plays at most until the end of the timeline's sound: keep a frame more, so the cut fades it out.
    for audio_id, pcm in pcm_by_id.items():
        pcm_by_id[audio_id] = pcm[:max(0, audio_end - earliest[audio_id]) + FRAME_SAMPLES]
        sounds[audio_id]['wav'] = f'{timeline.name}.{audio_id:x}.wav'
    if sum(len(pcm) for pcm in pcm_by_id.values()) > MAX_SOUND_SAMPLES:
        raise CreationError(_('The sounds of the creation exceed {seconds} seconds.', seconds=MAX_SOUND_SECONDS))
    keyframes.sort(key=lambda f: f.trigger_time_ms)
    clip = enc.AnimClip(timeline.name, keyframes)
    from .original_media import frame_time
    manifest = _manifest('timeline', timeline, keyframes, timeline.duration_ms, list(sounds.values()),
                         motion=motion, audio={'end_ms': frame_time(audio_frames), 'peak': MAX_AUDIO_PEAK},
                         cues=cues)
    data = clip_to_bin(clip)
    if len(data) > MAX_BIN_BYTES:
        raise CreationError(_('The compiled animation exceeds the maximum size.'))
    return Compiled(data, manifest, pcm_by_id, tuple(messages))


def retarget_motion(clip, motion, initial_head_deg=0, initial_lift_mm=32):
    """Limit a compiled timeline's head and lift moves from the measured pose, in place; returns messages.

    The clip holds the wanted angle or height at the end of each two-frame segment. As the editor has always done,
    each segment moves at most ``speed`` from where the previous one ended, starting from the measured pose; before
    the first keyframe of a track, the curve starts from that pose too. The timing never changes.
    """
    from pycozmo import anim_encoder as enc
    from .animation_editor import _clamp, _finite, _speed_message, ease
    messages = {}
    for track, kind, attribute, initial, unit in (
            ('head', enc.AnimHeadAngle, 'angle_deg', initial_head_deg, '°/s'),
            ('lift', enc.AnimLiftHeight, 'height_mm', initial_lift_mm, 'mm/s')):
        spec = motion.get(track) if isinstance(motion, dict) else None
        if not spec:
            continue
        low, high, speed, first = spec['low'], spec['high'], spec['speed'], spec.get('first')
        initial = _finite(initial)
        previous = round(_clamp(initial, low, high, _('Initial head position limited.') if track == 'head'
                                else _('Initial lift position limited.'), messages))
        for frame in sorted((f for f in clip.keyframes if isinstance(f, kind)), key=lambda f: f.trigger_time_ms):
            end = frame.trigger_time_ms + frame.duration_ms
            wanted = getattr(frame, attribute)
            if first is not None and end < first[0]:
                weight = ease(first[2], end / first[0])
                wanted = round(_clamp(initial + (first[1] - initial) * weight, low, high,
                                      _('Head position limited after the curve.') if track == 'head'
                                      else _('Lift position limited after the curve.'), messages))
            max_delta = math.floor(speed * frame.duration_ms / 1000)
            target = _clamp(wanted, previous - max_delta, previous + max_delta,
                            _speed_message(track, speed, unit), messages)
            setattr(frame, attribute, int(target))
            previous = target
    return tuple(messages)


def play(compiled, player, resolve, *, motion=False, still=False, initial_head_deg=0, initial_lift_mm=32):
    """PreprocessedClip of a compiled creation, played like an original clip by ``player`` (a ``ClipPlayer``).

    The clip is read back from its FlatBuffers bytes by PyCozmo. A timeline's motor moves are limited from the
    measured pose and its sound is cut at its end and limited in level, as the editor promises. The result also
    has ``messages``, ``sound_cues``, ``duration_ms`` and ``pcm`` (the mixed sound from the clip's start).
    """
    clip = compiled.clip()
    manifest = compiled.manifest
    messages = dict.fromkeys(compiled.messages)
    audio = {}
    if compiled.timeline:
        messages.update(dict.fromkeys(retarget_motion(clip, manifest.get('motion'), initial_head_deg,
                                                      initial_lift_mm)))
        audio = manifest.get('audio') or {}
    played = player.render(clip, motion=motion and not compiled.timeline, still=still, resolve=resolve,
                           interpolate_faces=False,
                           end_ms=manifest['duration_ms'] if compiled.timeline else None,
                           audio_end_ms=audio.get('end_ms'), peak=audio.get('peak'))
    messages.update(dict.fromkeys(player.audio_messages))
    played.messages = tuple(messages)
    played.sound_cues = tuple(manifest.get('cues', ()))
    played.duration_ms = max(played.keyframes, default=0)
    track = played.audio
    if track is None:
        played.pcm = np.zeros(0, np.int16)
    else:
        from .original_media import frame_index
        lead = np.zeros(frame_index(track[0]) * FRAME_SAMPLES, dtype=np.int16)
        played.pcm = np.concatenate([lead, np.asarray(track[1], dtype=np.int16)])
    return played


def wav_to_pcm(data):
    """int16 PCM of a stored sound (mono 16-bit WAV at the robot rate, at most ``MAX_SOUND_SAMPLES``)."""
    try:
        with wave.open(io.BytesIO(data), 'rb') as w:
            if (w.getnchannels(), w.getsampwidth(), w.getframerate()) != (1, 2, ROBOT_SAMPLE_RATE) \
                    or w.getnframes() > MAX_SOUND_SAMPLES:
                raise ValueError('format')
            frames = w.readframes(w.getnframes())
    except (EOFError, wave.Error) as exc:
        raise ValueError('wav') from exc
    return np.frombuffer(frames, dtype='<i2').astype(np.int16)


BUNDLE_README = """{name}: a Cozmonaute creation as a Cozmo animation clip.

{name}.bin is a FlatBuffers clip, the format of the original animation files. PyCozmo reads it
(pycozmo_anim info {name}.bin) and plays it. Its sounds that are not WWise events have ids from
2 ** 40: sounds.json maps them to the WAV files of this archive (mono, 16-bit, 22,320 Hz).

    import json, wave
    import numpy as np
    import pycozmo

    with pycozmo.connect() as cli:
        for sound in json.load(open('sounds.json'))['sounds']:
            with wave.open(sound['file']) as w:
                samples = np.frombuffer(w.readframes(w.getnframes()), dtype='<i2')
                cli.register_anim_sound(sound['id'], samples, w.getframerate())
        cli.load_anims('.')
        cli.play_anim('{name}')
"""


def bundle(name, data, sounds):
    """ZIP bytes: the clip, the WAV of each sound ``(id, name, int16 PCM)``, ``sounds.json`` and a short README."""
    out = io.BytesIO()
    entries = []
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f'{name}.bin', data)
        for audio_id, label, pcm in sounds:
            filename = f'sounds/{audio_id:x}.wav'
            archive.writestr(filename, pcm_to_wav(pcm))
            entries.append({'id': audio_id, 'file': filename, 'name': label})
        archive.writestr('sounds.json', json.dumps({'clip': name, 'sounds': entries}, indent=1, ensure_ascii=False))
        archive.writestr('README.txt', BUNDLE_README.format(name=name))
    return out.getvalue()
