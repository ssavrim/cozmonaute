"""Independent planar navigation on a caller-declared floor map.

Coordinates use millimetres and headings use radians in one reported origin.
The map describes the caller's scene. Sensor mapping, visual localization and
charger docking remain separate functions. Control requires fresh pose samples.
"""
from cozmonaute.i18n import _
from dataclasses import dataclass
import heapq
import math
import re


def number(value, name, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise ValueError(name + ' outside supported range')
    if not math.isfinite(value):
        raise ValueError(name + ' must be finite')
    return float(value)


def uint32(value, name):
    if type(value) is not int or not 0 <= value <= 0xffffffff:
        raise ValueError(name + ' must be an unsigned 32-bit integer')
    return value


def angle(value):
    return math.atan2(math.sin(value), math.cos(value))


def reason_message(reason):
    if reason is None:
        return None
    messages = {
        'link_or_pose_stale': _('The robot connection or pose is too old.'),
        'pose_stale': _('The robot pose is too old.'),
        'pose_unavailable': _('The robot pose is unavailable.'),
        'origin_changed': _('The robot reference frame changed.'),
        'connection_changed': _('The robot connection changed.'),
        'disconnected': _('Navigation interrupted by disconnection.'),
        'picked_up_cliff_or_charger': _('Navigation stopped after a pickup, cliff or charger signal.'),
        'lifecycle_changed': _('Navigation interrupted by a wake or sleep transition.'),
        'battery_unavailable': _('Battery voltage is unavailable.'),
        'low_battery': _('Navigation stopped for low battery.'),
        'requested_stop': _('Navigation stopped on request.'),
        'manual_drive': _('Navigation interrupted by manual driving.'),
        'new_navigation': _('The previous path was interrupted.'),
        'planning_failed': _('No path could be prepared on the declared map.'),
        'planner_start_failed': _('Path planning could not start.'),
        'pose_changed_during_planning': _('The pose changed during path planning.'),
        'segment_blocked_from_current_pose': _('The next segment meets a declared obstacle from the received pose.'),
        'outside_declared_free_space': _('The received pose is outside the declared free space.'),
        'command_lease_expired': _('Movement command renewal expired.'),
        'timeout': _('The maximum path duration was reached.'),
        'no_observed_progress': _('The received pose is no longer moving toward the target.'),
        'wheel_command_failed': _('A wheel command failed.'),
        'navigation_update_failed': _('Path update failed.'),
        'pose_observed_in_tolerance': _('Target reached according to the received pose.'),
        'stop_not_confirmed': _('Sending the stop command failed.'),
    }
    message = messages.get(reason.split(':', 1)[0], _('Navigation interrupted.'))
    if ': stop_not_confirmed' in reason:
        message = _('{reason} Sending the stop command failed.', reason=message)
    return message


def distance(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def rectangle(values, name):
    if not isinstance(values, (list, tuple)) or len(values) != 4:
        raise ValueError(name + ' requires four coordinates')
    result = tuple(number(v, name, -10000, 10000) for v in values)
    if result[0] > result[2] or result[1] > result[3]:
        raise ValueError(name + ' has reversed coordinates')
    return result


def segment_intersects_rectangle(start, end, rect):
    enter, leave = 0.0, 1.0
    for axis in (0, 1):
        delta = end[axis] - start[axis]
        if delta == 0:
            if not rect[axis] <= start[axis] <= rect[axis + 2]:
                return False
            continue
        a = (rect[axis] - start[axis]) / delta
        b = (rect[axis + 2] - start[axis]) / delta
        enter = max(enter, min(a, b))
        leave = min(leave, max(a, b))
        if enter > leave:
            return False
    return True


@dataclass(frozen=True)
class FloorMap:
    bounds: tuple
    obstacles: tuple = ()
    cell_mm: float = 20
    clearance_mm: float = 60

    def __post_init__(self):
        bounds = rectangle(self.bounds, 'bounds_mm')
        cell = number(self.cell_mm, 'cell_mm', 10, 100)
        clearance = number(self.clearance_mm, 'clearance_mm', 0, 200)
        if not isinstance(self.obstacles, (tuple, list)) or len(self.obstacles) > 32:
            raise ValueError('At most 32 obstacle rectangles supported')
        obstacles = tuple(rectangle(r, 'obstacle') for r in self.obstacles)
        if bounds[2] - bounds[0] <= 2 * clearance or bounds[3] - bounds[1] <= 2 * clearance:
            raise ValueError('Map must have space after applying clearance')
        object.__setattr__(self, 'bounds', bounds)
        object.__setattr__(self, 'obstacles', obstacles)
        object.__setattr__(self, 'cell_mm', cell)
        object.__setattr__(self, 'clearance_mm', clearance)
        cols, rows = self.grid_size
        if cols * rows > 16384:
            raise ValueError('Navigation grid exceeds 16384 points')

    @property
    def center_bounds(self):
        a, b, c, d = self.bounds
        margin = self.clearance_mm
        return a + margin, b + margin, c - margin, d - margin

    @property
    def inflated_obstacles(self):
        margin = self.clearance_mm
        return tuple((a - margin, b - margin, c + margin, d + margin)
                     for a, b, c, d in self.obstacles)

    @property
    def grid_size(self):
        a, b, c, d = self.center_bounds
        return math.floor((c - a) / self.cell_mm) + 1, math.floor((d - b) / self.cell_mm) + 1

    def point_clear(self, point):
        x, y = point
        a, b, c, d = self.center_bounds
        return a <= x <= c and b <= y <= d and not any(
            r[0] <= x <= r[2] and r[1] <= y <= r[3] for r in self.inflated_obstacles)

    def segment_clear(self, start, end):
        return self.point_clear(start) and self.point_clear(end) and not any(
            segment_intersects_rectangle(start, end, r) for r in self.inflated_obstacles)

    def grid_point(self, node):
        a, b, _unused, _unused = self.center_bounds
        return a + node[0] * self.cell_mm, b + node[1] * self.cell_mm


@dataclass(frozen=True)
class PoseSample:
    x_mm: float
    y_mm: float
    heading_rad: float
    origin_id: int
    frame_id: int
    received_at: float
    left_mmps: float = 0
    right_mmps: float = 0

    def __post_init__(self):
        for name in ('x_mm', 'y_mm'):
            number(getattr(self, name), name, -1e6, 1e6)
        number(self.heading_rad, 'heading_rad', -math.tau, math.tau)
        number(self.received_at, 'received_at', 0, 1e12)
        for name in ('left_mmps', 'right_mmps'):
            number(getattr(self, name), name, -1000, 1000)
        uint32(self.origin_id, 'origin_id')
        uint32(self.frame_id, 'frame_id')

    @property
    def point(self):
        return self.x_mm, self.y_mm


@dataclass(frozen=True)
class NavigationRequest:
    origin_id: int
    goal: tuple
    floor: FloorMap
    speed_mmps: float
    timeout_s: float
    session_reference: str | None = None

    @classmethod
    def parse(cls, data):
        if not isinstance(data, dict) or set(data) - {'origin_id', 'goal', 'map', 'speed_mmps', 'timeout_s', 'session_reference'}:
            raise ValueError('Unknown navigation fields')
        reference = data.get('session_reference')
        if reference is not None and (not isinstance(reference, str) or not re.fullmatch(r'[0-9a-f]{32}', reference)):
            raise ValueError('Invalid navigation session reference')
        origin = uint32(data.get('origin_id'), 'origin_id')
        goal, floor = data.get('goal'), data.get('map')
        if not isinstance(goal, dict) or set(goal) != {'x_mm', 'y_mm', 'heading_rad'}:
            raise ValueError('Goal requires x_mm, y_mm and heading_rad')
        point = (number(goal['x_mm'], 'x_mm', -10000, 10000),
                 number(goal['y_mm'], 'y_mm', -10000, 10000),
                 number(goal['heading_rad'], 'heading_rad', -math.pi, math.pi))
        if not isinstance(floor, dict) or set(floor) - {'bounds_mm', 'obstacles_mm', 'cell_mm', 'clearance_mm'}:
            raise ValueError('Invalid declared map')
        scene = FloorMap(floor.get('bounds_mm'), floor.get('obstacles_mm', ()),
                         floor.get('cell_mm', 20), floor.get('clearance_mm', 60))
        if not scene.point_clear(point[:2]):
            raise ValueError('Goal intersects declared boundary or obstacle clearance')
        speed = number(data.get('speed_mmps', 40), 'speed_mmps', 8, 50)
        timeout = number(data.get('timeout_s', 45), 'timeout_s', 1, 60)
        return cls(origin, point, scene, speed, timeout, reference)


@dataclass(frozen=True)
class NavigationPlan:
    request: NavigationRequest
    points: tuple
    length_mm: float
    expanded_nodes: int


def plan_navigation(request, start):
    if start.origin_id != request.origin_id:
        raise ValueError('Navigation origin changed')
    floor, goal = request.floor, request.goal[:2]
    if not floor.point_clear(start.point):
        raise ValueError('Start intersects declared boundary or obstacle clearance')
    if floor.segment_clear(start.point, goal):
        points, expanded = (start.point, goal), 0
    else:
        cols, rows = floor.grid_size
        free = {(x, y) for x in range(cols) for y in range(rows) if floor.point_clear(floor.grid_point((x, y)))}

        def visible_neighbours(point):
            ordered = sorted(free, key=lambda node: (distance(point, floor.grid_point(node)), node))
            visible = []
            for node in ordered:
                if floor.segment_clear(point, floor.grid_point(node)):
                    visible.append(node)
                    if len(visible) == 8:
                        break
            return visible

        start_links = visible_neighbours(start.point)
        goal_links = set(visible_neighbours(goal))
        if not start_links or not goal_links:
            raise ValueError('No grid connection for start or goal')
        start_node, goal_node = (-1, -1), (-2, -2)

        def point(node):
            if node == start_node:
                return start.point
            if node == goal_node:
                return goal
            return floor.grid_point(node)

        frontier = [(distance(start.point, goal), 0.0, start_node)]
        costs, parents = {start_node: 0.0}, {}
        expanded = 0
        while frontier:
            _unused, cost, node = heapq.heappop(frontier)
            if cost != costs[node]:
                continue
            if node == goal_node:
                break
            expanded += 1
            if node == start_node:
                neighbours = start_links
            else:
                x, y = node
                neighbours = [(x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)]
                neighbours = [candidate for candidate in neighbours if candidate in free]
                if node in goal_links:
                    neighbours.append(goal_node)
            for candidate in neighbours:
                a, b = point(node), point(candidate)
                if not floor.segment_clear(a, b):
                    continue
                total = cost + distance(a, b)
                if total < costs.get(candidate, math.inf):
                    costs[candidate] = total
                    parents[candidate] = node
                    heapq.heappush(frontier, (total + distance(b, goal), total, candidate))
        if goal_node not in parents:
            raise ValueError('No path in declared navigation grid')
        route, node = [goal], goal_node
        while node != start_node:
            node = parents[node]
            route.append(point(node))
        route.reverse()
        # Keep the furthest visible successor. Every replacement segment is
        # checked against continuous obstacle geometry, including boundary hits.
        simplified, index = [route[0]], 0
        while index < len(route) - 1:
            successor = len(route) - 1
            while not floor.segment_clear(route[index], route[successor]):
                successor -= 1
            simplified.append(route[successor])
            index = successor
        points = tuple(simplified)
    length = sum(distance(a, b) for a, b in zip(points, points[1:]))
    if len(points) > 256 or length > min(2000, request.speed_mmps * request.timeout_s):
        raise ValueError('Path exceeds navigation distance or time budget')
    return NavigationPlan(request, points, length, expanded)


class NavigationRun:
    MAX_POSE_AGE = .5
    POSITION_TOLERANCE_MM = 5
    HEADING_TOLERANCE_RAD = .06
    STALL_SECONDS = 4
    # Measured 2026-11-12 (firmware 2381): below ~10 mm/s one tread often stays
    # still, so slower commands stall the robot instead of refining the pose.
    MIN_DRIVE_MMPS = 14
    MIN_TURN_MMPS = 10
    # Close to a waypoint the bearing is dominated by lateral noise: keep
    # driving within a wider heading error, and back up after an overshoot.
    NEAR_MM = 20
    NEAR_TURN_RAD = .35
    # Once the goal point is reached, turning to the final heading drifts the
    # pose by a few mm; chasing the point again from 5 mm meant aiming 90° away
    # and oscillating until the stall check fired (hardware 2026-11-13). The
    # reached point is kept until the drift exceeds this distance.
    GOAL_HOLD_MM = 15

    def __init__(self):
        self.state, self.reason = 'idle', None
        self.request = self.plan = None
        self.run_id = 0
        self.started_at = self.next_command_at = 0.0
        self.cursor = 1
        self._settle_samples = 0
        self._last_settle_at = None
        self._progress_mode = None
        self._best_metric = math.inf
        self._progress_at = 0.0
        self._goal_held = False
        self._near_reverse = None

    @property
    def active(self):
        return self.state in ('planning', 'turning', 'driving', 'settling')

    def prepare(self, request, pose, now, run_id):
        if self.active:
            raise ValueError('Navigation is already active')
        if pose.origin_id != request.origin_id:
            raise ValueError('Navigation origin changed')
        self.__init__()
        self.request, self.run_id = request, run_id
        self.started_at = self._progress_at = now
        self.state = 'planning'

    def install(self, plan, pose, now):
        if self.state != 'planning':
            return False
        problem = self._problem(pose, now)
        if problem:
            self.finish('failed', problem)
            return False
        if plan.request != self.request or not plan.request.floor.segment_clear(pose.point, plan.points[1]):
            self.finish('failed', 'pose_changed_during_planning')
            return False
        self.plan = plan
        self.state = 'turning'
        self._progress_at = now
        return True

    def finish(self, state, reason):
        if self.active:
            self.state, self.reason = state, reason
            return True
        return False

    def _problem(self, pose, now):
        if pose is None:
            return 'pose_unavailable'
        if not 0 <= now - pose.received_at <= self.MAX_POSE_AGE:
            return 'pose_stale'
        if pose.origin_id != self.request.origin_id:
            return 'origin_changed'
        if now - self.started_at >= self.request.timeout_s:
            return 'timeout'
        if not self.request.floor.point_clear(pose.point):
            return 'outside_declared_free_space'
        return None

    def step(self, pose, now, *, advance=True):
        if not self.active:
            return None
        problem = self._problem(pose, now)
        if problem:
            self.finish('failed', problem)
            return 0.0, 0.0
        if self.state == 'planning' or not advance or now < self.next_command_at:
            return None
        self.next_command_at = now + .1
        points = self.plan.points
        while self.cursor < len(points) - 1 and distance(pose.point, points[self.cursor]) <= self.POSITION_TOLERANCE_MM:
            self.cursor += 1
            self._progress_mode = None
        target = points[self.cursor]
        if not self.request.floor.segment_clear(pose.point, target):
            self.finish('failed', 'segment_blocked_from_current_pose')
            return 0.0, 0.0
        remaining = distance(pose.point, target)
        last = self.cursor == len(points) - 1
        self._goal_held = last and remaining <= (self.GOAL_HOLD_MM if self._goal_held else self.POSITION_TOLERANCE_MM)
        at_goal = self._goal_held
        bearing = self.request.goal[2] if at_goal else math.atan2(target[1] - pose.y_mm, target[0] - pose.x_mm)
        error = angle(bearing - pose.heading_rad)
        near = not at_goal and remaining < self.NEAR_MM
        # Keep the forward/backward choice made on arrival near the point: while
        # turning, the error crosses 90° and flipping there resets the turn and
        # trips the stall check (hardware 2026-11-13, predock at ~10 mm).
        if not near:
            self._near_reverse = None
        elif self._near_reverse is None or self._near_reverse[0] != self.cursor:
            self._near_reverse = (self.cursor, abs(error) > math.pi / 2)
        reverse = near and self._near_reverse[1]
        if reverse:
            error = angle(error - math.pi)
        if at_goal and abs(error) <= self.HEADING_TOLERANCE_RAD:
            self.state = 'settling'
            if abs(pose.left_mmps) <= 3 and abs(pose.right_mmps) <= 3:
                if self._last_settle_at is None or pose.received_at > self._last_settle_at:
                    self._settle_samples += 1
                    self._last_settle_at = pose.received_at
            else:
                self._settle_samples = 0
            if self._settle_samples >= 3:
                self.finish('completed', 'pose_observed_in_tolerance')
            return 0.0, 0.0
        self._settle_samples = 0
        self._last_settle_at = None
        turning = at_goal or abs(error) > (self.NEAR_TURN_RAD if near else .08)
        # Turning toward the point and turning to the final heading are different
        # targets: each starts its own progress record.
        mode = ('turn' if turning else 'reverse' if reverse else 'drive', self.cursor, at_goal, reverse)
        metric = abs(error) if turning else remaining
        improvement = .04 if turning else 2
        if mode != self._progress_mode or metric <= self._best_metric - improvement:
            self._progress_mode, self._best_metric = mode, metric
            self._progress_at = now
        elif now - self._progress_at >= self.STALL_SECONDS:
            self.finish('failed', 'no_observed_progress')
            return 0.0, 0.0
        if turning:
            self.state = 'turning'
            speed = math.copysign(min(25, max(self.MIN_TURN_MMPS, 20 * abs(error))), error)
            return -speed, speed
        self.state = 'driving'
        speed = min(self.request.speed_mmps, max(self.MIN_DRIVE_MMPS, remaining * .8))
        return (-speed, -speed) if reverse else (speed, speed)

    def snapshot(self):
        return {'state': self.state, 'reason': self.reason, 'run_id': self.run_id,
                'message': {'planning': _('Planning the path on the declared map.'),
                            'turning': _('Aligning with the path.'), 'driving': _('Moving toward the target.'),
                            'settling': _('Checking the pose and stop.')}.get(self.state, reason_message(self.reason)),
                'origin_id': self.request.origin_id if self.request else None,
                'goal': dict(zip(('x_mm', 'y_mm', 'heading_rad'), self.request.goal)) if self.request else None,
                'path_mm': [list(p) for p in self.plan.points] if self.plan else [],
                'path_length_mm': round(self.plan.length_mm, 2) if self.plan else None,
                'waypoint': self.cursor if self.plan else None,
                'observed_settle_samples': self._settle_samples,
                'hardware_validated': False}


# --- Return to the charger (odometry only) ---------------------------------
# Cozmo backs onto its charger. The charger pose is the robot pose recorded
# while it sat on the charger, in the same origin. Approach: navigate to a
# pre-dock point in front of it, facing away; then reverse along its axis.

PREDOCK_MM = 100.0
DOCK_REVERSE_MMPS = 25.0
DOCK_STEER_MAX_MMPS = 12.0
DOCK_CROSS_GAIN = .015      # rad of heading per mm of lateral offset
DOCK_CROSS_MAX_RAD = .3
DOCK_HEADING_GAIN = 60.0    # mm/s of differential per rad of heading error


def charger_frame(pose_xy, home):
    """(along, lateral) of a point in the charger frame; along > 0 is in front."""
    hx, hy, hh = home
    dx, dy = pose_xy[0] - hx, pose_xy[1] - hy
    return dx * math.cos(hh) + dy * math.sin(hh), -dx * math.sin(hh) + dy * math.cos(hh)


def predock_goal(home, distance_mm=PREDOCK_MM):
    hx, hy, hh = home
    return hx + distance_mm * math.cos(hh), hy + distance_mm * math.sin(hh), angle(hh)


def dock_reverse_command(pose, home):
    """Wheel speeds to back up along the charger axis, correcting lateral drift.

    Backing up with heading h moves the robot along -(cos h, sin h); its lateral
    rate is -sin(h - h0). A robot left of the axis (lateral > 0) therefore needs
    a heading slightly above h0 to drift back while reversing.
    """
    _unused, lateral = charger_frame((pose.x_mm, pose.y_mm), home)
    desired = home[2] + max(-DOCK_CROSS_MAX_RAD, min(DOCK_CROSS_MAX_RAD, DOCK_CROSS_GAIN * lateral))
    error = angle(desired - pose.heading_rad)
    steer = max(-DOCK_STEER_MAX_MMPS, min(DOCK_STEER_MAX_MMPS, DOCK_HEADING_GAIN * error))
    return -DOCK_REVERSE_MMPS - steer, -DOCK_REVERSE_MMPS + steer
