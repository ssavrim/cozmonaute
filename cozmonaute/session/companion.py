"""Companion mode: pokes and shakes, pause, resume, sleep, exploring.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

import datetime
import math
import time
from collections import deque
from ..escape import Escape
from ..games import ReveilleMoiGame
from .. import life
from ..reactions import gentle_touch
from .. import i18n
from ..i18n import _, N_
from .common import RobotError
from .limits import PROVISIONAL_HAND_SHAKE_GYRO, PROVISIONAL_HAND_SHAKE_ACCEL, PROVISIONAL_HAND_SHAKEN_S


class CompanionMixin:
    """Companion mode: pokes and shakes, pause, resume, sleep, exploring."""

    SEARCH_LIMIT = 45.0
    SEARCH_HEAD_DEG = 25.0

    def _init_companion_state(self):
        self.touch_times = deque()
        self.autonomy = False
        self.searching = False
        self.explore = None              # ExploreRun while the companion wanders
        self.escape = Escape()
        self.escape_lease = None
        self.escape_probe = None
        self.bumped_at = None            # last collision report from the robot
        self.search_started = 0.0
        self.search_next_wheels = 0.0
        self.search_motion_origin = 'compagnon'
        self.search_step = 0
        self.search_head_raised = False
        self.search_wheels_active = False
        self.search_reason = None
        self.poked_at = 0.0
        # Companion reactions: animation in progress, orientation memory, triggers.
        self.companion_busy_until = 0.0
        self.companion_orientation = 'upright'
        self.companion_sleep_full_since = None
        self.companion_slept_at = None
        self.companion_off_charger_since = None
        self.companion_wanted = True
        self.companion_resume_after = 0.0
        self.companion_disabled_controls = set()
        self.companion_errors = 0
        self.companion_healthy_since = None
        self._trigger_library = None
        self.robot_shaken_at = None
        self.robot_shake_times = deque(maxlen=16)
        self._companion_body_until = 0.0
        self._shake_motion_until = -math.inf
        self._shake_face_hold = None

    def _on_poked(self, client, _packet):
        with self.lock:
            if self._owns_packet_source(client):
                now = time.monotonic()
                self.bumped_at = now
                c = self.client
                moving = bool(self.drive_deadline) or bool(c and type(c.robot_status) is int and c.robot_status & 0x8000)
                if moving:
                    # Reported while driving: a collision, handled as an obstacle, not a touch.
                    self._event(_('Bump while driving'))
                    if self.motion.origin == 'compagnon' and self.explore is None and (
                            self.escape_lease or self.escape.bump(now)):
                        self._start_escape(c, now)
                else:
                    self._note_touch(now)

    def _cancel_escape(self):
        if self.escape_lease is not None:
            self.motion.finish(self.escape_lease)
        self.escape_lease = self.escape_probe = None
        self.escape.steps.clear()

    def _escape_safe(self, c, now):
        return (not self._reaction_block(c, now) and self.companion_wheels
                and self._edge_guard_applies(self._edge_flags(c)) and not self._edge_flags(c) & 0x4000
                and not self.cliff_retreat and not self._near_charger(now) and self._turn_safe(now)
                and not self._hand_owns_motion() and self.learning_trial is None
                and not self._shake_priority(now) and not self.self_righting.active
                and self.companion_orientation == 'upright' and not self.enrolling)

    def _start_escape(self, c, now):
        if (not self.brain.enabled or self.navigation.active or self.game.active or self.program.active
                or self.docking or self.charger_exit or self.charger_search or self.fw_dock
                or self._hand_owns_motion() or self.learning_trial is not None):
            return
        self._cancel_escape()
        self._halt_companion_motion(_('Bump while driving'))
        if not self.escape.plan(now, self._backup_room(60), self._escape_safe(c, now)):
            return self._companion_react('escape_help', c, now)
        self._event(f'escape {len(self.escape.attempts)}', category='robot.reaction')
        self._reaction_eyes('escape', c, now, 'annoyed')
        self._escape_tick(now)

    def _escape_tick(self, now):
        c, lease = self.client, self.escape_lease
        if not lease and not self.escape.steps:
            return
        pose = self._navigation_pose() if c else None
        if (pose is None or not self._escape_safe(c, now)
                or lease and (self.motion.active is not lease or now - lease.started_at >= .6)):
            self._cancel_escape()
            return self._reaction_result('escape', 'refused:gate_refused')
        if lease:
            if now - lease.started_at < lease.motion.duration_s:
                return
            if not self.motion.finish(lease):
                self._cancel_escape()
                return self._reaction_result('escape', 'refused:gate_refused')
            self.escape_lease = None
        if not self.escape.steps:
            start, self.escape_probe = self.escape_probe, None
            if start.origin_id == pose.origin_id and math.hypot(pose.x_mm - start.x_mm, pose.y_mm - start.y_mm) >= 8:
                return self._companion_react('fun', c, now)
            if self.brain.alive:
                self.brain.freeplay.outcome(now, 'escape', False)
            return self._start_escape(c, now)
        move = self.escape.steps.pop(0)
        if not self.escape.steps:
            self.escape_probe = pose
        result = self.motion.request('compagnon', move, client=c)
        if not result:
            self._cancel_escape()
            return self._reaction_result('escape', 'refused:gate_refused')
        self.escape_lease = result

    def _shake_priority(self, now):
        return self.shake_detector.still_shaking or now < self.brain.memory.shake_until

    def _note_touch(self, now, *, gentle=False):
        if self._shake_priority(now):
            return self._reaction_result('poked', 'merged')
        # RobotPoked and accelerometer detection can describe the same tap.
        if self.touch_times and 0 <= now - self.touch_times[-1] < self.TOUCH_DEBOUNCE_S:
            return
        self._cancel_escape()
        self.escape.blocked = False
        self._camera_activity()
        self.caress_praise.touch(now, gentle=gentle)
        self.poked_at = now
        self.touch_times.append(now)
        while self.touch_times and now - self.touch_times[0] > self.brain.TOUCH_WINDOW_S:
            self.touch_times.popleft()
        if self.moteur is not None:
            if (self.brain.enabled and self.phase == 'connected' and self.lifecycle == 'awake'
                    and not self.motion.stop_latched and not (self.enrolling or self.hand_enrollment)):
                count = len(self.touch_times)
                situation = 'touch_annoyed' if count >= 3 else 'touch_happy' if gentle and count == 1 else 'poked'
                self.moteur.receive('pet', situation=situation)
        elif now < self.companion_busy_until and self.brain.enabled:
            if self.enrolling or self.hand_enrollment:
                self._reaction_result('poked', 'refused:enrollment')
            else:
                self._companion_react('poked', self.client, now)
            self.brain.memory.last['poke'] = now
        self._event(_('Contact detected'))
        self._mood_event('touche')

    def _hold_shake_face(self, client):
        """Hold the controller's last clip image when its short queue drains."""
        controller = getattr(client, 'anim_controller', None)
        if controller is not None and self._shake_face_hold is None:
            self._shake_face_hold = (controller, controller.image_displayed)
            # play_anim_ppclip does not set this flag, unlike display_image.
            # Clip frames still play; background and reactive eyes cannot replace them.
            controller.image_displayed = True
        if self.reactive_face is not None:
            self.reactive_face.clear()

    def _release_shake_face(self):
        if self._shake_face_hold is not None:
            controller, displayed = self._shake_face_hold
            self._shake_face_hold = None
            controller.image_displayed = displayed

    def _end_shake_reaction(self):
        """Release the bounded reaction before an explicit command takes over."""
        self._release_shake_face()
        if self.motion.origin == 'secousse':
            self.motion.finish(self.motion.active)
            self.brain_generation += 1
            self._shake_motion_until = -math.inf
            self.companion_busy_until = 0.0

    def _stop_companion(self, reason, keep_wanted=True, *, restore_hand_lift=True, now=None):
        self._cancel_moteur('stop' if self.motion.stop_latched else 'companion_stopped')
        self._cancel_escape()
        self.escape.last_bump = -math.inf
        self._interrupt_goals('companion_stopped')
        self._end_shake_reaction()
        if self.self_righting.active or self.self_righting.phase == 'announcing':
            self.self_righting.interrupt()
            if self.self_right_lease:
                self.motion.finish(self.self_right_lease)
        self.companion_busy_until = 0.0
        self._companion_body_until = 0.0
        self._voice_pending = None
        self._stop_motor_sessions(reason, now)
        self._clear_gaze()
        self._clear_hand_activity(restore_lift=restore_hand_lift)
        self.name_called_at = None
        self.name_look_until = 0.0
        self.name_focus_until = 0.0
        self._restore_gift_lights()
        # Activities pause the companion; only the Stop latch requires a user resume.
        if not keep_wanted:
            self.companion_wanted = False
            self.rest_return_error = None
            self.camera_reward = None
        self.pending_home = None
        self.home_purpose = None
        self.intentions.clear()
        self._stop_explore(reason)
        self._stop_cube_play(reason)
        self._stop_cube_search()
        self._stop_put_down()
        self.cliff_retreat = None
        if self.brain.enabled:
            self.brain.stop(reason)
            self.brain_generation += 1
            self._event(reason)

    def _companion_control_preference(self, control, enabled):
        """Explicit off choices suspend automatic resume for this connection."""
        if enabled and control in ('camera', 'vision', 'autonomy'):
            self.camera_continuous = True
        if enabled:
            self.companion_disabled_controls.discard(control)
        else:
            self.companion_disabled_controls.add(control)

    def _companion_pause_reason(self, now):
        labels = {'camera': _('camera off'), 'vision': _('detection off'),
                  'autonomy': _('following off'), 'search': _('search stopped')}
        if self.companion_disabled_controls:
            return ', '.join(labels[key] for key in labels if key in self.companion_disabled_controls)
        if self.companion_errors and now < self.companion_resume_after:
            return _('companion error; trying again in a few moments')
        return None

    def _enable_companion(self, c, resumed=False):
        if self.motion.stop_latched or self.companion_disabled_controls:
            return
        self._clear_gaze()
        self.companion_wanted = True
        if self.lifecycle == 'asleep' or (self.lifecycle == 'awake' and self.newborn and self.memoire.is_open):
            # Asleep: wake up. Never born in this memory: companion mode starts with the birth (the wake decides).
            self._start_lifecycle('wake', c)
        if not self.vision:
            try:
                from ..vision import FaceVision
                self.vision = FaceVision(self._on_detection)
            except Exception:
                self._event(_('Face detection unavailable: reactions without the camera'))
        self._set_camera(c, True)
        self.camera_colour_failed = False
        self.camera_frames.clear()
        if self.hand_detector is not None and not self.hand_detector.available:
            self.hand_detector = None
        self._stop_search(_('Preparing companion mode'))
        self.motion.halt(c)
        self.drive_deadline = 0
        self.autonomy = True
        self.brain_generation += 1
        self.brain.start(time.monotonic())
        self._event(_('Companion resumed') if resumed else _('Companion ready'))

    # Asleep on the charger in companion mode: what wakes Cozmo up.
    COMPANION_WAKE_FULL_FOR = 30.0      # charging stopped this long: battery full
    COMPANION_MAX_SLEEP = 3600.0

    def _companion_sleep_tick(self, now):
        c = self.client
        if (not self.brain.enabled or self.lifecycle != 'asleep' or c is None or self.phase != 'connected'
                or self.enrolling or self.motion.stop_latched):
            return
        if self.state_at is None or now - self.state_at > self.TELEMETRY_TIMEOUT:
            return
        flags = self._edge_flags(c)
        if flags & 0x1000:
            self.companion_off_charger_since = None
        elif self.companion_off_charger_since is None:
            self.companion_off_charger_since = now
        if flags & 0x2000:
            self.companion_sleep_full_since = None
        elif self.companion_sleep_full_since is None:
            self.companion_sleep_full_since = now
        reason = None
        if flags & 0x8:
            reason = _('Woken: picked up')
        elif not flags & 0x1000 and self.companion_off_charger_since is not None \
                and now - self.companion_off_charger_since >= 1.5:
            # The charger contact flickers now and then: only a lasting absence counts.
            reason = _('Woken: no longer on the charger')
        elif self.poked_at and now - self.poked_at < 1.0:
            reason = _('Woken: touched')
            self.brain.called(now)
        elif self.cube_signal_at and now - self.cube_signal_at < 1.0:
            reason = _('Woken: cube handled')
            self.brain.called(now)
        elif (not self._rest_sleep_held() and self.companion_sleep_full_since is not None
              and now - self.companion_sleep_full_since >= self.COMPANION_WAKE_FULL_FOR):
            reason = _('Woken: charge complete')
        elif (not self._rest_sleep_held() and self.companion_slept_at is not None
              and now - self.companion_slept_at >= self.COMPANION_MAX_SLEEP):
            reason = _('Woken: long charge complete')
        if reason:
            self._event(reason)
            self.brain.woke(now)
            self._start_lifecycle('wake', c)

    def _rest_sleep_held(self):
        return bool(self.day_phase and self.day_phase.phase == 'nuit' or self.besoins.values()['repos'] < .3)

    def _night_id(self):
        if not self.day_phase or self.day_phase.phase != 'nuit':
            return None
        local = datetime.datetime.fromtimestamp(self.memoire.clock()).astimezone()
        if local.hour < life.MORNING_WAKE_HOUR:
            local -= datetime.timedelta(days=1)
        return local.date().isoformat()

    def _companion_resume_blockers(self, now, *, include_running=False):
        """Use the same conditions for automatic resume and its status diagnostic."""
        if self.brain.enabled and not include_running:
            return []
        c = self.client
        conditions = [
            ('not_requested', not self.companion_wanted, N_('Companion is not requested.')),
            ('stop', self.motion.stop_latched, N_('Stop is active. Touch Play to continue.')),
            ('controls_off', bool(self.companion_disabled_controls), N_('A companion control was explicitly turned off.')),
            ('connection', c is None or self.phase != 'connected' or c.conn.state != c.conn.CONNECTED,
             N_('The robot is not connected.')),
            ('lifecycle', self.lifecycle != 'awake', N_('Cozmo is not awake.')),
            ('telemetry', self.state_at is None or now - self.state_at > 1.0,
             N_('Waiting for fresh robot telemetry.')),
            ('protection', self.cliff_guard_requested_at is not None and not self._cliff_protection_ready(),
             N_('Waiting for edge protection confirmation.')),
            ('sequence', self.program.active, N_('A sequence is running.')),
            ('game', self.game.active or self._preparing_game(), N_('A game is running or being prepared.')),
            ('navigation', self.navigation.active, N_('Navigation is running.')),
            ('learning', self.learning_mode is not None, N_('Motor discovery is running.')),
            ('enrollment', bool(self.enrolling or self.hand_enrollment or self.colour_pending),
             N_('Learning a face, gesture or colour.')),
            ('cubes', bool(self.cubes_multi_diagnostic), N_('The cube check is running.')),
            ('handling', self.fw_dock is not None or self.put_down_run is not None,
             N_('A cube pickup or put-down is running.')),
            ('search', self.searching or self.charger_search is not None, N_('A search is running.')),
            ('delay', now < self.companion_resume_after or now < self.companion_busy_until,
             N_('Waiting for the current reaction or recovery delay.')),
            ('manual_control', bool(self.drive_deadline) or self.motion.origin == 'interface',
             N_('Manual controls still own the movement.')),
            ('media', any(bool(getattr(getattr(c, 'anim_controller', None), key, False))
                          for key in ('playing_animation', 'streaming_animation', 'playing_audio')),
             N_('Animation or audio playback is still active.')),
            ('charger', self.docking is not None or self.charger_exit is not None,
             N_('A charger manoeuvre is running.')),
        ]
        return [{'code': code, 'reason': i18n._(message)} for code, blocked, message in conditions if blocked]

    def _companion_resume_tick(self, now):
        """Resume after an activity, quiet manual controls or a recovered link."""
        blockers = self._companion_resume_blockers(now, include_running=True)
        if self._recover_program_media(now, blockers):
            blockers = self._companion_resume_blockers(now, include_running=True)
        if self.brain.enabled:
            return
        if blockers:
            return
        c = self.client
        self._enable_companion(c, resumed=True)

    def _detect_robot_shake(self, client, now):
        flags = client.robot_status if type(client.robot_status) is int else 0
        own_motion = (self.motion.own_body_motion(client, now)
                      or now < self._companion_body_until)
        # Sitting on the charger contacts the robot cannot be shaken: only our
        # own head tracks move the IMU there (field loop, 2026-12-18). Blind
        # the detector as for own body motion; lifting it off re-arms it.
        on_charger = bool(flags & 0x1000) and not flags & 0x8
        onset = self.shake_detector.update(now, self._accel(client), self._gyro(client),
                                           own_motion=own_motion or on_charger,
                                           falling=bool(flags & 0x20),
                                           held=bool(flags & 0x8),
                                           reaction_motion=not on_charger and (
                                               now < self._shake_motion_until
                                               or now < self._companion_body_until))
        if not onset:
            if (self.brain.enabled and not self.game.active and not self.motion.stop_latched
                    and (self.shake_detector.ended or self.moteur is None and self.shake_detector.still_shaking
                         and now >= self.brain.memory.shake_next)):
                self._brain_tick(now)
            return
        self.poked_at = 0.0
        self.tap_detector.reset()
        self._camera_activity()
        self.robot_shake_times.append(now)
        data = {'rms_mmps2': round(self.shake_detector.rms),
                'gyro_radps': round(self.shake_detector.gyro_peak, 3)}
        self._mood_event('secoue', data=data)
        self._remember('humeur', data={'evenement': 'secousse_robot', **data})
        self._event(_('Cozmo shake detected'), category='robot.secousse')
        if self.motion.stop_latched or self.phase != 'connected' or self.lifecycle != 'awake':
            return self._reaction_result('robot_shaken', 'refused:' + self._reaction_block(client, now))
        if isinstance(self.game, ReveilleMoiGame) and self.game.active:
            if self._game_problem(now):
                self._reaction_result('robot_shaken', 'refused:game')
                self._stop_game(self._game_problem(now))
                return
            before = self.game.state
            self.game.robot_shaken(now)
            if self.game.state != before:
                self.game_had_input = True
                self.game_shared |= bool(self._people_present(now) or self._face_in_view(now))
            self._reaction_result('robot_shaken', 'merged')
            self._dispatch_game_actions(now, body_shake=True)
        elif self.brain.enabled and not self.game.active:
            self.robot_shaken_at = now
            self._brain_tick(now)
        else:
            self._reaction_result('robot_shaken', 'refused:game' if self.game.active else 'refused:companion_off')

    def _detect_tap(self, client, now):
        if self._shake_priority(now):
            self.caress_praise.step(now, blocked=True)
            self.tap_detector.reset()
            return
        flags = client.robot_status if type(client.robot_status) is int else 0
        accel, gyro = self._accel(client), self._gyro(client)
        if flags & 0x8 and accel and gyro and (
                max(abs(v) for v in gyro) > PROVISIONAL_HAND_SHAKE_GYRO
                or abs(math.sqrt(sum(v * v for v in accel)) - 9810.) > PROVISIONAL_HAND_SHAKE_ACCEL):
            self.hand_shaken_until = now + PROVISIONAL_HAND_SHAKEN_S
        try:
            wheels = abs(client.left_wheel_speed.mmps) + abs(client.right_wheel_speed.mmps)
        except (AttributeError, TypeError):
            wheels = 0.0
        # Still: head and lift in position, no animation, no wheel motion, not held or falling.
        still = (flags & 0x300 == 0x300 and not flags & (0x8 | 0x20 | 0x40) and wheels < 1.0
                 and now >= self.companion_busy_until and not self.searching and not self.drive_deadline)
        if self._high_five_contact(client, now, flags, wheels):
            return
        if self.tap_detector.update(now, accel, gyro, still):
            # A grounded impact already owns this IMU sample in original mode.
            if self.moteur is None or self._moteur_impact.last_impact != now:
                self._note_touch(now, gentle=gentle_touch(accel, gyro))
        blocked = (bool(flags & (0x8 | 0x20 | 0x40)) or wheels >= 1.0
                   or bool(self.drive_deadline) or self.game.active or self.program.active
                   or self.motion.stop_latched or self.lifecycle != 'awake'
                   or not self.memoire.is_open or self.memory_opening)
        last_caress = self.caress_praise.last_caress
        praise = self.caress_praise.step(now, blocked=blocked)
        if self.caress_praise.last_caress != last_caress:
            self._camera_reward('hearts', now)
        if praise:
            self.praise()

    def _trigger_lib(self):
        catalog = self.media.originals()
        if catalog is None:
            return None
        if self._trigger_library is None:
            from ..reactions import TriggerLibrary
            self._trigger_library = TriggerLibrary(catalog.root, self.media.animation_names())
        if self.brain.alive:
            from ..moods import simple_mood
            self._trigger_library.alive = True
            self._trigger_library.mood = simple_mood(self.humeurs.values(), self._trigger_library.mood)
        return self._trigger_library

    def _stop_search(self, reason):
        self._end_goal('searching', 'stopped', 'search_stopped')
        self._stop_explore(reason)
        self.searching = False
        self.search_reason = reason
        if self.search_wheels_active and self.client:
            self.motion.wheels('compagnon', self.client, 0, 0)
            self.search_wheels_active = False
            self.drive_deadline = 0

    # --- Free exploration (companion) ------------------------------------
    def _start_explore(self, c, now, duration=None, look_back_s=None):
        from ..explore import ExploreRun, Snapshot
        if self._edge_flags(c) & (0x8 | 0x20 | 0x1000 | 0x2000 | 0x4000):
            raise RobotError(_('Cannot explore: robot picked up, on the charger or at the edge.'))
        pose = self._navigation_pose()
        if pose is None:
            raise RobotError(_('Robot position unavailable.'))
        home = self._valid_home()
        anchor = (home[0], home[1]) if home is not None else None
        c.cancel_anim()
        self.motion.lift('compagnon', c, 32)
        if self.vision:
            self._set_camera(c, True)
        origin = pose.origin_id
        self.explore = ExploreRun(Snapshot(now, pose.x_mm, pose.y_mm, pose.heading_rad), anchor=anchor,
                                  clear=lambda x, y, h: self.table.clear_ahead(x, y, h, origin, time.monotonic()),
                                  back_room=lambda x, y, h: self.table.backup_room(x, y, h, origin, ExploreRun.BACKUP_MM),
                                  duration=duration, look_back_s=look_back_s)
        self.bumped_at = None
        self._event(_('Hiking') if look_back_s else _('Exploration'))

    def _stop_explore(self, reason):
        if self.explore is None:
            return
        self._end_goal('explore', 'stopped', 'exploration_stopped')
        if self.moteur is not None:
            self._moteur_end_explore('exploration_stopped')
        self.explore = None
        self.drive_deadline = 0
        if self.client:
            try:
                self.motion.wheels('compagnon', self.client, 0, 0)
            except Exception:
                pass

    def _explore_tick(self, now):
        from ..explore import Snapshot
        run, c = self.explore, self.client
        if run is None:
            return
        if (self.moteur is not None and self._moteur_exploration is not None
                and now >= self._moteur_exploration.ends):
            self._moteur_end_explore()
            self._stop_explore(_('Exploration finished'))
            return
        if (c is None or self.phase != 'connected' or c.conn.state != c.conn.CONNECTED
                or self.state_at is None or now - self.state_at > self.TELEMETRY_TIMEOUT
                or not self.brain.enabled or not self.companion_wheels or self.lifecycle != 'awake'):
            self._stop_explore(_('Exploration interrupted'))
            return
        flags = self._edge_flags(c)
        if flags & (0x8 | 0x20 | 0x1000):
            self._stop_explore(_('Exploration interrupted: picked up or on the charger'))
            return
        pose = self._navigation_pose()
        if pose is None:
            self._stop_explore(_('Position unavailable'))
            return
        bumped = self.bumped_at is not None and now - self.bumped_at < 0.5
        self.bumped_at = None if bumped else self.bumped_at
        commands = run.step(Snapshot(now, pose.x_mm, pose.y_mm, pose.heading_rad,
                                     cliff=bool(flags & 0x4000), bumped=bumped))
        for command in commands:
            kind = command[0]
            if kind == 'wheels':
                result = self.motion.wheels('compagnon', c, command[1], command[2])
                if self.moteur is not None and (command[1] or command[2]):
                    self._moteur_explore_result(result, now)
                    if self.explore is None:
                        return
                self.drive_deadline = now + 0.6
            elif kind == 'stop':
                self.motion.wheels('compagnon', c, 0, 0)
                self.drive_deadline = 0
            elif kind == 'head':
                self.motion.head('compagnon', c, math.radians(command[1]))
            elif kind == 'react':
                self._companion_react(command[1], c, now)
            elif kind == 'done':
                self._event(command[1])
                blocked = run.escapes > run.MAX_ESCAPES
                self._end_goal('explore', 'failed' if blocked else 'completed',
                               'obstacles' if blocked else 'route_finished')
                self.explore = None
                self.drive_deadline = 0
                if self.moteur is not None and self._moteur_exploration is not None:
                    self._moteur_end_explore('obstacles' if blocked else None)
                    self.moteur.outcome(not blocked)

    def _search_tick(self, now):
        c = self.client
        if not self.searching or not c:
            return
        if (not self.autonomy or not self.vision or c.conn.state != c.conn.CONNECTED
                or self.state_at is None or now - self.state_at > self.TELEMETRY_TIMEOUT
                or not self.face_time or now - self.face_time > 2):
            self._stop_search(_('Camera or telemetry unavailable'))
            return
        if c.robot_status & self.SEARCH_UNSAFE_FLAGS:
            self._stop_search(_('Search stopped: robot picked up, on the charger or edge detected'))
            return
        if now - self.search_started >= self.SEARCH_LIMIT:
            self._mood_event('recherche_visage_vaine')
            self._end_goal('searching', 'failed', 'timeout')
            self._stop_search(_('Search finished without a face'))
            return
        if self.faces and now - self.face_time < 2:
            self._end_goal('searching', 'completed', 'face_detected')
            self._stop_search(_('Face found'))
            return
        if not self.search_head_raised:
            # Look up once, where faces are, and hold: only the body sweeps.
            self.motion.head(self.search_motion_origin, c, math.radians(self.SEARCH_HEAD_DEG),
                             max_speed=self.GAZE_HEAD_SPEED_RADPS, accel=self.GAZE_HEAD_ACC_RADPS2)
            self.search_head_raised = True
        if (now >= self.search_next_wheels and not self.search_wheels_active
                and not (self.brain.enabled and not self._turn_safe(now))):     # near an edge: head only
            # Sweep left, then right, return towards the start and change position.
            movements = ([(-35, 35)] * 2 + [(35, -35)] * 4
                         + [(-35, 35)] * 2 + [(35, 35), (-35, -35)])
            if self.brain.enabled:
                # The supervisor has no obstacle map, so it may only turn in place.
                movements = [(-25, 25)] * 2 + [(25, -25)] * 4 + [(-25, 25)] * 2
            left, right = movements[self.search_step % len(movements)]
            self.motion.wheels(self.search_motion_origin, c, left, right)
            self.search_wheels_active = True
            self.drive_deadline = now + .6
            self.search_step += 1
            self.search_next_wheels = now + 1.25
