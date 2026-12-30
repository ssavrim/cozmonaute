import struct
from unittest.mock import patch

import pytest

from pycozmo import protocol_encoder

from cozmonaute.pycozmo_ext import wem
from ext_client import Client


def _report(frames_played):
    """ The fields of AnimationState that the animation controller reads. """
    from types import SimpleNamespace
    return SimpleNamespace(num_audio_frames_played=frames_played, num_anim_bytes_played=0)


def test_animation_controller_keeps_a_lead_on_the_robot():
    from types import SimpleNamespace
    from cozmonaute.pycozmo_ext import anim_controller
    ctrl = anim_controller.AnimationController(SimpleNamespace())
    assert ctrl.frame_sleeps() == 1                 # no report yet: real time
    ctrl.frames_sent = 3
    ctrl._on_animation_state(None, _report(500))
    assert ctrl.lead() == 0 and ctrl.frame_sleeps() == 0   # fill the lead at once
    ctrl.frames_sent = 3 + ctrl.LEAD_FRAMES
    assert ctrl.frame_sleeps() == 1
    ctrl.frames_sent += ctrl.LEAD_SLACK + 1
    assert ctrl.frame_sleeps() == 2                 # drain an excess
    ctrl._on_animation_state(None, _report(500 + ctrl.LEAD_SLACK + 1))
    assert ctrl.lead() == ctrl.LEAD_FRAMES
    # No burst while an animation is streamed.
    ctrl.streaming_animation = True
    ctrl.frames_sent = 3
    ctrl._on_animation_state(None, _report(500 + 3 + 100))
    # The robot never plays more than it was sent: the lead does not go below 0.
    assert ctrl.lead() == 0 and ctrl.frame_sleeps() == 1


def test_sound_lead_fits_the_buffer_of_the_robot():
    from cozmonaute.pycozmo_ext import anim_controller
    assert anim_controller.AnimationController.LEAD_FRAMES <= 7


def test_late_cube_disconnect_does_not_remove_reused_slot():
    client = Client()
    typ = protocol_encoder.ObjectType.Block_LIGHTCUBE1
    client._on_object_connection_state(None, protocol_encoder.ObjectConnectionState(
        object_id=1, factory_id=1, object_type=typ, connected=True))
    client._on_object_connection_state(None, protocol_encoder.ObjectConnectionState(
        object_id=1, factory_id=2, object_type=typ, connected=True))
    client._on_object_connection_state(None, protocol_encoder.ObjectConnectionState(
        object_id=1, factory_id=1, object_type=typ, connected=False))
    assert client.connected_objects[1]['factory_id'] == 2
    client._on_object_connection_state(None, protocol_encoder.ObjectConnectionState(
        object_id=1, factory_id=2, object_type=typ, connected=False))
    assert client.connected_objects == {}
    client._on_object_connection_state(None, protocol_encoder.ObjectConnectionState(
        object_id=1, factory_id=3, object_type=typ, connected=True))
    client._on_object_connection_state(None, protocol_encoder.ObjectConnectionState(
        object_id=1, factory_id=0, object_type=typ, connected=False))
    assert client.connected_objects == {}


def _wem(format_tag, channels, rate, data, fmt_extra=b""):
    """ WEM file; IMA ADPCM blocks are 0x24 bytes per channel. """
    fmt = struct.pack('<HHIIHHHH', format_tag, channels, rate, 0, 0x24 * channels, 4, 2, 0) + fmt_extra
    body = b'WAVE' + b'fmt ' + struct.pack('<I', len(fmt)) + fmt + b'data' + struct.pack('<I', len(data)) + data
    return b'RIFF' + struct.pack('<I', len(body)) + body


def _ima_blocks(levels):
    """ IMA ADPCM blocks of constant levels (code 0 at step index 0 adds nothing). """
    return b''.join(struct.pack('<hbB', level, 0, 0) + bytes(32) for level in levels)


def test_play_anim_ppclip_places_keyframes_on_consecutive_frames():
    # Consecutive 33 ms keyframes (an audio stream) must not get empty frames
    # in between; a 99 ms gap gets exactly two empty frames.
    from types import SimpleNamespace
    from pycozmo import anim, protocol_encoder
    frames = []
    ctrl = SimpleNamespace(play_anim_frame=lambda a, i, p: frames.append(a), cancel_anim=lambda: None)
    cli = SimpleNamespace(anim_controller=ctrl, _next_anim_id=0, cancel_anim=lambda: None)
    audio = [protocol_encoder.OutputAudio(samples=bytes([n]) * 744) for n in range(4)]
    clip = anim.PreprocessedClip({0: [audio[0]], 33: [audio[1]], 66: [audio[2]], 165: [audio[3]]})
    Client.play_anim_ppclip(cli, clip)
    body = frames[1:-1]                      # StartAnimation / EndAnimation frames
    assert [f.samples[0] if f else None for f in body] == [0, 1, 2, None, None, 3]


def test_animation_ids_wrap_around_after_255():
    from pycozmo import anim
    client = Client()
    client._next_anim_id = 255
    clip = anim.PreprocessedClip()
    with patch.object(client, 'cancel_anim'), patch.object(client.anim_controller, 'play_anim_frame'):
        client.play_anim_ppclip(clip)
        assert client._next_anim_id == 1
        client.play_anim_ppclip(clip)
        assert client._next_anim_id == 2


def test_play_anim_ppclip_puts_keyframes_of_a_frame_together():
    from types import SimpleNamespace
    from pycozmo import protocol_encoder as pe
    sent = []
    cli = Client.__new__(Client)
    cli._next_anim_id = 1
    cli.anim_controller = SimpleNamespace(cancel_anim=lambda: None,
                                          play_anim_frame=lambda a, i, p: sent.append((a, i, p)))
    audio = [pe.OutputAudio(samples=bytes(744)) for _ in range(3)]
    keyframes = {0: [audio[0]], 5: [pe.AnimHead(duration_ms=100, angle_deg=5)],
                 12: [pe.AnimBody(speed=10), pe.AnimBody(speed=20)],
                 33: [audio[1]], 66: [audio[2]]}
    cli.play_anim_ppclip(SimpleNamespace(keyframes=keyframes))
    # StartAnimation, frames 0, 1, 2, EndAnimation: no frame per keyframe, no empty frame in between.
    assert len(sent) == 5
    assert sent[1][0] is audio[0]
    assert [type(p) for p in sent[1][2]] == [pe.AnimHead, pe.AnimBody]
    assert sent[1][2][1].speed == 20
    assert sent[2][0] is audio[1] and sent[3][0] is audio[2]


def test_animation_completion_from_the_frame_count():
    from types import SimpleNamespace
    from pycozmo import event
    from cozmonaute.pycozmo_ext import anim_controller
    posted = []
    cli = SimpleNamespace(conn=SimpleNamespace(post_event=lambda *args: posted.append(args[0])))
    ctrl = anim_controller.AnimationController(cli)
    ctrl.frames_sent = 10
    ctrl._on_animation_state(None, _report(100))      # base: 90
    ctrl.frames_sent = 40
    ctrl._end_frame = 40                                    # EndAnimation was the 40th frame sent
    ctrl._on_animation_state(None, _report(120))      # 30 frames played
    assert posted == []
    ctrl.frames_sent = 60                                   # idle frames after the end
    ctrl._on_animation_state(None, _report(135))      # 45 frames played
    assert posted == [event.EvtAnimationCompleted]
    ctrl._on_animation_ended(None, None)                    # a late AnimationEnded is not reported twice
    assert posted == [event.EvtAnimationCompleted]
    ctrl._on_animation_ended(None, None)                    # one that stands alone is
    assert posted == [event.EvtAnimationCompleted] * 2


def test_animation_ended_during_streaming_is_the_reply_to_a_cancel():
    from types import SimpleNamespace
    from pycozmo import event
    from cozmonaute.pycozmo_ext import anim_controller
    posted = []
    cli = SimpleNamespace(conn=SimpleNamespace(post_event=lambda *args: posted.append(args[0]), send=lambda pkt: None))
    ctrl = anim_controller.AnimationController(cli)
    ctrl.streaming_animation = True
    ctrl._on_animation_ended(None, None)
    assert posted == []
    ctrl.cancel_anim()
    assert not ctrl.streaming_animation
    ctrl._on_animation_ended(None, None)
    assert posted == [event.EvtAnimationCompleted]


def test_decode_wem_mixes_channels():
    samples, rate = wem.decode_wem(_wem(0x0002, 2, 44100, _ima_blocks([1000, 3000] * 10)))
    assert rate == 44100 and samples[100] == 2000


def test_decode_wem_rejects_other_data():
    with pytest.raises(ValueError, match='decoding failed'):
        wem.decode_wem(b'RIFF\x04\0\0\0WAVX')


def test_codebooks_are_kept_out_of_the_prepared_resources(tmp_path, monkeypatch):
    from pycozmo.audiokinetic import exception
    monkeypatch.setenv('PYCOZMO_DIR', str(tmp_path))
    assert wem.codebooks_path().parent == tmp_path / 'wwise'
    assert wem.codebooks() is None
    with pytest.raises(exception.AudioKineticIOError):
        wem.decode_wem(_wem(0xffff, 1, 22050, bytes(64), fmt_extra=bytes(0x42 - 16)))


def test_client_keeps_the_animation_settings():
    # The streaming controller replaces PyCozmo's after it was set up.
    controller = Client().anim_controller
    assert controller.animations_enabled and controller.procedural_face_enabled
    controller = Client(enable_procedural_face=False).anim_controller
    assert controller.animations_enabled and not controller.procedural_face_enabled
