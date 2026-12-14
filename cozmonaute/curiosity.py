"""Budgeted curiosity for cube skills: a bounded bonus term for the shared goal scoring.

Pure bookkeeping over symbolic states and Phase 0 outcome records (``objectif_termine``);
no I/O, no controller access, no LLM. It only adds to the scores of eligible cube goals
(never creates a candidate, never starts or stops a controller), so every veto, cooldown,
Stop priority and MotionGate rule of the caller still applies first and unchanged.

Two honest signals, both over symbols (never pixels, so a television cannot attract it):

* novelty: decayed visit counts of a coarse state (day phase, cube availability, person);
* prediction error: before a cube skill runs its expected outcome is predicted from its own
  past (prequential success rate); the squared error of that prediction is averaged. A skill
  that is *inconsistent* in a state is worth practising. One that always fails, or whose
  failures were safety stops (cliff, pickup, obstacles), is unreliable and earns nothing.
"""
import math
import re
import time
from .memoire import from_iso

CUBE_SKILLS = frozenset({'look_for_cube', 'play_cube'})
# Outcomes that say something about the skill itself. User Stop, disconnection, erasure,
# replacement or a revoked gate say nothing about it and are ignored.
_INFORMATIVE = {'cube_found': 1., 'cube_not_found': 0., 'game_finished': None}   # None: follows the status
_STATE = r'(matin|journee|soiree|other)/cube=(seen|recent|connected[23]?|none)/person=(present|absent|unknown)'
_VISIT, _SKILL = re.compile(_STATE), re.compile(_STATE + r'\|(look_for_cube|play_cube)')
_UNSAFE = frozenset({'cliff', 'picked_up', 'obstacles'})


def today():
    """UTC day, the same clock as the memory timestamps."""
    return time.strftime('%Y-%m-%d', time.gmtime())


class CubeCuriosity:
    SESSION_BUDGET = 6       # curiosity-driven picks per session
    DAY_BUDGET = 12          # and per UTC day, across restarts (rebuilt from records)
    COOLDOWN_S = 300.        # minimum time between two curiosity-driven picks
    NOVELTY_WEIGHT = .4
    SURPRISE_WEIGHT = .3
    MAX_BONUS = .5
    DECAY = .95              # visit counts fade by this factor at every recorded visit
    MIN_TRIALS = 3           # a skill must have been tried this often before it can surprise
    SURPRISE_FULL = .2       # mean squared error that earns the whole surprise weight
    PREDICTION_WINDOW = 8

    def __init__(self, source=None, day_clock=today):
        self.source = source             # () -> recent outcome rows (newest first) or None
        self.day_clock = day_clock
        self.reset()

    def reset(self, *, erased=False):
        self._visits = {}
        self._skills = {}                # (state, skill) -> {'n', 'p', 'error', 'unsafe'}
        self._session_spent = 0
        self._day_spent = {}
        self._last_state = None          # state of the latest curiosity-driven pick
        self._last_at = None
        self._restored = False           # counts come from stored facts: records must not count them twice
        # After an erasure nothing may be rebuilt from a memory window that is still draining.
        self._replayed = erased

    # --- symbols ---------------------------------------------------------
    @staticmethod
    def state(obs):
        phase = obs.day_phase if obs.day_phase in ('matin', 'journee', 'soiree') else 'other'
        cube = ('seen' if obs.cube_seen else 'recent' if obs.cube_recently_seen
                else 'connected' if obs.connected_cube else 'none')
        if cube == 'connected' and obs.connected_cube_count > 1:
            cube += str(min(3, obs.connected_cube_count))
        person = 'present' if obs.face else 'absent' if obs.camera_ok else 'unknown'
        return f'{phase}/cube={cube}/person={person}'

    def snapshot(self):
        return {'visits': {k: round(v, 3) for k, v in self._visits.items()},
                'skills': {f'{state}|{skill}': dict(row) for (state, skill), row in self._skills.items()},
                'session_spent': self._session_spent, 'day_spent': dict(self._day_spent)}

    # --- persistence ------------------------------------------------------
    def export(self):
        """{predicate: (value, confidence)} for visits and per-skill predictions (budgets are rebuilt from records)."""
        out = {f'curiosite:visite:{state}': (round(visits, 6), min(1., visits / 10))
               for state, visits in self._visits.items() if visits > 1e-6}
        for (state, skill), row in self._skills.items():
            out[f'curiosite:competence:{state}|{skill}'] = (
                {'n': row['n'], 'p': round(row['p'], 6), 'error': round(row['error'], 6), 'unsafe': row['unsafe']},
                min(1., (row['n'] + row['unsafe']) / 10))
        return out

    def restore(self, items):
        """Load stored counts; unreadable ones are dropped altogether and the records rebuild them as before.

        Budgets and habituation belong to the session, not to the learning: a reconnection keeps them."""
        self._visits, self._skills, self._restored, self._replayed = {}, {}, False, False
        visits, skills = {}, {}
        try:
            for predicate, (value, _confidence) in (items or {}).items():
                if predicate.startswith('curiosite:visite:'):
                    state = predicate[len('curiosite:visite:'):]
                    if (not _VISIT.fullmatch(state) or type(value) not in (int, float)
                            or not math.isfinite(value) or not 0 < value <= 1e6):
                        raise ValueError(predicate)
                    visits[state] = float(value)
                elif predicate.startswith('curiosite:competence:'):
                    key = predicate[len('curiosite:competence:'):]
                    if not _SKILL.fullmatch(key):
                        raise ValueError(predicate)
                    state, skill = key.split('|')
                    n, unsafe = value['n'], value['unsafe']
                    p, error = value['p'], value['error']
                    if (type(n) is not int or type(unsafe) is not int or not 0 <= n <= 1e6 or not 0 <= unsafe <= 1e6
                            or any(type(x) not in (int, float) or not math.isfinite(x) or not 0 <= x <= 1 for x in (p, error))):
                        raise ValueError(predicate)
                    skills[(state, skill)] = {'n': n, 'p': float(p), 'error': float(error), 'unsafe': unsafe}
        except (KeyError, TypeError, ValueError, AttributeError):
            return False
        if not visits and not skills:
            return False
        self._visits, self._skills, self._restored = visits, skills, True
        return True

    # --- scoring ---------------------------------------------------------
    def _allowed(self, obs, calm):
        """Curiosity is a luxury: any sign of discomfort, need or danger and it stays silent."""
        return not (obs.curiosity_blocked or obs.busy or not obs.link_ok or calm < 0 or obs.needs.get('repos', 1.) < .6
                    or obs.needs.get('entretien', 1.) < .3 or obs.quiet or obs.sleepy or obs.rest_requested or obs.cliff or obs.picked_up
                    or obs.falling or obs.on_charger or not obs.wheels_allowed or obs.gesture == 'stop')

    def _budget_left(self, now):
        if self._session_spent >= self.SESSION_BUDGET or self._day_spent.get(self.day_clock(), 0) >= self.DAY_BUDGET:
            return False
        return self._last_at is None or now - self._last_at >= self.COOLDOWN_S

    def bonuses(self, obs, calm, candidates):
        """{goal: (bonus, novelty, surprise)} for the cube skills among the candidates."""
        if not self._ensure_replayed(obs.now):
            return {}
        state = self.state(obs)
        if (not self._allowed(obs, calm) or not self._budget_left(obs.now)
                or state == self._last_state):      # habituation: the same novelty never attracts twice running
            return {}
        novelty = self.NOVELTY_WEIGHT / (1. + self._visits.get(state, 0.)) ** .5
        found = {}
        for goal in candidates:
            if goal not in CUBE_SKILLS:
                continue
            row = self._skills.get((state, goal))
            if row and (row['unsafe'] or row['n'] >= self.MIN_TRIALS and row['p'] == 0):
                continue
            surprise = 0.
            if row and row['n'] >= self.MIN_TRIALS:
                surprise = self.SURPRISE_WEIGHT * min(1., row['error'] / self.SURPRISE_FULL)
            bonus = min(self.MAX_BONUS, novelty + surprise)
            if bonus > 0:
                found[goal] = (round(bonus, 6), round(novelty, 6), round(surprise, 6))
        return found

    def spend(self, obs):
        """A curiosity bonus changed the pick: count it against both budgets."""
        self._session_spent += 1
        day = self.day_clock()
        self._day_spent[day] = self._day_spent.get(day, 0) + 1
        self._last_state, self._last_at = self.state(obs), obs.now
        return day

    # --- outcomes --------------------------------------------------------
    def predict(self, obs, goal, choice):
        """Freeze the prediction at dispatch, including reactive games outside UCB."""
        self._ensure_replayed(obs.now)
        state = self.state(obs)
        info = {'state': state, 'curious': bool(choice and choice.curious)}
        if info['curious']:
            info['day'] = self.spend(obs)   # charged only now that the goal really starts
        row = self._skills.get((state, goal))
        if row and row['n']:
            info['prediction'] = row['p']
        return info

    def observe(self, data):
        info = data['curiosity']
        self._apply(info['state'], data['goal'], data['cause'], data['status'], info.get('prediction'))

    def replay(self, rows, now=None):
        """Rebuild in commit order. Older paid records only restore budget and habituation."""
        day = self.day_clock()
        charged = 0
        for row in reversed(rows):
            data = row.get('donnees')
            info = data.get('curiosity') if isinstance(data, dict) else None
            if not isinstance(info, dict) or not isinstance(info.get('state'), str):
                continue
            if not row.get('budget_only') and not self._restored and isinstance(data.get('goal'), str) and isinstance(data.get('cause'), str):
                self.observe({**data, 'status': data.get('status')})
            if info.get('curious') is True:
                if info.get('day', str(row.get('a', ''))[:10]) == day:
                    charged += 1
                self._last_state = info['state']
                at = from_iso(str(row.get('a', '')))
                if now is not None and at is not None:
                    self._last_at = now - max(0., time.time() - at)
        if charged:
            # Never below what this session already spent: a rebuild after a reconnection must not refund it.
            self._day_spent[day] = max(self._day_spent.get(day, 0), charged)
        self._replayed = True

    def _apply(self, state, goal, cause, status, prediction=None):
        for key in self._visits:
            self._visits[key] *= self.DECAY
        self._visits[state] = self._visits.get(state, 0.) + 1.
        if goal not in CUBE_SKILLS:
            return
        row = self._skills.setdefault((state, goal), {'n': 0, 'p': .5, 'error': 0., 'unsafe': 0})
        if cause in _UNSAFE:
            row['unsafe'] += 1
            return
        if cause not in _INFORMATIVE or status not in ('success', 'failed'):
            return
        outcome = _INFORMATIVE[cause]
        if outcome is None:
            outcome = float(status == 'success')
        row['n'] += 1
        if row['n'] == 1:
            row['p'] = outcome                           # no earlier prediction to be wrong about
            return
        if type(prediction) not in (float, int) or not 0 <= prediction <= 1:
            prediction = row['p']
        miss = (outcome - prediction) ** 2                 # prequential: scored before it is learned
        weight = 1. / min(row['n'], self.PREDICTION_WINDOW)
        row['error'] += (miss - row['error']) / min(row['n'] - 1, self.PREDICTION_WINDOW)
        row['p'] += (outcome - row['p']) * weight

    def _ensure_replayed(self, now):
        if self._replayed or self.source is None:
            return True
        try:
            rows = self.source()
        except Exception:
            return False
        if rows is None:
            return False
        self.replay(rows, now)
        return True
