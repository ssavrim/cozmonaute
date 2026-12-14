"""Latest-only gaze frames at the existing PyCozmo frame boundary.

No packets bypass the animation controller: DisplayImage shares the robot's
audio clock. Instance hooks shorten idle lookahead and prefill silence before
queued media, without cancelling clips or changing their queues. See
docs/feasibility/gaze.md for the integration and measurement contract.
"""
from __future__ import annotations

from collections import deque
from copy import deepcopy
from dataclasses import dataclass
import math
import logging
from threading import RLock
import time

from pycozmo.image_encoder import ImageEncoder
from pycozmo.protocol_encoder import DisplayImage, OutputAudio

from .sequences import procedural_image


CAMERA_FPS = 15.0
# Provisional: validate the short lead and its jitter on the physical robot.
IDLE_LEAD_FRAMES = 2
IDLE_LEAD_SLACK = 0
# Provisional: tolerate brief camera jitter, then resume the background face.
GAZE_STALE_SECONDS = 0.5
TRACE_SIZE = 300
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FaceLatencySample:
    command_id: int
    requested_at: float
    selected_at: float
    sent_at: float
    frame_number: int
    frames_ahead: int | None


class ReactiveFace:
    """Attach to one client's running or stopped AnimationController.

    set_gaze(params, now) accepts the keyword parameters of procedural_image
    (e.g. shift_x/shift_y, lid, height). ``now`` and ``clock`` must use the same
    monotonic PC clock. The next idle controller tick renders the latest request;
    distinct gaze frames are limited to camera_fps. Existing frames are repeated
    at the controller's 30 Hz transport cadence, as required by the audio clock.

    Clips (including silent clips), explicit images, disabled procedural face
    and audio have priority. Requests during them replace one pending request.
    Never calls cancel_anim, clear_screen, enable_animations or motor methods.
    Gaze expires after GAZE_STALE_SECONDS without a fresh observation. clear()
    drops gaze on Stop/target loss; close() restores all instance hooks.
    Use one adapter per client; close it before replacing the controller/queue.
    """

    def __init__(self, client, *, camera_fps=CAMERA_FPS, clock=time.monotonic):
        if not math.isfinite(camera_fps) or not 0 < camera_fps <= CAMERA_FPS:
            raise ValueError('camera_fps must be in (0, 15].')
        self.controller = client.anim_controller
        self.queue = self.controller.queue
        if getattr(self.controller, '_reactive_face', None) is not None:
            raise ValueError('A ReactiveFace is already attached to this controller.')
        self._clock = clock
        self._period = 1 / camera_fps
        self._lock = RLock()
        self._closed = False
        self._pending = None
        self._active = None
        self._last_selected_at = -math.inf
        self._last_requested_at = -math.inf
        self._cleared_at = -math.inf
        self._generation = 0
        self._sequence = 0
        self._last_audio_frame = None
        self._shortened = False
        self._rendered = None
        self._samples = deque(maxlen=TRACE_SIZE)
        self._original_get = self.queue.get
        self._original_clear = self.queue.clear
        self._original_sleeps = self.controller.frame_sleeps
        self._original_send = self.controller._send_frame_packet
        self._original_run = self.controller._run_frame
        self.controller._run_frame = self._run_frame
        self.queue.get = self._get_frame
        self.queue.clear = self._clear_queue
        self.controller.frame_sleeps = self._frame_sleeps
        self.controller._send_frame_packet = self._send_packet
        self.controller._reactive_face = self

    def set_gaze(self, params, now):
        """Replace the pending complete face snapshot; return its command ID.

        Older camera results and results captured at/before clear() are ignored
        (return None). This method copies params under a short lock; it neither
        renders nor sends packets. Rendering happens on the controller thread,
        outside the adapter, queue and stream locks, at most once per camera interval. A
        rendering failure is logged and the previous unexpired frame retained.
        """
        if not math.isfinite(now):
            raise ValueError('now must be finite.')
        with self._lock:
            if self._closed:
                raise RuntimeError('ReactiveFace is closed.')
            if now < self._last_requested_at or now <= self._cleared_at:
                return None
            self._sequence += 1
            self._last_requested_at = now
            self._pending = (self._sequence, now, deepcopy(dict(params)))
            return self._sequence

    @property
    def samples(self):
        """Bounded first-send observations, not robot display acknowledgements."""
        with self._lock:
            return tuple(self._samples)

    def clear(self):
        """Drop gaze and reject camera results captured at/before this clear."""
        with self._lock:
            self._pending = self._active = None
            self._cleared_at = max(self._cleared_at, self._last_requested_at, self._clock())
            self._generation += 1

    def close(self):
        """Restore the controller methods; safe to call repeatedly."""
        with self._lock:
            if self._closed:
                return
            self.clear()
            self.queue.get = self._original_get
            self.queue.clear = self._original_clear
            self.controller.frame_sleeps = self._original_sleeps
            self.controller._send_frame_packet = self._original_send
            self.controller._run_frame = self._original_run
            del self.controller._reactive_face
            self._closed = True

    def _clear_queue(self):
        # A normal cancel/Stop must not resurrect an adapter-owned gaze later.
        with self._lock:
            self.clear()
            return self._original_clear()

    def _idle(self):
        """Called with queue.lock held; include audio already on the robot."""
        c = self.controller
        if (self.queue.audio_queue or self.queue.image_queue or self.queue.pkt_queue
                or c.playing_audio or c.playing_animation or c.streaming_animation
                or c._end_frame is not None):
            return False
        if self._last_audio_frame is not None:
            lead = c.lead()
            if lead is None or c.frames_sent - lead <= self._last_audio_frame:
                return False
        return True

    def _can_gaze(self):
        c = self.controller
        return (c.animations_enabled and c.procedural_face_enabled
                and not c.image_displayed and self._idle())

    def _expire(self, at):
        # Called under self._lock. Age is measured from capture/request time,
        # not selection time, so a long clip cannot revive an obsolete target.
        if self._pending and at - self._pending[1] >= GAZE_STALE_SECONDS:
            self._pending = None
        if self._active and at - self._active[2] >= GAZE_STALE_SECONDS:
            self._active = None

    def _frame_override(self):
        # Called under both locks, after expiry and after any rendering.
        c = self.controller
        queued = bool(self.queue.audio_queue or self.queue.image_queue or self.queue.pkt_queue)
        lead = c.lead()
        if (queued and self._shortened and not c.playing_audio
                and not c.playing_animation and not c.streaming_animation
                and lead is not None and lead < c.LEAD_FRAMES):
            # Leave every media slot untouched while refilling the normal lead.
            return None, self._active[0] if self._active else None, None
        if queued and lead is not None and lead >= c.LEAD_FRAMES:
            self._shortened = False
        if self._can_gaze() and self._active:
            return None, self._active[0], None
        return None

    def _run_frame(self):
        # PyCozmo holds its stream lock while it sends a frame, so render first:
        # new audio, clips and Stop must not wait for an image.
        self._render_pending()
        return self._original_run()

    def _render_pending(self):
        request = None
        with self._lock:
            with self.queue.lock:
                at = self._clock()
                self._expire(at)
                if (not self._closed and self._can_gaze() and self._pending
                        and at + 1e-9 >= self._last_selected_at + self._period):
                    request = self._pending
                    generation = self._generation
                    self._pending = None
                    self._last_selected_at = at

        if not request:
            return
        command_id, requested_at, params = request
        try:
            pkt = DisplayImage(image=bytes(ImageEncoder(procedural_image(**params)).encode()))
        except Exception:
            logger.exception('Cannot render reactive face.')
            return
        with self._lock:
            self._rendered = (pkt, request, generation, at)

    def _get_frame(self):
        with self._lock:
            with self.queue.lock:
                finished_at = self._clock()
                self._expire(finished_at)
                # Rendering may overlap Stop, a newer camera result or a new
                # media. Recheck ownership before publishing the rendered frame.
                rendered, self._rendered = self._rendered, None
                if rendered and not self._closed:
                    pkt, request, generation, at = rendered
                    command_id, requested_at, _ = request
                    if (generation == self._generation and command_id == self._sequence
                            and finished_at - requested_at < GAZE_STALE_SECONDS):
                        if self._can_gaze():
                            self._active = (pkt, command_id, requested_at, at)
                        else:
                            self._pending = request
                override = self._frame_override() if not self._closed else None
        return override if override is not None else self._original_get()

    def _frame_sleeps(self):
        c = self.controller
        with self._lock:
            self._expire(self._clock())
            with self.queue.lock:
                lead = c.lead()
                if (self._can_gaze() and (self._pending or self._active)
                        and lead is not None):
                    self._shortened = True
                    if lead < IDLE_LEAD_FRAMES:
                        return 0
                    if lead > IDLE_LEAD_FRAMES + IDLE_LEAD_SLACK:
                        return 2
                    return 1
            return self._original_sleeps()

    def _send_packet(self, pkt):
        # Observe the actual connection enqueue, after the original byte count.
        # This hook changes neither packet order nor controller frame counters.
        result = self._original_send(pkt)
        at = self._clock()
        with self._lock:
            if isinstance(pkt, OutputAudio):
                self._last_audio_frame = self.controller.frames_sent
            if self._active and pkt is self._active[0]:
                _, command_id, requested_at, selected_at = self._active
                if not self._samples or self._samples[-1].command_id != command_id:
                    self._samples.append(FaceLatencySample(
                        command_id, requested_at, selected_at, at,
                        self.controller.frames_sent, self.controller.lead()))
        return result
