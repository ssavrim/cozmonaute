"""Seeded freeplay ranking over candidates already admitted by the brain."""
from dataclasses import dataclass, field


@dataclass
class Freeplay:
    last_tick: float
    boredom: float = 0
    history: list = field(default_factory=list)
    top: list = field(default_factory=list)
    failures: list = field(default_factory=list)
    feedback: bool = False
    interacting: bool = False
    social_at: float = 0
    last_outburst: float = -float('inf')

    def update(self, obs):
        now = obs.now
        self.boredom = min(1., self.boredom + max(0, now - self.last_tick) / 180)
        active = obs.poked or obs.cube_tapped or obs.called_by_name or obs.picked_up or bool(obs.sign)
        if active and not self.interacting:
            self.boredom = max(0., self.boredom - .5)
        self.interacting = active
        self.last_tick = now
        self.failures = [(t, name) for t, name in self.failures if now - t < 300]

    def outcome(self, now, name, success):
        if success:
            self.boredom = max(0., self.boredom - .3)
            self.failures = self.failures[1:]
        else:
            self.failures.append((now, name))
        self.feedback = not success

    def frustration(self, confidence):
        if len(self.failures) >= 4 or confidence < -.6:
            return 2
        return int(len(self.failures) >= 2 or confidence < -.3)

    def rank(self, bases, rng, *, choice=None, continuing=None):
        rows = []
        for name, base in bases.items():
            repeat = .5 if self.history[-1:] == [name] else .25 if name in self.history[-2:] else 0
            if self.failures and self.failures[-1][1] == name:
                repeat += .25
            multiplier = 1 + 1.5 * self.boredom if name in (
                'attention', 'explore', 'look_for_cube', 'fun', 'face_play') else 1
            ucb = choice.scores.get(name, 0) if choice else 0
            bonus = choice.bonus.get(name, (0,))[0] if choice else 0
            terms = dict(base=base, repeat=repeat, multiplier=multiplier,
                         continuation=.3 if continuing == name else 0,
                         bandit=2 if ucb == 'new' else ucb, curiosity=bonus, noise=rng.gauss(0, .1))
            score = base * (1 - repeat) * multiplier + sum(terms[k] for k in (
                'continuation', 'bandit', 'curiosity', 'noise'))
            rows.append(dict(activity=name, score=score, **terms))
        self.top = sorted(rows, key=lambda row: -row['score'])[:3]
        selected = self.top[0]['activity']
        self.history = self.history[-1:] + [selected]
        return selected
