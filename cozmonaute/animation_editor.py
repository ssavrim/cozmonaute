"""Pure, bounded version 2 animation timelines; no playback or robot connection.

Documents use ``kind: animation``, ``version: 2``, ``duration_ms`` and a
``tracks`` object containing face/head/lift/lights/sound lists. Keyframes have
``at_ms`` and an incoming ``ease`` (``linear``, ``doux`` = soft, ``rebond`` = bounce, ``élan`` = surge). Face values
are ``params`` accepted by sequences.face_params, plus scale_x/scale_y/angle,
or a 43-number ``parameters`` vector. Other values are angle_deg, height_mm,
color (RGB), and either voice (emotion/intensity/pitch_hz/seed/syllables) or
sound (a catalog name), with volume. Spec aliases at/deg/mm/rgb are accepted.

Parsing copies and normalizes documents. Sampling applies the same limits as
compilation and preview. Motors use two-frame segments (66 or 67 ms); face
and audio share the robot's 30 Hz grid, with 744 audio samples per slot.
Timestamps are rounded from frame indices, avoiding drift in long clips.
Preview sends parameters instead of bitmap data, at most 121 frames.

compile_timeline returns a PreprocessedClip, ready for MotionGate.play_clip.
It never sends commands: Stop and all physical protection stay with the caller.
Version 1 assembly recipes remain supported by creations, without migration.
Speed limiting reduces movement amplitude while retaining the authored timing.
"""

from bisect import bisect_right
from copy import deepcopy
from dataclasses import dataclass
import math

import numpy as np
from pycozmo.anim import PreprocessedClip
from pycozmo.robot import FRAME_RATE

from .audio import FRAME_SAMPLES, ROBOT_SAMPLE_RATE, pcm_to_packets
from .creations import (CreationError, MAX_DURATION_MS, MAX_KEYFRAMES,
                        _document_size, _items, _name, _object, _text)
from .sequences import face_params, procedural_image
from .vocalizations import EMOTIONS, Personality, synthesize
from .i18n import _


VERSION = 2
TRACKS = ('face', 'head', 'lift', 'lights', 'sound')
FRAME_MS = 1000 / FRAME_RATE
MOTOR_SEGMENT_MS = round(2 * FRAME_MS)
MAX_TIMELINE_MS = MAX_DURATION_MS
SOUND_TAIL_FRAMES = 20
MAX_SOUND_FRAMES = 32
MAX_PREVIEW_FRAMES = 121
HEAD_MIN_DEG, HEAD_MAX_DEG = -25, 44   # Integer wire angles cannot represent 44.5°.
LIFT_MIN_MM, LIFT_MAX_MM = 32, 92
# Provisional: motor speeds and acoustic listening level need robot measurements.
MAX_HEAD_SPEED_DEG_S = 60.0
MAX_LIFT_SPEED_MM_S = 60.0
MAX_VOLUME = .8
MAX_AUDIO_PEAK = 10000

_EASE_ALIASES = {'in_out': 'doux', 'back_out': 'élan', 'elastic_out': 'rebond',
                 'elan': 'élan'}
EASINGS = ('linear', 'doux', 'rebond', 'élan', 'in', 'out', 'step')
_EYE_LIMITS = ((-16, 16), (-12, 12), (.2, 2), (.05, 2), (-30, 30)) + \
    ((0, 1),) * 8 + ((0, 1), (-30, 30), (-1, 1), (0, 1), (-30, 30), (-1, 1))
FACE_LIMITS = ((-32, 32), (-20, 20), (.2, 2), (.2, 2), (-30, 30)) + _EYE_LIMITS * 2


def _speed_message(track, speed, unit):
    if track == 'head':
        return _('Head speed limited to {speed} {unit}.', speed=f'{speed:g}', unit=unit)
    return _('Lift speed limited to {speed} {unit}.', speed=f'{speed:g}', unit=unit)


def _frame_time(index):
    return round(index * FRAME_MS)


def _finite(value, *, integer=False):
    if (type(value) not in (int, float) or integer and type(value) is not int
            or not -1e9 <= value <= 1e9):
        raise CreationError(_('A finite number of reasonable size is expected.'))
    return value


def _clamp(value, low, high, message, messages):
    result = max(low, min(high, value))
    if result != value:
        messages[message] = None
    return result


def _ease_name(value):
    if not isinstance(value, str):
        raise CreationError(_('Unknown curve.'))
    value = _EASE_ALIASES.get(value, value)
    if value not in EASINGS:
        raise CreationError(_('Unknown curve.'))
    return value


def ease(curve, progress):
    """Incoming interpolation weight; ``élan`` (surge) includes anticipation and overshoot."""
    curve = _ease_name(curve)
    t = max(0., min(1., _finite(progress)))
    if t in (0., 1.):
        return t
    if curve == 'linear':
        return t
    if curve == 'doux':
        return t * t * (3 - 2 * t)
    if curve == 'in':
        return t * t
    if curve == 'out':
        return 1 - (1 - t) ** 2
    if curve == 'step':
        return 0.
    if curve == 'élan':
        c = 1.70158 * 1.525
        if t < .5:
            return (2 * t) ** 2 * ((c + 1) * 2 * t - c) / 2
        return ((2 * t - 2) ** 2 * ((c + 1) * (2 * t - 2) + c) + 2) / 2
    # Standard ease-out bounce, continuous at all four piece boundaries.
    if t < 1 / 2.75:
        return 7.5625 * t * t
    if t < 2 / 2.75:
        return 7.5625 * (t - 1.5 / 2.75) ** 2 + .75
    if t < 2.5 / 2.75:
        return 7.5625 * (t - 2.25 / 2.75) ** 2 + .9375
    return 7.5625 * (t - 2.625 / 2.75) ** 2 + .984375


@dataclass(frozen=True)
class Keyframe:
    at_ms: int
    value: object
    ease: str = 'doux'


@dataclass(frozen=True)
class Timeline:
    name: str
    label: str
    duration_ms: int
    tracks: dict[str, tuple[Keyframe, ...]]
    messages: tuple[str, ...] = ()

    def to_document(self):
        """Canonical JSON document, with no shared mutable values."""
        fields = {'face': 'parameters', 'head': 'angle_deg', 'lift': 'height_mm',
                  'lights': 'color'}
        tracks = {}
        for track, frames in self.tracks.items():
            values = []
            for frame in frames:
                item = {'at_ms': frame.at_ms, 'ease': frame.ease}
                if track == 'sound':
                    item.update(deepcopy(frame.value))
                else:
                    value = frame.value
                    item[fields[track]] = list(value) if isinstance(value, tuple) else value
                values.append(item)
            tracks[track] = values
        return {'version': VERSION, 'kind': 'animation', 'name': self.name,
                'label': self.label, 'duration_ms': self.duration_ms,
                'motion': False, 'tracks': tracks}


@dataclass(frozen=True)
class SampledTimeline:
    duration_ms: int
    frames: tuple[dict, ...]
    messages: tuple[str, ...]


class CompiledTimeline(PreprocessedClip):
    """Playable packets with validation feedback and sound synchronization cues."""

    def __init__(self, keyframes, duration_ms, messages, sound_cues):
        super().__init__(keyframes)
        self.duration_ms = duration_ms
        self.messages = tuple(messages)
        self.sound_cues = tuple(sound_cues)


def _field(item, canonical, alias):
    if (canonical in item) == (alias in item):
        raise CreationError(_('Choose only one field: {canonical} or {alias}.', canonical=canonical, alias=alias))
    return item[canonical] if canonical in item else item[alias]


def _face(item, messages):
    raw = _field(item, 'parameters', 'params')
    if 'params' in item:
        _object(raw, ('shift_x', 'shift_y', 'scale_x', 'scale_y', 'angle',
                      'lid', 'lower', 'droop', 'look', 'height', 'width', 'left', 'right'))
        eye_fields = ('lid', 'lower', 'droop', 'look', 'height', 'width')
        for key, value in raw.items():
            if key in ('left', 'right'):
                _object(value, eye_fields)
                for number in value.values():
                    _finite(number)
            else:
                _finite(value)
        shape = {k: v for k, v in raw.items() if k not in ('scale_x', 'scale_y', 'angle')}
        raw = face_params(**shape)
        raw[2:5] = [item['params'].get('scale_x', 1), item['params'].get('scale_y', 1),
                    item['params'].get('angle', 0)]
    _items(raw, 43, 43)
    return tuple(_clamp(_finite(v), low, high,
                        _('Face: parameter {index} limited to between {low} and {high}.', index=index + 1, low=low, high=high), messages)
                 for index, (v, (low, high)) in enumerate(zip(raw, FACE_LIMITS)))


def parse_timeline(document, known_sound=None):
    """Validate untrusted JSON, clamp physical values and return feedback messages in the current language.

    Times are sorted; duplicate times after snapping are rejected. Late first
    keyframes interpolate from neutral (head 0°, lift 32 mm, lights off).
    ``known_sound`` may validate names against the caller's local sound catalog.
    """
    _document_size(document)
    _object(document, ('version', 'kind', 'name', 'label', 'duration_ms', 'motion', 'tracks'),
            ('version', 'kind', 'name', 'duration_ms', 'tracks'))
    if type(document['version']) is not int or document['version'] != VERSION:
        raise CreationError(_('Unknown timeline version.'))
    if document['kind'] != 'animation':
        raise CreationError(_('Invalid creation type.'))
    name = _name(document['name'])
    label = _text(document.get('label', name))
    if len(label) > 60:
        raise CreationError(_('The label is longer than 60 characters.'))
    if document.get('motion', False) is not False:
        raise CreationError(_('Editor creations do not drive the treads.'))
    messages = {}
    duration = _clamp(_finite(document['duration_ms'], integer=True), MOTOR_SEGMENT_MS,
                      MAX_TIMELINE_MS, _('Duration limited to what the robot can do.'), messages)
    duration = _frame_time(max(2, round(duration / (2 * FRAME_MS)) * 2))
    tracks = document['tracks']
    _object(tracks, TRACKS)
    if not tracks or not any(tracks.values()):
        raise CreationError(_('Add at least one keyframe.'))
    result, count = {}, 0
    fields = {'face': ('params', 'parameters'), 'head': ('angle_deg', 'deg'),
              'lift': ('height_mm', 'mm'), 'lights': ('color', 'rgb'),
              'sound': ('voice', 'sound', 'volume')}
    for track, items in tracks.items():
        _items(items, 0, MAX_SOUND_FRAMES if track == 'sound' else MAX_KEYFRAMES)
        count += len(items)
        if count > MAX_KEYFRAMES:
            raise CreationError(_('The timeline contains too many keyframes.'))
        frames = []
        for item in items:
            _object(item, ('at_ms', 'at', 'ease') + fields[track])
            at = _clamp(_finite(_field(item, 'at_ms', 'at'), integer=True), 0, duration,
                        _('Track {track}: time limited to the animation duration.', track=track), messages)
            at = _frame_time(round(at / FRAME_MS))
            curve = _ease_name(item.get('ease', 'doux'))
            if track == 'face':
                value = _face(item, messages)
            elif track in ('head', 'lift'):
                lo, hi = (HEAD_MIN_DEG, HEAD_MAX_DEG) if track == 'head' else (LIFT_MIN_MM, LIFT_MAX_MM)
                value = _clamp(_finite(_field(item, *fields[track])), lo, hi,
                               (_('Head: position limited to between {low} and {high}.', low=lo, high=hi) if track == 'head'
                                else _('Lift: position limited to between {low} and {high}.', low=lo, high=hi)), messages)
            elif track == 'lights':
                rgb = _items(_field(item, 'color', 'rgb'), 3, 3)
                value = tuple(round(_clamp(_finite(v), 0, 255,
                              _('Lights: color limited to between 0 and 255.'), messages)) for v in rgb)
            else:
                source = _field(item, 'voice', 'sound')
                volume = _clamp(_finite(item.get('volume', .6)), 0, MAX_VOLUME,
                                _('Volume limited to between 0 and {maximum}.', maximum=MAX_VOLUME), messages)
                value = {'volume': volume}
                if 'sound' in item:
                    source = _text(source)
                    if len(source) > 160 or known_sound is not None and not known_sound(source):
                        raise CreationError(_('Unknown or invalid existing sound.'))
                    value['sound'] = source
                else:
                    _object(source, ('emotion', 'intensity', 'pitch_hz', 'seed', 'syllables'), ('emotion',))
                    if not isinstance(source['emotion'], str) or source['emotion'] not in (*EMOTIONS, 'babil'):
                        raise CreationError(_('Unknown emotion.'))
                    voice = {'emotion': source['emotion']}
                    for key, default, lo, hi, integer in (
                            ('intensity', .6, 0, 1, False),
                            ('pitch_hz', 430, 260, 650, False),
                            ('seed', 0, 0, 1e9, True)):
                        voice[key] = _clamp(_finite(source.get(key, default), integer=integer), lo, hi,
                                           (_('Voice: intensity limited to between {low} and {high}.', low=lo, high=hi) if key == 'intensity'
                                            else _('Voice: pitch in Hz limited to between {low} and {high}.', low=lo, high=hi) if key == 'pitch_hz'
                                            else _('Voice: seed limited to between {low} and {high}.', low=lo, high=hi)), messages)
                    if 'syllables' in source:
                        voice['syllables'] = _clamp(_finite(source['syllables'], integer=True), 1, 6,
                                                  _('Voice: syllable count limited to between 1 and 6.'), messages)
                    value['voice'] = voice
            frames.append(Keyframe(at, value, curve))
        frames.sort(key=lambda frame: frame.at_ms)
        if track != 'sound' and len({f.at_ms for f in frames}) != len(frames):
            raise CreationError(_('Two keyframes fall on the same frame.'))
        if track == 'face':
            frames = [frame for i, frame in enumerate(frames)
                      if i == 0 or frame.value != frames[i - 1].value
                      or i + 1 < len(frames) and frames[i + 1].value != frame.value]
        result[track] = tuple(frames)
    timeline = Timeline(name, label, int(duration), result, tuple(messages))
    # Named faces expand on save; a successfully parsed model must round-trip.
    _document_size(timeline.to_document())
    return timeline


def _timeline(value):
    if isinstance(value, Timeline):
        checked = parse_timeline(value.to_document())
        return Timeline(checked.name, checked.label, checked.duration_ms, checked.tracks,
                        tuple(dict.fromkeys(value.messages + checked.messages)))
    return parse_timeline(value)


def _interpolate(frames, at, default):
    if not frames:
        return default
    # An implicit neutral keyframe at zero makes late track starts predictable.
    if frames[0].at_ms > 0:
        frames = (Keyframe(0, default),) + frames
    index = bisect_right([frame.at_ms for frame in frames], at)
    if index == len(frames):
        return frames[-1].value
    before, after = frames[index - 1], frames[index]
    weight = ease(after.ease, (at - before.at_ms) / (after.at_ms - before.at_ms))
    if isinstance(default, tuple):
        return tuple(a + (b - a) * weight for a, b in zip(before.value, after.value))
    return before.value + (after.value - before.value) * weight


def sample_timeline(timeline, *, initial_head_deg=0, initial_lift_mm=32):
    """30 Hz samples, with integer motor endpoints and speed-limited 66 ms moves.

    Provide the measured starting pose when available. Defaults describe a
    neutral simulated robot; a clip cannot infer the real robot's initial pose.
    """
    timeline = _timeline(timeline)
    messages = dict.fromkeys(timeline.messages)
    frames = [{'at_ms': _frame_time(i)} for i in range(round(timeline.duration_ms / FRAME_MS) + 1)]
    for track, default, limits in (('face', tuple(face_params()), FACE_LIMITS),
                                   ('lights', (0, 0, 0), ((0, 255),) * 3)):
        if not timeline.tracks.get(track):
            continue
        for frame in frames:
            value = _interpolate(timeline.tracks[track], frame['at_ms'], default)
            frame[track] = tuple(_clamp(v, lo, hi, _('Track {track}: curve overshoot limited.', track=track), messages)
                                 for v, (lo, hi) in zip(value, limits))
        if track == 'lights':
            frames[-1][track] = (0, 0, 0)
    for track, initial, low, high, speed, unit in (
            ('head', initial_head_deg, HEAD_MIN_DEG, HEAD_MAX_DEG, MAX_HEAD_SPEED_DEG_S, '°/s'),
            ('lift', initial_lift_mm, LIFT_MIN_MM, LIFT_MAX_MM, MAX_LIFT_SPEED_MM_S, 'mm/s')):
        if not timeline.tracks.get(track):
            continue
        previous = round(_clamp(_finite(initial), low, high, (_('Initial head position limited.') if track == 'head'
                                                                    else _('Initial lift position limited.')), messages))
        frames[0][track] = previous
        if _interpolate(timeline.tracks[track], 0, initial) != previous:
            messages[_speed_message(track, speed, unit)] = None
        for index in range(2, len(frames), 2):
            duration = frames[index]['at_ms'] - frames[index - 2]['at_ms']
            max_delta = math.floor(speed * duration / 1000)
            wanted = _interpolate(timeline.tracks[track], frames[index]['at_ms'], initial)
            wanted = round(_clamp(wanted, low, high, (_('Head position limited after the curve.') if track == 'head'
                                                         else _('Lift position limited after the curve.')), messages))
            target = _clamp(wanted, previous - max_delta, previous + max_delta,
                            _speed_message(track, speed, unit), messages)
            fraction = (frames[index - 1]['at_ms'] - frames[index - 2]['at_ms']) / duration
            frames[index - 1][track] = previous + (target - previous) * fraction
            frames[index][track] = target
            previous = target
    return SampledTimeline(timeline.duration_ms, tuple(frames), tuple(messages))


def preview_timeline(timeline, *args, max_frames=MAX_PREVIEW_FRAMES, **pose):
    """Small JSON-ready preview; motor values describe the compiled trajectory."""
    if args or set(pose) - {'initial_head_deg', 'initial_lift_mm'}:
        raise CreationError(_('Unknown preview parameter.'))
    _finite(max_frames, integer=True)
    if not 2 <= max_frames <= MAX_PREVIEW_FRAMES:
        raise CreationError(_('The preview must contain between 2 and {maximum} frames.', maximum=MAX_PREVIEW_FRAMES))
    sampled = sample_timeline(timeline, **pose)
    messages = dict.fromkeys(sampled.messages)
    initial_head = _clamp(_finite(pose.get('initial_head_deg', 0)), HEAD_MIN_DEG, HEAD_MAX_DEG,
                          _('Initial head position limited.'), messages)
    initial_lift = _clamp(_finite(pose.get('initial_lift_mm', 32)), LIFT_MIN_MM, LIFT_MAX_MM,
                          _('Initial lift position limited.'), messages)
    indices = sorted({round(i * (len(sampled.frames) - 1) / (min(max_frames, len(sampled.frames)) - 1))
                      for i in range(min(max_frames, len(sampled.frames)))})
    frames = []
    for index in indices:
        frame = deepcopy(sampled.frames[index])
        frame['parameters'] = [round(v, 4) for v in frame.pop('face', tuple(face_params()))]
        frame['color'] = [round(v) for v in frame.pop('lights', (0, 0, 0))]
        frame['head_deg'] = frame.pop('head', round(initial_head))
        frame['lift_mm'] = frame.pop('lift', round(initial_lift))
        frames.append(frame)
    timeline = _timeline(timeline)
    sounds = [{'at_ms': f.at_ms, **deepcopy(f.value)} for f in timeline.tracks.get('sound', ())]
    return {'duration_ms': sampled.duration_ms, 'frames': frames,
            'sounds': sounds, 'messages': list(messages)}


def compile_timeline(timeline, load_sound=None, *, still=False, initial_head_deg=0, initial_lift_mm=32):
    """Render a fresh playable clip, mix audio, limit its peak and keep sync cues.

    ``load_sound(name)`` returns bounded mono numeric PCM at ROBOT_SAMPLE_RATE.
    Audio is trimmed/faded at the content end. A silent buffering tail is added
    without exceeding MAX_DURATION_MS. No callback is invoked for synthesized
    voices. The returned clip must be played through the common MotionGate.
    """
    from pycozmo.image_encoder import ImageEncoder
    from pycozmo.lights import Color
    from pycozmo.protocol_encoder import AnimBackpackLights, AnimHead, AnimLift, DisplayImage

    timeline = _timeline(timeline)
    sampled = sample_timeline(timeline, initial_head_deg=initial_head_deg, initial_lift_mm=initial_lift_mm)
    messages = dict.fromkeys(sampled.messages)
    grid = {}
    previous_face = None
    for index, frame in enumerate(sampled.frames):
        at = frame['at_ms']
        packets = grid.setdefault(at, [])
        if 'face' in frame and frame['face'] != previous_face:
            image = procedural_image(parameters=[float(v) for v in frame['face']])
            packets.append(DisplayImage(image=bytes(ImageEncoder(image).encode())))
            previous_face = frame['face']
        if 'lights' in frame:
            color = Color(rgb=tuple(round(v) for v in frame['lights'])).to_int16()
            packets.append(AnimBackpackLights(colors=(color,) * 5))
        if not still and index % 2 == 0 and index + 2 < len(sampled.frames):
            target = sampled.frames[index + 2]
            if 'head' in target:
                packets.append(AnimHead(duration_ms=target['at_ms'] - at, angle_deg=target['head']))
            if 'lift' in target:
                packets.append(AnimLift(duration_ms=target['at_ms'] - at, height_mm=target['lift']))
    audio_frames = min(round(timeline.duration_ms / FRAME_MS),
                       round(MAX_TIMELINE_MS / FRAME_MS) - SOUND_TAIL_FRAMES)
    mixed = np.zeros(audio_frames * FRAME_SAMPLES, dtype=np.float64)
    cues, last_sample = [], 0
    for frame in timeline.tracks.get('sound', ()):
        value = frame.value
        if 'voice' in value:
            voice = value['voice']
            vocal = synthesize(voice['emotion'], intensity=voice['intensity'],
                               personality=Personality(base_pitch=voice['pitch_hz']), seed=voice['seed'],
                               syllables=voice.get('syllables'))
            pcm = vocal.samples.astype(np.float64)
            onset, peak = vocal.timing.onset, vocal.timing.peak
        else:
            if load_sound is None:
                raise CreationError(_('A PCM provider is required for existing sounds.'))
            try:
                raw = load_sound(value['sound'])
            except (KeyError, OSError, ValueError) as exc:
                raise CreationError(_('Existing sound unavailable.')) from exc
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
            onset = 0.
            peak = int(np.argmax(np.abs(pcm))) / ROBOT_SAMPLE_RATE if len(pcm) else 0.
        offset = round(frame.at_ms / FRAME_MS) * FRAME_SAMPLES
        count = max(0, min(len(pcm), len(mixed) - offset))
        if count < len(pcm):
            messages[_('Sound shortened to respect the maximum animation duration.')] = None
        if not count:
            continue
        pcm = pcm[:count].copy() * value['volume']
        if count < (len(vocal.samples) if 'voice' in value else len(source)):
            fade = min(count, round(.01 * ROBOT_SAMPLE_RATE))
            pcm[-fade:] *= np.linspace(1, 0, fade)
        mixed[offset:offset + count] += pcm
        last_sample = max(last_sample, offset + count)
        end_ms = frame.at_ms + count / ROBOT_SAMPLE_RATE * 1000
        cues.append({'at_ms': frame.at_ms, 'onset_ms': min(end_ms, frame.at_ms + onset * 1000),
                     'peak_ms': min(end_ms, frame.at_ms + peak * 1000), 'end_ms': end_ms})
    duration = timeline.duration_ms
    if last_sample:
        mixed = mixed[:last_sample]
        peak = float(np.max(np.abs(mixed)))
        if peak > MAX_AUDIO_PEAK:
            mixed *= MAX_AUDIO_PEAK / peak
            messages[_('Mix volume limited to protect the speaker.')] = None
        for index, packet in enumerate(pcm_to_packets(np.rint(mixed).astype(np.int16))):
            grid.setdefault(_frame_time(index), []).append(packet)
        duration = max(duration, _frame_time(math.ceil(last_sample / FRAME_SAMPLES) + SOUND_TAIL_FRAMES))
    # Clear lights even if the final authored keyframe leaves them on.
    if timeline.tracks.get('lights'):
        grid.setdefault(timeline.duration_ms, []).append(AnimBackpackLights(colors=(0,) * 5))
    grid.setdefault(duration, [])
    clip = CompiledTimeline(grid, duration, messages, cues)
    clip.pcm = np.rint(mixed[:last_sample]).astype(np.int16)
    return clip
