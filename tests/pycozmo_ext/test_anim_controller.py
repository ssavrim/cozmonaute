import pytest

from pycozmo import protocol_encoder
from cozmonaute.pycozmo_ext.anim_controller import AnimationController
from fakes import FakeClient


@pytest.fixture
def controller() -> AnimationController:
    ctrl = AnimationController(FakeClient())  # type: ignore[arg-type]
    ctrl.animations_enabled = True
    return ctrl


def report(controller: AnimationController, bytes_played: int) -> None:
    controller._on_animation_state(None, protocol_encoder.AnimationState(
        num_anim_bytes_played=bytes_played, num_audio_frames_played=0))


def send_all(controller: AnimationController) -> int:
    sent = 0
    while controller.queue.audio_queue and controller._run_frame():
        sent += 1
    return sent


# Sound frames are held while the buffer of the robot is full.

def test_sound_waits_for_room(controller: AnimationController) -> None:
    report(controller, 1000)
    frame = protocol_encoder.OutputAudio(samples=bytes(744))
    controller.play_audio([frame] * 20)

    assert send_all(controller) == 8
    pending = controller.bytes_pending()
    assert pending is not None
    assert pending <= AnimationController.BUFFER_BYTES
    assert len(controller.queue.audio_queue) == 12

    # Two frames played: two more can go.
    report(controller, 1000 + 2 * (len(frame) + 1 + 5))
    assert send_all(controller) == 2


def test_held_sound_is_sent_after_lost_bytes(controller: AnimationController) -> None:
    report(controller, 0)
    controller.play_audio([protocol_encoder.OutputAudio(samples=bytes(744))] * 20)
    send_all(controller)
    assert not controller._run_frame()

    # The robot plays nothing more: the bytes counted as waiting are lost.
    controller._progress_at -= AnimationController.STALL_TIMEOUT
    assert controller._run_frame()
    pending = controller.bytes_pending()
    assert pending is not None
    assert pending < 800


def test_silence_is_never_held(controller: AnimationController) -> None:
    report(controller, 0)
    controller.bytes_sent = 10 * AnimationController.BUFFER_BYTES
    assert controller._run_frame()
