"""Free exploration for the companion: wander, look around, back off from edges and obstacles.

Pure decisions: ``ExploreRun.step`` gets a sensor snapshot and returns commands that
RobotSession executes. Shaped after the app's look-around behaviour (body turns of
40–55°, short pauses while the head scans) with short forward drives between looks.

Reflexes, like the app's ReactToCliff / ReactToObstacle:
- edge: the robot's cliff flag (it also stops the wheels itself when cliff protection
  is on) → back up a little, turn away, react;
- obstacle: a collision report from the robot, or the wheels driving without the pose
  moving (stall) → back up, turn away, react.
Backing up is blind (the cliff sensor looks forward), so it stays short; 6 cm off an
edge leaves room for the body to turn. ``clear(x, y, heading)``, when given, says how far
the robot can drive before a known edge: headings toward one are avoided and drives stop
short of it. ``back_room(x, y, heading)``, when given, says how far it can back up over
floor already stood on: backups stay within it, and an obstacle with no room behind is
escaped by turning in place.

Commands: ('wheels', left, right), ('stop',), ('head', degrees), ('react', situation),
('done', reason).
"""
from .i18n import _

import math
import random
from dataclasses import dataclass


def _angle(value):
    return math.atan2(math.sin(value), math.cos(value))


@dataclass(frozen=True)
class Snapshot:
    now: float
    x_mm: float
    y_mm: float
    heading_rad: float
    cliff: bool = False
    bumped: bool = False          # collision report received since the last step


class ExploreRun:
    DRIVE_MMPS = 40.0
    TURN_MMPS = 28.0
    BACKUP_MMPS = 30.0
    BACKUP_MM = 60.0
    EDGE_STOP_MM = 40.0             # drive no closer than this to a known edge
    HEADING_TRIES = 8
    STEP_MIN_MM, STEP_MAX_MM = 120.0, 260.0
    TURN_MIN_DEG, TURN_MAX_DEG = 40.0, 120.0       # app look-around turns 40–55°, wider to roam
    PAUSE_MIN_S, PAUSE_MAX_S = .8, 2.0
    HEAD_SCAN_DEG = (-5.0, 15.0, 0.0)
    STALL_S = 1.0                  # driving without progress for this long = blocked
    STALL_PROGRESS_MM = 12.0
    TURN_TIMEOUT_S = 6.0
    DRIVE_TIMEOUT_S = 8.0
    MAX_RANGE_MM = 500.0           # from the anchor (charger or start), so the way back stays short
    DURATION_MIN_S, DURATION_MAX_S = 60.0, 120.0
    MAX_ESCAPES = 4                # in a row without a clean step: give up for now

    MIN_BACKUP_MM = 15.0

    LOOK_BACK_MIN_MM = 100.0       # no look-back while this close to the anchor

    def __init__(self, start: Snapshot, anchor=None, rng=None, clear=None, back_room=None,
                 duration=None, look_back_s=None):
        """``duration``: fixed run length in seconds (default: random 60-120 s).
        ``look_back_s``: when set, every that many seconds a pause turns in place toward the anchor
        and scans the head, then the walk resumes (hiking). Defaults leave behaviour unchanged."""
        self.rng = rng or random.Random()
        self.clear = clear
        self.back_room = back_room
        self.backup_mm = self.BACKUP_MM
        self.anchor = anchor or (start.x_mm, start.y_mm)
        self.started = start.now
        self.ends_at = start.now + (duration if duration is not None
                                    else self.rng.uniform(self.DURATION_MIN_S, self.DURATION_MAX_S))
        self.look_back_s = look_back_s
        self.next_look_back = start.now + look_back_s if look_back_s else math.inf
        self.look_backs = 0
        self.phase = 'pause'
        self.phase_started = start.now
        self.pause_until = start.now + 0.5
        self.head_index = 0
        self.next_head_at = start.now
        self.target_heading = start.heading_rad
        self.turn_sign = 1.0
        self.drive_from = (start.x_mm, start.y_mm)
        self.drive_mm = 0.0
        self.progress = []             # (time, travelled) while driving
        self.escapes = 0
        self.steps = 0
        self.last_reflex = None

    # --- helpers ---------------------------------------------------------
    def _distance_from_anchor(self, s):
        return math.hypot(s.x_mm - self.anchor[0], s.y_mm - self.anchor[1])

    def _candidate_heading(self, s):
        if self._distance_from_anchor(s) > self.MAX_RANGE_MM * 0.8:
            # Far out: head back toward the anchor, with some spread.
            home = math.atan2(self.anchor[1] - s.y_mm, self.anchor[0] - s.x_mm)
            return _angle(home + math.radians(self.rng.uniform(-30, 30)))
        turn = math.radians(self.rng.uniform(self.TURN_MIN_DEG, self.TURN_MAX_DEG))
        return _angle(s.heading_rad + self.rng.choice((-1, 1)) * turn)

    def _pick_heading(self, s):
        if self.clear is None:
            return self._candidate_heading(s)
        # Away from known edges: the first heading with room for a full step, else the roomiest.
        best, best_room = None, -1.0
        for _ in range(self.HEADING_TRIES):
            heading = self._candidate_heading(s)
            room = self.clear(s.x_mm, s.y_mm, heading)
            if room >= self.STEP_MIN_MM + self.EDGE_STOP_MM:
                return heading
            if room > best_room:
                best, best_room = heading, room
        return best

    def _start_turn(self, s, heading, then):
        self.phase, self.phase_started = 'turn', s.now
        self.target_heading = heading
        self.after_turn = then
        error = _angle(heading - s.heading_rad)
        self.turn_sign = 1.0 if error >= 0 else -1.0
        return [('wheels', -self.TURN_MMPS * self.turn_sign, self.TURN_MMPS * self.turn_sign)]

    def _start_drive(self, s):
        self.phase, self.phase_started = 'drive', s.now
        self.drive_from = (s.x_mm, s.y_mm)
        self.drive_mm = self.rng.uniform(self.STEP_MIN_MM, self.STEP_MAX_MM)
        room = self.MAX_RANGE_MM - self._distance_from_anchor(s)
        ahead = math.cos(_angle(math.atan2(s.y_mm - self.anchor[1], s.x_mm - self.anchor[0]) - s.heading_rad))
        if ahead > 0:                  # driving outward: keep within range
            self.drive_mm = max(30.0, min(self.drive_mm, room))
        if self.clear is not None:
            self.drive_mm = min(self.drive_mm, self.clear(s.x_mm, s.y_mm, s.heading_rad) - self.EDGE_STOP_MM)
            if self.drive_mm < 20.0:   # a known edge right ahead: look around instead
                return self._start_pause(s)
        self.progress = [(s.now, 0.0)]
        return [('wheels', self.DRIVE_MMPS, self.DRIVE_MMPS)]

    LOOK_CHANCE = .15                  # pauses that play a look-around animation

    def _start_pause(self, s):
        self.phase, self.phase_started = 'pause', s.now
        self.pause_until = s.now + self.rng.uniform(self.PAUSE_MIN_S, self.PAUSE_MAX_S)
        self.next_head_at = s.now
        if self.rng.random() < self.LOOK_CHANCE:
            self.pause_until += 2.0
            self.head_index = len(self.HEAD_SCAN_DEG)      # the animation moves the head
            return [('stop',), ('react', 'explore_look')]
        return [('stop',)]

    def _reflex(self, s, situation):
        self.escapes += 1
        self.last_reflex = situation
        if self.escapes > self.MAX_ESCAPES:
            self.phase = 'done'
            return [('stop',), ('react', situation), ('done', _('Too many obstacles around me'))]
        room = self.BACKUP_MM if self.back_room is None else self.back_room(s.x_mm, s.y_mm, s.heading_rad)
        self.backup_mm = min(self.BACKUP_MM, room)
        if situation == 'cliff':
            # The drop is ahead: back off at least enough to lift the sensor off it.
            self.backup_mm = max(self.backup_mm, self.MIN_BACKUP_MM)
        elif self.backup_mm < self.MIN_BACKUP_MM:
            # Nothing known behind: escape the obstacle by turning in place.
            away = _angle(s.heading_rad + self.rng.choice((-1, 1)) * math.radians(self.rng.uniform(100, 170)))
            return [('stop',), ('react', situation)] + self._start_turn(s, away, 'pause')
        self.phase, self.phase_started = 'backup', s.now
        self.drive_from = (s.x_mm, s.y_mm)
        return [('stop',), ('react', situation), ('wheels', -self.BACKUP_MMPS, -self.BACKUP_MMPS)]

    # --- main step -------------------------------------------------------
    def step(self, s: Snapshot):
        if self.phase == 'done':
            return []
        if self.phase in ('drive', 'turn') and s.cliff:
            return self._reflex(s, 'cliff')
        if self.phase in ('drive', 'turn') and s.bumped:
            return self._reflex(s, 'obstacle')

        if self.phase == 'pause':
            if s.now >= self.ends_at:
                self.phase = 'done'
                return [('stop',), ('head', 0.0), ('done', _('Exploration finished'))]
            out = []
            if s.now >= self.next_head_at and self.head_index < len(self.HEAD_SCAN_DEG):
                out.append(('head', self.HEAD_SCAN_DEG[self.head_index]))
                self.head_index += 1
                self.next_head_at = s.now + 0.8
            if s.now >= self.pause_until:
                self.head_index = 0
                if s.now >= self.next_look_back and self._distance_from_anchor(s) >= self.LOOK_BACK_MIN_MM:
                    # Look back at where the walk started, in place, then pause and scan.
                    self.next_look_back = s.now + self.look_back_s
                    self.look_backs += 1
                    home = math.atan2(self.anchor[1] - s.y_mm, self.anchor[0] - s.x_mm)
                    return out + self._start_turn(s, home, 'pause')
                return out + self._start_turn(s, self._pick_heading(s), 'drive')
            return out

        if self.phase == 'turn':
            error = _angle(self.target_heading - s.heading_rad)
            if error * self.turn_sign <= math.radians(4) or s.now - self.phase_started > self.TURN_TIMEOUT_S:
                if self.after_turn == 'drive':
                    return [('stop',)] + self._start_drive(s)
                return self._start_pause(s)
            return [('wheels', -self.TURN_MMPS * self.turn_sign, self.TURN_MMPS * self.turn_sign)]

        if self.phase == 'drive':
            travelled = math.hypot(s.x_mm - self.drive_from[0], s.y_mm - self.drive_from[1])
            self.progress.append((s.now, travelled))
            old = [p for p in self.progress if p[0] <= s.now - self.STALL_S]
            if old and s.now - self.phase_started > self.STALL_S + 0.3 \
                    and travelled - old[-1][1] < self.STALL_PROGRESS_MM:
                return self._reflex(s, 'obstacle')
            self.progress = [p for p in self.progress if p[0] > s.now - 3 * self.STALL_S]
            if travelled >= self.drive_mm or s.now - self.phase_started > self.DRIVE_TIMEOUT_S:
                self.steps += 1
                self.escapes = 0
                return self._start_pause(s)
            return [('wheels', self.DRIVE_MMPS, self.DRIVE_MMPS)]

        if self.phase == 'backup':
            travelled = math.hypot(s.x_mm - self.drive_from[0], s.y_mm - self.drive_from[1])
            if travelled >= self.backup_mm or s.now - self.phase_started > 3.0:
                away = _angle(s.heading_rad + self.rng.choice((-1, 1)) * math.radians(self.rng.uniform(100, 170)))
                return [('stop',)] + self._start_turn(s, away, 'pause')
            return [('wheels', -self.BACKUP_MMPS, -self.BACKUP_MMPS)]
        return []
