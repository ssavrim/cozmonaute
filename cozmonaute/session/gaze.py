"""Gaze: where Cozmo looks, faces and objects followed, touches, tiredness.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

import math
import threading
import time
from .. import gaze_decisions
from ..i18n import _


class GazeMixin:
    """Gaze: where Cozmo looks, faces and objects followed, touches, tiredness."""

    # Provisional: validate observation age, tracking association and settling on hardware.
    GAZE_FACE_MAX_AGE_S = 1.2
    GAZE_FRAME_MAX_AGE_S = .5
    GAZE_MATCH_DISTANCE = .25
    GAZE_SETTLE_S = .35
    # Eyes kept while the battery is low or very low: heavy lids, outer corners drooping.
    TIRED_FACES = {1: {'lid': .42, 'height': .9, 'droop': 12}, 2: {'lid': .56, 'height': .85, 'droop': 15}}
    TIRED_GAZE = (.5, .62)
    # Camera frames arrive late: after a pivot, wait longer before comparing them, or the
    # scenery sliding into view reads as motion and Cozmo chases it round and round.
    GAZE_BODY_SETTLE_S = 1.0
    # Backstop: at most this many pivots the same way in a row, until a quiet spell.
    GAZE_BODY_MAX_REPEATS = 3
    GAZE_BODY_REPEAT_RESET_S = 5.0
    GAZE_STILL_GYRO = .1
    GAZE_WARY_BELOW = -.3
    GAZE_CURIOUS_ABOVE = .5
    GAZE_HEAD_MIN_DEG, GAZE_HEAD_MAX_DEG = -20., 35.
    GAZE_BODY_LEASE_S = .5
    GAZE_BODY_DEG_PER_S = 48.
    GAZE_TURN_MMPS = 40.0  # At 22 mm/s the short pulse barely moved the robot (3-4 degrees).
    # Ramped moves: at the default rates the head snaps and the wheels jolt.
    GAZE_TURN_ACC_MMPS2 = 150.0
    GAZE_HEAD_SPEED_RADPS = 1.5
    GAZE_HEAD_ACC_RADPS2 = 5.0
    TOUCH_DEBOUNCE_S = .15
    GAZE_FOLLOWER_HOLD_S = 1.0  # UI persistence after an actual motor command.
    # Following an object: this many motion sightings within the window start it. It ends
    # after the hold time without any, or after the longest session, followed by a rest so
    # that a busy room does not keep Cozmo following for ever.
    OBJECT_FOLLOW_SIGHTINGS = 3
    OBJECT_FOLLOW_WINDOW_S = 2.0
    OBJECT_FOLLOW_HOLD_S = 3.0
    OBJECT_FOLLOW_MAX_S = 30.0
    OBJECT_FOLLOW_REST_S = 15.0
    OBJECT_FOLLOW_MIN_PIXELS = 150      # of a 320x240 frame; smaller changes only move the eyes
    # Brain actions that still run while following (physical reactions and energy).
    OBJECT_FOLLOW_ACTIONS = frozenset({'halt', 'hand_stop', 'consume_whim', 'stop_search', 'stop_relocalise',
                                       'recharge', 'find_charger'})
    NAME_VALID_S = 10.0
    NAME_LOOK_S = 1.5
    NAME_GLANCE_S = .5
    NAME_HEAD_NUDGE_DEG = 5.

    def _init_gaze_state(self):
        self.gaze_state = gaze_decisions.GazeState()
        self.gaze_faces = []
        self.gaze_face_serial = 0
        self.gaze_motion = None
        self.gaze_cube = None
        self.gaze_previous = None
        self.gaze_frame_at = 0.0
        self.gaze_nonstill_at = 0.0
        self.object_sightings = []
        self.object_follow_until = 0.0
        self.object_follow_since = 0.0
        self.object_follow_rest_until = 0.0
        self.gaze_body_at = None
        self.gaze_turn_sign, self.gaze_turn_count, self.gaze_turn_at = 0, 0, 0.0
        self.gaze_motion_lock = threading.Lock()
        self.reactive_face = None
        self.gaze_follower, self.gaze_follower_at = None, 0.0
        self.regard_status = {'target_kind': None, 'point': [.5, .5], 'follower': None}
        self.name_look_until = 0.0
        self.name_look_step = None
        self.name_focus_until = 0.0
        self.last_auto_move = 0.0

    def _clear_gaze(self, close=False):
        self._stop_following()
        self.follow_samples.clear()
        self.follow_target = None
        self.follow_distance = 0.
        self.gaze_state = gaze_decisions.GazeState()
        self.gaze_previous = None
        self.gaze_motion = self.gaze_cube = None
        self.gaze_faces = []
        self.gaze_frame_at = 0.0
        self.object_sightings, self.object_follow_until = [], 0.0
        self.gaze_follower, self.gaze_follower_at = None, 0.0
        self.regard_status = {'target_kind': None, 'point': [.5, .5], 'follower': None}
        if self.reactive_face is not None:
            self.reactive_face.close() if close else self.reactive_face.clear()
            if close:
                self.reactive_face = None

    def _note_gaze_follower(self, follower, now):
        """Record only head/wheel commands that were actually issued."""
        self.gaze_follower, self.gaze_follower_at = follower, now
        self.regard_status['follower'] = follower

    def _current_gaze_follower(self, now, eyes=False):
        if self.gaze_follower is not None and 0 <= now - self.gaze_follower_at < self.GAZE_FOLLOWER_HOLD_S:
            return self.gaze_follower
        return 'eyes' if eyes else None

    def _gaze_available(self, c, now, camera=True):
        return bool(c is self.client and c and self.phase == 'connected' and self.brain.enabled
                    and self.lifecycle == 'awake' and (self.camera_enabled or not camera)
                    and c.conn.state == c.conn.CONNECTED and self.state_at is not None
                    and 0 <= now - self.state_at < self.TELEMETRY_TIMEOUT)

    def _note_object_motion(self, now):
        """Sustained motion in view makes Cozmo attend to it and drop spontaneous behaviour."""
        if (self.game.active or self.program.active or self.navigation.active or self.cube_play is not None
                or self.learning_mode is not None or self.companion_orientation != 'upright'
                # Roaming and cube hunting are not interrupted by whatever moves.
                or self.explore is not None or self.cube_search is not None
                or now < self.object_follow_rest_until):
            return
        following = now < self.object_follow_until
        if following and now - self.object_follow_since >= self.OBJECT_FOLLOW_MAX_S:
            self.object_sightings, self.object_follow_until = [], 0.0
            self.object_follow_rest_until = now + self.OBJECT_FOLLOW_REST_S
            return
        self.object_sightings = [at for at in self.object_sightings
                                 if now - at <= self.OBJECT_FOLLOW_WINDOW_S] + [now]
        if not following and len(self.object_sightings) < self.OBJECT_FOLLOW_SIGHTINGS:
            return
        if not following:
            self.object_follow_since = now
            self._event(_("I'm following what moves"))
        self.object_follow_until = now + self.OBJECT_FOLLOW_HOLD_S

    def _gaze_image(self, client, image, captured_at):
        """Diff at camera cadence outside the session lock; drop concurrent work."""
        if not self.gaze_motion_lock.acquire(blocking=False):
            return
        try:
            with self.lock:
                if not self._gaze_available(client, captured_at) or captured_at < self.gaze_frame_at:
                    return
                generation = self.connection_generation, self.brain_generation
                previous = self.gaze_previous
                flags = client.robot_status if type(client.robot_status) is int else 0
                gyro = self._gyro(client)
                still = (not self.drive_deadline and flags & 0x300 == 0x300
                         and not flags & (0x1 | 0x8 | 0x20 | 0x40 | 0x8000)
                         and (gyro is None or max(abs(v) for v in gyro) < self.GAZE_STILL_GYRO))
                if not still:
                    self.gaze_nonstill_at = captured_at
                    self.gaze_previous = self.gaze_motion = None
                if captured_at - self.gaze_frame_at < .8 / 15:
                    return
                settled = (still and captured_at - max(self.last_auto_move, self.gaze_nonstill_at)
                           >= self.GAZE_SETTLE_S
                           and (self.gaze_body_at is None
                                or captured_at - self.gaze_body_at >= self.GAZE_BODY_SETTLE_S))
            import numpy as np
            gray = np.asarray(image.convert('L'))
            blob = gaze_decisions.detect_motion(previous if settled and previous is not None
                                        and previous.shape == gray.shape else None, gray)
            with self.lock:
                now = time.monotonic()
                if (generation != (self.connection_generation, self.brain_generation)
                        or not self._gaze_available(client, now)
                        or now - captured_at >= self.GAZE_FRAME_MAX_AGE_S):
                    return
                self.gaze_previous = gray if settled else None
                self.gaze_frame_at = captured_at
                self.gaze_motion = (gaze_decisions.Target('motion', 'motion', blob.point), captured_at) if blob else None
                if blob and blob.area >= self.OBJECT_FOLLOW_MIN_PIXELS:
                    self._note_object_motion(now)
                self._update_gaze(client, now, captured_at)
        finally:
            self.gaze_motion_lock.release()

    def _gaze_face_candidates(self, faces, names, width, height, at):
        """Keep anonymous IDs across reordered detector results by nearest centre."""
        previous = [t for t, seen in self.gaze_faces if at - seen <= self.GAZE_FACE_MAX_AGE_S]
        tracked = []
        for (x, y, w, h), name in zip(faces, names):
            point = ((x + w / 2) / max(1, width), (y + h / 2) / max(1, height))
            matches = [t for t in previous if not (name and t.name and name != t.name)
                       and math.dist(t.point, point) <= self.GAZE_MATCH_DISTANCE]
            old = min(matches, key=lambda t: (t.name != name, math.dist(t.point, point))) if matches else None
            if old:
                previous.remove(old)
                ident = old.id
            else:
                self.gaze_face_serial += 1
                ident = 'face:' + str(self.gaze_face_serial)
            tracked.append((gaze_decisions.Target(ident, 'face', point, name,
                                          self._familiar(name)['visits'] if name else 0), at))
        self.gaze_faces = tracked

    def _gaze_motor_safe(self, c, now):
        if c is None or self._shake_priority(now) or self._episode_live('peekaboo'):
            return False
        flags = self._edge_flags(c)
        controller = getattr(c, 'anim_controller', None)
        return (self._gaze_available(c, now, camera=False)
                and not flags & (0x8 | 0x20 | 0x40 | 0x4000)
                and self.companion_orientation == 'upright'
                and not any(bool(getattr(controller, key, False)) for key in
                            ('playing_audio', 'playing_animation', 'streaming_animation'))
                and now >= self.companion_busy_until and not self.enrolling and not self._hand_owns_motion()
                and self.learning_mode is None
                and not self.program.active and not self.game.active and not self.navigation.active
                and not self.searching and self.explore is None and self.cube_play is None
                and self.cube_search is None and self.fw_dock is None and self.put_down_run is None
                and self.cliff_retreat is None and self.charger_exit is None and self.docking is None
                and self.charger_search is None and now >= self.edge_quiet_until
                and now >= self.cube_glance_until)

    def _show_tired_face(self, c, captured_at, tiredness):
        """Hold tired eyes between animations; clips and sounds keep priority over them."""
        if self.reactive_face is None:
            if getattr(c, 'anim_controller', None) is None:
                return
            from ..reactive_face import ReactiveFace
            self.reactive_face = ReactiveFace(c)
        from ..sequences import face_params
        parameters = gaze_decisions.face_parameters(self.TIRED_GAZE, face_params(**self.TIRED_FACES[tiredness]))
        self.reactive_face.set_gaze({'parameters': parameters}, captured_at)

    def _tiredness(self):
        """0, 1 (low battery) or 2 (very low): the median of the recent off-charger samples against the thresholds."""
        voltage = self._filtered_battery()
        if not voltage or self.charger_since is not None:
            return 0
        return 2 if voltage < self.brain.battery_critical else 1 if voltage < self.brain.battery_low else 0

    def _update_gaze(self, c, now, captured_at):
        tiredness = self._tiredness()
        if not self._gaze_motor_safe(c, now):
            # Reset dwell while another activity owns the head/body.
            self.gaze_state = gaze_decisions.GazeState()
            self.regard_status = {'target_kind': None, 'point': [.5, .5],
                                  'follower': self._current_gaze_follower(now)}
            if tiredness:
                self._show_tired_face(c, captured_at, tiredness)
            elif self.reactive_face is not None:
                self.reactive_face.clear()
            self._gaze_body_movement(c, now)
            return
        if now < self.name_look_until:
            self._name_search_gaze(c, now)
            return
        candidates = [gaze_decisions.Target(t.id, t.kind, t.point, t.name,
                                   self._familiar(t.name)['visits'] if t.name else 0)
                      for t, at in self.gaze_faces if now - at <= self.GAZE_FACE_MAX_AGE_S]
        candidates += [entry[0] for entry in (self.gaze_motion, self.gaze_cube)
                       if entry is not None and now - entry[1] < self.GAZE_FRAME_MAX_AGE_S]
        moods = self.humeurs.values()
        mood = ('wary' if moods['confiance'] < self.GAZE_WARY_BELOW or moods['calme'] < self.GAZE_WARY_BELOW else
                'curious' if moods['envie_de_jouer'] > self.GAZE_CURIOUS_ABOVE else 'neutral')
        if now < self.object_follow_until:
            mood = 'curious'                # motion wins over faces, and no wary glances away
        if now < self.name_focus_until and any(t.kind == 'face' for t in candidates):
            candidates = [t for t in candidates if t.kind == 'face']
            mood = 'neutral'
        decision, self.gaze_state = gaze_decisions.step(candidates, now, self.gaze_state, mood)
        if self.reactive_face is None and getattr(c, 'anim_controller', None) is not None:
            from ..reactive_face import ReactiveFace
            self.reactive_face = ReactiveFace(c)
        if self.reactive_face is not None:
            if decision.target is None and decision.movement.search_point is None:
                if tiredness:
                    self._show_tired_face(c, captured_at, tiredness)
                else:
                    self.reactive_face.clear()
            else:
                from ..sequences import face_params
                sleepy = bool(self.day_phase and self.day_phase.sleepy)
                base = (face_params(**self.TIRED_FACES[tiredness]) if tiredness else
                        face_params(lid=.3 if sleepy else 0., height=.9 if sleepy else 1.))
                self.reactive_face.set_gaze({'parameters': gaze_decisions.face_parameters(decision.point, base)}, captured_at)
        self.regard_status = {'target_kind': decision.target.kind if decision.target else None,
                              'point': list(decision.point),
                              'follower': self._current_gaze_follower(now, self.reactive_face is not None
                                  and (decision.target is not None or decision.movement.search_point is not None))}
        if self.brain.state == 'resting':
            return
        if self.follow_lease is not None or self._follow_driving(decision, now):
            return
        move = decision.movement
        moved_at = self.last_auto_move
        if move.head_deg and now - self.last_auto_move >= .35 and self._turn_safe(now):
            current = math.degrees(c.head_angle.radians)
            self.motion.head('compagnon', c, math.radians(max(self.GAZE_HEAD_MIN_DEG, min(self.GAZE_HEAD_MAX_DEG, current + move.head_deg))),
                             max_speed=self.GAZE_HEAD_SPEED_RADPS, accel=self.GAZE_HEAD_ACC_RADPS2)
            self._note_gaze_follower('head', now)
            self.last_auto_move = now
        self._gaze_body_movement(c, now, move.body_deg, decision.target, moved_at)

    def _gaze_body_movement(self, c, now, body_deg=0., target=None, moved_at=None):
        """Arbitrate edge handoffs and requested face following under one wheel lease.

        ``moved_at`` is the last move before this tick, so that a head move issued
        just now does not delay the wheels: both move together.
        """
        moved_at = self.last_auto_move if moved_at is None else moved_at
        if (self._shake_priority(now) or self.drive_deadline or self.gaze_body_at == now or not self._gaze_available(c, now, camera=False)
                or self.companion_orientation != 'upright'
                or self.enrolling or self._hand_owns_motion() or self.program.active or self.game.active
                or now < self.name_look_until or now < self.name_focus_until
                or self.cube_play is not None or self.cube_search is not None or self.fw_dock is not None
                or self.put_down_run is not None or now < self.edge_quiet_until or now < self.cube_glance_until
                or now - moved_at < self.GAZE_SETTLE_S):
            return
        face_target = target or self.gaze_state.handoff.target
        following = now < self.face_follow_until
        if following or (face_target is not None and face_target.kind == 'face') or not body_deg:
            # A camera frame cannot reuse a pre-move face observation for another pulse.
            if (not self._face_in_view(now) or not self.faces
                    or not 0 <= now - self.face_capture_at <= self.GAZE_FACE_MAX_AGE_S
                    or self.face_capture_at <= moved_at):
                return
            x, _y, w, _h = self._focus_face(self.faces, self.face_names)
            error = (x + w / 2) / self.face_width - .5
            # Eyes may alternate people; the body keeps the best-known face.
            if following:
                body_deg = 0.
            elif body_deg:
                body_deg = -math.copysign(abs(body_deg), error) if abs(error) >= .5 - gaze_decisions.EDGE_MARGIN else 0.
        flags = self._edge_flags(c)
        if (body_deg and self.companion_wheels and not flags & (0x1000 | 0x2000)
                and self._gaze_motor_safe(c, now) and self._turn_safe(now)):
            sign = 1 if body_deg > 0 else -1
            repeated = (sign == self.gaze_turn_sign and now - self.gaze_turn_at < self.GAZE_BODY_REPEAT_RESET_S)
            if repeated and self.gaze_turn_count >= self.GAZE_BODY_MAX_REPEATS:
                return
            self.gaze_turn_count = self.gaze_turn_count + 1 if repeated else 1
            self.gaze_turn_sign, self.gaze_turn_at = sign, now
            self.motion.wheels('compagnon', c, -self.GAZE_TURN_MMPS * sign, self.GAZE_TURN_MMPS * sign,
                               lwheel_acc=self.GAZE_TURN_ACC_MMPS2, rwheel_acc=self.GAZE_TURN_ACC_MMPS2)
            self.search_wheels_active = True
            # Provisional angular calibration; always bounded by the existing lease.
            self.drive_deadline = now + min(self.GAZE_BODY_LEASE_S, abs(body_deg) / self.GAZE_BODY_DEG_PER_S)
        elif not body_deg and self._face_in_view(now) and self.faces:
            self._follow_face_with_body(c, error, now)
        if self.drive_deadline:
            self._note_gaze_follower('body', now)
            self.gaze_body_at = now
            self.last_auto_move = now

    def _name_search_gaze(self, c, now):
        """Refresh the sideways search independently of camera candidates."""
        if self._shake_priority(now):
            return
        if self.reactive_face is None and getattr(c, 'anim_controller', None) is not None:
            from ..reactive_face import ReactiveFace
            self.reactive_face = ReactiveFace(c)
        step = int((self.name_look_until - now) / self.NAME_GLANCE_S)
        point = (.3 if step % 2 == 0 else .7, .5)
        if self.reactive_face is not None:
            self.reactive_face.set_gaze({'parameters': gaze_decisions.face_parameters(point)}, now)
        self.regard_status = {'target_kind': None, 'point': list(point),
                              'follower': self._current_gaze_follower(now, self.reactive_face is not None)}

    def _gaze_maintenance(self, now):
        self.regard_status['follower'] = self._current_gaze_follower(
            now, self.reactive_face is not None and self.regard_status['follower'] is not None
            and (self.regard_status['target_kind'] is not None or now < self.name_look_until))
        if self.gaze_frame_at and ((now - self.gaze_frame_at >= self.GAZE_FRAME_MAX_AGE_S
                                    and now >= self.name_look_until)
                                   or not self._gaze_available(self.client, now)):
            self._clear_gaze()
        if self.name_look_until > now and self._gaze_motor_safe(self.client, now):
            self._name_search_gaze(self.client, now)
            step = int((self.name_look_until - now) / self.NAME_GLANCE_S)
            if step != self.name_look_step and self._turn_safe(now):
                current = math.degrees(self.client.head_angle.radians)
                offset = self.NAME_HEAD_NUDGE_DEG * (1 if step % 2 else -1)
                self.motion.head('compagnon', self.client, math.radians(max(self.GAZE_HEAD_MIN_DEG, min(self.GAZE_HEAD_MAX_DEG, current + offset))))
                self._note_gaze_follower('head', now)
                self.last_auto_move, self.name_look_step = now, step
