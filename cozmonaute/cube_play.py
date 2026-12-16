"""Playing with a cube the companion has seen: approach, look closer, then one game.

Pure decisions: ``CubePlay.step`` gets a snapshot and returns commands that RobotSession
executes. Games, never the same twice in a row:
- pounce: from close in front, lift raised, the app's cube-pounce slam;
- push: drive into the cube and shove it ~5 cm (stall or edge stops it);
- tap: light the cube and invite the person to tap it, react to the result;
- inspect: look it over with a light show;
- carry: the robot's own controller picks it up, Cozmo turns around with it and puts it down;
- roll: the robot's own controller tips it onto another face.
- stack: decision logic for picking up one cube and placing it on another.

Commands: ('navigate', x, y, heading), ('look',), ('wheels', l, r), ('stop',),
('lift', mm), ('light', color), ('react', situation), ('pickup',), ('roll',), ('put_down',), ('note', text),
('done', reason).

Stack decisions additionally name the target in ('pickup', cube) and ('place_high', cube).
The live session leaves this game disabled until those commands can preserve cube identity and carry state.
"""
from cozmonaute.i18n import _
import math
import random
from dataclasses import dataclass


@dataclass(frozen=True)
class CubeSnapshot:
    now: float
    x_mm: float
    y_mm: float
    heading_rad: float
    nav: str = 'idle'            # 'active', 'completed', 'failed' or 'idle'
    cube: tuple = None           # latest (x, y) of the cube centre from a look, or None
    looked_at: float = 0.0       # when that look finished
    tapped: bool = False         # the cube reported a tap since the last step
    busy: bool = False           # a reaction is playing
    cliff: bool = False
    pickup: str = None           # None, 'active', 'success' or 'failed' (robot-controlled pickup)
    cube_normals: tuple = ()     # candidate directions the seen cube face points to (odometry frame)
    putting_down: bool = False
    stack_cubes: tuple = ()      # (identity, (x, y), observed_at), current frame only
    placement: str = None       # None, 'active', 'success' or 'failed'
    stack_verified: bool = False  # a new observation supports the intended pair


class CubePlay:
    GAMES = ('pounce', 'push', 'tap', 'inspect', 'carry', 'roll')
    STACK_FRESH_S = 3.0
    STACK_MIN_SEPARATION_MM = 65.0
    CARRY_TURN_S = 2.5               # in-place turn with the cube held (about half a turn)
    CARRY_DRIVE_MM = 80.0            # then forward, back over floor already driven: the put-down
    CARRY_DRIVE_S = 4.0              # backs up onto floor known to be there
    SIDE_LOOK_RAD = math.radians(30)  # second viewpoint around the cube, to tell the face's yaw
    SQUARE_UP_MM = 130.0             # pickup start: this far from the cube centre, facing its face
    APPROACH_MM = 120.0          # from the cube centre: room to look at it
    POUNCE_MM = 75.0             # close enough for the lift to come down on it
    PUSH_MM = 50.0
    PUSH_MMPS = 40.0
    BACKUP_MM = 50.0
    TAP_WAIT_S = 10.0
    LOOK_TIMEOUT_S = 4.0
    STEP_TIMEOUT_S = 25.0

    def __init__(self, start: CubeSnapshot, cube_xy, rng=None, last_game=None, game=None):
        if game is not None and game not in (*self.GAMES, 'stack'):
            raise ValueError(_('Unknown cube game.'))
        self.rng = rng or random.Random()
        self.cube = cube_xy
        games = [g for g in self.GAMES if g != last_game]
        self.game = game if game is not None else self.rng.choice(games)
        self.phase = None
        self.started = start.now
        self.phase_started = start.now
        self.reference = (start.x_mm, start.y_mm)
        self.look_requested = 0.0
        if self.game == 'stack':
            pair = self.stack_pair(start)
            if pair is None:
                raise ValueError(_('Show Cozmo two separate cubes first.'))
            self.stack_top, self.stack_base = (cube[0] for cube in pair)
            self.cube = pair[0][1]

    @classmethod
    def _fresh_stack_cubes(cls, s, since=-math.inf):
        return {name: xy for name, xy, at in sorted(s.stack_cubes, key=lambda cube: cube[2])
                if since <= at <= s.now and s.now - at <= cls.STACK_FRESH_S}

    @classmethod
    def stack_pair(cls, s):
        cubes = sorted(cls._fresh_stack_cubes(s).items(),
                       key=lambda cube: math.dist((s.x_mm, s.y_mm), cube[1]))
        for index, top in enumerate(cubes):
            for base in cubes[index + 1:]:
                if math.dist(top[1], base[1]) >= cls.STACK_MIN_SEPARATION_MM:
                    return top, base
        return None

    def _goal(self, s, distance):
        dx, dy = self.cube[0] - s.x_mm, self.cube[1] - s.y_mm
        d = max(math.hypot(dx, dy), 1.0)
        heading = math.atan2(dy, dx)
        return self.cube[0] - dx / d * distance, self.cube[1] - dy / d * distance, heading

    def _enter(self, phase, s):
        self.phase, self.phase_started = phase, s.now

    def _finish(self, s, reason):
        self._enter('backup', s)
        self.reference = (s.x_mm, s.y_mm)
        self.reason = reason
        return [('light', 'off'), ('wheels', -30.0, -30.0)]

    def step(self, s: CubeSnapshot):
        if self.game == 'stack':
            return self._stack_step(s)
        if self.phase is None:
            # Starting a navigation cancels the animation playing: let the reaction finish.
            if s.busy and s.now - self.started < 6.0:
                return []
            self._enter('approach', s)
            return [('navigate',) + self._goal(s, self.APPROACH_MM)]
        if self.phase == 'done':
            return []
        if s.cliff and self.phase in ('push', 'close_in'):
            self.phase = 'done'
            return [('stop',), ('react', 'cliff'), ('light', 'off'), ('done', _('Edge detected near the cube'))]
        if s.now - self.phase_started > self.STEP_TIMEOUT_S and self.phase not in ('tap_wait', 'pickup'):
            self.phase = 'done'
            return [('stop',), ('light', 'off'), ('done', _('Cube play interrupted'))]

        if self.phase == 'approach':
            if s.nav == 'completed':
                self._enter('look', s)
                self.look_requested = s.now
                return [('look',)]
            if s.nav == 'failed':
                self.phase = 'done'
                return [('done', _('Cube out of reach'))]
            return []

        if self.phase == 'look':
            if s.looked_at >= self.look_requested and s.cube is not None and s.looked_at > 0:
                self.cube = s.cube
                return self._start_game(s)
            if s.now - self.look_requested > self.LOOK_TIMEOUT_S:
                self.phase = 'done'
                return [('react', 'cube_lost'), ('done', _('Cube lost from sight'))]
            return []

        if self.phase == 'ready':
            if not s.busy or s.now - self.phase_started > 6.0:
                self._enter('close_in', s)
                return [('navigate',) + self._goal(s, self.POUNCE_MM)]
            return []

        if self.phase == 'close_in':
            if s.nav == 'completed':
                self._enter('pounce', s)
                return [('lift', 70.0), ('react', 'cube_pounce')]
            if s.nav == 'failed':
                return self._finish(s, _('Unable to approach the cube'))
            return []

        if self.phase == 'pounce':
            if not s.busy and s.now - self.phase_started > 1.5:
                self._enter('celebrate', s)
                return [('lift', 32.0), ('react', 'cube_win')]
            return []

        if self.phase == 'push':
            travelled = math.hypot(s.x_mm - self.reference[0], s.y_mm - self.reference[1])
            if travelled >= self.push_total:
                self._enter('celebrate', s)
                return [('stop',), ('react', 'cube_win')]
            # Stalled: no progress over the last 1.2 s (the cube or something behind it resists).
            self.progress = [p for p in getattr(self, 'progress', []) if s.now - p[0] <= 1.2] + [(s.now, travelled)]
            if s.now - self.phase_started > 1.5 and travelled - self.progress[0][1] < 5.0 \
                    and s.now - self.progress[0][0] >= 1.0:
                return [('stop',)] + self._finish(s, _("The cube isn't moving"))
            return [('wheels', self.PUSH_MMPS, self.PUSH_MMPS)]

        if self.phase == 'tap_wait':
            if s.tapped:
                self._enter('celebrate', s)
                return [('light', 'green'), ('react', 'cube_win')]
            if s.now - self.phase_started > self.TAP_WAIT_S:
                self._enter('celebrate', s)
                return [('light', 'red'), ('react', 'cube_sad')]
            return []

        if self.phase == 'inspect':
            if not s.busy and s.now - self.phase_started > 1.0:
                elapsed = s.now - self.phase_started
                if elapsed > 6.0:
                    self._enter('celebrate', s)
                    return [('react', 'cube_win')]
                color = ('blue', 'green', 'red', 'white')[int(elapsed) % 4]
                return [('light', color)]
            return []

        if self.phase == 'side_nav':
            if s.nav in ('completed', 'failed'):
                self._enter('side_look', s)
                self.look_requested = s.now
                return [('look',)]
            return []

        if self.phase == 'side_look':
            if s.looked_at >= self.look_requested and s.looked_at > 0 and s.cube_normals:
                normal = self._shared_normal(self.normals_a, s.cube_normals)
                if s.cube is not None:
                    self.cube = s.cube
                if normal is not None:
                    self.face_normal = normal
                    self._enter('square_up', s)
                    x = self.cube[0] + self.SQUARE_UP_MM * math.cos(normal)
                    y = self.cube[1] + self.SQUARE_UP_MM * math.sin(normal)
                    return [('note', _('Cube face toward {angle:.0f}°: moving in front', angle=math.degrees(normal))),
                            ('navigate', x, y, normal + math.pi)]
            if s.now - self.look_requested > self.LOOK_TIMEOUT_S or (s.looked_at >= self.look_requested
                                                                      and s.looked_at > 0):
                self._enter('pickup', s)
                return [('note', _('Uncertain cube orientation: picking it up directly')), self._dock_command()]
            return []

        if self.phase == 'square_up':
            if s.nav in ('completed', 'failed'):
                self._enter('pickup', s)
                return [self._dock_command()]
            return []

        if self.phase == 'pickup':
            if s.pickup == 'success' and self.game == 'roll':
                self._enter('celebrate', s)
                return [('lift', 32.0), ('react', 'cube_win')]
            if s.pickup == 'success':
                self._enter('carry', s)
                return [('react', 'cube_win')]
            if s.pickup == 'failed':
                # The lift may be up and the robot may believe it carries something: reset both.
                self._enter('celebrate', s)
                return [('put_down',), ('react', 'cube_sad')]
            if s.now - self.phase_started > 40.0:
                self.phase = 'done'
                return [('stop',), ('done', _('Cube pickup took too long'))]
            return []

        if self.phase == 'carry':
            if s.busy and s.now - self.phase_started < 6.0:
                return []
            if s.now - self.phase_started < 6.0 + self.CARRY_TURN_S and not hasattr(self, 'carry_turn_done'):
                self.carry_turn_started = getattr(self, 'carry_turn_started', s.now)
                if s.now - self.carry_turn_started < self.CARRY_TURN_S:
                    return [('wheels', -30.0, 30.0)]
            if not hasattr(self, 'carry_turn_done'):
                self.carry_turn_done = True
                self.carry_from = (s.x_mm, s.y_mm)
                self.carry_drive_started = s.now
            travelled = math.hypot(s.x_mm - self.carry_from[0], s.y_mm - self.carry_from[1])
            if travelled < self.CARRY_DRIVE_MM and s.now - self.carry_drive_started < self.CARRY_DRIVE_S and not s.cliff:
                return [('wheels', 30.0, 30.0)]
            self._enter('put_down', s)
            return [('stop',), ('put_down',)]

        if self.phase == 'put_down':
            if not s.putting_down and s.now - self.phase_started > 1.0:
                self._enter('celebrate', s)
                return [('react', 'cube_win')]
            return []

        if self.phase == 'celebrate':
            if not s.busy and s.now - self.phase_started > 1.0:
                return self._finish(s, _('Cube play finished'))
            return []

        if self.phase == 'backup':
            travelled = math.hypot(s.x_mm - self.reference[0], s.y_mm - self.reference[1])
            if travelled >= self.BACKUP_MM or s.now - self.phase_started > 3.0:
                self.phase = 'done'
                return [('stop',), ('done', self.reason)]
            return [('wheels', -30.0, -30.0)]
        return []

    def _stack_failure(self, s, *, put_down):
        self._enter('stack_cleanup', s)
        return [('stop',), ('put_down',)] if put_down else [('stop',)]

    def _stack_step(self, s):
        if self.phase == 'done':
            return []
        if s.cliff:
            self.phase = 'done'
            return [('stop',), ('react', 'cliff'), ('done', _('Edge detected near the cube'))]
        if self.phase == 'stack_cleanup':
            if s.putting_down and s.now - self.phase_started < self.STEP_TIMEOUT_S:
                return []
            self.phase = 'done'
            return [('react', 'cube_sad'), ('done', _('Cube stack failed'))]
        if self.phase is None:
            self._enter('stack_approach', s)
            return [('navigate',) + self._goal(s, self.APPROACH_MM)]
        elapsed = s.now - self.phase_started
        if self.phase in ('stack_approach', 'stack_base_approach'):
            carrying = self.phase == 'stack_base_approach'
            if s.nav == 'failed' or elapsed > self.STEP_TIMEOUT_S:
                return self._stack_failure(s, put_down=carrying)
            if s.nav == 'completed':
                self._enter('stack_base_look' if carrying else 'stack_top_look', s)
                return [('look',)]
        elif self.phase in ('stack_top_look', 'stack_base_look'):
            carrying = self.phase == 'stack_base_look'
            target = self.stack_base if carrying else self.stack_top
            if target in self._fresh_stack_cubes(s, since=self.phase_started):
                self._enter('stack_place' if carrying else 'stack_pickup', s)
                return [('place_high' if carrying else 'pickup', target)]
            if elapsed > self.LOOK_TIMEOUT_S:
                return self._stack_failure(s, put_down=carrying)
        elif self.phase == 'stack_pickup':
            if s.pickup == 'success':
                self._enter('stack_find_base', s)
                return [('look',)]
            if s.pickup == 'failed' or elapsed > 40:
                return self._stack_failure(s, put_down=True)
        elif self.phase == 'stack_find_base':
            base = self._fresh_stack_cubes(s, since=self.phase_started).get(self.stack_base)
            if base is not None:
                self.cube = base
                self._enter('stack_base_approach', s)
                return [('navigate',) + self._goal(s, self.APPROACH_MM)]
            if elapsed > self.LOOK_TIMEOUT_S:
                return self._stack_failure(s, put_down=True)
        elif self.phase == 'stack_place':
            if s.placement == 'success':
                self._enter('stack_verify', s)
                return [('look',)]
            if s.placement == 'failed' or elapsed > 40:
                return self._stack_failure(s, put_down=True)
        elif self.phase == 'stack_verify':
            if s.stack_verified and s.looked_at > self.phase_started:
                self.phase = 'done'
                return [('react', 'cube_win'), ('done', _('Cube play finished'))]
            if elapsed > self.LOOK_TIMEOUT_S:
                return self._stack_failure(s, put_down=True)
        return []

    def _dock_command(self):
        return ('roll',) if self.game == 'roll' else ('pickup',)

    @staticmethod
    def _shared_normal(first, second, tolerance=math.radians(15)):
        """The direction both views agree on (mean of the closest pair), or None."""
        best = None
        for a in first:
            for b in second:
                gap = abs(math.atan2(math.sin(a - b), math.cos(a - b)))
                if best is None or gap < best[0]:
                    best = (gap, math.atan2(math.sin(a) + math.sin(b), math.cos(a) + math.cos(b)))
        return best[1] if best is not None and best[0] <= tolerance else None

    def _start_game(self, s):
        if self.game == 'pounce':
            self._enter('ready', s)
            return [('react', 'cube_ready')]
        if self.game == 'push':
            distance = math.hypot(self.cube[0] - s.x_mm, self.cube[1] - s.y_mm)
            # From here to the cube's near face (22 mm from its centre, ~10 mm of robot nose),
            # then the push itself.
            self.push_total = max(0.0, distance - 32.0) + self.PUSH_MM
            self.reference = (s.x_mm, s.y_mm)
            self._enter('push', s)
            return [('react', 'cube_ready'), ('wheels', self.PUSH_MMPS, self.PUSH_MMPS)]
        if self.game in ('carry', 'roll'):
            # One small marker cannot tell which way its face is turned (mirror ambiguity);
            # a second look from 30° aside can: the true direction is the one both views share.
            self.normals_a = tuple(s.cube_normals)
            if not self.normals_a:
                self._enter('pickup', s)
                return [self._dock_command()]
            dx, dy = s.x_mm - self.cube[0], s.y_mm - self.cube[1]
            d = max(math.hypot(dx, dy), 1.0)
            side = math.atan2(dy, dx) + self.SIDE_LOOK_RAD
            x, y = self.cube[0] + d * math.cos(side), self.cube[1] + d * math.sin(side)
            self._enter('side_nav', s)
            return [('navigate', x, y, side + math.pi)]
        if self.game == 'tap':
            self._enter('tap_wait', s)
            return [('light', 'blue'), ('react', 'cube_invite')]
        self._enter('inspect', s)
        return [('light', 'blue'), ('react', 'cube_inspect')]
