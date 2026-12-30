"""

Animation controller for audio, image, and animation playback.

"""

import logging
import time
from typing import TYPE_CHECKING, Any
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from threading import Thread, Lock, RLock, current_thread
from collections import deque

from pycozmo.logger import logger
from pycozmo import protocol_encoder
from pycozmo import util
from pycozmo import robot
from pycozmo import event
from pycozmo import exception
from pycozmo import procedural_face
from pycozmo import image_encoder

if TYPE_CHECKING:
    from pycozmo.client import Client


#: DisplayImage data that clears the screen.
BLANK_IMAGE = b"\x3f\x3f"

#: How frames are streamed to the robot and what it reports, for diagnosis on a robot. Debug level, under
#: "pycozmo.animation".
logger_stream = logging.getLogger("pycozmo.animation.stream")


@dataclass
class _Submission:
    """ The animation being streamed, for the playback deadline and the diagnosis of an overrun. """
    at: float
    #: Playback length in frames, for the deadline, and frames queued.
    num_frames: int
    queued: int
    budget: float
    frames_before: int
    anim_id: int | None = None
    end_sent_at: float | None = None
    held: int = 0


class AnimationQueue:
    """ Synchronized animation queue class. """

    MAXLEN = 4500   # ~2.5 min of frames

    def __init__(self) -> None:
        self.lock = Lock()
        self.audio_queue: deque[protocol_encoder.OutputAudio | None] = deque(maxlen=self.MAXLEN)
        self.image_queue: deque[protocol_encoder.DisplayImage | None] = deque(maxlen=self.MAXLEN)
        self.pkt_queue: deque[Iterable[protocol_encoder.Packet] | None] = deque(maxlen=self.MAXLEN)

    def is_empty(self) -> bool:
        """ Return whether the queue is empty. """
        with self.lock:
            return not len(self.audio_queue) and \
                   not len(self.image_queue) and \
                   not len(self.pkt_queue)

    def put_audio(self, pkts: list[protocol_encoder.OutputAudio]) -> None:
        """ Queue audio frames. """
        with self.lock:
            if self.pkt_queue and len(self.audio_queue) + len(pkts) > self.MAXLEN:
                raise exception.NoSpace("Audio would displace an animation frame.")
            self.audio_queue.extend(pkts)

    def put_image(self, pkt: protocol_encoder.DisplayImage) -> None:
        """ Queue an image frame. """
        with self.lock:
            if self.pkt_queue and len(self.image_queue) == self.MAXLEN:
                raise exception.NoSpace("The animation image queue is full.")
            self.image_queue.append(pkt)

    def put_anim_frame(
            self,
            audio_pkt: protocol_encoder.OutputAudio | None,
            image_pkt: protocol_encoder.DisplayImage | None,
            pkts: Iterable[protocol_encoder.Packet] | None) -> None:
        """ Queue an animation frame with audio, an image and other packets, any of which may be None. """
        with self.lock:
            if max(len(self.audio_queue), len(self.image_queue), len(self.pkt_queue)) == self.MAXLEN:
                raise exception.NoSpace("The animation queue is full.")
            self.audio_queue.append(audio_pkt)
            self.image_queue.append(image_pkt)
            self.pkt_queue.append(pkts)

    def get(self) -> tuple[protocol_encoder.OutputAudio | None,
                           protocol_encoder.DisplayImage | None,
                           Iterable[protocol_encoder.Packet] | None]:
        """ Return the next frame's audio, image and other packets. Each is None when there is none. """
        with self.lock:
            # Audio
            try:
                audio_pkt = self.audio_queue.popleft()
            except IndexError:
                audio_pkt = None
            # Image
            try:
                image_pkt = self.image_queue.popleft()
            except IndexError:
                image_pkt = None
            # Action
            try:
                pkts = self.pkt_queue.popleft()
            except IndexError:
                pkts = None

        return audio_pkt, image_pkt, pkts

    def peek(self) -> tuple[protocol_encoder.OutputAudio | None, protocol_encoder.DisplayImage | None]:
        """ The sound and the image of the next frame, without taking them. """
        with self.lock:
            return (self.audio_queue[0] if self.audio_queue else None,
                    self.image_queue[0] if self.image_queue else None)

    def clear(self) -> None:
        """ Clear the queue. """
        with self.lock:
            self.audio_queue.clear()
            self.image_queue.clear()
            self.pkt_queue.clear()


class AnimationController:
    """ Animation controller class. """

    #: Frames kept queued on the robot ahead of playback. The robot buffers
    #: animation frames and plays them on its own 30 fps clock; streaming each
    #: frame just in time turned every Wi-Fi delay longer than one frame into an
    #: audible gap. The lead is measured with AnimationState.num_audio_frames_played.
    LEAD_FRAMES = 7
    #: Extra lead tolerated before slowing down, to absorb clock drift.
    LEAD_SLACK = 3
    #: Bytes of frames that may wait on the robot. Its buffer holds about 8 KB (ten frames of sound) and what does
    #: not fit is discarded, never to be counted as played. The frame lead alone does not keep within it: the reports
    #: of the robot arrive late, and the controller went on sending sound, which lost parts of spoken sentences.
    BUFFER_BYTES = 6000
    #: A frame held for lack of room is sent after this long without the robot playing anything: the bytes counted as
    #: waiting on it were lost.
    STALL_TIMEOUT = 0.5
    #: Longest clip accepted. The longest original clip lasts 29.7 s.
    MAX_ANIMATION_SECONDS = 30.0
    #: Allow two buffer stalls and an additional interval for the robot's completion report.
    PLAYBACK_GRACE_SECONDS = 3 * STALL_TIMEOUT
    #: Allowed slowdown of playback: the frame timer never catches up after a late frame, and holds delay frames.
    PLAYBACK_SLOWDOWN = 1.25
    #: Frames the robot never counts as played, such as those that did not fit in its buffer, stay in the lead for
    #: good: past LEAD_FRAMES + LEAD_SLACK, frames went at 15 per second outside animations and the end of every
    #: animation came too late, until the next connection. The robot plays 30 frames per second while it has some.
    #: Over RESYNC_WINDOW, a robot that played less than RESYNC_PLAY_RATIO of that while the lead never fell below
    #: RESYNC_MIN_LEAD went without frames: after two such windows in a row, the lead loses its smallest value.
    RESYNC_WINDOW = 1.0
    RESYNC_MIN_LEAD = 3
    RESYNC_PLAY_RATIO = 0.75
    #: Most frames sent back to back to fill the lead, whatever the reports say.
    MAX_BURST = LEAD_FRAMES + LEAD_SLACK
    #: Period of the debug summary of the stream.
    STATS_PERIOD = 5.0

    def __init__(self, cli: "Client") -> None:
        self.cli = cli
        self.thread: Thread | None = None
        self.stop_flag = False
        self.queue = AnimationQueue()
        self._stream_lock = RLock()
        self._animation_deadline: float | None = None
        self._wheel_animation: tuple[Thread | None, int | None] | None = None
        self.num_audio_frames_played: int | None = None
        self.frames_sent = 0
        self._played_base: int | None = None
        #: Bytes of frames sent to the robot, and played by it as it reports.
        self.bytes_sent = 0
        self.num_anim_bytes_played: int | None = None
        self._bytes_base: int | None = None
        #: When the robot last reported that it had played more bytes.
        self._progress_at = 0.0
        self.playing_audio = False
        self.playing_animation = False
        #: True between the StartAnimation and the EndAnimation sent to the robot.
        self.streaming_animation = False
        self._streamed_anim_id: int | None = None
        #: Frames sent when EndAnimation went out; the animation is over when the robot has played them.
        self._end_frame: int | None = None
        #: Completion was already reported from the frame count or an automatic cancellation.
        self._completed_locally = False
        #: Number of the last frame sent with sound (frames_sent after it), and when it was sent.
        self._last_sound_frame: int | None = None
        self._last_sound_at = 0.0
        self._submission: _Submission | None = None
        #: Frames sent back to back so far.
        self._burst = 0
        #: Start of the current starvation window: time, frames played, smallest lead since.
        self._resync_window: tuple[float, int, int] | None = None
        self._starved_windows = 0
        #: The robot's count of frames that it dropped, from AnimationState.
        self.robot_drop_count: int | None = None
        self._stats: dict[str, int] = {}
        self._stats_at = 0.0
        self._stats_played: int | None = None
        # Whether an image, displayed with display_image(), is shown. Procedural face is paused while it is.
        self.image_displayed = False
        self.last_image_pkt = protocol_encoder.DisplayImage(image=BLANK_IMAGE)
        self.procedural_face = procedural_face.ProceduralFaceGenerator()
        self.face_generator = iter(self.procedural_face)
        self.animations_enabled = False
        self.procedural_face_enabled = False

    @property
    def anim_id(self) -> int | None:
        """
        ID of the last animation started with StartAnimation, upstream's name. Only its end completes the animation.
        """
        return self._streamed_anim_id

    @anim_id.setter
    def anim_id(self, anim_id: int | None) -> None:
        self._streamed_anim_id = anim_id

    def _clear_last_image_pkt(self) -> None:
        self.last_image_pkt = protocol_encoder.DisplayImage(image=BLANK_IMAGE)

    def start(self) -> None:
        """ Start the animation thread. """
        self.frames_sent = 0
        self.num_audio_frames_played = None
        self._played_base = None
        self._last_sound_frame = None
        self._resync_window = None
        self._starved_windows = 0
        self._reset_byte_count()
        self.thread = Thread(daemon=True, name=AnimationController.__name__, target=self._run)
        self.stop_flag = False
        self.thread.start()
        self.cli.add_handler(protocol_encoder.AnimationState, self._on_animation_state)
        self.cli.add_handler(protocol_encoder.Keyframe, self._on_keyframe)
        self.cli.add_handler(protocol_encoder.AnimationStarted, self._on_animation_started)
        self.cli.add_handler(protocol_encoder.AnimationEnded, self._on_animation_ended)
        self.cli.add_handler(event.EvtRobotAnimatingChange, self._on_animating_change)
        self.cli.add_handler(event.EvtRobotAnimBufferFullChange, self._on_anim_buffer_full_change)
        self.cli.add_handler(event.EvtRobotAnimatingIdleChange, self._on_amimating_idle_change)

    def stop(self) -> None:
        """ Stop the animation thread. """
        self.stop_flag = True
        if self.thread:
            self.thread.join()
            self.thread = None
        self.cancel_wheel_animation()

    def _on_animation_state(self, cli: Any, pkt: protocol_encoder.AnimationState) -> None:
        with self._stream_lock:
            self._update_animation_state(pkt)

    def _update_animation_state(self, pkt: protocol_encoder.AnimationState) -> None:
        played = pkt.num_audio_frames_played
        if self._played_base is None or (self.num_audio_frames_played is not None
                                         and played < self.num_audio_frames_played):
            if self._played_base is not None:
                logger_stream.debug("The robot's count of frames played went back from %d to %d: counting again.",
                                    self.num_audio_frames_played, played)
            # Assume everything sent so far has been played; this underestimates
            # the lead by the frames in flight, which only adds margin.
            self._played_base = played - self.frames_sent
            self._resync_window = None
        self.num_audio_frames_played = played
        lead = self.lead()
        if lead is not None and lead < 0:
            # The robot never plays more than it was sent: a negative lead sent frames back to back.
            self._played_base = played - self.frames_sent
        self.robot_drop_count = getattr(pkt, "client_drop_count", None)
        if pkt.num_anim_bytes_played != self.num_anim_bytes_played:
            self.num_anim_bytes_played = pkt.num_anim_bytes_played
            self._progress_at = time.monotonic()
        if self._bytes_base is None:
            self._bytes_base = pkt.num_anim_bytes_played - self.bytes_sent
        pending = self.bytes_pending()
        if pending is not None and pending < 0:
            self._bytes_base = int(pkt.num_anim_bytes_played) - self.bytes_sent
        self._check_starvation(time.monotonic())
        # The robot does not always send AnimationEnded (not when the animation has sound): the
        # animation is also over when it has played every frame sent up to EndAnimation.
        lead = self.lead()
        if self._end_frame is not None and lead is not None and lead <= self.frames_sent - self._end_frame:
            self._end_frame = None
            submission = self._submission
            if submission is not None:
                logger_stream.debug("Animation %s played %.2f s after its submission.", submission.anim_id,
                                    time.monotonic() - submission.at)
            self._finish_animation(locally=True)

    def _check_starvation(self, now: float) -> None:
        """ Remove from the lead the frames that the robot will never play (see RESYNC_WINDOW). """
        lead = self.lead()
        played = self.num_audio_frames_played
        if lead is None or played is None:
            return
        window = self._resync_window
        if window is None:
            self._resync_window = (now, played, lead)
            return
        start, played_at_start, smallest = window
        smallest = min(smallest, lead)
        if now - start < self.RESYNC_WINDOW:
            self._resync_window = (start, played_at_start, smallest)
            return
        expected = (now - start) * robot.FRAME_RATE
        starved = smallest >= self.RESYNC_MIN_LEAD and played - played_at_start < self.RESYNC_PLAY_RATIO * expected
        self._starved_windows = self._starved_windows + 1 if starved else 0
        if self._starved_windows >= 2:
            assert self._played_base is not None
            self._played_base -= smallest
            self._starved_windows = 0
            self._count("resyncs")
            logger_stream.debug("The robot played %d frames in %.2f s with a lead of at least %d: %d frames were "
                                "never played, the lead is now %s.", played - played_at_start, now - start,
                                smallest, smallest, self.lead())
        lead = self.lead()
        assert lead is not None
        self._resync_window = (now, played, lead)

    def _finish_animation(self, *, locally: bool = False, cancelled: bool = False) -> None:
        self._completed_locally = locally
        self.playing_animation = False
        self._submission = None
        self._clear_last_image_pkt()
        try:
            self._finish_motion(cancelled=cancelled)
        finally:
            self.cli.conn.post_event(event.EvtAnimationCompleted, self.cli)

    def lead(self) -> int | None:
        """ Frames sent but not yet played by the robot, or None before the first report. """
        if self._played_base is None or self.num_audio_frames_played is None:
            return None
        return self.frames_sent - (self.num_audio_frames_played - self._played_base)

    def _reset_byte_count(self) -> None:
        self.bytes_sent = 0
        self.num_anim_bytes_played = None
        self._bytes_base = None
        self._progress_at = 0.0

    def bytes_pending(self) -> int | None:
        """ Bytes of frames sent but not yet played by the robot, or None before the first report. """
        if self._bytes_base is None or self.num_anim_bytes_played is None:
            return None
        return self.bytes_sent - (int(self.num_anim_bytes_played) - self._bytes_base)

    def _send_frame_packet(self, pkt: protocol_encoder.Packet) -> None:
        """ Send a packet of a frame and count the room that it takes on the robot: its ID and its payload. """
        self.cli.conn.send(pkt)
        self.bytes_sent += len(pkt) + 1

    def _has_room_for_next_frame(self) -> bool:
        """ Whether the next frame, if it carries sound, fits in the buffer of the robot. """
        audio_pkt, image_pkt = self.queue.peek()
        pending = self.bytes_pending()
        if audio_pkt is None or pending is None:
            return True
        size = len(audio_pkt) + 1 + len(image_pkt or self.last_image_pkt) + 1
        if pending + size <= self.BUFFER_BYTES:
            return True
        if time.monotonic() - self._progress_at < self.STALL_TIMEOUT:
            return False
        assert self.num_anim_bytes_played is not None
        self._bytes_base = self.num_anim_bytes_played - self.bytes_sent
        return True

    def _drain_seconds(self) -> float:
        """ Longest time the robot takes to play the lead of frames that it has, with the allowed slowdown. """
        return (self.LEAD_FRAMES + self.LEAD_SLACK) / robot.FRAME_RATE * self.PLAYBACK_SLOWDOWN \
            + self.PLAYBACK_GRACE_SECONDS

    def sound_pending(self) -> bool:
        """
        Whether sound queued with play_audio() or in an animation is still to be played by the robot.

        Sound sent is played when the robot reports that it played its last frame or, without such a report, when the
        lead of frames has had time to play. Cancelling clears the queued sound, not what was sent.
        """
        with self.queue.lock:
            if any(pkt is not None for pkt in self.queue.audio_queue):
                return True
        last = self._last_sound_frame
        if last is None:
            return False
        lead = self.lead()
        if lead is not None and self.frames_sent - lead >= last:
            return False
        return time.monotonic() < self._last_sound_at + self._drain_seconds()

    def _sleeps_after(self, sent: bool) -> int:
        """ Timer periods to wait after a frame, with at most MAX_BURST frames sent back to back. """
        sleeps = self.frame_sleeps() if sent else 1
        if sleeps:
            self._burst = 0
            return sleeps
        self._burst += 1
        if self._burst < self.MAX_BURST:
            return 0
        # The lead stays short whatever is sent: the reports of the robot are wrong or late.
        self._burst = 0
        self._count("bursts capped")
        return 1

    def _count(self, name: str, n: int = 1) -> None:
        self._stats[name] = self._stats.get(name, 0) + n

    def _log_stats(self, now: float) -> None:
        """ Log a summary of the stream every STATS_PERIOD at debug level. """
        if now - self._stats_at < self.STATS_PERIOD:
            return
        played = self.num_audio_frames_played
        if self._stats_at and logger_stream.isEnabledFor(logging.DEBUG):
            elapsed = now - self._stats_at
            sent = self._stats.get("frames sent", 0)
            robot_played = played - self._stats_played if played is not None and self._stats_played is not None \
                else None
            with self.queue.lock:
                queued = (sum(pkt is not None for pkt in self.queue.audio_queue), len(self.queue.image_queue),
                          len(self.queue.pkt_queue))
            logger_stream.debug(
                "Stream over %.1f s: %d frames sent (%.1f/s), robot played %s, lead %s, %s bytes pending, "
                "queued %d sound frames, %d images, %d frames, robot drop count %s, %s.",
                elapsed, sent, sent / elapsed, robot_played, self.lead(), self.bytes_pending(), *queued,
                self.robot_drop_count,
                ", ".join(f"{n} {name}" for name, n in sorted(self._stats.items()) if name != "frames sent")
                or "no hold")
        self._stats = {}
        self._stats_at = now
        self._stats_played = played

    def frame_sleeps(self) -> int:
        """ Timer periods to wait after a frame: 0 to fill the lead, 2 to drain an excess. """
        lead = self.lead()
        if lead is None:
            return 1
        # While an animation is streamed, frames are never sent in bursts: on a robot, an animation
        # with sound does not start when its frames arrive faster than 30 fps.
        if self.streaming_animation:
            return 1
        if lead < self.LEAD_FRAMES:
            return 0
        if lead > self.LEAD_FRAMES + self.LEAD_SLACK:
            return 2
        return 1

    def _on_keyframe(self, cli: Any, pkt: protocol_encoder.Keyframe) -> None:
        pass

    def _on_animation_started(self, cli: Any, pkt: protocol_encoder.AnimationStarted) -> None:
        with self._stream_lock:
            if self._streamed_anim_id is not None and pkt.anim_id != self._streamed_anim_id:
                return
            if not self._completed_locally:
                self.playing_animation = True

    def _on_animation_ended(self, cli: Any, pkt: protocol_encoder.AnimationEnded) -> None:
        with self._stream_lock:
            if self._streamed_anim_id is not None and pkt.anim_id != self._streamed_anim_id:
                return
            if self.streaming_animation or (self._animation_deadline is not None and self._end_frame is None):
                # The reply to a cancellation can arrive before the next animation has sent its ending frame.
                return
            self._end_frame = None
            if self._completed_locally:
                if self._streamed_anim_id is None:
                    self._completed_locally = False
                return
            self._finish_animation()

    def _on_animating_change(self, cli: Any, state: bool) -> None:
        pass

    def _on_anim_buffer_full_change(self, cli: Any, state: bool) -> None:
        pass

    def _on_amimating_idle_change(self, cli: Any, state: bool) -> None:
        pass

    def _get_face_image(self) -> protocol_encoder.DisplayImage | None:
        im = next(self.face_generator)
        if im is None:
            if self.last_image_pkt.image != BLANK_IMAGE:
                # The face does not move. Keep showing it.
                return None
            # The end of an animation cleared the screen while the face does not move. Show the face again.
            im = self.procedural_face.render_current()
        encoder = image_encoder.ImageEncoder(im)
        buf = bytes(encoder.encode())
        image_pkt = protocol_encoder.DisplayImage(image=buf)
        return image_pkt

    def _run(self) -> None:
        logger.debug("Animation controller started...")

        # Initialize animation playback, which also enables AnimationState events. Requires Enable (0x25).
        pkt: protocol_encoder.Packet = protocol_encoder.InitAnimController()
        self.cli.conn.send(pkt)

        timer = util.FPSTimer(robot.FRAME_RATE)
        period = 1.0 / robot.FRAME_RATE
        try:
            while not self.stop_flag:
                started = time.perf_counter()
                sent = self._run_frame()
                sleeps = self._sleeps_after(sent)
                for _ in range(sleeps):
                    timer.sleep()
                if time.perf_counter() - started > (sleeps + 1) * period:
                    # The thread ran late: the timer does not catch up, the robot plays fewer frames.
                    self._count("late ticks")
                self._log_stats(time.monotonic())
        finally:
            self.cancel_wheel_animation()

        logger.debug("Animation controller stopped...")

    def _run_frame(self) -> bool:
        """ Send the audio, image, and animation packets for a single frame. Return False if none was sent. """
        with self._stream_lock:
            if self._animation_deadline is not None:
                reason = None
                if self._wheel_animation is not None:
                    owner, origin_id = self._wheel_animation
                    if owner is not None:  # None: the caller supervises the movement.
                        reason = (self.cli._wheel_motion_error(origin_id) if owner.is_alive()
                                  else "The wheel animation caller exited.")
                if not reason and time.monotonic() >= self._animation_deadline and self._end_frame is not None:
                    # Every frame was sent: only the report of the robot is missing. What was queued after the
                    # animation, such as sound queued with play_audio(), is not part of it and stays queued.
                    self._finish_unconfirmed()
                    return False
                if reason or time.monotonic() >= self._animation_deadline:
                    logger.warning("Cancelling animation: %s%s", reason or "Playback timed out.",
                                   self._overrun_details())
                    self._cancel_anim(notify_completion=True)
                    return False
            return self._send_next_frame()

    def _overrun_details(self) -> str:
        """ What the animation being streamed has done so far, for the cancellation warning. """
        submission = self._submission
        if submission is None:
            return ""
        with self.queue.lock:
            sound = sum(pkt is not None for pkt in self.queue.audio_queue)
            frames = len(self.queue.pkt_queue)
        now = time.monotonic()
        return (f" Animation {submission.anim_id}: {now - submission.at:.2f} s after its submission, budget "
                f"{submission.budget:.2f} s, {self.frames_sent - submission.frames_before} of "
                f"{submission.queued} frames sent, {submission.held} held for room, end "
                + (f"sent {now - submission.end_sent_at:.2f} s ago" if submission.end_sent_at is not None
                   else "not sent")
                + f", lead {self.lead()}, {self.bytes_pending()} bytes pending, robot drop count "
                f"{self.robot_drop_count}; clearing {sound} sound frames and {frames} frames.")

    def _finish_unconfirmed(self) -> None:
        """ End an animation whose frames were all sent but whose playback the robot did not confirm in time. """
        submission = self._submission
        logger.warning("Animation %s not confirmed as played %.2f s after its end was sent (lead %s, robot drop count "
                       "%s): it is over, the queue is kept.",
                       submission.anim_id if submission else None,
                       time.monotonic() - submission.end_sent_at if submission and submission.end_sent_at else 0.0,
                       self.lead(), self.robot_drop_count)
        self._end_frame = None
        wheels = self._wheel_animation is not None
        try:
            if wheels:
                self._send_frame_packet(protocol_encoder.EndAnimation())
        finally:
            self._finish_animation(locally=True, cancelled=wheels)

    def _send_next_frame(self) -> bool:
        if not self.animations_enabled:
            # Keep queued frames until animations are enabled.
            return False
        if not self._has_room_for_next_frame():
            if self._submission is not None and self._animation_deadline is not None:
                # Holding a frame is the buffer regulation, not an overrun: it delays the end by one frame.
                self._submission.held += 1
                self._animation_deadline += 1.0 / robot.FRAME_RATE
            self._count("frames held for room")
            return False

        audio_pkt, image_pkt, pkts = self.queue.get()

        audio_out: protocol_encoder.Packet
        if audio_pkt:
            audio_out = audio_pkt
            self._last_sound_frame = self.frames_sent + 1
            self._last_sound_at = time.monotonic()
            if not self.playing_audio:
                self.playing_audio = True
        else:
            audio_out = protocol_encoder.OutputSilence()
            if self.playing_audio:
                self.playing_audio = False
                self.cli.conn.post_event(event.EvtAudioCompleted, self.cli)
        self._send_frame_packet(audio_out)

        if not image_pkt and self.procedural_face_enabled and not self.playing_animation \
                and not self.image_displayed:
            image_pkt = self._get_face_image()

        if image_pkt:
            self._send_frame_packet(image_pkt)
            self.last_image_pkt = image_pkt
        else:
            # If not refreshed, the robot stops displaying an image after 30 s.
            self._send_frame_packet(self.last_image_pkt)

        if pkts:
            for pkt in pkts:
                self._send_frame_packet(pkt)
                if isinstance(pkt, protocol_encoder.StartAnimation):
                    self.streaming_animation = True
                    self._streamed_anim_id = pkt.anim_id
                    self._completed_locally = False
                    if self._submission is not None:
                        self._submission.anim_id = pkt.anim_id
                elif isinstance(pkt, protocol_encoder.EndAnimation):
                    self.streaming_animation = False
                    self._end_frame = self.frames_sent + 1
                    self._ended_stream()

        self.frames_sent += 1
        self._count("frames sent")
        return True

    def _ended_stream(self) -> None:
        """ The last frame of the animation is sent: the robot has its lead of frames left to play. """
        now = time.monotonic()
        if self._animation_deadline is not None:
            self._animation_deadline = max(self._animation_deadline, now + self._drain_seconds())
        submission = self._submission
        if submission is not None:
            submission.end_sent_at = now
            logger_stream.debug("Animation %s streamed: %d frames in %.2f s (%d held for room), lead %s, %s bytes "
                                "pending.", submission.anim_id, self.frames_sent + 1 - submission.frames_before,
                                now - submission.at, submission.held, self.lead(), self.bytes_pending())

    def play_audio(self, pkts: list[protocol_encoder.OutputAudio]) -> None:
        """ Queue audio frames for playing. """
        with self._stream_lock:
            self.queue.put_audio(pkts)

    def display_image(self, pkt: protocol_encoder.DisplayImage) -> None:
        """ Display an image until clear_screen() is called or another image is displayed. """
        with self._stream_lock:
            self.queue.put_image(pkt)
            self.image_displayed = True

    def clear_screen(self) -> None:
        """ Clear the screen and resume procedural face, if enabled. """
        with self._stream_lock:
            self.queue.put_image(protocol_encoder.DisplayImage(image=BLANK_IMAGE))
            self.image_displayed = False

    def play_anim_frame(
            self,
            audio_pkt: protocol_encoder.OutputAudio | None,
            image_pkt: protocol_encoder.DisplayImage | None,
            pkts: Iterable[protocol_encoder.Packet] | None) -> None:
        """ Queue an animation frame with audio, an image and other packets, any of which may be None. """
        with self._stream_lock:
            self.queue.put_anim_frame(audio_pkt, image_pkt, pkts)

    @contextmanager
    def animation_submission(self, moves_wheels: bool, num_frames: int,
                             supervised: bool = False) -> Iterator[None]:
        """Validate and queue a complete clip, using its playback length in frames for the deadline."""
        with self._stream_lock:
            wheel_animation: tuple[Thread | None, int | None] | None = None
            if moves_wheels and supervised:
                # No state checks, but still a wheel animation: the deadline, cancel and final stop apply.
                wheel_animation = (None, None)
            elif moves_wheels:
                origin_id = self.cli.pose.origin_id
                reason = self.cli._wheel_motion_error(origin_id)
                if reason:
                    raise exception.InvalidOperation(reason)
                wheel_animation = (current_thread(), origin_id)
            try:
                yield
            except BaseException:
                self.queue.clear()
                raise
            self._wheel_animation = wheel_animation
            lead = self.LEAD_FRAMES + self.LEAD_SLACK
            nominal = (num_frames + lead) / robot.FRAME_RATE
            budget = nominal * self.PLAYBACK_SLOWDOWN + self.PLAYBACK_GRACE_SECONDS
            now = time.monotonic()
            self._animation_deadline = now + budget
            # Frames sent before StartAnimation, which the submission queued after the cancellation of the last one.
            with self.queue.lock:
                queued = len(self.queue.pkt_queue)
            self._submission = _Submission(now, num_frames, queued, budget, self.frames_sent)
            logger_stream.debug("Animation submitted: %d frames queued, %d to play in %.2f s (lead %s, %s bytes "
                                "pending).", queued, num_frames, budget, self.lead(), self.bytes_pending())

    def _finish_motion(self, *, cancelled: bool) -> None:
        self._animation_deadline = None
        if self._wheel_animation is not None:
            self._wheel_animation = None
            if cancelled:
                self.cli.stop_all_motors()
            else:
                # Head and lift moves can outlast the last frame: only stop the wheels.
                self.cli._stop_wheels()

    def cancel_wheel_animation(self) -> None:
        with self._stream_lock:
            if self._wheel_animation is not None:
                self.cancel_anim()

    def cancel_anim(self) -> None:
        """ Clear the queue and end the animation that is playing. """
        with self._stream_lock:
            self._cancel_anim(notify_completion=False)

    def _cancel_anim(self, *, notify_completion: bool) -> None:
        if logger_stream.isEnabledFor(logging.DEBUG):
            with self.queue.lock:
                sound = sum(pkt is not None for pkt in self.queue.audio_queue)
                frames = len(self.queue.pkt_queue)
            if sound or frames or self.streaming_animation:
                logger_stream.debug("Cancelling: clearing %d sound frames and %d frames, streaming %s.",
                                    sound, frames, self.streaming_animation)
        self.queue.clear()
        self.streaming_animation = False
        self._end_frame = None
        # The robot does not report the end of a cancelled animation with sound.
        self.playing_animation = False
        self._submission = None
        try:
            self._send_frame_packet(protocol_encoder.EndAnimation())
        finally:
            if notify_completion:
                self._finish_animation(locally=True, cancelled=True)
            else:
                self._finish_motion(cancelled=True)

    def enable_animations(self, enabled: bool = True) -> None:
        """ Enable or disable sending animation frames to the robot. """
        with self._stream_lock:
            self.animations_enabled = bool(enabled)
            if not enabled:
                self.cancel_wheel_animation()

    def enable_procedural_face(self, enabled: bool = True) -> None:
        """ Enable or disable the procedural face, shown when no animation is playing. """
        self.procedural_face_enabled = bool(enabled)
