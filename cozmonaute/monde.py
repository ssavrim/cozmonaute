"""What Cozmo really knows about its cubes (docs/specs/modele-monde.md).

A position seen by the camera stays the last known one until something says otherwise: the cube reports a movement,
or Cozmo looks at the place and does not find it. Nothing here decays with time. Positions are in the odometry frame
where they were seen; relative to the charger, they survive a lost frame and a restart. No threads and no I/O: the
caller gives the time of each event (monotonic seconds).

The cube also reports, by radio, that it stopped moving and which face is up. These are facts computed by the robot,
kept as they come (no threshold here) and shown, but no reaction uses them before the cube bench has measured them
(docs/specs/protocoles-evaluation.md, « Banc des cubes »).
"""
from dataclasses import dataclass
import math


CUBES = ('LIGHTCUBE1', 'LIGHTCUBE2', 'LIGHTCUBE3')
OBSERVED_FOR = 3.0              # seen within this long: "observe" (two periods of the cube watch)
VIEW_HALF_ANGLE = math.radians(25)
VIEW_NEAR_MM = 90.0
VIEW_FAR_MM = 400.0
VIEW_HEAD_DEG = (-25.0, 8.0)    # head angles at which a cube on the table is in view
# The marker detection flickers at a distance and near the edges of the image: on 2026-11-27 a cube seen a moment
# before was told absent every 12 s or so. A look counts as a miss only when the known place is well inside the view
# (MISS_MARGIN from the edges, between MISS_NEAR_MM and MISS_FAR_MM); the cube is displaced after MISSES_TO_MOVE misses
# that each come less than MISSES_WITHIN after the previous one, and not before ABSENT_AFTER since it was last seen.
# Provisional values, to be measured.
MISS_MARGIN = math.radians(8)
MISS_NEAR_MM = VIEW_NEAR_MM + 30
MISS_FAR_MM = VIEW_FAR_MM - 100
MISSES_TO_MOVE = 4
MISSES_WITHIN = 30.0
ABSENT_AFTER = 10.0
SAME_PLACE_MM = 50.0            # absent again where it was found absent: no new report
# Provisional uncertainty, until measured: 10 mm and 5 % of the distance measured and driven since.
UNCERTAINTY_MM = 10.0
UNCERTAINTY_RATE = .05

REMEMBERED = 'souvenir d’avant le redémarrage'
UP_AXES = ('XNegative', 'XPositive', 'YNegative', 'YPositive', 'ZNegative', 'ZPositive')


@dataclass
class Cube:
    xy: tuple | None = None             # last place seen, in the odometry frame `origin`
    origin: int | None = None
    rel: tuple | None = None            # the same place relative to the charger
    valid: bool = False                 # xy can be driven to now
    seen_at: float | None = None
    moved_at: float | None = None       # latest movement reported after seen_at
    displaced: bool = False             # no longer known to be at the last place
    reason: str = ''
    distance_mm: float = 0.0
    misses: int = 0
    missed_at: float | None = None
    absent_at: tuple | None = None      # (xy, origin) of the last place where it was found absent, reported once
    connected: bool = False
    radio_moved_at: float | None = None # latest movement reported by radio, seen or not
    rest_at: float | None = None        # latest "stopped moving" reported by radio
    up_axis: str | None = None          # face up reported by radio (PyCozmo UpAxis name)
    flipped_at: float | None = None     # the face up changed after the cube was seen


def to_relative(xy, home):
    """`xy` seen from the charger pose `home` = (x, y, heading)."""
    dx, dy = xy[0] - home[0], xy[1] - home[1]
    c, s = math.cos(home[2]), math.sin(home[2])
    return dx * c + dy * s, -dx * s + dy * c


def from_relative(rel, home):
    c, s = math.cos(home[2]), math.sin(home[2])
    return home[0] + rel[0] * c - rel[1] * s, home[1] + rel[0] * s + rel[1] * c


def ago(seconds):
    if seconds < 90:
        return 'à l’instant' if seconds < 10 else 'il y a {:.0f} s'.format(seconds)
    if seconds < 5400:
        return 'il y a {:.0f} min'.format(seconds / 60)
    if seconds < 129600:
        return 'il y a {:.0f} h'.format(seconds / 3600)
    return 'il y a {:.0f} jours'.format(seconds / 86400)


class CubeWorld:
    def __init__(self):
        self.cubes = {name: Cube() for name in CUBES}

    # Events

    def seen(self, name, xy, origin, distance_mm, now, home=None):
        """The camera saw the cube at `xy`; `home` is the charger pose in the same frame, if known."""
        cube = self.cubes[name]
        if cube.absent_at is not None and not self._same_place(cube.absent_at, xy, origin):
            cube.absent_at = None
        cube.xy, cube.origin, cube.valid = (float(xy[0]), float(xy[1])), origin, True
        cube.rel = to_relative(cube.xy, home) if home is not None else None
        cube.seen_at, cube.moved_at, cube.displaced, cube.misses, cube.missed_at = now, None, False, 0, None
        cube.flipped_at = None
        cube.distance_mm, cube.reason = float(distance_mm), 'vu par la caméra'

    def moved(self, name, now, own=False):
        """The cube reports a movement. True when someone takes it from a known place, out of view; `own` tells
        that Cozmo is moving it."""
        cube = self.cubes[name]
        cube.radio_moved_at = now
        if cube.seen_at is None:
            return False
        cube.absent_at = None               # it really moved: an absence later is news again
        if own:
            cube.displaced, cube.moved_at, cube.reason = True, now, 'je l’ai bougé'
            return False
        if self.state(name, now) == 'observe':
            return False                    # moving before the eyes of Cozmo
        taken = not cube.displaced
        cube.displaced, cube.moved_at, cube.reason = True, now, 'il a bougé depuis'
        return taken

    def stopped(self, name, now):
        """The cube reports that it stopped moving."""
        self.cubes[name].rest_at = now

    def up_axis(self, name, axis, now):
        """The cube reports the face that is up; an unknown axis is ignored. A change from a known face after the
        cube was seen marks it turned over since."""
        if axis not in UP_AXES:
            return
        cube = self.cubes[name]
        if cube.up_axis is not None and axis != cube.up_axis and cube.seen_at is not None:
            cube.flipped_at = now
        cube.up_axis = axis

    @staticmethod
    def _same_place(place, xy, origin):
        return place[1] == origin and math.hypot(xy[0] - place[0][0], xy[1] - place[0][1]) < SAME_PLACE_MM

    def looked(self, seen, pose, origin, head_deg, now):
        """A camera look that saw the cubes named in `seen`, from `pose` = (x, y, heading). Returns the cubes
        that should have been in view and are now known to have moved, once per place."""
        gone = []
        if not VIEW_HEAD_DEG[0] <= head_deg <= VIEW_HEAD_DEG[1]:
            return gone
        for name, cube in self.cubes.items():
            if name in seen or cube.displaced or not cube.valid or cube.origin != origin:
                continue
            dx, dy = cube.xy[0] - pose[0], cube.xy[1] - pose[1]
            bearing = math.atan2(dy, dx) - pose[2]
            bearing = math.atan2(math.sin(bearing), math.cos(bearing))
            # Near the edges of the view or far away, not seeing the marker proves nothing.
            if not MISS_NEAR_MM <= math.hypot(dx, dy) <= MISS_FAR_MM or abs(bearing) > VIEW_HALF_ANGLE - MISS_MARGIN:
                continue
            if cube.missed_at is not None and now - cube.missed_at > MISSES_WITHIN:
                cube.misses = 0                 # an old miss and a new one are not a series
            cube.misses, cube.missed_at = cube.misses + 1, now
            if cube.misses >= MISSES_TO_MOVE and now - cube.seen_at >= ABSENT_AFTER:
                cube.displaced, cube.reason = True, 'pas là où je l’avais vu'
                again = cube.absent_at is not None and self._same_place(cube.absent_at, cube.xy, origin)
                cube.absent_at = (cube.xy, origin)
                if not again:
                    gone.append(name)
        return gone

    def connection(self, name, connected):
        cube = self.cubes[name]
        if cube.connected and not connected and cube.seen_at is not None and not cube.displaced:
            cube.reason = 'je ne saurais pas s’il bouge'
        cube.connected = connected

    def frame_lost(self):
        """The robot was lifted or its odometry frame changed: no position can be driven to."""
        for cube in self.cubes.values():
            cube.valid, cube.misses, cube.missed_at = False, 0, None

    def charger(self, home, origin):
        """The charger pose is known in the frame `origin`: place the positions that are relative to it."""
        for cube in self.cubes.values():
            if cube.seen_at is None:
                continue
            if cube.valid and cube.origin == origin:
                cube.rel = to_relative(cube.xy, home)           # also follows a charger located better
            elif cube.rel is not None:
                cube.xy, cube.origin, cube.valid = from_relative(cube.rel, home), origin, True

    # Questions

    def state(self, name, now):
        cube = self.cubes[name]
        if cube.seen_at is None:
            return 'inconnu'
        if cube.displaced:
            return 'deplace'
        return 'observe' if cube.valid and now - cube.seen_at < OBSERVED_FOR else 'connu'

    def radio(self, name):
        """What the cube says by radio: at rest (None when it never said), face up, turned over since seen."""
        cube = self.cubes[name]
        rest = None
        if cube.rest_at is not None:
            rest = cube.radio_moved_at is None or cube.rest_at >= cube.radio_moved_at
        elif cube.radio_moved_at is not None:
            rest = False
        return {'au_repos': rest, 'face_haut': cube.up_axis, 'retourne': cube.flipped_at is not None}

    def where(self, name, now):
        """What is known about the cube, with a sentence built only from these fields."""
        cube, state = self.cubes[name], self.state(name, now)
        if state == 'inconnu':
            return {'etat': state, 'position': None, 'repere_valide': False, 'depuis_s': None, 'raison': '',
                    'incertitude_mm': None, 'phrase': 'Je ne l’ai pas vu.', **self.radio(name)}
        age = max(0.0, now - cube.seen_at)
        if state == 'observe':
            phrase = 'Il est devant moi, à {:.0f} cm.'.format(cube.distance_mm / 10)
        elif state == 'deplace':
            phrase = 'Je l’ai vu là {} ; il a bougé depuis ; je dois le chercher.'.format(ago(age))
            if cube.reason == 'pas là où je l’avais vu':
                phrase = 'Je l’ai vu là {} ; il n’y est plus ; je dois le chercher.'.format(ago(age))
        else:
            phrase = 'Je l’ai vu là {} ; rien ne dit qu’il a bougé.'.format(ago(age))
        if not cube.valid:
            phrase = phrase[:-1] + ', mais on m’a déplacé depuis.'
        return {'etat': state, 'position': cube.xy, 'repere_valide': cube.valid, 'depuis_s': round(age, 1),
                'raison': cube.reason, 'phrase': phrase,
                'incertitude_mm': round(UNCERTAINTY_MM + UNCERTAINTY_RATE * cube.distance_mm), **self.radio(name)}

    # Memory

    def remembered(self, name, now, wall):
        """The last known place as a fact to keep, or None when it would mean nothing after a restart."""
        cube = self.cubes[name]
        if cube.seen_at is None or cube.rel is None:
            return None
        return {'x': round(cube.rel[0], 1), 'y': round(cube.rel[1], 1), 'deplace': cube.displaced,
                'vu_a': round(wall - (now - cube.seen_at), 1)}

    def restore(self, name, fact, now, wall):
        """Take back a remembered place; ignored when unreadable or when the cube was seen since."""
        cube = self.cubes[name]
        try:
            rel = float(fact['x']), float(fact['y'])
            age = max(0.0, wall - float(fact['vu_a']))
            displaced = bool(fact['deplace'])
        except (KeyError, TypeError, ValueError):
            return False
        if cube.seen_at is not None or not all(math.isfinite(v) for v in (*rel, age)):
            return False
        cube.rel, cube.seen_at, cube.displaced, cube.valid = rel, now - age, displaced, False
        cube.reason = 'il a bougé depuis' if displaced else REMEMBERED
        return True
