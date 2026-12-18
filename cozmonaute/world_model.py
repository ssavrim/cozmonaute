"""What Cozmo really knows about its cubes (docs/specs/world-model.md).

A position seen by the camera stays the last known one until something says otherwise: the cube reports a movement,
or Cozmo looks at the place and does not find it. Nothing here decays with time. Positions are in the odometry frame
where they were seen; relative to the charger, they survive a lost frame and a restart. No threads and no I/O: the
caller gives the time of each event (monotonic seconds).

The cube also reports, by radio, that it stopped moving and which face is up. These are facts computed by the robot,
kept as they come (no threshold here), but do not enable unvalidated gesture
reactions (docs/specs/evaluation-protocols.md, "Cube gestures").
"""
from cozmonaute.i18n import _, N_
from cozmonaute import i18n
from collections import deque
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
CHANGE_COOLDOWN = 10.0          # provisional seconds between reports for the same cube
CHANGE_HISTORY_SIZE = 32

REMEMBERED = N_('memory from before restart')
UP_AXES = ('XNegative', 'XPositive', 'YNegative', 'YPositive', 'ZNegative', 'ZPositive')


@dataclass
class Cube:
    xy: tuple | None = None             # last known place, possibly reprojected from the charger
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
    driven_at_seen: float | None = None # unknown for restored memories
    camera_current: bool = False       # charger revalidation is not a new camera sighting
    observed_xy: tuple | None = None   # camera-only baseline, cleared when the frame is lost
    observed_origin: int | None = None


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
        return _('just now') if seconds < 10 else _('{count:.0f} s ago', count=seconds)
    if seconds < 5400:
        return _('{count:.0f} min ago', count=seconds / 60)
    if seconds < 129600:
        return _('{count:.0f} h ago', count=seconds / 3600)
    return _('{count:.0f} days ago', count=seconds / 86400)


class CubeWorld:
    def __init__(self):
        self.cubes = {name: Cube() for name in CUBES}
        self._changes = deque(maxlen=CHANGE_HISTORY_SIZE)
        self._changed_at = {}
        self._driven_mm = self._odometry_mm = 0.0
        self._relocalisation = 'retrouvé'
        self._lost_at = None
        self.frame_loss_id = 0
        self.camera_positions = {}
        self._supports = set()

    def seen_3d(self, positions, now):
        """Camera centres in one stationary frame; support remains a hypothesis."""
        for position in positions:
            if position.cube in self.cubes and position.at <= now:
                old = self.camera_positions.get(position.cube)
                if old is None or position.at > old.at:
                    self.camera_positions[position.cube] = position
        supports = self.stacks(now)
        current = {(r['dessus'], r['dessous']) for r in supports}
        for row in supports:
            if (row['dessus'], row['dessous']) not in self._supports:
                self._change(row['dessus'], 'pile', now, dessous=CUBES.index(row['dessous']) + 1)
        self._supports = current

    def stacks(self, now):
        from .cube_stacks import on_top_of
        result = []
        for top in self.camera_positions.values():
            for bottom in self.camera_positions.values():
                relation = on_top_of(top, bottom, now)
                if relation.on_top and not any(self.radio(n)['au_repos'] is False
                                                for n in (top.cube, bottom.cube)):
                    result.append({'dessus': top.cube, 'dessous': bottom.cube,
                                   'confiance': relation.confidence, 'nature': 'hypothese',
                                   'phrase': _('Cube {top} is on cube {bottom}.', top=CUBES.index(top.cube) + 1, bottom=CUBES.index(bottom.cube) + 1)})
        return result

    def _change(self, name, kind, now, **fields):
        """Suppressed reports are not replayed after the per-cube cooldown."""
        key = (name, kind) if kind == 'pile' else name
        if key in self._changed_at and now - self._changed_at[key] < CHANGE_COOLDOWN:
            return
        event = {'cube': name, 'numero': CUBES.index(name) + 1, 'type': kind, 'a': now, **fields}
        templates = {
            'apparition': _('Look, I can see cube {numero}.'),
            'disparition': _('Look, cube {numero} is no longer where I saw it.'),
            'deplacement': _('Look, I can see cube {numero} somewhere other than its last known place.'),
            'mouvement': _('Cube {numero} has moved since I saw it.'),
            'retournement': _('Cube {numero} was turned over.'),
            'pile': _('Cube {numero} is on cube {dessous}.'),
        }
        event['phrase'] = templates[kind].format(**event)
        self._changes.append(event)
        self._changed_at[key] = now

    def odometry(self, distance_mm):
        """Cumulative driven path in mm, not displacement. A reset starts a new segment."""
        distance_mm = float(distance_mm)
        if not math.isfinite(distance_mm) or distance_mm < 0:
            raise ValueError('odometry distance must be finite and nonnegative')
        self._driven_mm += max(0.0, distance_mm - self._odometry_mm)
        self._odometry_mm = distance_mm

    # Events

    def seen(self, name, xy, origin, distance_mm, now, home=None):
        """The camera saw the cube at `xy`; `home` is the charger pose in the same frame, if known."""
        cube = self.cubes[name]
        previous = cube.observed_xy
        comparable = cube.valid and cube.observed_origin == origin and previous is not None
        if cube.seen_at is None:
            self._change(name, 'apparition', now, position=tuple(xy), repere=origin)
        elif comparable and not self._same_place((previous, origin), xy, origin):
            self._change(name, 'deplacement', now, avant=previous, position=tuple(xy), repere=origin)
        cube.driven_at_seen, cube.camera_current = self._driven_mm, True
        if cube.absent_at is not None and not self._same_place(cube.absent_at, xy, origin):
            cube.absent_at = None
        cube.xy, cube.origin, cube.valid = (float(xy[0]), float(xy[1])), origin, True
        cube.observed_xy, cube.observed_origin = cube.xy, origin
        cube.rel = to_relative(cube.xy, home) if home is not None else None
        cube.seen_at, cube.moved_at, cube.displaced, cube.misses, cube.missed_at = now, None, False, 0, None
        cube.flipped_at = None
        cube.distance_mm, cube.reason = float(distance_mm), N_('seen by the camera')

    def invalidate_cube_camera(self, name, now):
        cube = self.cubes[name]
        cube.radio_moved_at = now
        cube.camera_current = False
        self.camera_positions.pop(name, None)
        self._supports = {pair for pair in self._supports if name not in pair}

    def moved(self, name, now, own=False):
        """The cube reports a movement. True when someone takes it from a known place, out of view; `own` tells
        that Cozmo is moving it."""
        cube = self.cubes[name]
        cube.radio_moved_at = now
        self.camera_positions.pop(name, None)
        self._supports = {pair for pair in self._supports if name not in pair}
        if cube.seen_at is None:
            return False
        cube.absent_at = None               # it really moved: an absence later is news again
        if own:
            cube.displaced, cube.moved_at, cube.reason = True, now, N_('I moved it')
            return False
        if self.state(name, now) == 'observe':
            return False                    # moving before the eyes of Cozmo
        taken = not cube.displaced
        cube.displaced, cube.moved_at, cube.reason = True, now, N_('it has moved since')
        if taken:
            self._change(name, 'mouvement', now)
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
            self._change(name, 'retournement', now, face_avant=cube.up_axis, face_haut=axis)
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
            # A charger estimate alone cannot prove absence from a place seen in this frame.
            if cube.observed_xy is None or cube.observed_origin != origin:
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
                cube.displaced, cube.reason = True, N_('not where I saw it')
                again = cube.absent_at is not None and self._same_place(cube.absent_at, cube.xy, origin)
                cube.absent_at = (cube.xy, origin)
                if not again:
                    gone.append(name)
                    self._change(name, 'disparition', now, derniere_position=cube.observed_xy, repere=origin)
        return gone

    def connection(self, name, connected):
        cube = self.cubes[name]
        if cube.connected and not connected and cube.seen_at is not None and not cube.displaced:
            cube.reason = N_("I wouldn't know if it moved")
        cube.connected = connected

    def frame_lost(self, now=None):
        """The robot was lifted or its odometry frame changed: no position can be driven to."""
        self.frame_loss_id += 1
        self.camera_positions.clear()
        self._supports.clear()
        if self._relocalisation == 'retrouvé' or self._lost_at is None:
            self._lost_at = now
        self._relocalisation = 'perdu'
        for cube in self.cubes.values():
            cube.valid, cube.misses, cube.missed_at = False, 0, None
            cube.camera_current = False
            cube.observed_xy, cube.observed_origin = None, None

    def relocalisation_failed(self):
        """A failed look does not count as a new physical displacement."""
        self._relocalisation = 'perdu'

    def start_relocalisation(self):
        """The session starts searching; this alone restores no positions."""
        if self._relocalisation != 'retrouvé':
            self._relocalisation = 'en cours'

    def relocalisation(self, now):
        return {'etat': self._relocalisation, 'perdu_a': self._lost_at,
                'depuis_s': None if self._lost_at is None else round(max(0.0, now - self._lost_at), 1)}

    def charger(self, home, origin):
        """The charger pose is known in the frame `origin`: place the positions that are relative to it."""
        self._relocalisation = 'retrouvé'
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
        return 'observe' if cube.valid and cube.camera_current and now - cube.seen_at < OBSERVED_FOR else 'connu'

    def radio(self, name):
        """What the cube says by radio: at rest (None when it never said), face up, turned over since seen."""
        cube = self.cubes[name]
        rest = None
        if cube.rest_at is not None:
            rest = cube.radio_moved_at is None or cube.rest_at >= cube.radio_moved_at
        elif cube.radio_moved_at is not None:
            rest = False
        return {'au_repos': rest, 'face_haut': cube.up_axis, 'retourne': cube.flipped_at is not None}

    def uncertainty_mm(self, name):
        """Rounded positional uncertainty, independent of localized descriptions."""
        cube = self.cubes[name]
        distance, driven, baseline = cube.distance_mm, self._driven_mm, cube.driven_at_seen
        try:
            if not all(type(v) in (int, float) and math.isfinite(v) for v in (distance, driven, baseline)):
                return None
            estimate = UNCERTAINTY_MM + UNCERTAINTY_RATE * (distance + driven - baseline)
        except OverflowError:
            return None
        return round(estimate) if math.isfinite(estimate) else None

    def where(self, name, now):
        """What is known about the cube, with a sentence built only from these fields."""
        cube, state = self.cubes[name], self.state(name, now)
        if state == 'inconnu':
            return {'etat': state, 'position': None, 'repere_valide': False, 'depuis_s': None, 'raison': '',
                    'repere': None, 'incertitude_mm': None, 'phrase': _("I haven't seen it."), **self.radio(name)}
        age = max(0.0, now - cube.seen_at)
        if state == 'observe':
            phrase = _("It's in front of me, {distance:.0f} cm away.", distance=cube.distance_mm / 10)
        elif state == 'deplace':
            phrase = _('I saw it there {ago}; it has moved since; I need to find it.', ago=ago(age))
            if cube.reason == N_('not where I saw it'):
                phrase = _('I saw it there {ago}; it is no longer there; I need to find it.', ago=ago(age))
        else:
            phrase = _('I saw it there {ago}; nothing suggests it has moved.', ago=ago(age))
        if not cube.valid:
            phrase = _('{description}, but I have been moved since.', description=phrase[:-1])
        return {'etat': state, 'position': cube.xy, 'repere_valide': cube.valid, 'depuis_s': round(age, 1),
                'repere': cube.origin, 'raison': i18n._(cube.reason), 'phrase': phrase,
                'incertitude_mm': self.uncertainty_mm(name),
                **self.radio(name)}

    def snapshot(self, now):
        """Detached UI data: positions are memories, possibly reprojected from the charger."""
        return {'cubes': {name: self.where(name, now) for name in CUBES},
                'piles': self.stacks(now),
                'changements': [dict(event) for event in self._changes],
                'relocalisation': self.relocalisation(now)}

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
        cube.reason = N_('it has moved since') if displaced else REMEMBERED
        return True
