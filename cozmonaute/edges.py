"""Where the table ends: drops seen by the cliff sensor, and floor the robot has stood on.

The cliff sensor looks down just ahead of the robot; nothing watches the sides or the
back. Two memories, in the odometry frame of the current pose origin (a pick-up starts
a new one, and both are forgotten):

- edges: where the sensor saw a drop, taken as a short straight segment across the
  heading at that moment;
- floor: the robot's footprint at each recorded pose.

Blind moves are checked before and while they run: backing up only onto floor the robot
has stood on, turning in place only with every known edge out of reach of the body.

``CliffRetreat`` is the reflex when the sensor sees a drop: stop, back off (within known
floor), then turn away once the body can turn without swinging over the edge.
Commands: ('wheels', left, right), ('stop',), ('react', situation), ('done', outcome)
with outcome 'safe' (backed off and turned), 'backed' (backed off, no room to turn) or
'stuck' (still over the drop).
"""
import math
import random
from collections import deque

# Robot footprint around its pose origin, which sits near the front: most of the body,
# and the corners that swing widest in a turn, are behind it.
FRONT_MM = 22.1
REAR_MM = 55.9
HALF_WIDTH_MM = 27.1
SENSOR_MM = 20.0            # cliff sensor, under the front: where a detected drop lies
EDGE_HALF_SPAN_MM = 80.0    # a seen edge is taken as straight this far on each side
SWEEP_MM = math.hypot(max(FRONT_MM, REAR_MM), HALF_WIDTH_MM)    # corner farthest from the turn centre
TURN_MARGIN_MM = 15.0
FLOOR_TOLERANCE_MM = 5.0


def _angle(value):
    return math.atan2(math.sin(value), math.cos(value))


class TableMemory:
    MAX_POSES = 600
    MAX_EDGES = 24
    EDGE_TTL_S = 1800.0
    POSE_STEP_MM = 10.0
    POSE_STEP_RAD = math.radians(10)
    EDGE_MERGE_MM = 15.0

    def __init__(self):
        self.origin = None
        self.poses = deque(maxlen=self.MAX_POSES)      # (x, y, heading)
        self.edges = deque(maxlen=self.MAX_EDGES)      # (x, y, heading, seen_at)

    def _use(self, origin):
        if origin != self.origin:
            self.origin = origin
            self.poses.clear()
            self.edges.clear()

    def note_pose(self, x, y, heading, origin):
        self._use(origin)
        if self.poses:
            px, py, ph = self.poses[-1]
            if math.hypot(x - px, y - py) < self.POSE_STEP_MM and abs(_angle(heading - ph)) < self.POSE_STEP_RAD:
                return
        self.poses.append((x, y, heading))

    def note_edge(self, x, y, heading, origin, now):
        """The sensor sees a drop with the robot at this pose."""
        self._use(origin)
        ex, ey = x + SENSOR_MM * math.cos(heading), y + SENSOR_MM * math.sin(heading)
        for i, (ox, oy, oh, _) in enumerate(self.edges):
            if math.hypot(ex - ox, ey - oy) < self.EDGE_MERGE_MM:
                self.edges[i] = (ox, oy, oh, now)
                return
        self.edges.append((ex, ey, heading, now))

    def forget_edges_since(self, since):
        """Drop edges seen at or after ``since`` (a lift shows a drop before it is reported)."""
        self.edges = deque((e for e in self.edges if e[3] < since), maxlen=self.MAX_EDGES)

    def edges_known(self, origin, now):
        return [e for e in self.edges if origin == self.origin and now - e[3] <= self.EDGE_TTL_S]

    def edge_distance(self, x, y, origin, now):
        """Distance from a point to the nearest known edge segment (inf if none)."""
        best = math.inf
        for ex, ey, heading, _ in self.edges_known(origin, now):
            # Segment across the heading, centred on the drop.
            ux, uy = -math.sin(heading), math.cos(heading)
            t = max(-EDGE_HALF_SPAN_MM, min(EDGE_HALF_SPAN_MM, (x - ex) * ux + (y - ey) * uy))
            best = min(best, math.hypot(x - (ex + t * ux), y - (ey + t * uy)))
        return best

    def can_turn(self, x, y, origin, now):
        return self.edge_distance(x, y, origin, now) >= SWEEP_MM + TURN_MARGIN_MM

    def on_floor(self, px, py):
        for x, y, heading in self.poses:
            c, s = math.cos(heading), math.sin(heading)
            dx, dy = px - x, py - y
            along, across = dx * c + dy * s, -dx * s + dy * c
            if (-REAR_MM - FLOOR_TOLERANCE_MM <= along <= FRONT_MM + FLOOR_TOLERANCE_MM
                    and abs(across) <= HALF_WIDTH_MM + FLOOR_TOLERANCE_MM):
                return True
        return False

    def backup_room(self, x, y, heading, origin, limit_mm=100.0, step_mm=5.0):
        """How far the robot can back up with its rear on floor it has stood on."""
        if origin != self.origin or not self.poses:
            return 0.0
        c, s = math.cos(heading), math.sin(heading)
        room, d = 0.0, step_mm
        while d <= limit_mm + 1e-6:
            back = REAR_MM + d
            # Rear centre and rear corners: local (-back, across) in the world frame.
            points = [(x - back * c - across * s, y - back * s + across * c)
                      for across in (-HALF_WIDTH_MM, 0.0, HALF_WIDTH_MM)]
            if not all(self.on_floor(px, py) for px, py in points):
                break
            room, d = d, d + step_mm
        return room

    def clear_ahead(self, x, y, heading, origin, now, limit_mm=300.0, step_mm=10.0):
        """How far the robot can drive forward before its front nears a known edge."""
        c, s = math.cos(heading), math.sin(heading)
        d = 0.0
        while d < limit_mm:
            nd = d + step_mm
            fx, fy = x + (nd + FRONT_MM) * c, y + (nd + FRONT_MM) * s
            if self.edge_distance(fx, fy, origin, now) < TURN_MARGIN_MM + 10.0:
                break
            d = nd
        return d


class CliffRetreat:
    BACKUP_MMPS = 40.0
    BACKUP_MM = 60.0             # drop 20 mm ahead + 60 mm: room for the rear corners to turn
    MIN_BACKUP_MM = 15.0         # even without known floor: just enough to lift the sensor off
    BACKUP_TIMEOUT_S = 4.0
    TURN_MMPS = 25.0
    TURN_MIN_DEG, TURN_MAX_DEG = 110.0, 160.0
    TURN_TIMEOUT_S = 6.0

    def __init__(self, x, y, heading, now, room_mm, rng=None):
        self.rng = rng or random.Random()
        self.start = (x, y)
        self.started = now
        self.goal_mm = min(self.BACKUP_MM, max(room_mm, self.MIN_BACKUP_MM))
        self.phase = 'backup'
        self.target = heading
        self.sign = 1.0

    def first(self):
        return [('stop',), ('wheels', -self.BACKUP_MMPS, -self.BACKUP_MMPS)]

    def step(self, x, y, heading, cliff, now, can_turn):
        if self.phase == 'done':
            return []
        if self.phase == 'backup':
            travelled = math.hypot(x - self.start[0], y - self.start[1])
            if travelled < self.goal_mm and now - self.started < self.BACKUP_TIMEOUT_S:
                return [('wheels', -self.BACKUP_MMPS, -self.BACKUP_MMPS)]
            if cliff:
                self.phase = 'done'
                return [('stop',), ('done', 'stuck')]
            if not can_turn:
                self.phase = 'done'
                return [('stop',), ('react', 'cliff'), ('done', 'backed')]
            self.sign = self.rng.choice((-1.0, 1.0))
            self.target = _angle(heading + self.sign * math.radians(self.rng.uniform(self.TURN_MIN_DEG,
                                                                                    self.TURN_MAX_DEG)))
            self.phase, self.started = 'turn', now
            return [('stop',), ('react', 'cliff'), ('wheels', -self.TURN_MMPS * self.sign, self.TURN_MMPS * self.sign)]
        # turn
        error = _angle(self.target - heading) * self.sign
        if cliff or error <= math.radians(4) or now - self.started > self.TURN_TIMEOUT_S:
            self.phase = 'done'
            return [('stop',), ('done', 'stuck' if cliff else 'safe')]
        return [('wheels', -self.TURN_MMPS * self.sign, self.TURN_MMPS * self.sign)]
