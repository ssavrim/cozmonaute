"""Wake and sleep transitions, played by a worker thread.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

import threading
import time
from ..protection import Refusal
from .. import i18n
from ..i18n import _
from .common import RobotError


class LifecycleMixin:
    """Wake and sleep transitions, played by a worker thread."""

    def _init_lifecycle_state(self):
        self.lifecycle = 'awake'
        self.lifecycle_generation = 0
        self.lifecycle_worker = None
        self.pending_wake_after_put_down = False
        self.pending_sleep_after_put_down = False
        self.lifecycle_variant = None       # what the current wake plays: 'wake', 'reunion' or 'birth'

    def _cancel_lifecycle(self, reason=None):
        self.lifecycle_generation += 1
        self.pending_wake_after_put_down = False
        self.pending_sleep_after_put_down = False
        c = self.client
        if c and self.lifecycle in ('waking', 'sleeping', 'asleep'):
            try:
                c.cancel_anim()
                c.enable_procedural_face(True)
            except Exception:
                pass
        self._end_goal('sleep', 'stopped', 'transition_cancelled')
        self.lifecycle = 'awake'
        self.lifecycle_variant = None
        if reason:
            self._event(reason)

    def _start_lifecycle(self, kind, client, disconnect_after=False):
        if self.motion.stop_latched:
            return
        self._clear_gaze()
        self._clear_hand_activity()
        self._restore_gift_lights()
        self._stop_navigation('lifecycle_changed')
        self._stop_program(_('Wake or sleep transition.'))
        self._stop_game(_('Wake or sleep transition.'))
        if self.lifecycle in ('waking', 'sleeping'):
            self._end_goal('sleep', 'stopped', 'transition_replaced')
            try:
                client.cancel_anim()
            except Exception:
                pass
        self.lifecycle_generation += 1
        generation = self.lifecycle_generation
        self.lifecycle = 'waking' if kind == 'wake' else 'sleeping'
        if kind == 'wake' and not self.camera_enabled:
            self._wake_camera(client)
        self._event(_('Cozmo is waking up') if kind == 'wake' else _('Cozmo is falling asleep'))
        worker = threading.Thread(target=self._run_lifecycle,
                                  args=(kind, client, generation, disconnect_after), daemon=True)
        self.lifecycle_worker = worker
        worker.start()

    def _enter_sleep(self, client):
        self._end_goal('sleep', 'completed', 'entered_sleep')
        self.lifecycle = 'asleep'
        if self.camera_enabled or self.camera_paused_until is not None:
            self._set_camera(client, False)
        self.image = self.raw_image = self.gaze_previous = None

    def _run_lifecycle(self, kind, client, generation, disconnect_after):
        variant = clip_kind = kind
        try:
            start = time.monotonic()
            deadline = start + 3.0
            while True:
                with self.lock:
                    if self.client is not client or self.lifecycle_generation != generation:
                        return
                    fresh = self.state_at is not None and time.monotonic() - self.state_at < self.TELEMETRY_TIMEOUT
                    # Never substitute an ordinary wake while the first-contact decision is still unknown.
                    # Stop, link loss and disconnection can still interrupt this wait.
                    reading = self.memory_opening
                    if fresh and not reading:
                        if self.newborn and (kind != 'wake' or not self.companion_wanted):
                            # A technical connection is not the first meeting. Until companion mode is
                            # requested, do not pre-empt the birth with an ordinary wake or sleep clip.
                            self._end_goal('sleep', 'stopped', 'first_contact')
                            self.lifecycle = 'awake'
                            self.lifecycle_variant = None
                            self._event(_('First awakening waiting to resume'))
                            return
                        if kind == 'wake':
                            variant = self._wake_variant()
                            if variant == 'birth':
                                from ..sequences import BIRTH_VARIANTS
                                self._event(_('Birth: {story}', story=i18n._(BIRTH_VARIANTS[self.birth_sequence][1])))
                            elif variant == 'reunion':
                                self._event(_('Slow wake after a long absence'))
                        clip_kind = 'birth:' + self.birth_sequence if variant == 'birth' else variant
                        self.lifecycle_variant = variant
                        break
                    if not fresh and (client.conn.state != client.conn.CONNECTED or time.monotonic() >= deadline):
                        raise RobotError(_('Telemetry unavailable during the transition.'))
                if self.closed.wait(.05):
                    return
            clip = self.media.lifecycle_clip(clip_kind)
            try:
                voice = self.media.lifecycle_audio(clip_kind)
            except (ValueError, OSError):
                voice = []
            with self.lock:
                if self.client is not client or self.lifecycle_generation != generation:
                    return
                if (client.conn.state != client.conn.CONNECTED or self.state_at is None
                        or time.monotonic() - self.state_at >= self.TELEMETRY_TIMEOUT):
                    raise RobotError(_('Link lost during the transition.'))
                self.motion.halt(client)
                client.enable_animations(True)
                client.enable_procedural_face(False)
                result = self.motion.play_clip('compagnon', client, clip, lifecycle=True)
                if isinstance(result, Refusal):
                    self._end_goal('sleep', 'stopped', result.code)
                    return
                # The animation queue contains one audio slot per frame.
                # Replace its first silent slots with our synthesized signal.
                queue = client.anim_controller.queue
                with queue.lock:
                    for index, packet in enumerate(voice[:len(queue.audio_queue)]):
                        queue.audio_queue[index] = packet
            # PyCozmo queues frames at 30 Hz; allow the final frames to reach the robot.
            duration = min(self.LIFECYCLE_MAX.get(variant, self.LIFECYCLE_DEFAULT_MAX),
                           max(clip.keyframes) / 1000.0 + 1.0)
            deadline = time.monotonic() + duration
            while time.monotonic() < deadline:
                if self.closed.wait(.1):
                    break
                with self.lock:
                    if self.client is not client or self.lifecycle_generation != generation:
                        return
                    if (client.conn.state != client.conn.CONNECTED or self.state_at is None
                            or time.monotonic() - self.state_at >= self.TELEMETRY_TIMEOUT):
                        raise RobotError(_('Link lost during the transition.'))
            with self.lock:
                if self.client is not client or self.lifecycle_generation != generation:
                    return
                if kind == 'wake':
                    client.enable_procedural_face(True)
                    self.lifecycle = 'awake'
                    if variant == 'birth':
                        self._record_birth()
                    else:
                        self._event(_('Cozmo is awake'))
                    self._wake_camera(client)
                else:
                    self._enter_sleep(client)
                    self._event(_('Cozmo is asleep'))
        except Exception as exc:
            with self.lock:
                if self.client is not client or self.lifecycle_generation != generation:
                    return
                self._event(_('Transition unavailable: {error}', error=str(exc) or type(exc).__name__))
                if kind == 'wake':
                    try:
                        client.enable_procedural_face(True)
                    except Exception:
                        pass
                    self.lifecycle = 'awake'
                    self._wake_camera(client)
                else:
                    self._enter_sleep(client)
        finally:
            if disconnect_after:
                with self.lock:
                    still_current = self.client is client and self.lifecycle_generation == generation
                if still_current:
                    self._disconnect_now()
