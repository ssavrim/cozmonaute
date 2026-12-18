"""Self-righting: motion readings, diagnosis, permission and its tick.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

import threading
import time
from ..i18n import _


class RightingMixin:
    """Self-righting: motion readings, diagnosis, permission and its tick."""

    def _init_righting_state(self):
        self.self_right_lease = None
        self.self_right_back = False
        self._self_right_preparation = None
        self._self_right_help_clip = None
        self._self_right_help_at = None
        self._self_right_back_since = None

    @staticmethod
    def _gyro(c):
        gyro = getattr(c, 'gyro', None)
        try:
            return [round(float(gyro.x), 3), round(float(gyro.y), 3), round(float(gyro.z), 3)]
        except (AttributeError, TypeError, ValueError):
            return None

    @staticmethod
    def _accel(c):
        accel = getattr(c, 'accel', None)
        try:
            return [round(float(accel.x)), round(float(accel.y)), round(float(accel.z))]
        except (AttributeError, TypeError, ValueError):
            return None

    def _self_right_diagnosis(self, now):
        """Status text only: a diagnostic must never break the status."""
        try:
            return self._self_right_blockers(now, preparing=True)
        except Exception:
            return [_('diagnosis unavailable')]

    def _self_right_blockers(self, now, *, preparing=False):
        """Why a self-righting attempt is not allowed right now (empty list: allowed)."""
        from ..self_righting import finite_vector, on_back, STILL_GYRO, STILL_S
        c = self.client
        if c is None or self.phase != 'connected' or c.conn.state != c.conn.CONNECTED:
            return [_('offline')]
        blockers = []
        if not self.brain.enabled or not self.companion_wanted:
            blockers.append(_('companion stopped'))
        if not self.companion_wheels:
            blockers.append(_('wheels not allowed'))
        if self.lifecycle != 'awake':
            blockers.append(_('asleep'))
        if self.motion.stop_latched:
            blockers.append(_('Stop is on'))
        if self.state_at is None or not 0 <= now - self.state_at < .1:
            blockers.append(_('old telemetry'))
        if not self._cliff_protection_ready():
            blockers.append(_('edge protection not ready'))
        if getattr(c, 'robot_status', 0) & (0x20 | 0x1000 | 0x2000):
            blockers.append(_('falling or on the charger'))
        voltage = getattr(c, 'battery_voltage', None)
        if not isinstance(voltage, (int, float)) or not self.low_battery_voltage <= voltage < 5:
            blockers.append(_('battery'))
        if self.program.active or self.game.active or self.navigation.active:
            blockers.append(_('activity running'))
        if self.charger_exit is not None or self.docking is not None or self.charger_search is not None:
            blockers.append(_('charger trip running'))
        controller = self.self_righting
        gyro = self._gyro(c)
        accel = self._accel(c)
        if not finite_vector(accel):
            blockers.append(_('accelerometer'))
        if not controller.active and (not finite_vector(gyro) or max(map(abs, gyro)) > STILL_GYRO):
            blockers.append(_('moving'))
        if not controller.active:
            ready = (controller.phase == 'announcing' and controller.still_since is not None
                     and now - controller.still_since >= STILL_S
                     and controller.announced_at is not None and now - controller.announced_at >= .4)
            if not (preparing or ready):
                blockers.append(_('waiting'))
            elif not on_back(accel, getattr(getattr(c, 'pose_pitch', None), 'radians', None)):
                blockers.append(_('not on his back'))
        return blockers

    def _self_right_permitted(self, now, *, preparing=False):
        from ..self_righting import finite_vector, on_back, STILL_GYRO, STILL_S
        c = self.client
        if (c is None or self.phase != 'connected' or c.conn.state != c.conn.CONNECTED
                or not self.brain.enabled or not self.companion_wanted or not self.companion_wheels
                or self.lifecycle != 'awake'
                or self.motion.stop_latched or self.state_at is None or not 0 <= now - self.state_at < .1
                or not self._cliff_protection_ready() or c.robot_status & (0x20 | 0x1000 | 0x2000)
                or not self.low_battery_voltage <= c.battery_voltage < 5
                or self.program.active or self.game.active or self.navigation.active
                or self.charger_exit is not None or self.docking is not None or self.charger_search is not None):
            return False
        gyro = self._gyro(c)
        if (not finite_vector(self._accel(c)) or (not self.self_righting.active
                and (not finite_vector(gyro) or max(map(abs, gyro)) > STILL_GYRO))):
            return False
        controller = self.self_righting
        ready = (controller.phase == 'announcing' and controller.still_since is not None
                 and now - controller.still_since >= STILL_S
                 and controller.announced_at is not None and now - controller.announced_at >= .4)
        return controller.active or (preparing or ready) and on_back(
            self._accel(c), getattr(getattr(c, 'pose_pitch', None), 'radians', None))

    def _self_right_help(self, now=None):
        self._event(_('Turn me over please: I need help.'), category='robot.redressement')
        self.brain.reason = _('Turn me over please!')
        self._self_right_help_at = time.monotonic() if now is None else now
        self._self_right_signal()

    def _self_right_signal(self):
        """A local eyes/audio request, independent of originals and motor consent."""
        c = self.client
        if (c is None or self.phase != 'connected' or c.conn.state != c.conn.CONNECTED
                or not self.brain.enabled or not self.companion_wanted
                or self.lifecycle != 'awake' or self.motion.stop_latched
                or self.self_righting.active):
            return
        if self._self_right_help_clip is None:
            from ..sequences import animation
            from pycozmo.anim import PreprocessedClip
            clip = animation('rea:reponse', still=True)
            self._self_right_help_clip = PreprocessedClip({at: [p for p in packets
                if type(p).__name__ in ('DisplayImage', 'OutputAudio')]
                for at, packets in clip.keyframes.items()})
        self.motion.play_clip('compagnon', c, self._charger_calm_clip(c, self._self_right_help_clip))

    def _prepare_self_righting(self, prepared):
        """Decode assets off the state callback; publish data, never motion."""
        from ..self_righting import SELF_RIGHT_CLIP
        try:
            catalog = self.media.originals()
            if catalog is None or not catalog.has(SELF_RIGHT_CLIP):
                raise ValueError(_('Original resources missing.'))
            clip = catalog.clip(SELF_RIGHT_CLIP, motion=True, sound=False)
            from ..sequences import animation
            from pycozmo.anim import PreprocessedClip
            signal = animation('rea:sursaut', still=True)
            signal = PreprocessedClip({at: packets for at, packets in signal.keyframes.items() if at < 350})
            prepared['assets'] = (clip, signal)
        except Exception:
            prepared['assets'] = None
        finally:
            prepared['done'].set()

    def _self_right_tick(self, now):
        from ..reactions import orientation
        from ..self_righting import SELF_RIGHT_CLIP, on_back
        controller, c = self.self_righting, self.client
        pitch = getattr(getattr(c, 'pose_pitch', None), 'radians', None)
        back = on_back(self._accel(c), pitch)
        if c is not None and not self.shake_detector.latched:
            # Orientation is telemetry, not consent: keep it truthful even
            # while Stop/companion-off freezes the moteur body tick, or the
            # status claims "upright" for a robot lying on his back.
            import math
            head = getattr(getattr(c, 'head_angle', None), 'radians', 0.0)
            self.companion_orientation = orientation(
                self._accel(c), math.degrees(head), pitch, self.companion_orientation)
        if not back and not controller.active:
            self.self_right_back = False
            self._self_right_back_since = None
        if back and self._self_right_back_since is None:
            self._self_right_back_since = now
        if back and self.brain.enabled and not self.self_right_back:
            # Clear ordinary activities before measuring stillness, and invalidate
            # prepared reactions so they cannot replace the recovery animation.
            self.self_right_back = True
            self.companion_orientation = 'on_back'
            self.brain_generation += 1
            self._halt_companion_motion(_('On his back'))
            self._clear_gaze()
            self._clear_hand_activity(restore_lift=False)
            c.cancel_anim()
            self.motion.halt(c)
        if back and self.brain.enabled and not self.companion_wheels and controller.phase != 'help':
            controller.interrupt()
            if self.self_right_lease:
                self.motion.finish(self.self_right_lease)
            self._self_right_help(now)
        prepared = self._self_right_preparation
        if (controller.phase == 'announcing' and controller.announced_at is None
                and prepared is not None and prepared['done'].is_set()
                and self._self_right_permitted(now, preparing=True)):
            try:
                clip, signal = prepared['assets']
                self.motion.prepare_self_right_clip(SELF_RIGHT_CLIP, clip)
                self._event(_('I will try to get back on my treads.'), category='robot.redressement')
                self.brain.reason = _('I will try to turn over.')
                self.motion.play_clip('compagnon', c, self._charger_calm_clip(c, signal))
                controller.announced_at = now
            except Exception:
                controller.interrupt()
                self._self_right_help()
        lease = self.self_right_lease
        if controller.active and lease and not lease.active:
            if lease.stopped_by == 'lease_expired':
                if controller.finished() == 'help':
                    self._self_right_help()
            else:
                controller.interrupt()
                self._self_right_help()
        if self.motion.stop_latched:
            # Stop silences help; the repeat clock restarts from here.
            self._self_right_help_at = now
        help_due = (now - self._self_right_help_at >= self.brain.STUCK_REPEAT
                    if self._self_right_help_at is not None
                    else self._self_right_back_since is not None
                    and now - self._self_right_back_since >= self.brain.STUCK_REPEAT)
        if (back and self.brain.enabled and not controller.active
                and controller.phase in ('help', 'waiting') and help_due):
            self._self_right_help(now)
        pose = self._navigation_pose()
        action = controller.update(now, accel=self._accel(c), gyro=self._gyro(c),
            pitch=getattr(getattr(c, 'pose_pitch', None), 'radians', None),
            permitted=self._self_right_permitted(now, preparing=True),
            wheels_still=bool(pose and abs(pose.left_mmps) < 1 and abs(pose.right_mmps) < 1))
        if not back and controller.phase == 'waiting' and controller.attempts == 0:
            self._self_right_help_at = None
            # A failed decode is not a permanent cache entry. Re-arm only after
            # the controller has confirmed upright, never while awaiting help.
            if prepared is not None and prepared['done'].is_set() and prepared.get('assets') is None:
                self._self_right_preparation = None
        if action in ('cancel', 'cancel_help'):
            if lease:
                self.motion.finish(lease)
            self.self_right_lease = None
            if action == 'cancel_help':
                self._self_right_help()
        elif action == 'announce':
            # Preparation cannot block telemetry or restart the stillness window.
            controller.announced_at = None
            if self._self_right_preparation is None:
                prepared = {'done': threading.Event()}
                self._self_right_preparation = prepared
                threading.Thread(target=self._prepare_self_righting, args=(prepared,),
                                 daemon=True, name='self-right-assets').start()
        elif action == 'attempt':
            try:
                result = self.motion.play_clip('redressement', c,
                                               self._charger_calm_clip(c, self.motion._self_right_clip))
            except Exception:
                result = None
            if not result:
                controller.interrupt()
                self._self_right_help()
            else:
                self.self_right_lease = result
                controller.started()
                self._event(_('Self-righting: attempt {attempt}/2', attempt=controller.attempts), category='robot.redressement')
