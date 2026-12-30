from typing import Any

import numpy as np

from pycozmo import anim_encoder
from pycozmo import audio
from pycozmo import protocol_encoder
from fakes import FakeAnimationController
from ext_client import Client
from cozmonaute.pycozmo_ext import clips


def play_with_audio(clip: anim_encoder.AnimClip, num_audio_pkts: int) -> list[tuple[Any, Any, Any]]:
    """ Frames that play_anim_ppclip() sends for a clip and some silent sound. """
    cli = Client()
    cli.anim_controller = FakeAnimationController()  # type: ignore[assignment]
    audio_pkts = audio.encode_pcm(np.zeros(num_audio_pkts * audio.SAMPLES_PER_FRAME, dtype=np.int16))
    cli.play_anim_ppclip(clips.preprocess(clip), audio_pkts)
    frames: list[tuple[Any, Any, Any]] = cli.anim_controller.frames  # type: ignore[attr-defined]
    # The first frame starts the animation and the last one ends it.
    assert frames[0][0] is None and frames[-1][0] is None
    assert [audio_pkt for audio_pkt, _, _ in frames[1:-1] if audio_pkt] == audio_pkts
    return frames


def test_sound_keeps_its_offset_to_a_late_first_keyframe() -> None:
    clip = anim_encoder.AnimClip("audio", [
        anim_encoder.AnimHeadAngle(trigger_time_ms=100, duration_ms=33, angle_deg=10),
    ])
    frames = play_with_audio(clip, 6)
    assert [i - 1 for i, (_, _, pkts) in enumerate(frames)
            if any(isinstance(pkt, protocol_encoder.AnimHead) for pkt in pkts or ())] == [3]


def test_long_sound_is_cut_at_the_playback_limit() -> None:
    clip = anim_encoder.AnimClip("audio", [
        anim_encoder.AnimHeadAngle(trigger_time_ms=0, duration_ms=33, angle_deg=10),
    ])
    cli = Client()
    cli.anim_controller = FakeAnimationController()  # type: ignore[assignment]
    cli.play_anim_ppclip(clips.preprocess(clip),
                         audio.encode_pcm(np.ones(1000 * audio.SAMPLES_PER_FRAME, dtype=np.int16)))
    assert len(cli.anim_controller.frames) == 30 * 30  # type: ignore[attr-defined]
