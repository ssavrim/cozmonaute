"""
The animation controller streaming to a model of the robot.

The model follows what the fork measured on robots (see AnimationController): the robot plays one frame every 1/30 s
from a buffer of about 8 KB, drops what does not fit and never counts it as played, reports AnimationState late, and
sends no AnimationEnded for an animation with sound. Packets can be held on the way, as by Wi-Fi.
"""

from collections import deque
from types import SimpleNamespace
from typing import Any

import pytest

from pycozmo import event, protocol_encoder as pe
from cozmonaute.pycozmo_ext import anim_controller
from cozmonaute.pycozmo_ext.anim_controller import AnimationController


AUDIO = {"OutputAudio", "OutputSilence"}


class Clock:

    def __init__(self) -> None:
        self.now = 100.0

    def monotonic(self) -> float:
        return self.now

    def perf_counter(self) -> float:
        return self.now


class RobotModel:

    def __init__(self, controller: AnimationController, clock: Clock, *, buffer_bytes: int = 8000,
                 report_delay: int = 3) -> None:
        self.controller = controller
        self.clock = clock
        self.buffer_bytes = buffer_bytes
        self.report_delay = report_delay
        self.frames: deque[list[tuple[str, int]]] = deque()
        self.dropping = False
        self.in_flight: list[tuple[pe.Packet, int]] = []
        self.stalled_until = 0
        self.tick = 0
        self.frames_played = 0
        #: Whether the reports count the frames played.
        self.count_frames = True
        self.bytes_played = 0
        self.dropped_frames = 0
        self.sound_played = 0
        self.animating: int | None = None
        self.animation_has_sound = False
        self.reports: deque[tuple[int, pe.AnimationState]] = deque()
        self.events: list[Any] = []

    # The connection of the client.

    def send(self, pkt: pe.Packet) -> None:
        self.in_flight.append((pkt, self.tick))

    def post_event(self, evt: Any, *args: Any) -> None:
        self.events.append(evt)

    def stall(self, ticks: int) -> None:
        """ Hold every packet on the way for that long, then deliver them at once. """
        self.stalled_until = self.tick + ticks

    def _receive(self, pkt: pe.Packet) -> None:
        name = type(pkt).__name__
        size = len(pkt) + 1
        if name in AUDIO or not self.frames and not self.dropping:
            waiting = sum(size for frame in self.frames for _, size in frame)
            self.dropping = waiting + size > self.buffer_bytes
            if self.dropping:
                self.dropped_frames += 1
                return
            self.frames.append([])
        if self.dropping:
            return
        self.frames[-1].append((name, size))

    def step(self) -> None:
        """ One robot frame: receive, play a frame, report. """
        self.tick += 1
        if self.tick >= self.stalled_until:
            for pkt, _ in self.in_flight:
                self._receive(pkt)
            self.in_flight.clear()
        if self.frames:
            frame = self.frames.popleft()
            for name, size in frame:
                self.bytes_played += size
                if name == "OutputAudio":
                    self.sound_played += 1
                    if self.animating is not None:
                        self.animation_has_sound = True
                elif name == "StartAnimation":
                    self.animating, self.animation_has_sound = 1, False
                elif name == "EndAnimation":
                    if self.animating is not None and not self.animation_has_sound:
                        self.controller._on_animation_ended(None, pe.AnimationEnded(anim_id=0))
                    self.animating = None
            if any(name in AUDIO for name, _ in frame) and self.count_frames:
                self.frames_played += 1
        if self.tick % 2 == 0:
            self.reports.append((self.tick + self.report_delay, pe.AnimationState(
                num_anim_bytes_played=self.bytes_played, num_audio_frames_played=self.frames_played)))
        while self.reports and self.reports[0][0] <= self.tick and self.tick >= self.stalled_until:
            self.controller._on_animation_state(None, self.reports.popleft()[1])


class Stream:
    """ The controller thread and the robot, one frame period at a time. """

    def __init__(self, monkeypatch: pytest.MonkeyPatch, **robot: Any) -> None:
        self.clock = Clock()
        monkeypatch.setattr(anim_controller, "time", self.clock)
        self.robot: RobotModel
        self.controller = AnimationController(SimpleNamespace(conn=self))  # type: ignore[arg-type]
        self.robot = RobotModel(self.controller, self.clock, **robot)
        self.controller.animations_enabled = True
        self.wait = 0
        self.warnings: list[str] = []
        self.next_id = 1

    def send(self, pkt: pe.Packet) -> None:
        self.robot.send(pkt)

    def post_event(self, evt: Any, *args: Any) -> None:
        self.robot.post_event(evt)

    def run(self, seconds: float) -> None:
        for _ in range(round(seconds * 30)):
            if self.wait:
                self.wait -= 1
            for _ in range(100):
                if self.wait:
                    break
                self.wait = self.controller._sleeps_after(self.controller._run_frame())
            self.clock.now += 1 / 30
            self.robot.step()

    def clip(self, frames: int, *, sound: bool) -> None:
        """ Queue a clip as Client.play_anim_ppclip() does. """
        ctrl = self.controller
        with ctrl.animation_submission(False, frames + 2):
            ctrl.cancel_anim()
            ctrl.play_anim_frame(None, None, [pe.StartAnimation(anim_id=self.next_id)])
            for _ in range(frames):
                ctrl.play_anim_frame(pe.OutputAudio(samples=bytes(744)) if sound else None,
                                     pe.DisplayImage(image=bytes(200)), [])
            ctrl.play_anim_frame(None, None, [pe.EndAnimation()])
        self.next_id += 1

    def speech(self, frames: int) -> None:
        self.controller.play_audio([pe.OutputAudio(samples=bytes(744)) for _ in range(frames)])


@pytest.fixture
def stream(monkeypatch: pytest.MonkeyPatch) -> Stream:
    return Stream(monkeypatch)


def timeouts(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if "Cancelling animation" in r.getMessage()]


def test_clips_with_sound_complete_without_timeout(stream: Stream, caplog: pytest.LogCaptureFixture) -> None:
    stream.run(1)
    for _ in range(5):
        stream.clip(60, sound=True)
        stream.run(3)
    assert stream.robot.events.count(event.EvtAnimationCompleted) == 5
    assert not timeouts(caplog)


def lose_frames(stream: Stream) -> None:
    """ Packets held for 2 s while sentences play, three times. """
    # The controller sends what it believes lost, then the held packets arrive with it: what does not fit in the
    # buffer of the robot is dropped, never counted as played.
    stream.run(1)
    for _ in range(3):
        stream.speech(150)
        stream.run(0.5)
        stream.robot.stall(60)
        stream.run(8)
    assert stream.robot.dropped_frames > 30


def test_lost_frames_do_not_make_every_later_clip_time_out(monkeypatch: pytest.MonkeyPatch,
                                                           caplog: pytest.LogCaptureFixture) -> None:
    stream = Stream(monkeypatch)
    lose_frames(stream)
    stream.run(3)
    caplog.clear()

    for _ in range(4):
        stream.clip(45, sound=True)
        stream.run(5)
    assert not timeouts(caplog)
    assert stream.robot.events.count(event.EvtAnimationCompleted) == 4


def test_lost_frames_do_not_slow_sound_outside_animations(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = Stream(monkeypatch)
    lose_frames(stream)
    stream.run(3)

    # A sentence after that goes at 30 frames per second, as the robot plays it, not at 15.
    before = stream.robot.sound_played
    stream.speech(60)
    stream.run(2.5)
    assert stream.robot.sound_played - before == 60


def test_sound_queued_after_an_unconfirmed_animation_is_kept(stream: Stream, caplog: pytest.LogCaptureFixture) -> None:
    stream.run(1)
    stream.robot.count_frames = False         # The end of the animation is never confirmed.
    stream.clip(30, sound=True)
    stream.run(0.5)
    stream.speech(150)
    stream.run(15)
    assert stream.robot.sound_played == 30 + 150
    assert not timeouts(caplog)
    assert stream.robot.events.count(event.EvtAnimationCompleted) == 1


def test_an_animation_that_cannot_be_sent_is_still_cancelled(stream: Stream, caplog: pytest.LogCaptureFixture) -> None:
    stream.run(1)
    stream.clip(30, sound=True)
    stream.controller.animations_enabled = False
    stream.run(5)
    assert len(timeouts(caplog)) == 1
    assert "0 of 32 frames sent" in timeouts(caplog)[0]
    assert stream.controller.queue.is_empty()
    assert not stream.controller.playing_animation


def test_sound_pending_until_the_robot_plays_it(stream: Stream) -> None:
    stream.run(1)
    assert not stream.controller.sound_pending()
    stream.speech(30)
    assert stream.controller.sound_pending()
    stream.run(1.1)                           # every frame sent, the last ones not yet played
    assert not stream.controller.queue.audio_queue
    assert stream.robot.sound_played < 30
    assert stream.controller.sound_pending()
    stream.run(0.3)
    assert stream.robot.sound_played == 30
    assert not stream.controller.sound_pending()


def test_sound_pending_ends_without_reports(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = Stream(monkeypatch, report_delay=10 ** 6)
    stream.run(1)
    stream.speech(30)
    stream.run(1.5)
    assert stream.controller.sound_pending()
    stream.run(AnimationController.LEAD_FRAMES / 30 + 2)
    assert not stream.controller.sound_pending()


def test_wrong_reports_do_not_send_frames_back_to_back_without_end(stream: Stream) -> None:
    ctrl = stream.controller
    ctrl.frames_sent = 100
    ctrl._on_animation_state(None, pe.AnimationState(num_audio_frames_played=0))
    ctrl.frames_sent = 0                      # Every report now says that more was played than sent.
    sleeps = [ctrl._sleeps_after(True) for _ in range(3 * AnimationController.MAX_BURST)]
    assert sleeps.count(0) <= 3 * (AnimationController.MAX_BURST - 1)
    assert sleeps.count(1) >= 3


def test_cancel_releases_an_animation_with_sound(stream: Stream) -> None:
    stream.run(1)
    stream.clip(60, sound=True)
    stream.run(0.5)
    ctrl = stream.controller
    ctrl._on_animation_started(None, pe.AnimationStarted(anim_id=1))
    assert (ctrl.playing_animation, ctrl.streaming_animation) == (True, True)
    ctrl.cancel_anim()
    assert (ctrl.playing_animation, ctrl.streaming_animation) == (False, False)
