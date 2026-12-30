"""

Packets of an animation clip, from PyCozmo's ``anim.PreprocessedClip.from_anim_clip()``, with keyframe type filters,
head and lift variability, speed limits, event keyframes and face animations that replace procedural faces.
See docs/specs/pycozmo/animation-stream.md.

"""

from collections.abc import Iterable
import copy
import pathlib
import random
from typing import Any

from pycozmo import anim
from pycozmo import anim_encoder
from pycozmo import anim_renderer
from pycozmo import image_encoder
from pycozmo import protocol_encoder
from pycozmo.logger import logger


__all__ = [
    "MAX_BODY_SPEED_MMPS",
    "MAX_BODY_TURN_SPEED_DEGPS",

    "preprocess",
]


#: Speed limit of straight and arc motions.
MAX_BODY_SPEED_MMPS = 220
#: Speed limit of turns in place.
MAX_BODY_TURN_SPEED_DEGPS = 300
#: Duration of an animation frame, in milliseconds, as in anim.FRAME_MS.
FRAME_MS = 33


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, value))


def _vary(value: int, variability: int, rng: random.Random | None) -> int:
    """ Draw from [value - variability, value + variability]. """
    if variability <= 0:
        return value
    return (rng or random).randint(value - variability, value + variability)


def _limit(keyframe: anim_encoder.AnimKeyframe, rng: random.Random | None) -> anim_encoder.AnimKeyframe:
    """ Copy of a keyframe with its variability drawn and its values within the ranges of the robot. """
    if isinstance(keyframe, anim_encoder.AnimHeadAngle):
        keyframe = copy.copy(keyframe)
        keyframe.angle_deg = _clamp(_vary(keyframe.angle_deg, keyframe.variability_deg, rng), -128, 127)
        keyframe.duration_ms = _clamp(keyframe.duration_ms, 0, 0xffff)
    elif isinstance(keyframe, anim_encoder.AnimLiftHeight):
        keyframe = copy.copy(keyframe)
        keyframe.height_mm = _clamp(_vary(keyframe.height_mm, keyframe.variability_mm or 0, rng), 0, 255)
        keyframe.duration_ms = _clamp(keyframe.duration_ms, 0, 0xffff)
    elif isinstance(keyframe, anim_encoder.AnimBodyMotion):
        keyframe = copy.copy(keyframe)
        if keyframe.radius_mm == "POINT_TURN":
            keyframe.radius_mm = "TURN_IN_PLACE"
        elif keyframe.radius_mm not in ("STRAIGHT", "TURN_IN_PLACE"):
            keyframe.radius_mm = float(keyframe.radius_mm)
        limit = MAX_BODY_TURN_SPEED_DEGPS if keyframe.radius_mm == "TURN_IN_PLACE" else MAX_BODY_SPEED_MMPS
        keyframe.speed = _clamp(keyframe.speed, -limit, limit)
    return keyframe


def _prepare_clip(clip: anim_encoder.AnimClip, allowed_types: Any = None,
                 rng: random.Random | None = None) -> anim_encoder.AnimClip:
    """
    Copy of a clip with only the keyframes of allowed_types (all for None), their variability drawn from rng (the
    module generator by default) and their values within the ranges of the robot.
    """
    return anim_encoder.AnimClip(clip.name, [
        _limit(keyframe, rng) for keyframe in clip.keyframes
        if allowed_types is None or isinstance(keyframe, allowed_types)])


def _event_packet(keyframe: anim_encoder.AnimEvent, clip_name: str) -> list[protocol_encoder.Packet]:
    """ Packet of an event keyframe. The robot reports it back with AnimationEvent when it plays it. """
    try:
        event_type = protocol_encoder.AnimEventType[keyframe.event_id]
    except KeyError:
        logger.warning("Ignoring unknown animation event '{}' in clip '{}'.".format(keyframe.event_id, clip_name))
        return []
    return [protocol_encoder.AnimEvent(event_id=event_type)]


def _remove_covered_faces(keyframes: dict[int, list[protocol_encoder.Packet]],
                         sprite_anims: Iterable[anim_encoder.AnimFaceAnimation],
                         face_anim_dir: str | pathlib.Path | None) -> None:
    """ Remove the procedural faces during face animations, whose images are the last ones of their frames. """
    for sprite_anim in sprite_anims:
        start = sprite_anim.trigger_time_ms
        count = len(anim_renderer.load_face_sprites(face_anim_dir, sprite_anim.anim_name))
        for time_ms in [t for t in keyframes if start <= t < start + count * FRAME_MS]:
            pkts = keyframes[time_ms]
            images = [pkt for pkt in pkts if isinstance(pkt, protocol_encoder.DisplayImage)]
            covered = images[:-1] if (time_ms - start) % FRAME_MS == 0 else images
            pkts[:] = [pkt for pkt in pkts if not any(pkt is image for image in covered)]
            if not pkts:
                del keyframes[time_ms]


def preprocess(clip: anim_encoder.AnimClip, *, allowed_types: Any = None, rng: random.Random | None = None,
               face_anim_dir: str | pathlib.Path | None = None,
               interpolate_faces: bool = True) -> anim.PreprocessedClip:
    """
    Packets of the keyframes of allowed_types (all for None) in a clip, by time in ms.

    rng draws the variability of the head and the lift. Face animations are skipped without face_anim_dir. The sound
    is not included (see wwise_audio). PyCozmo draws the faces between two procedural face keyframes, as the original
    application does; interpolate_faces=False keeps each face until the next keyframe, for clips that have a keyframe
    for each change.
    """
    prepared = _prepare_clip(clip, allowed_types, rng)
    faces: list[anim_encoder.AnimProceduralFace] = []
    if not interpolate_faces:
        faces = [keyframe for keyframe in prepared.keyframes if isinstance(keyframe, anim_encoder.AnimProceduralFace)]
        prepared = anim_encoder.AnimClip(clip.name, [
            keyframe for keyframe in prepared.keyframes if not isinstance(keyframe, anim_encoder.AnimProceduralFace)])
    ppclip = anim.PreprocessedClip.from_anim_clip(prepared, face_anim_dir)
    for face in faces:
        image = image_encoder.ImageEncoder(anim.PreprocessedClip.keyframe_to_im(face)).encode()
        ppclip.keyframes.setdefault(face.trigger_time_ms, []).insert(
            0, protocol_encoder.DisplayImage(image=bytes(image)))
    for keyframe in prepared.keyframes:
        if isinstance(keyframe, anim_encoder.AnimEvent):
            for pkt in _event_packet(keyframe, clip.name):
                ppclip.keyframes.setdefault(keyframe.trigger_time_ms, []).append(pkt)
    _remove_covered_faces(ppclip.keyframes, [keyframe for keyframe in prepared.keyframes
                                             if isinstance(keyframe, anim_encoder.AnimFaceAnimation)], face_anim_dir)
    # The keyframes left out still count in the duration of the clip.
    duration_ms = max((getattr(keyframe, "trigger_time_ms", 0) + getattr(keyframe, "duration_ms", 0)
                       for keyframe in clip.keyframes), default=0)
    return anim.PreprocessedClip(ppclip.keyframes, max(duration_ms, ppclip.duration_ms))
