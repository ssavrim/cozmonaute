"""Pure freeplay-activity planning and the Sparks economy. No I/O, no clock, no robot.

Every numeric value here is a Cozmonaute calibration of our own, chosen for
the supervised trials in docs/protocols/. None is read from, or claims to match,
any original application resource. Hardware validation is still pending.

Planners return a plan object, or a refusal reason string (``str``); callers test
``isinstance(result, str)``.
"""

import math
from dataclasses import dataclass

FRESH_S = 3.0                      # a sighting older than this is not "localized now"
MIN_SEPARATION_MM = 65.0           # same bound as CubePlay.STACK_MIN_SEPARATION_MM
GATHER_RADIUS_MM = 80.0            # a cube this close to the zone centre is already gathered

# Explicit refusal for any execution that must place a carried cube high (stack, pyramid top).
HIGH_PLACEMENT_REFUSAL = 'high_placement_identity_not_guaranteed'
GATHER_REFUSAL = 'gather_carry_navigation_unvalidated'


@dataclass(frozen=True)
class CubeObservation:
    name: str
    xy: tuple
    at: float


@dataclass(frozen=True)
class PyramidPlan:
    base: tuple                    # two cube names, ordered by name
    top: str


@dataclass(frozen=True)
class GatherStep:
    name: str
    xy: tuple
    zone_xy: tuple


def fresh_cubes(cubes, now, max_age=FRESH_S):
    """Latest observation per distinct cube name that is no older than ``max_age`` (and not future)."""
    latest = {}
    for cube in cubes:
        if 0 <= now - cube.at <= max_age and (cube.name not in latest or cube.at > latest[cube.name].at):
            latest[cube.name] = cube
    return sorted(latest.values(), key=lambda cube: cube.name)


def _names(cubes):
    return {cube.name for cube in cubes}


def plan_pyramid(cubes, now):
    """Two base cubes plus one top, all distinct, fresh and pairwise >= 65 mm apart."""
    cubes = list(cubes)
    if len(_names(cubes)) < 3:
        return 'pyramid_needs_3_seen_cubes'
    fresh = fresh_cubes(cubes, now)
    if len(fresh) < 3:
        return 'pyramid_cubes_stale'
    best = None
    for i, a in enumerate(fresh):
        for j in range(i + 1, len(fresh)):
            for k in range(j + 1, len(fresh)):
                trio = (a, fresh[j], fresh[k])
                pairs = [(math.dist(p.xy, q.xy), p, q) for n, p in enumerate(trio) for q in trio[n + 1:]]
                if min(gap for gap, _, _ in pairs) < MIN_SEPARATION_MM:
                    continue
                # The closest pair becomes the base: the top then rests across a short gap.
                gap, p, q = min(pairs, key=lambda item: (item[0], item[1].name, item[2].name))
                top = next(cube for cube in trio if cube is not p and cube is not q)
                if best is None or gap < best[0]:
                    best = gap, PyramidPlan((p.name, q.name), top.name)
    return best[1] if best is not None else 'pyramid_cubes_too_close'


def plan_gather(cubes, zone_xy, now, radius=GATHER_RADIUS_MM):
    """Ordered steps (nearest to the zone first) for fresh cubes outside the zone radius."""
    cubes = list(cubes)
    if len(_names(cubes)) < 2:
        return 'gather_needs_2_seen_cubes'
    fresh = fresh_cubes(cubes, now)
    if len(fresh) < 2:
        return 'gather_cubes_stale'
    outside = sorted((cube for cube in fresh if math.dist(cube.xy, zone_xy) > radius),
                     key=lambda cube: (math.dist(cube.xy, zone_xy), cube.name))
    if not outside:
        return 'gather_already_gathered'
    return [GatherStep(cube.name, cube.xy, tuple(zone_xy)) for cube in outside]


def high_placement_refusal(identity_locked=False, carry_preserved=False):
    """None only when both guarantees hold; today neither does (firmware dock, see fw_dock.py)."""
    return None if identity_locked and carry_preserved else HIGH_PLACEMENT_REFUSAL


class Sparks:
    """Virtual currency earned by being active and spent on optional showpieces.

    Disabled: ``earn`` and ``spend`` change nothing and return False. All values are ours.
    """

    CAP = 100
    EARN = {'freeplay': 1, 'face': 2, 'cube': 1}
    COST = {'trick': 10, 'sing': 15}

    def __init__(self, enabled=True, balance=0, cap=CAP):
        self.enabled, self.cap = bool(enabled), cap
        self.balance = self._clamp(balance)

    def _clamp(self, value):
        return max(0, min(int(value), self.cap)) if isinstance(value, (int, float)) and math.isfinite(value) else 0

    def earn(self, kind):
        amount = self.EARN.get(kind, 0)
        if not self.enabled or not amount:
            return False
        before, self.balance = self.balance, min(self.cap, self.balance + amount)
        return self.balance != before

    def can_spend(self, action):
        return self.enabled and action in self.COST and self.balance >= self.COST[action]

    def spend(self, action):
        if not self.can_spend(action):
            return False
        self.balance -= self.COST[action]
        return True

    def to_dict(self):
        return {'version': 1, 'balance': self.balance}

    @classmethod
    def from_dict(cls, data, enabled=True, cap=CAP):
        balance = data.get('balance') if isinstance(data, dict) else 0
        return cls(enabled, 0 if isinstance(balance, bool) else balance, cap)
