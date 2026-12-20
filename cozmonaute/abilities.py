"""Abilities Cozmo acquires one at a time, instead of life stages (issue #27).

Pure decisions: no clock, storage or robot access. The caller keeps the set of
acquired abilities, counts what happened since the last one, and passes its own
random source. Abilities are never lost.

Not wired yet: the session still reads the life stage from life.py.
"""
from __future__ import annotations

from dataclasses import dataclass

from .i18n import N_

DAY = 86400.0
# Provisional: spaced out so that each new ability is noticed.
MIN_INTERVAL_S = DAY

PLAY = 'play'
TALK = 'talk'


@dataclass(frozen=True)
class Ability:
    key: str
    kind: str                      # 'game', 'trick' or 'speech'
    affinity: str                  # what happens with people that favours it
    announcement: str
    needs: tuple[str, ...] = ()


CATALOGUE = {a.key: a for a in (
    Ability('words', 'speech', TALK, N_('Cozmo can now say a few words.')),
    Ability('names', 'speech', TALK, N_('Cozmo can now say your name.')),
    Ability('sentences', 'speech', TALK, N_('Cozmo can now make short sentences.'), ('words', 'names')),
    Ability('feu_vert', 'game', PLAY, N_('Cozmo can now play red light, green light.')),
    Ability('pounce', 'game', PLAY, N_('Cozmo can now pounce on his cube.')),
    Ability('push', 'game', PLAY, N_('Cozmo can now push his cube.')),
    Ability('cube_spin', 'trick', PLAY, N_('Cozmo can now spin with his cube.'), ('push',)),
    Ability('carry', 'game', PLAY, N_('Cozmo can now carry his cube.'), ('push',)),
    Ability('roll', 'game', PLAY, N_('Cozmo can now roll his cube over.'), ('push',)),
    Ability('stack', 'trick', PLAY, N_('Cozmo can now stack his cubes.'), ('carry',)),
)}

# What every Cozmo can do from the first day.
INNATE_GAMES = ('inspect', 'tap')

_CHILD = ('words', 'names', 'feu_vert', 'pounce', 'push', 'cube_spin')
# What each former stage allowed, so an existing robot loses nothing.
_FROM_STAGE = {'bebe': (), 'enfant': _CHILD, 'adulte': tuple(CATALOGUE)}


def from_stage(stage: str | None) -> frozenset[str]:
    """Abilities to grant a robot that grew up with life stages."""
    return frozenset(_FROM_STAGE.get(stage, ()))


def available(acquired) -> tuple[Ability, ...]:
    """Abilities not yet acquired whose prerequisites are."""
    have = set(acquired)
    return tuple(a for a in CATALOGUE.values() if a.key not in have and have.issuperset(a.needs))


def draw(acquired, experience, *, now: float, last_at: float | None, rng) -> Ability | None:
    """The next ability, or None if it is too soon or nothing happened.

    ``experience`` counts, per affinity, what was shared since the last ability,
    for example ``{'play': 3, 'talk': 1}``. It weighs the draw without ever
    ruling an available ability out. ``now`` and ``last_at`` are wall-clock
    seconds; ``rng`` is a ``random.Random``.
    """
    if last_at is not None and now - last_at < MIN_INTERVAL_S:
        return None
    counts = {key: max(0, value) for key, value in experience.items()}
    candidates = available(acquired)
    if not candidates or not any(counts.values()):
        return None
    weights = [1 + counts.get(a.affinity, 0) for a in candidates]
    return rng.choices(candidates, weights=weights)[0]


def games(acquired) -> tuple[str, ...]:
    have = set(acquired)
    return INNATE_GAMES + tuple(a.key for a in CATALOGUE.values() if a.kind == 'game' and a.key in have)


def tricks(acquired) -> tuple[str, ...]:
    have = set(acquired)
    return tuple(a.key for a in CATALOGUE.values() if a.kind == 'trick' and a.key in have)
