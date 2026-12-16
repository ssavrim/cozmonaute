"""Navigation runs: planning in a worker, the navigation tick and stop.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

import threading
import time
from ..i18n import _
from ..navigation import NavigationRequest, NavigationRun, PoseSample, plan_navigation, reason_message
from .common import RobotError


class NavigationMixin:
    """Navigation runs: planning in a worker, the navigation tick and stop."""

    def _init_navigation_state(self):
        self.navigation = NavigationRun()
        self.navigation_generation = 0
        self.navigation_client = None
        self.navigation_motion_origin = 'interface'
        self.navigation_worker = None

    def _navigation_pose(self):
        c = self.client
        if c is None or self.state_at is None:
            return None
        try:
            return PoseSample(c.pose.position.x, c.pose.position.y,
                              c.pose.rotation.angle_z.radians, c.pose.origin_id,
                              c.pose_frame_id, self.state_at,
                              c.left_wheel_speed.mmps, c.right_wheel_speed.mmps)
        except (AttributeError, TypeError, ValueError, OverflowError):
            return None

    def _navigation_problem(self, now):
        c = self.client
        if (not c or self.phase != 'connected' or c.conn.state != c.conn.CONNECTED
                or self.state_at is None or not 0 <= now - self.state_at <= NavigationRun.MAX_POSE_AGE):
            return 'link_or_pose_stale'
        if self.navigation.active and c is not self.navigation_client:
            return 'connection_changed'
        if self.lifecycle != 'awake':
            return 'lifecycle_changed'
        if type(c.robot_status) is not int or c.robot_status & self.SEARCH_UNSAFE_FLAGS:
            return 'picked_up_cliff_or_charger'
        voltage = getattr(c, 'battery_voltage', None)
        if type(voltage) not in (int, float) or not 0 < voltage < 10:
            return 'battery_unavailable'
        # Going home to recharge must stay possible on a low battery.
        if voltage < self.low_battery_voltage and self.docking is None and self.charger_search is None:
            return 'low_battery'
        if self._navigation_pose() is None:
            return 'pose_unavailable'
        return None

    def _stop_navigation(self, reason, *, failed=False):
        if not self.navigation.finish('failed' if failed else 'cancelled', reason):
            return False
        self.navigation_generation += 1
        c = self.navigation_client
        self.navigation_client = None
        self.drive_deadline = 0
        if c and c.conn.state == c.conn.CONNECTED:
            try:
                self.motion.halt(c)
            except Exception:
                self.navigation.reason += ': stop_not_confirmed'
        self._event(reason_message(self.navigation.reason))
        return True

    def _start_navigation(self, data, keep_companion=False):
        request = NavigationRequest.parse(data)
        with self.lock:
            if self.program.active or self.game.active:
                raise RobotError(_('Stop the sequence or the game before navigating.'))
            if self.navigation_worker and self.navigation_worker.is_alive():
                raise RobotError(_('The previous planning is ending. Try again afterwards.'))
            now = time.monotonic()
            if request.session_reference != self.pose_reference:
                raise RobotError(_('Read the pose reference again before declaring this route.'))
            problem = self._navigation_problem(now)
            if problem:
                raise RobotError(reason_message(problem))
            pose = self._navigation_pose()
            if pose.origin_id != request.origin_id:
                raise RobotError(_('The map frame no longer matches the robot.'))
            if not request.floor.point_clear(pose.point):
                raise RobotError(_('The start pose meets a limit of the declared map.'))
            self._stop_navigation('new_navigation')
            self._stop_search(_('Navigation requested'))
            if not keep_companion:
                self._stop_companion(_('Navigation requested'))
            self.autonomy = False
            c = self.client
            c.cancel_anim()
            self.motion.halt(c)
            self.drive_deadline = 0
            self.navigation_generation += 1
            generation = self.navigation_generation
            self.navigation_client = c
            origin = 'compagnon' if keep_companion else 'interface'
            if keep_companion:
                owner = self.charger_search or self.docking
                if owner:
                    origin = owner.get('motion_origin', origin)
            self.navigation_motion_origin = origin
            self.navigation.prepare(request, pose, now, generation)
            worker = threading.Thread(target=self._plan_navigation,
                                      args=(request, pose, c, generation), daemon=True)
            self.navigation_worker = worker
            try:
                worker.start()
            except RuntimeError:
                self._stop_navigation('planner_start_failed', failed=True)
                raise
            self._event(_('Computing the route on the declared map.'))

    def _plan_navigation(self, request, pose, client, generation):
        try:
            plan = plan_navigation(request, pose)
        except Exception as exc:
            with self.lock:
                if self.navigation_generation == generation and self.navigation_client is client:
                    self._stop_navigation('planning_failed: ' + str(exc)[:160], failed=True)
            return
        with self.lock:
            if (self.navigation_generation != generation or self.navigation_client is not client
                    or self.navigation.state != 'planning'):
                return
            now = time.monotonic()
            problem = self._navigation_problem(now)
            if problem:
                self._stop_navigation(problem, failed=True)
                return
            if self.navigation.install(plan, self._navigation_pose(), now):
                self._event(_('Route computed on the declared map.'))
            else:
                self.navigation_generation += 1
                self.navigation_client = None
                self._event(reason_message(self.navigation.reason))

    def _navigation_tick(self, now, advance=True):
        if not self.navigation.active:
            return
        problem = self._navigation_problem(now)
        if problem:
            self._stop_navigation(problem, failed=True)
            return
        command = self.navigation.step(self._navigation_pose(), now, advance=advance)
        if command is None:
            return
        c = self.client
        if not self.navigation.active:
            self.navigation_client = None
            self.drive_deadline = 0
            try:
                self.motion.halt(c)
            except Exception:
                self.navigation.reason += ': stop_not_confirmed'
                self.navigation.state = 'failed'
            self._event(reason_message(self.navigation.reason))
            return
        try:
            result = self.motion.wheels(self.navigation_motion_origin, c, *command)
            self.drive_deadline = now + .35
            if self.cube_play_nav == self.navigation.run_id and self.moteur is not None:
                self._moteur_cube_motion(result)
        except Exception:
            self._stop_navigation('wheel_command_failed', failed=True)
