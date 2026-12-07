"""Shared pure game contract: explicit monotonic times and queued action requests."""

from cozmonaute.i18n import _
from copy import deepcopy
import random


STAGES = ('bebe', 'enfant', 'adulte')


class Game:
    """Actions are descriptions, never executed here.

    The adapter calls drain_actions() after every event/tick, enqueues the returned
    requests, and applies all robot safety checks. snapshot() is read-only and
    includes pending actions for inspection. Pass host monotonic seconds as now;
    do not advance ticks until the adapter can enqueue the next cue. A delayed
    tick advances one visible cue, never a burst of unseen cues. RNG may be seeded
    or replaced by an object implementing choice(). Stop must call cancel() before
    dispatching any pending actions; cancellation discards those actions.

    Result transitions also replace undrained cues: a completed/aborted phase
    must not dispatch stale lights, sleep or search requests. Adapters must drain
    after each call and cancel already queued work on stop/stop_search.
    Compared with CubeReactionGame, phrase is also exposed as reason; level is
    the zero-based stage index with level_label. color defaults to off for games
    without light cues. Deadlines/results remain game-specific.
    """

    def __init__(self, rng=None):
        self.rng = rng if rng is not None else random.Random()
        self.state = 'idle'
        self.phrase = _('Ready to play together?')
        self.object_id = None
        self.stage = 'bebe'
        self.round = 0
        self.score = 0
        self.results = []
        self.deadline = None
        self._actions = []

    @property
    def active(self):
        return self.state not in ('idle', 'finished', 'cancelled')

    def _start(self, object_id, stage):
        if self.active:
            raise ValueError(_('A game is already in progress.'))
        if stage not in STAGES:
            raise ValueError(_('Unknown stage.'))
        self.object_id, self.stage = object_id, stage
        self.round, self.score = 1, 0
        self.results = []
        self.deadline = None
        self._actions = []

    def _emit(self, action, **data):
        self._actions.append({'type': action, **data})

    def drain_actions(self):
        """Consume pending requests exactly once; returned data is detached."""
        actions, self._actions = self._actions, []
        return deepcopy(actions)

    def cancel(self, reason=None):
        """Discard pending cues immediately, including pending motion requests."""
        if self.active:
            self.state, self.phrase = 'cancelled', reason if reason is not None else _('Game stopped. See you soon!')
            self.deadline = None
            self._actions = []
            self._emit('stop')

    def snapshot(self):
        """Return detached, JSON-compatible interface data without consuming cues."""
        return deepcopy({'state': self.state, 'active': self.active,
                         'object_id': self.object_id, 'stage': self.stage,
                         'level': STAGES.index(self.stage), 'round': self.round,
                         'level_label': (_('Baby'), _('Child'), _('Adult'))[STAGES.index(self.stage)],
                         'score': self.score, 'phrase': self.phrase,
                         'reason': self.phrase, 'color': 'off',
                         'deadline': self.deadline, 'results': self.results,
                         'actions': self._actions})
