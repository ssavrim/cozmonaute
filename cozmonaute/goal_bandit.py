"""Session-local UCB over eligible companion goals. No I/O or controller access."""
from copy import deepcopy
from dataclasses import dataclass, field
import math
import random


@dataclass(frozen=True)
class Choice:
    context: str
    goal: str
    scores: dict
    # Set only with curiosity: its symbolic state, whether it changed the pick, and its bonuses.
    state: str = ''
    curious: bool = False
    bonus: dict = field(default_factory=dict)
    day: str = ''


class GoalBandit:
    MAX_RUN = 3

    def __init__(self, seed=0, curiosity=None):
        self._seed = seed
        self.curiosity = curiosity
        self.reset()

    def reset(self, *, erased=False):
        """With erased, curiosity is never rebuilt from a memory window that is still draining."""
        self._rng = random.Random(self._seed)
        self._stats = {}
        self._last = None
        self._run = 0
        if self.curiosity is not None:
            self.curiosity.reset(erased=erased)

    def snapshot(self):
        snap = {'contexts': deepcopy(self._stats), 'last': self._last, 'run': self._run}
        if self.curiosity is not None:
            snap['curiosity'] = self.curiosity.snapshot()
        return snap

    def choose(self, obs, calm, candidates):
        phase = obs.day_phase if obs.day_phase in ('matin', 'journee', 'soiree') else 'other'
        person = 'absent' if obs.camera_ok else 'unknown'
        if obs.face:
            person = 'known' if obs.people else 'present'
        context = (f'{phase}/home={int(bool(obs.charger_known))}/rest={"low" if obs.needs.get("repos", 1.) < .6 else "ok"}'
                   f'/person={person}/cube={int(bool(obs.cube_seen or obs.cube_recently_seen))}'
                   f'/connected={int(bool(obs.connected_cube))}/calm={"high" if calm > .3 else "normal"}')
        arms = self._stats.get(context, {})
        total = sum(row['count'] for row in arms.values())
        scores = {}
        for goal in candidates:
            if self._run >= self.MAX_RUN and self._last[0] == goal:
                continue
            row = arms.get(goal)
            if row is None:
                scores[goal] = 'new'
            else:
                n = row['count']
                scores[goal] = row['reward'] / n + math.sqrt(2 * math.log(total) / n)
        if not scores:
            return None
        unseen = [goal for goal, score in scores.items() if score == 'new']
        if unseen:
            return Choice(context, self._rng.choice(unseen), scores,
                          self.curiosity.state(obs) if self.curiosity is not None else '')
        highest = max(scores.values())
        best = [goal for goal, score in scores.items() if score == highest]
        if self.curiosity is None:
            return Choice(context, self._rng.choice(best), scores)
        # Compare the winning sets before breaking ties.
        bonus = self.curiosity.bonuses(obs, calm, list(scores))
        boosted = {goal: score + bonus[goal][0] if goal in bonus else score for goal, score in scores.items()}
        top = max(boosted.values())
        winners = [goal for goal, score in boosted.items() if score == top]
        pick = self._rng.choice(winners)
        curious = pick in bonus and winners != best
        # The budget is charged when the goal is dispatched (Curiosity.predict), not here.
        day = self.curiosity.day_clock() if curious else ''
        return Choice(context, pick, scores, self.curiosity.state(obs), curious, bonus, day)

    def observe(self, choice, status, cause):
        """Called exactly once by the outcome owner, using the decision-time context."""
        if status == 'success':
            if cause not in ('face_detected', 'route_finished', 'cube_found'):
                return
            reward = 1.0 if cause == 'face_detected' else .75
        elif status == 'failed' and cause == 'cube_not_found' and choice.goal == 'look_for_cube':
            # A completed unsuccessful scan is a trial, otherwise this arm stays unseen forever.
            reward = 0.
        elif status in ('failed', 'interrupted') and cause in ('cliff', 'picked_up', 'obstacles', 'timeout'):
            reward = -1.0
        else:
            return

        outcome = (choice.goal, status, cause)
        self._run = self._run + 1 if outcome == self._last else 1
        self._last = outcome
        reward = max(-1., reward - .125 * (self._run - 1))
        arms = self._stats.setdefault(choice.context, {})
        row = arms.setdefault(choice.goal, {'count': 0, 'reward': 0.})
        row['count'] += 1
        row['reward'] += reward
