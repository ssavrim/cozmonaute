"""Session-local UCB over eligible companion goals. No I/O or controller access."""
from copy import deepcopy
from dataclasses import dataclass, field
import math
import random
import re

# The arms the brain can offer; anything else in a stored state is corruption, not a goal.
ARMS = frozenset({'look_for_cube', 'explore', 'search'})
_CONTEXT = re.compile(r'(matin|journee|soiree|other)/home=[01]/rest=(low|ok)/person=(absent|unknown|known|present)'
                      r'/cube=[01]/connected=[01]/calm=(high|normal)')
_PREFIX = 'bandit:'
MAX_COUNT = 1_000_000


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
    remembered: bool = False    # a count restored from an earlier session was in the scores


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
        self._prior = {}                 # context -> {goal: count restored from the memory}
        if self.curiosity is not None:
            self.curiosity.reset(erased=erased)

    def snapshot(self):
        snap = {'contexts': deepcopy(self._stats), 'last': self._last, 'run': self._run}
        if self.curiosity is not None:
            snap['curiosity'] = self.curiosity.snapshot()
        return snap

    @property
    def owned_prefixes(self):
        """Predicate prefixes this policy exports: a disabled part must never erase what it does not own."""
        return (_PREFIX,) if self.curiosity is None else (_PREFIX, 'curiosite:')

    # --- persistence (the caller stores the entries in the robot's memory) -------------
    def export(self):
        """{predicate: (value, confidence)}: counts per context and arm, plus the curiosity state when it is enabled."""
        out = {}
        for context, arms in self._stats.items():
            total = sum(row['count'] for row in arms.values())
            out[_PREFIX + context] = ({goal: {'count': row['count'], 'reward': round(row['reward'], 6)}
                                       for goal, row in arms.items()}, min(1., total / 20))
        if self.curiosity is not None:
            out.update(self.curiosity.export())
        return out

    def restore(self, items):
        """Start from the stored state. Anything unreadable leaves the part it concerns empty (Phase 0 behaviour):
        a corrupt or stale memory may only ever make the policy forget, never decide differently or move.
        The session guard rails (repeat streak, curiosity budgets) are not learning and survive a reconnection.
        Returns whether any count was restored."""
        stats = {}
        try:
            for predicate, (value, _confidence) in (items or {}).items():
                if not predicate.startswith(_PREFIX):
                    continue
                context = predicate[len(_PREFIX):]
                if not _CONTEXT.fullmatch(context) or not isinstance(value, dict) or not 0 < len(value) <= len(ARMS):
                    raise ValueError(predicate)
                arms = {}
                for goal, row in value.items():
                    count, reward = row['count'], row['reward']
                    if (goal not in ARMS or type(count) is not int or not 0 < count <= MAX_COUNT
                            or type(reward) not in (int, float) or not math.isfinite(reward) or abs(reward) > count):
                        raise ValueError(predicate)
                    arms[goal] = {'count': count, 'reward': float(reward)}
                stats[context] = arms
        except (KeyError, TypeError, ValueError, AttributeError):
            stats = {}
        self._stats = stats
        self._prior = {context: {goal: row['count'] for goal, row in arms.items()} for context, arms in stats.items()}
        if self.curiosity is not None:
            self.curiosity.restore(items)
        return bool(stats)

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
        remembered = any(goal in self._prior.get(context, ()) for goal in scores)
        if unseen:
            return Choice(context, self._rng.choice(unseen), scores,
                          self.curiosity.state(obs) if self.curiosity is not None else '', remembered=remembered)
        highest = max(scores.values())
        best = [goal for goal, score in scores.items() if score == highest]
        if self.curiosity is None:
            return Choice(context, self._rng.choice(best), scores, remembered=remembered)
        # Compare the winning sets before breaking ties.
        bonus = self.curiosity.bonuses(obs, calm, list(scores))
        boosted = {goal: score + bonus[goal][0] if goal in bonus else score for goal, score in scores.items()}
        top = max(boosted.values())
        winners = [goal for goal, score in boosted.items() if score == top]
        pick = self._rng.choice(winners)
        curious = pick in bonus and winners != best
        # The budget is charged when the goal is dispatched (Curiosity.predict), not here.
        day = self.curiosity.day_clock() if curious else ''
        return Choice(context, pick, scores, self.curiosity.state(obs), curious, bonus, day, remembered)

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
