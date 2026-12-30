"""Fakes shared by these tests."""

from typing import Any

from pycozmo import protocol_encoder


class FakeConnection:
    """ Records sent packets instead of sending them to a robot. """

    def __init__(self) -> None:
        self.sent: list[protocol_encoder.Packet] = []
        self.events: list[Any] = []

    def send(self, pkt: protocol_encoder.Packet) -> None:
        self.sent.append(pkt)

    def post_event(self, evt: Any, *args: Any) -> None:
        self.events.append(evt)


class FakeClient:

    def __init__(self) -> None:
        self.conn = FakeConnection()


class FakeAnimationController:

    def __init__(self) -> None:
        self.frames: list[tuple[Any, Any, Any]] = []

    def play_anim_frame(self, audio_pkt: Any, image_pkt: Any, pkts: Any) -> None:
        self.frames.append((audio_pkt, image_pkt, pkts))

    def cancel_anim(self) -> None:
        pass
