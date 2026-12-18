"""Going home: rest returns, charger search, mounting, docking and charging.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

import math
import os
import threading
import time
from ..i18n import _
from ..navigation import angle, charger_frame, dock_reverse_command, predock_goal, reason_message
from .common import RobotError


class DockingMixin:
    """Going home: rest returns, charger search, mounting, docking and charging."""

    REST_RECOVERED = .7                 # a rest return lasts until the rest need reaches this level
    REST_REQUEST_MAX_S = 900.0
    DOCK_TIMEOUT = 10.0
    DOCK_EXTRA_MM = 40.0

    def _init_docking_state(self):
        # Return to the charger: last robot pose seen on it (x, y, heading, origin).
        self.charger_home = None
        self.charger_home_source = None
        self.docking = None
        self.docking_result = {'state': 'idle', 'phase': None, 'reason': None}
        # Visual charger search (rotate, look for its marker, then dock).
        self.charger_search = None
        self.charger_search_result = {'state': 'idle', 'reason': None, 'sightings': 0}
        self._marker_catalog = None
        self.pending_home = None
        self.home_purpose = None
        self.rest_return_error = None
        self.rest_return_error_until = 0.0
        self.rest_requested_until = 0.0     # a rest return was asked: stay on the charger until rested

    def _valid_home(self):
        pose = self._navigation_pose()
        home = self.charger_home
        if home is None or pose is None or pose.origin_id != home[3]:
            return None
        return home[:3]

    def _home_tick(self):
        c = self.client
        if (c is None or self.phase != 'connected' or self.docking is not None
                or type(c.robot_status) is not int
                or not c.robot_status & 0x1000 or c.robot_status & (0x8 | 0x20)):
            return
        pose = self._navigation_pose()
        if pose is not None and abs(pose.left_mmps) < 1 and abs(pose.right_mmps) < 1:
            self.charger_home = (pose.x_mm, pose.y_mm, pose.heading_rad, pose.origin_id)
            self.charger_home_source = 'odometry'

    # --- Visual charger search --------------------------------------------
    SEARCH_STEP_RAD = 0.7            # ~40° per step: the camera sees ~58° horizontally
    SEARCH_MAX_STEPS = 10            # a bit more than a full turn
    SEARCH_TURN_MMPS = 22.0
    SEARCH_SETTLE_S = 0.7
    SEARCH_FOCUS_LOOKS = 6

    def _marker_catalog_loaded(self):
        if self._marker_catalog is None:
            catalog = self.media.originals()
            path = catalog.root / 'marker-catalog-local.json' if catalog is not None else None
            from ..markers import MarkerCatalog
            if path is not None and path.is_file():
                import json
                self._marker_catalog = MarkerCatalog(json.loads(path.read_text(encoding='utf-8')))
            else:
                # The library that PyCozmo prepares from the application holds the same symbols.
                library = self.media.marker_library()
                if library is None:
                    return None
                self._marker_catalog = MarkerCatalog.from_library(library)
        return self._marker_catalog

    def _rest_home(self, c, now):
        """Explicit moon action; keep the companion and all common motion guards."""
        if self.motion.stop_latched:
            raise RobotError(_('He is stopped. Touch Play before sending him home.'))
        if (self.phase != 'connected' or c is None or c.conn.state != c.conn.CONNECTED):
            raise RobotError(_('He is offline. Connect him before sending him home.'))
        if c.robot_status & 0x1000:
            return {'message': _('He is already resting.')}
        if self.pending_home is not None or self.docking is not None or self.charger_search is not None:
            return {'message': _('He is going back to rest') if self.home_purpose == 'rest' else _('He is already heading to his charger.')}
        if self.game.active or self._preparing_game() or self.cube_play is not None or self.cube_search is not None:
            raise RobotError(_('A game is running. Stop it before sending him home.'))
        if self.program.active:
            raise RobotError(_('A sequence is running. Stop it before sending him home.'))
        if (self.drive_deadline and self.explore is None) or now < self.companion_resume_after:
            raise RobotError(_('Driving is in progress. Release the controls and wait a moment.'))
        if (self.navigation.active or self.charger_exit is not None or self.learning_mode
                or self.cubes_multi_diagnostic or self.enrolling or self._hand_owns_motion()
                or self.fw_dock is not None or self.put_down_run is not None
                or self.self_righting.active or self.self_righting.phase == 'announcing'):
            raise RobotError(_('An activity is running. Finish it before sending him home.'))
        if problem := self._charger_motion_problem(c, now):
            raise RobotError(problem)
        if c.robot_status & 0x4000:
            raise RobotError(_('He is near an edge. Put him down flat, away from the drop.'))
        if self._shake_priority(now):
            raise RobotError(_('He is still dizzy. Wait until he comes round.'))
        if not self.brain.enabled or self.lifecycle != 'awake' or not self.companion_wheels:
            raise RobotError(_('Wait for the companion to resume before sending him home.'))
        if self._valid_home() is None or self.charger_home_source != 'odometry':
            if not self._turn_safe(now):
                raise RobotError(_('He cannot look for his charger here safely. Put him on his charger.'))
            if 'camera' in self.companion_disabled_controls:
                raise RobotError(_('The camera is off. Turn it on so he can look for his charger.'))
            if self._marker_catalog_loaded() is None:
                raise RobotError(_('He does not know his charger and cannot recognise it. Put him on it.'))
        if self._navigation_pose() is None:
            raise RobotError(_('His position is unknown. Put him on his charger.'))
        self.pending_wake_after_put_down = self.pending_sleep_after_put_down = False
        self._stop_explore(_('Going back to rest'))
        self.rest_requested_until = now + self.REST_REQUEST_MAX_S
        self._go_home(c, now, keep_companion=True, purpose='rest')
        return {'message': _('He is going back to rest')}

    def _set_rest_return_error(self, message, now=None):
        self.rest_return_error = message
        self.rest_return_error_until = (time.monotonic() if now is None else now) + 6.0

    def _go_home(self, c, now, keep_companion=False, visual=False, purpose=None):
        """Back to the charger: by odometry when it was left without being lifted
        (the app also trusts the remembered pose), otherwise find it by sight and mount."""
        self.rest_return_error = None
        voltage = self._filtered_battery()
        if purpose != 'rest' and voltage is not None and voltage < self.brain.battery_low:
            # Explicit low-battery return: keep the weak-charge bookkeeping
            # (a quick return makes the next stay longer).
            self._low_battery_return(now)
        self.home_purpose = purpose
        if keep_companion and self.brain.enabled and self.life is not None:
            self._announce_intention('aller_chargeur', c, now,
                                     phrase=_('I am going back to rest.') if purpose == 'rest' else None)
            self.pending_home = (c, now + .5, visual, self.brain_generation)
            return
        try:
            self._begin_home(c, now, keep_companion, visual)
        except (ValueError, RobotError):
            self.home_purpose = None
            raise

    def _begin_home(self, c, now, keep_companion=False, visual=False):
        if not visual and self._valid_home() is not None and self.charger_home_source == 'odometry':
            self._start_docking(c, now, keep_companion=keep_companion)
        else:
            self._start_charger_search(c, now, keep_companion=keep_companion)

    def _relocalisation_needs_calm(self):
        """An automatic relocalisation (a turn to find the charger) waits for rest, day and calm."""
        return bool(self.lifecycle != 'awake' or self.besoins.values()['repos'] < .3
                    or self.day_phase and (self.day_phase.phase == 'nuit' or self.day_phase.sleepy)
                    or self.humeurs.values()['calme'] < self.brain.AGITATED_BELOW
                    or getattr(self.brain, 'agitated', False))

    def _start_charger_search(self, c, now, keep_companion=False):
        if problem := self._charger_motion_problem(c, now):
            raise RobotError(problem)
        if c.robot_status & 0x1000:
            raise RobotError(_('Cozmo is already on his charger.'))
        if c.robot_status & (0x8 | 0x20):
            raise RobotError(_('Put Cozmo down flat before looking for the charger.'))
        if keep_companion and (not self.companion_wheels or not self._turn_safe(now)):
            raise RobotError(_('I cannot turn here to look for the charger.'))
        if self._marker_catalog_loaded() is None:
            raise RobotError(_('Marker catalog unavailable: start the console with --resources.'))
        pose = self._navigation_pose()
        if pose is None:
            raise RobotError(_('Robot position unavailable.'))
        if not keep_companion:
            self._stop_companion(_('Looking for the charger'))
        self._stop_search(_('Looking for the charger'))
        self.autonomy = False
        origin = 'compagnon' if keep_companion else 'interface'
        self.motion.halt(c)
        c.cancel_anim()
        self.motion.head(origin, c, math.radians(-5))
        # A raised lift hides the top of the image (seen 2026-11-13 after a reaction).
        self.motion.lift(origin, c, 32)
        self._set_camera(c, True)
        self.charger_search = {'client': c, 'motion_origin': origin, 'origin': pose.origin_id, 'phase': 'settle', 'step': 0,
                               'step_heading': pose.heading_rad, 'step_started': now, 'settle_until': now + 1.2,
                               'looks': 0, 'sightings': [], 'worker': None, 'keep_companion': keep_companion}
        self.charger_search_result = {'state': 'running', 'reason': None, 'sightings': 0}
        self._event(_('Looking for the charger'))

    def _finish_charger_search(self, state, reason):
        run = self.charger_search
        if run is None:
            return
        if self.home_purpose == 'rest' and state == 'failed':
            self._set_rest_return_error(reason)
        self.charger_search = None
        self.drive_deadline = 0
        self.charger_search_result = {'state': state, 'reason': reason, 'sightings': len(run['sightings'])}
        try:
            self.motion.halt(run['client'])
        except Exception:
            pass
        self._event(_('Looking for the charger: {reason}', reason=reason))
        if run.get('relocalise'):
            if state != 'completed':
                self.world.relocalisation_failed()
            self.home_purpose = None
            return
        real_failure = reason in {
            _('Turn blocked'), _('Charger contact lost'), _('Cozmo tilts while reversing'),
            _('Charger not reached while reversing'), _('Charger glimpsed but not confirmed'),
            _('Charger not found around Cozmo'), _('Charger marker lost from view'),
            _('Cannot line up with the charger'),
        } or reason == _('Route to the charger blocked') and self.navigation.reason in self.DOCK_NAV_FAILURES
        self._finish_intention('aller_chargeur', state if state != 'failed' or real_failure else 'stopped', run['client'])
        self.home_purpose = None

    def _look_for_charger(self, run, client, generation):
        """Worker: wait for a fresh frame, detect markers, keep charger sightings."""
        from ..perception import detect_markers, sightings
        deadline = time.monotonic() + 2.0
        image = None
        while time.monotonic() < deadline:
            with self.lock:
                if self.charger_search is not run:
                    return
                if self.raw_image is not None and self.raw_image_at >= run['look_after']:
                    image, pose = self.raw_image, self._navigation_pose()
                    head = math.degrees(client.head_angle.radians)
                    break
            time.sleep(.05)
        found = []
        debug = os.environ.get('COZMO_SEARCH_DEBUG')
        if image is not None and debug:
            try:
                image.save(os.path.join(debug, f'search-{time.time():.2f}-h{math.degrees(pose.heading_rad):.0f}.png'))
            except (OSError, AttributeError):
                pass
        if image is not None and pose is not None:
            try:
                detection = detect_markers(self._marker_catalog, image)
                found = [s for s in sightings(detection, (pose.x_mm, pose.y_mm, pose.heading_rad), head, time.monotonic())
                         if s.kind == 'charger']
            except Exception:
                found = []
        with self.lock:
            if self.charger_search is run:
                run['sightings'].extend(found)
                run['last_found'] = len(found)
                run['worker'] = None

    def _charger_search_tick(self, now):
        from ..perception import charger_dock_pose
        run = self.charger_search
        if run is None:
            return
        c = self.client
        if c is not run['client'] or self.phase != 'connected' or c.conn.state != c.conn.CONNECTED:
            self._finish_charger_search('failed', _('Link lost'))
            return
        if self._near_charger(now) and self.charger_edge.void:
            self._finish_charger_search('failed', _('Real drop detected (raw sensor)'))
            return
        if self.state_at is None or now - self.state_at > self.MOTION_TELEMETRY_MAX_AGE:
            self._finish_charger_search('failed', _('Telemetry too old'))
            return
        if c.robot_status & (0x8 | 0x20):
            self._finish_charger_search('failed', _('Robot picked up'))
            return
        if c.robot_status & 0x1000 and run['phase'] not in ('backup', 'seat', 'seated'):
            self._finish_charger_search('completed', _('Cozmo is on his charger'))
            return
        pose = self._navigation_pose()
        if pose is None or pose.origin_id != run['origin']:
            self._finish_charger_search('failed', _('Position frame changed'))
            return
        if run.get('relocalise') and self._relocalisation_needs_calm():
            self._finish_charger_search('stopped', _('I need calm; I am waiting to see my charger again'))
            return
        if run.get('relocalise') and (not self.companion_wheels or not self._turn_safe(now) or c.robot_status & 0x4000):
            self._finish_charger_search('stopped', _('I cannot turn here to find my bearings'))
            return
        self.charger_search_result['sightings'] = len(run['sightings'])
        if run['phase'] == 'turn':
            turned = abs(angle(pose.heading_rad - run['step_heading']))
            if turned >= self.SEARCH_STEP_RAD:
                self.motion.wheels(run.get('motion_origin', 'interface'), c, 0, 0)
                self.drive_deadline = 0
                run.update(phase='settle', settle_until=now + self.SEARCH_SETTLE_S, looks=0)
            elif now - run['step_started'] > 6.0:
                self._finish_charger_search('failed', _('Turn blocked'))
            else:
                self.motion.wheels(run.get('motion_origin', 'interface'), c, -self.SEARCH_TURN_MMPS, self.SEARCH_TURN_MMPS)
                self.drive_deadline = now + 0.6
        elif run['phase'] == 'settle' and now >= run['settle_until']:
            run.update(phase='look', look_after=now, last_found=0)
            run['worker'] = threading.Thread(target=self._look_for_charger, args=(run, c, self.brain_generation),
                                             daemon=True)
            run['worker'].start()
        elif run['phase'] == 'center':
            error = angle(run['target_heading'] - pose.heading_rad)
            if abs(error) <= .05 or now - run['step_started'] > 5.0:
                self.motion.wheels(run.get('motion_origin', 'interface'), c, 0, 0)
                self.drive_deadline = 0
                run.update(phase='settle', settle_until=now + self.SEARCH_SETTLE_S)
            else:
                speed = math.copysign(max(10.0, min(self.SEARCH_TURN_MMPS, 60 * abs(error))), error)
                self.motion.wheels(run.get('motion_origin', 'interface'), c, -speed, speed)
                self.drive_deadline = now + 0.6
        elif run['phase'] == 'approach':
            travelled = math.hypot(pose.x_mm - run['approach_from'][0], pose.y_mm - run['approach_from'][1])
            if travelled >= run['approach_mm'] or now - run['step_started'] > 8.0 or c.robot_status & 0x4000:
                self.motion.wheels(run.get('motion_origin', 'interface'), c, 0, 0)
                self.drive_deadline = 0
                run.update(phase='settle', settle_until=now + self.SEARCH_SETTLE_S)
            else:
                self.motion.wheels(run.get('motion_origin', 'interface'), c, 25.0, 25.0)
                self.drive_deadline = now + 0.6
        elif run['phase'] in ('mount_nav', 'turn_away'):
            if self.navigation.state == 'completed':
                if run['phase'] == 'turn_away' and run.get('after_turn') == 'look':
                    self._mount_look_again(run, now)
                elif run['phase'] == 'turn_away':
                    # The app raises the lift to 45 mm here; on this robot the treads then
                    # slipped at the charger edge, while with the lift down it climbed on
                    # (2026-11-13). Keep it down.
                    self.motion.lift(run.get('motion_origin', 'interface'), c, self.MOUNT_LIFT_MM)
                    run.update(phase='lift', settle_until=now + .8)
                else:
                    self._mount_look_again(run, now)
            elif not self.navigation.active:
                self._mount_failed(run, c, now, _('Route to the charger blocked'))
        elif run['phase'] == 'lift' and now >= run['settle_until']:
            run.update(phase='backup', backup_from=(pose.x_mm, pose.y_mm), step_started=now)
        elif run['phase'] == 'seat':
            # First contact happens at the platform edge and flickers: push on a little.
            if now - run['seat_started'] >= self.MOUNT_SEAT_S:
                self.motion.wheels(run.get('motion_origin', 'interface'), c, 0, 0)
                self.drive_deadline = 0
                run.update(phase='seated', settle_until=now + self.MOUNT_SEATED_S)
            else:
                self.motion.wheels(run.get('motion_origin', 'interface'), c, -self.MOUNT_BACKUP_MMPS, -self.MOUNT_BACKUP_MMPS)
                self.drive_deadline = now + 0.6
        elif run['phase'] == 'seated' and now >= run['settle_until']:
            if c.robot_status & 0x1000:
                self._finish_charger_search('completed', _('Cozmo is on his charger'))
            else:
                self._mount_failed(run, c, now, _('Charger contact lost'))
        elif run['phase'] == 'backup' and c.robot_status & 0x1000:
            run.update(phase='seat', seat_started=now)
        elif run['phase'] == 'backup':
            travelled = math.hypot(pose.x_mm - run['backup_from'][0], pose.y_mm - run['backup_from'][1])
            pitch = getattr(getattr(c, 'pose_pitch', None), 'radians', 0.0) or 0.0
            if pitch < self.MOUNT_PITCH_LIMIT_RAD:
                self._mount_failed(run, c, now, _('Cozmo tilts while reversing'))
            elif travelled > run['backup_mm'] or now - run['step_started'] > run['backup_mm'] / self.MOUNT_BACKUP_MMPS + 6:
                self._mount_failed(run, c, now, _('Charger not reached while reversing'))
            else:
                # Back up converging onto the charger axis (the controller of the odometry
                # return): a straight backup that arrives a few degrees off catches the ramp
                # edge and stalls there (seen by the user 2026-11-13).
                self.motion.wheels(run.get('motion_origin', 'interface'), c, *dock_reverse_command(pose, run['dock']))
                self.drive_deadline = now + 0.6
        elif run['phase'] in ('retry_drive', 'relocate'):
            travelled = math.hypot(pose.x_mm - run['drive_from'][0], pose.y_mm - run['drive_from'][1])
            if travelled >= run['drive_mm'] or now - run['step_started'] > 8.0 or c.robot_status & 0x4000:
                self.motion.wheels(run.get('motion_origin', 'interface'), c, 0, 0)
                self.drive_deadline = 0
                if run['phase'] == 'retry_drive':
                    # The backup left the robot facing away from the charger: face the
                    # marker again before looking.
                    self.motion.lift(run.get('motion_origin', 'interface'), c, 32)
                    dock = run.get('dock')
                    if dock is not None:
                        self._mount_turn(run, c, now, dock[2] + math.pi, then='look')
                    else:
                        self._mount_look_again(run, now)
                else:
                    run.update(phase='settle', settle_until=now + self.SEARCH_SETTLE_S, step=0,
                               step_heading=pose.heading_rad, step_started=now, looks=0, sightings=[], focus_looks=0,
                               approached=False)
            else:
                self.motion.wheels(run.get('motion_origin', 'interface'), c, self.MOUNT_DRIVE_MMPS, self.MOUNT_DRIVE_MMPS)
                self.drive_deadline = now + 0.6
        elif run['phase'] == 'look' and run['worker'] is None and run.get('mode') == 'mount':
            self._mount_after_look(run, c, now, pose)
        elif run['phase'] == 'look' and run['worker'] is None:
            run['looks'] += 1
            focused = run.get('focus_looks', 0)
            dock = charger_dock_pose(run['sightings'], minimum=3)
            if dock is None and focused >= self.SEARCH_FOCUS_LOOKS:
                dock = self._agreeing_pair(run['sightings'])
            if dock is not None:
                if run.get('relocalise'):
                    self.charger_home = (*dock, pose.origin_id)
                    self.charger_home_source = 'vision'
                    self.world.charger(dock, pose.origin_id)
                    self._finish_charger_search('completed', _('I see my charger again: I can find my bearings'))
                    return
                # Rough estimate, possibly from far or obliquely: go in front of it, then
                # align from closer and closer views before backing on (like the app).
                self._event(_('Charger spotted near ({x}, {y}) mm, {heading}°: approaching',
                              x='%.0f' % dock[0], y='%.0f' % dock[1], heading='%.0f' % math.degrees(dock[2])))
                run.update(mode='mount', align_steps=0, lost_looks=0)
                self._mount_approach(run, c, now, pose, dock)
                return
            if run['sightings'] and focused < self.SEARCH_FOCUS_LOOKS:
                # Seen: face it, get closer if far, then look several times.
                latest = run['sightings'][-1]
                target = math.atan2(latest.y_mm - pose.y_mm, latest.x_mm - pose.x_mm)
                distance = math.hypot(latest.x_mm - pose.x_mm, latest.y_mm - pose.y_mm)
                run['focus_looks'] = focused + 1
                if abs(angle(target - pose.heading_rad)) > .12:
                    run.update(phase='center', target_heading=target, step_started=now)
                elif distance > 300 and not run.get('approached') and not run.get('relocalise'):
                    run.update(phase='approach', approach_from=(pose.x_mm, pose.y_mm),
                               approach_mm=min(150.0, distance - 260), step_started=now, approached=True)
                else:
                    run.update(phase='settle', settle_until=now + 0.3)
            elif run['looks'] < 1:
                run.update(phase='settle', settle_until=now + 0.3)
            elif run['sightings']:
                self._finish_charger_search('failed', _('Charger glimpsed but not confirmed'))
            elif run['step'] + 1 >= self.SEARCH_MAX_STEPS:
                if run.get('relocations', 0) < self.SEARCH_MAX_RELOCATIONS and not run.get('relocalise'):
                    # Nothing in a full turn (hidden, or seen too obliquely): move and look again.
                    self._event(_('Charger not found here: moving, then another turn'))
                    run.update(phase='relocate', relocations=run.get('relocations', 0) + 1,
                               drive_from=(pose.x_mm, pose.y_mm), drive_mm=self.SEARCH_RELOCATE_MM, step_started=now)
                else:
                    self._finish_charger_search('failed', _('Charger not found around Cozmo'))
            else:
                run.update(phase='turn', step=run['step'] + 1, step_heading=pose.heading_rad, step_started=now)

    # Charger mounting, as the app sequences it: a pre-dock pose 250 mm in front of
    # the marker facing it, a visual alignment down to 120 mm, a turn that puts the
    # back toward the dock point, the lift raised to 45 mm, then a straight 30 mm/s
    # backup until the charger contacts (abort if pitched back more than 15°). A
    # failed mount drives 120 mm forward and tries again.
    MOUNT_PREDOCK_MM = 250.0
    MOUNT_ALIGN_MM = 120.0
    MOUNT_ALIGN_STEP_MM = 70.0
    MOUNT_APPROACH_STEP_MM = 110.0
    MOUNT_CLOSE_MM = 130.0          # from the marker, where its orientation becomes reliable
    MOUNT_TRUST_NORMAL_MM = 165.0
    MOUNT_ALIGN_LATERAL_MM = 25.0    # the backup aims at the dock point itself, not along the normal
    MOUNT_ALIGN_HEADING_RAD = math.radians(15)
    MOUNT_MAX_ALIGN_STEPS = 8
    MOUNT_LIFT_MM = 32.0
    MOUNT_BACKUP_MMPS = 25.0
    MOUNT_SEAT_S = 0.4
    MOUNT_SEATED_S = 0.8
    MOUNT_BACKUP_EXTRA_MM = 80.0     # the treads slip at the charger edge: odometry runs ahead
    MOUNT_PITCH_LIMIT_RAD = -math.radians(20)   # app: −15°; this robot rests at about −4°
    MOUNT_RETRY_MM = 120.0
    MOUNT_DRIVE_MMPS = 40.0
    MOUNT_MAX_RETRIES = 2
    MOUNT_FOCUS_LOOKS = 4
    SEARCH_RELOCATE_MM = 150.0
    SEARCH_MAX_RELOCATIONS = 2

    @staticmethod
    def _marker_from_dock(dock):
        from ..perception import MARKER_TO_DOCK_MM, MARKER_TO_DOCK_SIDE_MM
        c, s = math.cos(dock[2]), math.sin(dock[2])
        return (dock[0] - MARKER_TO_DOCK_MM * c + MARKER_TO_DOCK_SIDE_MM * s,
                dock[1] - MARKER_TO_DOCK_MM * s - MARKER_TO_DOCK_SIDE_MM * c)

    def _mount_navigate(self, run, c, now, dock, distance):
        """Drive to ``distance`` mm in front of the estimated marker, facing it."""
        marker = self._marker_from_dock(dock)
        normal = dock[2]
        goal = (marker[0] + distance * math.cos(normal), marker[1] + distance * math.sin(normal))
        self._mount_navigate_to(run, c, now, goal, normal + math.pi, dock)

    def _mount_navigate_to(self, run, c, now, goal, heading, dock):
        pose = self._navigation_pose()
        run['dock'] = dock
        xs, ys = (pose.x_mm, goal[0]), (pose.y_mm, goal[1])
        request = {'origin_id': pose.origin_id, 'session_reference': self.pose_reference,
                   'goal': {'x_mm': goal[0], 'y_mm': goal[1], 'heading_rad': angle(heading)},
                   'map': {'bounds_mm': [min(xs) - 150, min(ys) - 150, max(xs) + 150, max(ys) + 150],
                           'obstacles_mm': [], 'clearance_mm': 40}}
        try:
            self._start_navigation(request, keep_companion=True)
        except (ValueError, RobotError) as exc:
            self._mount_failed(run, c, now, _('Approach impossible: {error}', error=str(exc)))
            return
        run.update(phase='mount_nav', step_started=now)

    def _mount_look_again(self, run, now):
        run.update(phase='settle', settle_until=now + self.SEARCH_SETTLE_S, sightings=[], looks=0, lost_looks=0)

    def _mount_after_look(self, run, c, now, pose):
        from ..perception import charger_dock_pose
        run['looks'] += 1
        found = run['sightings']
        dock = charger_dock_pose(found, minimum=3) if len(found) >= 3 else None
        if dock is None and run['looks'] >= self.MOUNT_FOCUS_LOOKS and len(found) >= 2:
            dock = charger_dock_pose(found, minimum=2)
        if dock is None:
            if run['looks'] < self.MOUNT_FOCUS_LOOKS:
                run.update(phase='settle', settle_until=now + 0.3)
            else:
                self._mount_failed(run, c, now, _('Charger marker lost from view'))
            return
        marker = self._marker_from_dock(dock)
        normal = dock[2]
        dx, dy = pose.x_mm - marker[0], pose.y_mm - marker[1]
        along = dx * math.cos(normal) + dy * math.sin(normal)
        lateral = -dx * math.sin(normal) + dy * math.cos(normal)
        facing = abs(angle(pose.heading_rad - (normal + math.pi)))
        run['dock'] = dock
        if self._valid_home() is None or self.charger_home_source != 'odometry':
            # A pose remembered on the charger in this origin outranks sight (as in the app).
            self.charger_home = (dock[0], dock[1], dock[2], run['origin'])
            self.charger_home_source = 'vision'
        distance = math.hypot(dx, dy)
        aligned = (along <= self.MOUNT_ALIGN_MM + 15 and abs(lateral) <= self.MOUNT_ALIGN_LATERAL_MM
                   and facing <= self.MOUNT_ALIGN_HEADING_RAD)
        if aligned:
            self._event(_('Charger located at ({x}, {y}) mm, {heading}°: reversing',
                          x='%.0f' % dock[0], y='%.0f' % dock[1], heading='%.0f' % math.degrees(dock[2])))
            away = math.atan2(pose.y_mm - dock[1], pose.x_mm - dock[0])
            run.update(backup_heading=away,
                       backup_mm=math.hypot(pose.x_mm - dock[0], pose.y_mm - dock[1]) + self.MOUNT_BACKUP_EXTRA_MM)
            self._mount_turn(run, c, now, away)
            return
        run['align_steps'] = run.get('align_steps', 0) + 1
        if run['align_steps'] > self.MOUNT_MAX_ALIGN_STEPS:
            self._mount_failed(run, c, now, _('Cannot line up with the charger'))
            return
        if distance > self.MOUNT_TRUST_NORMAL_MM:
            self._mount_approach(run, c, now, pose, dock)
        else:
            # Close enough for the orientation: line up in front of the marker.
            self._mount_navigate(run, c, now, dock, self.MOUNT_ALIGN_MM)

    def _mount_approach(self, run, c, now, pose, dock):
        """Far away the marker's orientation is unreliable (its mirror pose wins ~40 %
        of the time beyond 200 mm): close in along the line of sight only."""
        marker = self._marker_from_dock(dock)
        dx, dy = pose.x_mm - marker[0], pose.y_mm - marker[1]
        distance = math.hypot(dx, dy)
        target = max(self.MOUNT_CLOSE_MM, distance - self.MOUNT_APPROACH_STEP_MM)
        goal = (marker[0] + dx / distance * target, marker[1] + dy / distance * target)
        self._mount_navigate_to(run, c, now, goal, math.atan2(-dy, -dx), dock)

    def _mount_turn(self, run, c, now, heading, then='backup'):
        pose = self._navigation_pose()
        request = {'origin_id': pose.origin_id, 'session_reference': self.pose_reference,
                   'goal': {'x_mm': pose.x_mm, 'y_mm': pose.y_mm, 'heading_rad': angle(heading)},
                   'map': {'bounds_mm': [pose.x_mm - 150, pose.y_mm - 150, pose.x_mm + 150, pose.y_mm + 150],
                           'obstacles_mm': [], 'clearance_mm': 40}}
        try:
            self._start_navigation(request, keep_companion=True)
        except (ValueError, RobotError) as exc:
            self._mount_failed(run, c, now, _('U-turn impossible: {error}', error=str(exc)))
            return
        run.update(phase='turn_away', step_started=now, after_turn=then)

    def _mount_failed(self, run, c, now, reason):
        self.motion.wheels('compagnon', c, 0, 0)
        self.drive_deadline = 0
        retries = run.get('mount_retries', 0)
        if retries >= self.MOUNT_MAX_RETRIES:
            self._finish_charger_search('failed', reason)
            return
        self._event(_('{reason}: trying again', reason=reason))
        pose = self._navigation_pose()
        if run['phase'] in ('backup', 'lift', 'seat', 'seated'):
            # Off the charger axis: drive forward, away from it, then align again.
            run.update(phase='retry_drive', mount_retries=retries + 1, drive_from=(pose.x_mm, pose.y_mm),
                       drive_mm=self.MOUNT_RETRY_MM, step_started=now, align_steps=0)
        else:
            run.update(mount_retries=retries + 1, align_steps=0)
            self._mount_look_again(run, now)

    @staticmethod
    def _agreeing_pair(found):
        """Accept two sightings when their marker directions agree (within ~11°)."""
        from ..perception import charger_dock_pose
        if len(found) < 2:
            return None
        dock = charger_dock_pose(found, minimum=2)
        if dock is None:
            return None
        spread = [min(abs(angle(a - dock[2])) for a in s.normals) for s in found if s.normals]
        return dock if spread and max(spread) < .2 else None

    def _start_docking(self, c, now, keep_companion=False):
        if problem := self._charger_motion_problem(c, now):
            raise RobotError(problem)
        if c.robot_status & 0x1000:
            raise RobotError(_('Cozmo is already on his charger.'))
        if c.robot_status & (0x8 | 0x20 | 0x4000):
            raise RobotError(_('Put Cozmo down flat, away from edges.'))
        home = self._valid_home()
        if home is None:
            raise RobotError(_('Charger position unknown: Cozmo must have left the charger without being picked up.'))
        pose = self._navigation_pose()
        along, lateral = charger_frame((pose.x_mm, pose.y_mm), home)
        if along < 40:
            raise RobotError(_('Cozmo must be in front of his charger.'))
        goal = predock_goal(home)
        if not keep_companion:
            self._stop_companion(_('Return to charger'))
        self._stop_search(_('Return to charger'))
        self.autonomy = False
        c.cancel_anim()
        self.motion.halt(c)
        self.docking = {'client': c, 'motion_origin': 'compagnon' if keep_companion else 'interface', 'home': home, 'origin': pose.origin_id, 'phase': 'approach',
                        'started': now, 'reverse_started': None}
        self.docking_result = {'state': 'running', 'phase': 'approach', 'reason': None}
        self._event(_('Return to charger requested'))
        if abs(lateral) < 8 and abs(angle(pose.heading_rad - goal[2])) < .1:
            # Already on the charger axis and facing away: back up directly.
            self._begin_dock_reverse(now)
            return
        xs, ys = (pose.x_mm, goal[0], home[0]), (pose.y_mm, goal[1], home[1])
        request = {'origin_id': pose.origin_id, 'session_reference': self.pose_reference,
                   'goal': {'x_mm': goal[0], 'y_mm': goal[1], 'heading_rad': goal[2]},
                   'map': {'bounds_mm': [min(xs) - 150, min(ys) - 150, max(xs) + 150, max(ys) + 150],
                           'obstacles_mm': [], 'clearance_mm': 40}}
        try:
            self._start_navigation(request, keep_companion=keep_companion)
        except Exception:
            self.docking = None
            self.docking_result = {'state': 'failed', 'phase': 'approach', 'reason': _('Approach route impossible')}
            raise

    def _begin_dock_reverse(self, now):
        self.docking['phase'], self.docking['reverse_started'] = 'reverse', now
        self.docking_result = {'state': 'running', 'phase': 'reverse', 'reason': None}
        self._event(_('Reversing towards the charger'))

    DOCK_NAV_FAILURES = frozenset({'timeout', 'no_observed_progress', 'segment_blocked_from_current_pose',
                                   'outside_declared_free_space'})

    def _finish_docking(self, state, reason):
        run = self.docking
        if run is None:
            return
        if self.home_purpose == 'rest' and state == 'failed':
            self._set_rest_return_error(reason)
        real_failure = (reason in (_('Charger not detected at the expected position'), _('Timed out'))
                        or reason.startswith(_('Approach interrupted: {reason}', reason=''))
                        and self.navigation.reason in self.DOCK_NAV_FAILURES)
        outcome_state = state if state != 'failed' or real_failure else 'stopped'
        self.docking = None
        self.docking_result = {'state': state, 'phase': run['phase'], 'reason': reason}
        if run['phase'] == 'approach':
            self._stop_navigation('requested_stop' if state == 'stopped' else 'new_navigation')
        self.drive_deadline = 0
        try:
            self.motion.halt(run['client'])
        except Exception:
            pass
        self._event(_('Return to charger: {reason}', reason=reason))
        if 'aller_chargeur' not in self.intentions and outcome_state in ('completed', 'failed'):
            self._mood_event('retour_chargeur_reussi' if outcome_state == 'completed' else 'retour_chargeur_rate',
                             data=self._return_data(time.monotonic()) if outcome_state == 'completed' else None)
        self._finish_intention('aller_chargeur', outcome_state, run['client'])
        self.home_purpose = None

    def _docking_tick(self, now):
        run = self.docking
        if run is None:
            return
        c = self.client
        if self._near_charger(now) and self.charger_edge.void:
            self._finish_docking('failed', _('Real drop detected (raw sensor)'))
            return
        if c is not run['client'] or self.phase != 'connected' or c.conn.state != c.conn.CONNECTED:
            self._finish_docking('failed', _('Link lost'))
            return
        if run['phase'] == 'approach':
            if self.navigation.state == 'completed':
                self._begin_dock_reverse(now)
            elif not self.navigation.active:
                self._finish_docking('failed', _('Approach interrupted: {reason}', reason=reason_message(self.navigation.reason) or ''))
            return
        if c.robot_status & 0x1000:
            self._finish_docking('completed', _('Cozmo is on his charger'))
            return
        if self.state_at is None or now - self.state_at > self.MOTION_TELEMETRY_MAX_AGE:
            self._finish_docking('failed', _('Telemetry too old'))
            return
        pose = self._navigation_pose()
        if pose is None or pose.origin_id != run['origin']:
            self._finish_docking('failed', _('Position frame changed'))
            return
        along, _across = charger_frame((pose.x_mm, pose.y_mm), run['home'])
        # The front cliff sensor crosses the platform edge while climbing on
        # (hardware 2026-11-12: bit at 10 mm). Near the platform the raw rule
        # distinguishes a brief dip from a sustained void; elsewhere the bit wins.
        unsafe = 0x8 | 0x20 | (0x4000 if along >= self.DOCK_CLIFF_IGNORE_MM else 0)
        if self._edge_flags(c, now) & unsafe:
            self._finish_docking('failed', _('Robot picked up or edge detected'))
            return
        if along < -self.DOCK_EXTRA_MM:
            self._finish_docking('failed', _('Charger not detected at the expected position'))
        elif now - run['reverse_started'] > self.DOCK_TIMEOUT:
            self._finish_docking('failed', _('Timed out'))
        else:
            self.motion.wheels(run.get('motion_origin', 'interface'), c, *dock_reverse_command(pose, run['home']))
            self.drive_deadline = now + 0.6

    def _charge_tick(self, now):
        if self.motion.stop_latched:
            return
        if self.charger_exit is not None or self.docking is not None or self.charger_search is not None:
            return
        if (self.phase != 'connected' or self.charger_present is None
                or self.charger_candidate is None or self.charger_candidate == self.charger_present
                or self.state_at is None or now - self.state_at >= self.TELEMETRY_TIMEOUT
                or now - self.charger_changed_at < 1.0):
            return
        self.charger_present = self.charger_candidate
        if self.brain.enabled or self.companion_wanted:
            # Companion mode handles the charger itself: reacts (PlacedOnCharger), sleeps
            # while charging and wakes up (_companion_sleep_tick). A paused companion
            # must resume first, otherwise charger contact strands it asleep.
            if self.charger_present:
                self._stop_search(_('Cozmo is heading to his charger'))
            return
        if self.charger_present:
            self._stop_search(_('Cozmo is heading to his charger'))
            self._stop_companion(_('Cozmo is heading to his charger'))
            self.autonomy = False
            self.motion.halt(self.client)
            if self.client.robot_status & (0x8 | 0x20):
                self.pending_sleep_after_put_down = True
            else:
                self._start_lifecycle('sleep', self.client)
        else:
            if self.client.robot_status & (0x8 | 0x20):
                self.pending_wake_after_put_down = True
            elif self.lifecycle != 'waking':
                self._start_lifecycle('wake', self.client)
