"""Short, alternating obstacle escapes. Each step needs a new strict lease."""
from dataclasses import dataclass, field

from .protection import Motion


@dataclass
class Escape:
    attempts: list[float] = field(default_factory=list)
    blocked: bool = False
    last_bump: float = -float('inf')
    steps: list[Motion] = field(default_factory=list)

    def bump(self, now):
        repeated = .08 <= now - self.last_bump <= 3
        if now - self.last_bump >= .08:
            self.last_bump = now
        return repeated

    def plan(self, now, room, safe):
        self.steps.clear()
        self.attempts = [t for t in self.attempts if now - t < 60]
        if len(self.attempts) >= 3:
            self.blocked = True
        if self.blocked or not safe or room < 60:
            return False
        turn = 45 if len(self.attempts) % 2 == 0 else -45
        self.attempts.append(now)
        self.steps = [Motion(left=-100, right=-100, duration_s=.45),
                      Motion(left=turn, right=-turn, duration_s=.35),
                      Motion(left=50, right=50, duration_s=.3)]
        return True
