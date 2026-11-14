"""Our stationary one-cube reaction game; no original game data or I/O.

All deadlines and results use host monotonic time. tick() starts a cue only
when the adapter can actually enqueue its light command, never by catching up
through missed states. Times reported are transport-inclusive estimates.
"""
import random
from .progress import LEVELS


class CubeReactionGame:
    ROUNDS = 6
    FEEDBACK_SECONDS = .85

    def __init__(self, rng=None):
        self.rng = rng or random.Random()
        self.state = 'idle'
        self.object_id = None
        self.round = 0
        self.deadline = None
        self.cue_at = None
        self.results = []
        self.level = 0
        self.automatic = True
        self.reason = 'Connectez un cube pour jouer.'

    @property
    def active(self):
        return self.state in ('waiting', 'ready', 'feedback')

    @property
    def color(self):
        if self.state == 'waiting':
            return 'blue'
        if self.state == 'ready':
            return 'green'
        if self.state == 'feedback':
            return 'white' if self.results[-1]['outcome'] == 'hit' else 'red'
        return 'off'

    def start(self, object_id, now, level=0, automatic=True):
        if self.active:
            raise ValueError('Une partie est déjà en cours.')
        if type(level) is not int or not 0 <= level < len(LEVELS) or type(automatic) is not bool:
            raise ValueError('Difficulté inconnue.')
        self.level, self.automatic = level, automatic
        self.object_id = object_id
        self.results = []
        self.round = 0
        self._next_round(now)

    def _next_round(self, now):
        self.round += 1
        self.state, self.reason = 'waiting', 'Attendez le vert, sans toucher le cube.'
        self.deadline = now + self.rng.uniform(1.3, 3.7)
        self.cue_at = None

    def tick(self, now):
        if not self.active or now < self.deadline:
            return
        if self.state == 'waiting':
            self.state, self.reason = 'ready', 'Vert : tapotez le cube !'
            self.cue_at = now
            self.deadline = now + LEVELS[self.level][1]
        elif self.state == 'ready':
            self._result('miss', now)
        elif self.round >= self.ROUNDS:
            self.state, self.reason = 'finished', 'Partie terminée.'
            self.deadline = None
        else:
            self._next_round(now)

    def tap(self, object_id, now):
        if not self.active or object_id != self.object_id:
            return
        # Do not tick from this callback: an overdue waiting phase has not yet
        # emitted its green cue. A late callback during ready is still a miss.
        if self.state == 'waiting':
            self._result('early', now)
        elif self.state == 'ready':
            self._result('miss' if now >= self.deadline else 'hit', now)

    def _result(self, outcome, now):
        elapsed = round((now - self.cue_at) * 1000, 1) if outcome == 'hit' else None
        self.results.append({'round': self.round, 'outcome': outcome, 'elapsed_ms': elapsed})
        self.state = 'feedback'
        self.reason = {'hit': 'Bien joué !', 'early': 'Trop tôt : attendez le vert.',
                       'miss': 'Délai écoulé.'}[outcome]
        self.deadline = now + self.FEEDBACK_SECONDS

    def cancel(self, reason):
        if self.active:
            self.state, self.reason = 'cancelled', reason
            self.deadline = None

    def snapshot(self):
        times = [item['elapsed_ms'] for item in self.results if item['outcome'] == 'hit']
        return {'state': self.state, 'active': self.active, 'object_id': self.object_id,
                'level': self.level, 'automatic': self.automatic,
                'level_label': LEVELS[self.level][0], 'response_s': LEVELS[self.level][1],
                'round': self.round, 'total_rounds': self.ROUNDS, 'reason': self.reason,
                'color': self.color, 'score': len(times),
                'best_ms': min(times) if times else None,
                'results': [dict(item) for item in self.results]}
