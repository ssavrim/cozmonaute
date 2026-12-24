"""The editor's former compiler of v2 timelines (Cozmonaute 431cf02), kept as the reference of the equivalence tests.

Timelines now compile to FlatBuffers clips (``cozmonaute.creation_clips``) and play like original clips. This copy
renders a timeline straight to packets, as the console did before: the tests compare both paths.
"""
import math

import numpy as np
from pycozmo.anim import PreprocessedClip

from cozmonaute.animation_editor import (FRAME_MS, MAX_AUDIO_PEAK, MAX_TIMELINE_MS, SOUND_TAIL_FRAMES, _frame_time,
                                         _timeline, sample_timeline)
from cozmonaute.audio import FRAME_SAMPLES, ROBOT_SAMPLE_RATE, pcm_to_packets
from cozmonaute.creations import CreationError, MAX_DURATION_MS
from cozmonaute.i18n import _
from cozmonaute.sequences import procedural_image
from cozmonaute.vocalizations import Personality, synthesize


class CompiledTimeline(PreprocessedClip):
    """Playable packets with validation feedback and sound synchronization cues."""

    def __init__(self, keyframes, duration_ms, messages, sound_cues):
        super().__init__(keyframes)
        self.duration_ms = duration_ms
        self.messages = tuple(messages)
        self.sound_cues = tuple(sound_cues)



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
