"""Bounded reaction accounting. The session lock serializes all transitions."""
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from math import ceil

REASONS = frozenset('stop not_awake disconnected stale_telemetry companion_off game sequence '
                    'enrollment gate_refused no_invitation tap_never_starts game_locked edge quiet_night clip_unavailable superseded shake_priority'.split())


OUTCOMES = {'played', 'deferred', 'merged', 'expired'} | {'refused:' + reason for reason in REASONS}


@dataclass(frozen=True)
class Pending:
    situation: str
    detected: float
    expires: float
    words: dict | None
    generation: int
    game_context: tuple | None = None
    cube_game: bool = False  # issued by a cube game, which counts its own result


class Ledger:
    def __init__(self):
        self.pending = deque()
        self.building = Counter()
        self.groggy_builds = set()
        self.counts = defaultdict(Counter)
        self.latency = defaultdict(lambda: deque(maxlen=128))

    def record(self, situation, outcome, latency_ms=None):
        if outcome not in OUTCOMES:
            raise ValueError(outcome)
        self.counts[situation][outcome.split(':')[0]] += 1
        if latency_ms is not None:
            self.latency[situation].append(round(max(0, latency_ms), 1))

    def snapshot(self):
        result = {}
        for key, counts in self.counts.items():
            row = result[key] = dict(counts)
            samples = sorted(self.latency.get(key, ()))
            if samples:
                for p in (50, 95):
                    row[f'p{p}_ms'] = samples[ceil(p * len(samples) / 100) - 1]
        return result
