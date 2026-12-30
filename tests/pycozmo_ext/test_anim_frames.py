"""
Keyframe times and animation frames in MotionMixin.play_anim_ppclip().
"""

from typing import Any

import numpy as np

from pycozmo import anim
from pycozmo import audio
from pycozmo import protocol_encoder
from ext_client import Client
from fakes import FakeAnimationController


def play(keyframes: dict[int, list[Any]]) -> list[tuple[Any, Any, Any]]:
    cli = Client()
    controller = FakeAnimationController()
    cli.anim_controller = controller  # type: ignore[assignment]
    cli.play_anim_ppclip(anim.PreprocessedClip(keyframes))
    # Without the frames that start and end the animation.
    return controller.frames[1:-1]


def packets(count: int) -> list[protocol_encoder.OutputAudio]:
    pcm = (np.arange(count * audio.SAMPLES_PER_FRAME) % 1000).astype(np.int16)
    return audio.encode_pcm(pcm)


def test_audio_on_a_33_ms_grid_is_not_dropped(caplog: Any) -> None:
    # Frames are 1000/30 ms long: on a 33 ms grid, the 51st packet falls in the same frame as the 50th.
    pkts = packets(120)
    frames = play({i * 33: [pkt] for i, pkt in enumerate(pkts)})
    sent = [audio_pkt for audio_pkt, _, _ in frames if audio_pkt is not None]
    assert sent == pkts
    assert "audio packet(s) of the animation fell in a frame that already had one" in caplog.text


def test_a_moved_audio_packet_takes_the_next_free_frame(caplog: Any) -> None:
    a, b, c = packets(3)
    image = protocol_encoder.DisplayImage(image=b"\x00")
    frames = play({0: [a], 10: [b, image], 66: [c]})
    # b falls in frame 0 with a, and moves to frame 1; the image stays in frame 0.
    assert [f[0] for f in frames] == [a, b, c]
    assert frames[0][1] is image


def test_audio_in_distinct_frames_is_not_moved(caplog: Any) -> None:
    pkts = packets(30)
    frames = play({round(i * 1000 / 30): [pkt] for i, pkt in enumerate(pkts)})
    assert [f[0] for f in frames] == pkts
    assert "fell in a frame" not in caplog.text
