"""Character needs and temperament: rest, play, maintenance, whims, praise, temperament.

Pure decision module (no I/O, no robot, no threads; time passed as an argument;
state serializable to a JSON dict so the session can save it in the memory table etats).

Conforms to:
- docs/use-cases/k-care-needs.md (K1 needs, K2 whims, K3 praise, K4 temperament,
  K5 absence without guilt, K6 holidays)
- docs/use-cases/README.md (principles: no death, no illness, no guilt, no punishment,
  reversible, honest, local, safe; Stop always wins)
- docs/specs/character-states.md
- docs/requirements/character.md (PERS-03 to PERS-07, PERS-09)
"""
from cozmonaute.i18n import _, N_
from cozmonaute import i18n
from collections import deque
from dataclasses import dataclass
import json
from math import isfinite
from typing import Any, Callable, Dict, Optional, Tuple


# Primary needs (K1, PERS-04)
NEEDS = ('repos', 'jeu', 'entretien')
LABELS = {
    'repos': N_('Rest'),
    'jeu': N_('Play'),
    'entretien': N_('Care'),
}
# Aliases for needs
NEED_ALIASES = {
    'energie': 'repos',
    'energy': 'repos',
    'play': 'jeu',
    'repair': 'entretien',
    'maintenance': 'entretien',
}

# Need levels bounds
NEED_MIN = 0.0
NEED_MAX = 1.0
INITIAL_NEEDS = {
    'repos': 1.0,
    'jeu': 1.0,
    'entretien': 1.0,
}

# Thresholds for need status
NEED_LOW_THRESHOLD = 0.3
NEED_WARNING_THRESHOLD = 0.5
NEED_DEPLETED_THRESHOLD = 0.8

# Provisional decay rates per second; initial estimates to tune on the robot.
# Repos: depletes over ~4 hours of continuous awake activity
DECAY_REPOS_PER_SECOND = 1.0 / (4.0 * 3600.0)
# Jeu: depletes over ~3 hours without play
DECAY_JEU_PER_SECOND = 1.0 / (3.0 * 3600.0)
# Entretien: depletes over ~24 hours of operation
DECAY_ENTRETIEN_PER_SECOND = 1.0 / (24.0 * 3600.0)

DECAY_PER_SECOND = {
    'repos': DECAY_REPOS_PER_SECOND,
    'jeu': DECAY_JEU_PER_SECOND,
    'entretien': DECAY_ENTRETIEN_PER_SECOND,
}

# Offline absence without guilt (K5, PERS-09)
# Needs drift is capped to at most 2 hours while offline so Cozmo is never found depleted or punished
MAX_OFFLINE_DRIFT_SECONDS = 7200.0
# After 24h absence, needs start again from a comfortable neutral/nominal level (never 0)
ABSENCE_NEUTRAL_AFTER = 24.0 * 3600.0
NEED_DEFAULT_ABSENCE_LEVEL = 0.7
# Absolute minimum floor on decay during offline drift
DRIFT_FLOOR = 0.2

# Event explanations window
CAUSE_WINDOW = 3600.0
RECENT_EVENT_LIMIT = 200
WHIM_HISTORY_LIMIT = 50
WHIM_WINDOW_SECONDS = 3600.0
MOOD_AGITATED_THRESHOLD = -0.4
MOOD_PLAY_REFUSAL_THRESHOLD = -0.3
CHANGE_EPSILON = 1e-6

# Whims (K2, PERS-06)
# At most 3 whims per hour, at least 15 min apart
MAX_WHIMS_PER_HOUR = 3
MIN_WHIM_INTERVAL_SECONDS = 900.0
WHIM_TENDENCY_DEFAULT = 0.4
WHIM_TENDENCY_MIN = 0.1
WHIM_TENDENCY_MAX = 0.8
WHIM_TENDENCY_STEP = 0.005
MAX_WHIM_TENDENCY_CHANGE_PER_DAY = 0.05
WHIM_TENDENCY_REVERSION_PER_SECOND = 0.01 / 86400.0

# Continuous intervals for spontaneous attention whims based on whim_tendency
SPONTANEOUS_INTERVAL_MIN = 900.0   # At maximum tendency (0.8), ~15 min
SPONTANEOUS_INTERVAL_MAX = 3600.0  # At minimum tendency (0.1), ~60 min

# Safety, energy and recovery activities that must NEVER be blocked by whims (Stop always wins)
SAFETY_ACTIVITIES = (
    'stop',
    'arret',
    'arrêt',
    'securite',
    'sécurité',
    'emergency',
    'fall',
    'chute',
    'hazard',
    'protection',
    'recharge_urgence',
    'urgence',
    'halt',
    'recharge',
    'find_charger',
    'rest_on_charger',
    'leave_charger',
    'sleep',
    'dormir',
    'repos',
    'chargeur',
    'back_away',
    'stop_search',
    'entretien',
    'maintenance',
    'etalonnage',
    'étalonnage',
    'nettoyage',
    'reparation',
    'réparation',
)

# Praise (K3, PERS-07)
PRAISE_CONFIDENCE_BOOST = 0.2
PRAISE_PREFERENCE_BOOST = 0.25
PRAISE_PREFERENCE_MAX = 1.0
PRAISE_DECAY_PER_SECOND = 1.0 / 1800.0
PRAISE_ACTIVITY_WINDOW_SECONDS = 5.0

# Temperament traits (K4, PERS-03, docs/specs/character-states.md)
TRAITS = ('affectueux', 'joueur', 'curieux', 'prudent')
LABELS_TRAITS = {
    'affectueux': N_('Affectionate'),
    'joueur': N_('Playful'),
    'curieux': N_('Curious'),
    'prudent': N_('Cautious'),
}
TRAIT_ALIASES = {
    'calm': 'affectueux',
    'playful': 'joueur',
    'bold': 'curieux',
    'shy': 'prudent',
}
TRAIT_BASELINE = 0.5
TRAIT_MIN = 0.0
TRAIT_MAX = 1.0
TRAIT_CHANGE_PER_EVENT = 0.005
MAX_TRAIT_CHANGE_PER_DAY = 0.05
ROLLING_DAY_SECONDS = 86400.0
TRAIT_REVERSION_RATE_PER_SECOND = 0.01 / 86400.0
TRAIT_WINDOW_DAYS = 14
TRAIT_WINDOW_SECONDS = TRAIT_WINDOW_DAYS * ROLLING_DAY_SECONDS
TRAIT_WEIGHT_STRENGTH = 0.25
PERSISTED_FLAG_THRESHOLD = 0.5

TRAIT_EXPLANATIONS = {
    'affectueux': N_('Nurtured by praise and shared closeness'),
    'joueur': N_('Nurtured by regular games'),
    'curieux': N_('Nurtured by exploration and discoveries'),
    'prudent': N_('Nurtured by care and repeated handling'),
}

# Events: (need_effects, (singular message, plural message))
EVENTS: Dict[str, Tuple[Dict[str, float], Tuple[str, str]]] = {
    'repos': ({'repos': 0.4}, (N_('sleep on the charger'), N_('sleeps on the charger'))),
    'sommeil_chargeur': ({'repos': 0.4}, (N_('sleep on the charger'), N_('sleeps on the charger'))),
    'sieste': ({'repos': 0.3}, (N_('nap'), N_('naps'))),
    'activite_longue': ({'repos': -0.25, 'entretien': -0.05}, (N_('long activity'), N_('long activities'))),
    'partie_jouee': ({'jeu': 0.25}, (N_('game played'), N_('games played'))),
    'jeu_gagne': ({'jeu': 0.3}, (N_('game won'), N_('games won'))),
    'jeu_perdu': ({'jeu': 0.2}, (N_('game played'), N_('games played'))),
    'cube_manipule': ({'jeu': 0.1}, (N_('cube handled'), N_('cubes handled'))),
    'jeu_long': ({'repos': -0.15, 'jeu': 0.15}, (N_('long game'), N_('long games'))),
    'invitation_acceptee': ({'jeu': 0.1}, (N_('invitation accepted'), N_('invitations accepted'))),
    'entretien': ({'entretien': 0.5}, (N_('maintenance'), N_('maintenance sessions'))),
    'etalonnage': ({'entretien': 0.4}, (N_('calibration'), N_('calibrations'))),
    'nettoyage': ({'entretien': 0.4}, (N_('cleaning'), N_('cleanings'))),
    'reparation': ({'entretien': 0.5}, (N_('repair'), N_('repairs'))),
    'roues_bloquees': ({'entretien': -0.2}, (N_('wheel jam'), N_('wheel jams'))),
    'secousse': ({'entretien': -0.1}, (N_('shake'), N_('shakes'))),
    'souleve': ({'entretien': -0.05}, (N_('pickup'), N_('pickups'))),
    'touche': ({'repos': -0.02}, (N_('tap'), N_('taps'))),
    'caresse': ({}, (N_('stroke'), N_('strokes'))),
    'visage_vu': ({}, (N_('face seen'), N_('faces seen'))),
    'exploration': ({}, (N_('exploration'), N_('explorations'))),
    'decouverte': ({}, (N_('discovery'), N_('discoveries'))),
    'cube_retrouve': ({}, (N_('cube found'), N_('cubes found'))),
    'nouveaute': ({}, (N_('novelty'), N_('novelties'))),
    'visage_inconnu': ({}, (N_('unknown face'), N_('unknown faces'))),
    'retourne': ({'repos': -0.02}, (N_('turnover'), N_('turnovers'))),
    'sursaut': ({}, (N_('startle'), N_('startles'))),
    'felicitation': ({}, (N_('praise'), N_('praises'))),
    'bravo': ({}, (N_('praise'), N_('praises'))),
    'caprice_cede': ({}, (N_('whim accepted'), N_('whims accepted'))),
    'caprice_ignore': ({}, (N_('whim ignored'), N_('whims ignored'))),
}

# Events that feed temperament traits (K4, PERS-03)
EVENT_TRAITS = {
    'felicitation': 'affectueux',
    'bravo': 'affectueux',
    'touche': 'affectueux',
    'caresse': 'affectueux',
    'visage_vu': 'affectueux',
    'partie_jouee': 'joueur',
    'jeu_gagne': 'joueur',
    'jeu_perdu': 'joueur',
    'cube_manipule': 'joueur',
    'invitation_acceptee': 'joueur',
    'exploration': 'curieux',
    'decouverte': 'curieux',
    'cube_retrouve': 'curieux',
    'nouveaute': 'curieux',
    'visage_inconnu': 'curieux',
    'souleve': 'prudent',
    'retourne': 'prudent',
    'secousse': 'prudent',
    'sursaut': 'prudent',
    'roues_bloquees': 'prudent',
}


def _number(value: Any, default: float, low: float = 0.0,
            high: float = float('inf')) -> float:
    """Read a finite bounded number, tolerating damaged persisted fields."""
    try:
        result = float(value)
    except (ValueError, TypeError, OverflowError):
        return default
    return max(low, min(high, result)) if isfinite(result) else default


@dataclass(frozen=True)
class Whim:
    """Whim result representing occasional refusals or preferences (K2)."""
    refused: bool
    reason: str
    preference: Optional[str] = None

    def __bool__(self) -> bool:
        return True

    def __getitem__(self, item: str) -> Any:
        return getattr(self, item)

    def get(self, item: str, default: Any = None) -> Any:
        return getattr(self, item, default)

    def to_dict(self) -> Dict[str, Any]:
        return {
            'refused': self.refused,
            'reason': self.reason,
            'preference': self.preference,
        }


class Besoins:
    """Pure needs model; one means satisfied, zero means less available.

    Pass monotonic seconds to tick() before applying events and reading decisions.
    Without an injected clock, events use the last tick's time (initially zero).
    A callable clock is supported for callers following Humeurs' style; it is never
    read from the system here. wall is accepted for compatibility but never used.
    apply() accepts declared facts, not commands to the robot. record_activity()
    marks a completed action; implicit praise associates it within five seconds.
    An explicit praise(activity=...) declares the action being praised directly.
    saved()/restore() preserve the full JSON state, including decision budgets.
    All rates are provisional, pending observation on the robot.
    """

    def __init__(self, clock: Optional[Callable[[], float]] = None,
                 wall: Optional[Callable[[], float]] = None):
        self.last_tick = 0.0
        self.clock = clock if clock is not None else lambda: self.last_tick
        self.wall = wall
        self.needs: Dict[str, float] = dict(INITIAL_NEEDS)
        self.traits_values: Dict[str, float] = {trait: TRAIT_BASELINE for trait in TRAITS}
        # Rolling day change budgets per trait: deque of (timestamp, delta)
        self.trait_daily_changes: Dict[str, deque] = {trait: deque() for trait in TRAITS}
        # Accepted contributions retain fourteen days of event evidence.
        # Daily budgets bound each day's influence on the rolling window.
        self.trait_evidence: Dict[str, deque] = {trait: deque() for trait in TRAITS}
        self.recent = deque(maxlen=RECENT_EVENT_LIMIT)  # (timestamp, event)
        self.whim_history = deque(maxlen=WHIM_HISTORY_LIMIT)
        self.last_whim_at: float = float('-inf')
        self.last_spontaneous_whim_at: float = self.clock()
        self.whim_tendency: float = WHIM_TENDENCY_DEFAULT
        self.whim_responses = deque()  # (timestamp, absolute change), rolling day budget
        self.confidence_boost: float = 0.0
        self.reinforced_activities: Dict[str, float] = {}
        self.last_activity: Optional[str] = None
        self.last_activity_at: Optional[float] = None
        self.vacances: bool = False
        self.holiday_started_at: Optional[float] = None
        self.last_tick: float = self.clock()

    def reset(self) -> None:
        """Reset needs, boosts and traits to default baseline."""
        self.needs = dict(INITIAL_NEEDS)
        self.traits_values = {trait: TRAIT_BASELINE for trait in TRAITS}
        for trait in TRAITS:
            self.trait_daily_changes[trait].clear()
            self.trait_evidence[trait].clear()
        self.recent.clear()
        self.whim_history.clear()
        self.last_whim_at = float('-inf')
        self.last_spontaneous_whim_at = self.clock()
        self.whim_tendency = WHIM_TENDENCY_DEFAULT
        self.whim_responses.clear()
        self.confidence_boost = 0.0
        self.reinforced_activities.clear()
        self.last_activity = None
        self.last_activity_at = None
        self.vacances = False
        self.holiday_started_at = None
        self.last_tick = self.clock()

    # Time drift and progression

    def tick(self, now: float) -> Dict[str, float]:
        """Advance time to `now` and apply natural decay. Returns current values."""
        now = _number(now, self.last_tick, low=self.last_tick)
        dt = now - self.last_tick
        self.last_tick = now

        # In holiday mode, drift is completely frozen (K6)
        if self.vacances or dt <= 0.0:
            return self.values()

        # Needs decay over time
        for need in NEEDS:
            decay = dt * DECAY_PER_SECOND[need]
            self.needs[need] = max(NEED_MIN, self.needs[need] - decay)

        # Praise confidence boost and activity preferences decay
        decay_praise = dt * PRAISE_DECAY_PER_SECOND
        self.confidence_boost = max(0.0, self.confidence_boost - decay_praise)
        for act in list(self.reinforced_activities):
            self.reinforced_activities[act] = max(0.0, self.reinforced_activities[act] - decay_praise)
            if self.reinforced_activities[act] == 0.0:
                del self.reinforced_activities[act]

        # Whim responses have no permanent consequence.
        tendency_decay = dt * WHIM_TENDENCY_REVERSION_PER_SECOND
        if self.whim_tendency > WHIM_TENDENCY_DEFAULT:
            self.whim_tendency = max(WHIM_TENDENCY_DEFAULT, self.whim_tendency - tendency_decay)
        else:
            self.whim_tendency = min(WHIM_TENDENCY_DEFAULT, self.whim_tendency + tendency_decay)

        # Retain a fixed rolling window of accepted trait evidence. Older saved
        # states without evidence still return gently towards the baseline.
        decay_trait = dt * TRAIT_REVERSION_RATE_PER_SECOND
        for trait in TRAITS:
            had_evidence = bool(self.trait_evidence[trait])
            self._expire_trait(trait, now)
            if had_evidence:
                continue
            val = self.traits_values[trait]
            if val > TRAIT_BASELINE:
                self.traits_values[trait] = max(TRAIT_BASELINE, val - decay_trait)
            elif val < TRAIT_BASELINE:
                self.traits_values[trait] = min(TRAIT_BASELINE, val + decay_trait)

        return self.values()

    # Values and explanations

    def values(self) -> Dict[str, float]:
        """Current levels of all needs in [0.0, 1.0]."""
        return {need: round(self.needs[need], 4) for need in NEEDS}

    def availability(self) -> float:
        """Advisory willingness in [0, 1]; never a gate on safety or Stop."""
        return round(min(self.needs['repos'], self.needs['jeu']), 4)

    def cause(self, name: str, window: float = CAUSE_WINDOW) -> Optional[str]:
        """A short French explanation of a need or trait, from recent events; None if none."""
        canonical = NEED_ALIASES.get(name, name)
        now = self.holiday_started_at if self.vacances else self.clock()
        since = now - window

        if canonical in NEEDS:
            value = self.needs[canonical]
            counts: Dict[str, int] = {}
            # Pass 1: strictly filter by expected sign according to current state
            for at, event in self.recent:
                if at < since or event not in EVENTS:
                    continue
                effect = EVENTS[event][0].get(canonical, 0.0)
                if effect == 0.0:
                    continue
                if value < NEED_DEPLETED_THRESHOLD and effect < 0.0:
                    counts[event] = counts.get(event, 0) + 1
                elif value >= NEED_DEPLETED_THRESHOLD and effect > 0.0:
                    counts[event] = counts.get(event, 0) + 1

            # Pass 2: fallback only if nothing matched expected sign
            if not counts:
                for at, event in self.recent:
                    if at < since or event not in EVENTS:
                        continue
                    effect = EVENTS[event][0].get(canonical, 0.0)
                    if effect != 0.0:
                        counts[event] = counts.get(event, 0) + 1

            if not counts:
                return None

            best_event = max(counts, key=lambda e: (counts[e] * abs(EVENTS[e][0].get(canonical, 0.0)), e))
            singular, plural = EVENTS[best_event][1]
            c = counts[best_event]
            return _('{count} {event}', count=c, event=i18n._(plural if c > 1 else singular))

        canonical_trait = TRAIT_ALIASES.get(name, name)
        if canonical_trait in TRAITS:
            counts = {}
            for at, event in self.recent:
                if at >= since and EVENT_TRAITS.get(event) == canonical_trait:
                    counts[event] = counts.get(event, 0) + 1
            if counts:
                best_event = max(counts, key=lambda e: counts[e])
                if best_event in EVENTS:
                    singular, plural = EVENTS[best_event][1]
                    c = counts[best_event]
                    return _('Nurtured by {count} {event}', count=c, event=i18n._(plural if c > 1 else singular))
            return None

        return None

    # Events and actions

    def _expire_trait(self, trait: str, now: float) -> None:
        evidence = self.trait_evidence[trait]
        while evidence and now - evidence[0][0] >= TRAIT_WINDOW_SECONDS:
            _unused, _unused, delta = evidence.popleft()
            self.traits_values[trait] = max(TRAIT_BASELINE, self.traits_values[trait] - delta)

    def _bump_trait(self, trait: str, delta: float, now: float,
                    event: str = 'felicitation') -> float:
        """Bump a temperament trait, clamped to MAX_TRAIT_CHANGE_PER_DAY in a rolling day."""
        if self.vacances or trait not in self.traits_values or delta <= 0.0:
            return 0.0
        self._expire_trait(trait, now)

        q = self.trait_daily_changes[trait]
        cutoff = now - ROLLING_DAY_SECONDS
        while q and q[0][0] <= cutoff:
            q.popleft()

        current_day = sum(d for _unused, d in q)
        available = max(0.0, MAX_TRAIT_CHANGE_PER_DAY - current_day)
        allowed = min(delta, available, TRAIT_MAX - self.traits_values[trait])
        if allowed > 0.0:
            q.append((now, allowed))
            self.trait_evidence[trait].append((now, event, allowed))
            self.traits_values[trait] += allowed
        return allowed

    def apply(self, event: str) -> Dict[str, float]:
        """Apply an event; returns {need: change} (empty if no need changed)."""
        if self.vacances:
            return {}

        now = self.clock()
        before = dict(self.needs)

        if event in EVENTS:
            effects = EVENTS[event][0]
            for need, delta in effects.items():
                if need in self.needs:
                    self.needs[need] = max(NEED_MIN, min(NEED_MAX, self.needs[need] + delta))
            # Record event once in self.recent (praise records its own event via self.praise)
            if event not in ('felicitation', 'bravo'):
                self.recent.append((now, event))

        # Praise event (K3)
        if event in ('felicitation', 'bravo'):
            self.praise(now=now)
        elif event == 'caprice_cede':
            self._respond_to_whim(WHIM_TENDENCY_STEP, now)
        elif event == 'caprice_ignore':
            self._respond_to_whim(-WHIM_TENDENCY_STEP, now)

        # Temperament evolution (K4, PERS-03)
        if event not in ('felicitation', 'bravo'):
            trait = EVENT_TRAITS.get(event)
            if trait in self.traits_values:
                self._bump_trait(trait, TRAIT_CHANGE_PER_EVENT, now, event)

        changes = {}
        for need in NEEDS:
            diff = self.needs[need] - before[need]
            if abs(diff) > CHANGE_EPSILON:
                changes[need] = round(diff, 4)
        return changes

    def _respond_to_whim(self, delta: float, now: float) -> None:
        while self.whim_responses and now - self.whim_responses[0][0] >= ROLLING_DAY_SECONDS:
            self.whim_responses.popleft()
        budget = max(0.0, MAX_WHIM_TENDENCY_CHANGE_PER_DAY
                     - sum(change for _unused, change in self.whim_responses))
        step = min(abs(delta), budget)
        target = max(WHIM_TENDENCY_MIN, min(WHIM_TENDENCY_MAX,
                     self.whim_tendency + (step if delta > 0 else -step)))
        change = abs(target - self.whim_tendency)
        if change > 0.0:
            self.whim_responses.append((now, change))
            self.whim_tendency = target

    def record_activity(self, activity: str, now: Optional[float] = None) -> None:
        """Record a just completed action; the praise association lasts five seconds."""
        if self.vacances:
            return
        self.last_activity = activity
        self.last_activity_at = self.clock() if now is None else now

    # Praise (K3, PERS-07)

    def praise(self, activity: Optional[str] = None, now: Optional[float] = None) -> float:
        """Praise Cozmo for an activity or his last action; raises confidence and reinforces the activity."""
        if self.vacances:
            return self.confidence()

        if now is None:
            now = self.clock()
        self.confidence_boost = min(1.0, self.confidence_boost + PRAISE_CONFIDENCE_BOOST)

        target_activity = activity
        if (target_activity is None and self.last_activity_at is not None
                and 0.0 <= now - self.last_activity_at <= PRAISE_ACTIVITY_WINDOW_SECONDS):
            target_activity = self.last_activity
        if target_activity:
            current = self.reinforced_activities.get(target_activity, 0.0)
            self.reinforced_activities[target_activity] = min(
                PRAISE_PREFERENCE_MAX, current + PRAISE_PREFERENCE_BOOST
            )

        # Praising also nurtures the affectionate trait, clamped to daily limit
        self._bump_trait('affectueux', TRAIT_CHANGE_PER_EVENT, now)
        self.recent.append((now, 'felicitation'))
        return self.confidence_boost

    def activity_preference(self, activity: str) -> float:
        """Return preference boost for an activity resulting from praise."""
        return round(self.reinforced_activities.get(activity, 0.0), 4)

    def confidence(self) -> float:
        """Return the current confidence boost in [0.0, 1.0]."""
        return round(self.confidence_boost, 4)

    # Whims (K2, PERS-06)

    def whim_available(self, now: Optional[float] = None) -> bool:
        """Inspect the budget without spending it or changing its history."""
        now = self.clock() if now is None else now
        return (not self.vacances and now - self.last_whim_at >= MIN_WHIM_INTERVAL_SECONDS
                and sum(now - at < WHIM_WINDOW_SECONDS for at in self.whim_history) < MAX_WHIMS_PER_HOUR)

    def whim(self, activity: str, moods: Optional[Dict[str, float]] = None,
             now: Optional[float] = None, person_present: bool = False,
             presence: Optional[bool] = None, safety: bool = False, commit: bool = True,
             maintenance_advisory: bool = False) -> Optional[Whim]:
        """Occasional refusal or preference depending on needs and moods.
        
        Bounded in frequency; never blocks safety, stop, energy or recovery.
        Pass safety=True for any physical protection action, including new actions.
        Attention whims require person presence (K2, PERS-06).
        Returns Whim or None. With commit=False this is a read-only candidate;
        commit only after the brain actually selects the refusal or preference.
        """
        if self.vacances or safety:
            return None

        if now is None:
            now = self.clock()

        if presence is not None:
            person_present = presence

        act_clean = activity.lower().strip()
        # Safety, energy and recovery activities must NEVER be blocked by whims (Stop always wins)
        if act_clean in SAFETY_ACTIVITIES:
            return None

        if not self.whim_available(now):
            return None

        # 1. Physical need: Rest / Energy depletion
        if self.needs['repos'] < NEED_LOW_THRESHOLD:
            # Active tasks are refused when exhausted, but resting/charging is never refused
            if act_clean not in ('repos', 'dormir', 'chargeur', 'recharge', 'sleep', 'find_charger', 'leave_charger'):
                whim_obj = Whim(
                    refused=True,
                    reason=_('Too tired for this activity, needs rest'),
                    preference='repos'
                )
                if commit:
                    self._record_whim(now)
                return whim_obj

        # 2. Emotional mood: Agitation / Over-solicitation (calme low)
        mood_calme = (moods or {}).get('calme', 0.0)
        if mood_calme < MOOD_AGITATED_THRESHOLD:
            if act_clean not in ('calme', 'repos', 'sleep', 'recharge', 'find_charger', 'leave_charger', 'chargeur'):
                whim_obj = Whim(
                    refused=True,
                    reason=_('Too restless right now, needs a quiet moment'),
                    preference='calme'
                )
                if commit:
                    self._record_whim(now)
                return whim_obj

        # 3. Physical need: Play craving
        if self.needs['jeu'] < NEED_LOW_THRESHOLD:
            if act_clean not in ('jeu', 'play', 'play_cube', 'cube'):
                whim_obj = Whim(
                    refused=True,
                    reason=_('An irresistible wish to play instead'),
                    preference='jeu'
                )
                if commit:
                    self._record_whim(now)
                return whim_obj

        # Legacy pure callers may still model a care refusal. The live companion uses
        # advisory maintenance until the interface has a reachable care action.
        if not maintenance_advisory and self.needs['entretien'] < NEED_LOW_THRESHOLD:
            whim_obj = Whim(refused=True, reason=_('Needs maintenance or cleaning before continuing'),
                            preference='entretien')
            if commit:
                self._record_whim(now)
            return whim_obj

        # 5. Emotional mood: Lack of desire to play
        mood_play = (moods or {}).get('envie_de_jouer', 0.0)
        if mood_play < MOOD_PLAY_REFUSAL_THRESHOLD and act_clean in ('jeu', 'play', 'play_cube'):
            whim_obj = Whim(
                refused=True,
                reason=_('Not in the mood to play right now'),
                preference='repos'
            )
            if commit:
                self._record_whim(now)
            return whim_obj

        # 6. Spontaneous whim / attention craving without urgent physical need (K2, PERS-06)
        # Requires a person to be present.
        if not person_present:
            return None

        # Interval scales continuously with whim_tendency between SPONTANEOUS_INTERVAL_MAX and SPONTANEOUS_INTERVAL_MIN
        t_norm = (self.whim_tendency - WHIM_TENDENCY_MIN) / (WHIM_TENDENCY_MAX - WHIM_TENDENCY_MIN)
        req_interval = SPONTANEOUS_INTERVAL_MAX - t_norm * (SPONTANEOUS_INTERVAL_MAX - SPONTANEOUS_INTERVAL_MIN)

        if now - self.last_spontaneous_whim_at >= req_interval:
            if commit:
                self.last_spontaneous_whim_at = now
            whim_obj = Whim(
                refused=False,
                reason=_('A little spontaneous wish for attention'),
                preference='attention'
            )
            if commit:
                self._record_whim(now)
            return whim_obj

        return None

    def _record_whim(self, now: float) -> None:
        while self.whim_history and now - self.whim_history[0] >= WHIM_WINDOW_SECONDS:
            self.whim_history.popleft()
        self.last_whim_at = now
        self.whim_history.append(now)

    # Temperament (K4, PERS-03)

    def traits(self) -> Dict[str, float]:
        """Return the four temperament traits in [0.0, 1.0]."""
        return {trait: round(self.traits_values[trait], 4) for trait in TRAITS}

    def trait_cause(self, trait: str) -> Optional[str]:
        """Explain the accepted evidence in the trait's fourteen-day window."""
        trait = TRAIT_ALIASES.get(trait, trait)
        counts: Dict[str, int] = {}
        now = self.holiday_started_at if self.vacances else self.clock()
        for at, event, _unused in self.trait_evidence.get(trait, ()):
            if now - at < TRAIT_WINDOW_SECONDS:
                counts[event] = counts.get(event, 0) + 1
        if not counts:
            return None
        event = max(counts, key=lambda name: (counts[name], name))
        singular, plural = EVENTS[event][1]
        count = counts[event]
        return _('Nurtured by {count} {event}', count=count, event=i18n._(plural if count > 1 else singular))

    def trait_weights(self) -> Dict[str, float]:
        """Small relative decision multipliers; equal traits all give one.

        Traits stay in [0, 1]; subtracting their mean ensures that no personality
        is globally better or worse.
        """
        mean = sum(self.traits_values.values()) / len(TRAITS)
        return {trait: 1.0 + TRAIT_WEIGHT_STRENGTH * (value - mean)
                for trait, value in self.traits_values.items()}

    # Holidays (K6)

    def set_vacances(self, active: bool, now: Optional[float] = None) -> None:
        """Set holiday mode. When active, all drifts are frozen."""
        if now is None:
            now = self.clock()
        now = _number(now, self.last_tick, low=self.last_tick)
        active = bool(active)
        if active != self.vacances:
            if active:
                # Settle drift up to now before entering holidays
                self.tick(now)
                self.vacances = True
                self.holiday_started_at = float(now)
                self.last_tick = float(now)
            else:
                # Shift event times so a holiday does not age praise or budgets.
                pause = max(0.0, now - self.holiday_started_at)
                self.recent = deque(((at + pause, event) for at, event in self.recent),
                                    maxlen=RECENT_EVENT_LIMIT)
                self.whim_history = deque((at + pause for at in self.whim_history),
                                          maxlen=WHIM_HISTORY_LIMIT)
                self.last_whim_at += pause
                self.last_spontaneous_whim_at += pause
                self.whim_responses = deque((at + pause, d) for at, d in self.whim_responses)
                if self.last_activity_at is not None:
                    self.last_activity_at += pause
                for trait, changes in self.trait_daily_changes.items():
                    self.trait_daily_changes[trait] = deque((at + pause, d) for at, d in changes)
                    self.trait_evidence[trait] = deque(
                        (at + pause, event, delta)
                        for at, event, delta in self.trait_evidence[trait])
                self.vacances = False
                self.holiday_started_at = None
                self.last_tick = float(now)

    def partir_en_vacances(self, now: Optional[float] = None) -> None:
        """Enable holiday mode (freeze drift)."""
        self.set_vacances(True, now=now)

    def rentrer_de_vacances(self, now: Optional[float] = None) -> None:
        """Disable holiday mode (resume normal activity)."""
        self.set_vacances(False, now=now)

    # Persistence & Absence without guilt (K5, K6)

    def to_states(self) -> Dict[str, Tuple[float, float]]:
        """Numeric summary for Memoire.save_states, excluding histories and budgets.

        Persist saved() for a complete round trip; this projection is for display.
        """
        states: Dict[str, Tuple[float, float]] = {}
        for k in NEEDS:
            states[f'besoin_{k}'] = (round(self.needs[k], 4), 0.0)
        for k in TRAITS:
            states[f'trait_{k}'] = (round(self.traits_values[k], 4), 0.0)
        states['vacances'] = (1.0 if self.vacances else 0.0, 0.0)
        states['confidence_boost'] = (round(self.confidence_boost, 4), 0.0)
        states['whim_tendency'] = (round(self.whim_tendency, 4), 0.0)
        return states

    def from_states(self, states: Any, elapsed_seconds: float = 0.0) -> None:
        """Restore from flat Memoire.load_states dict."""
        self.restore(states, elapsed_seconds=elapsed_seconds)

    def saved(self, now: Optional[float] = None) -> Dict[str, Any]:
        """JSON-serializable dict of all state for persistence."""
        if now is None:
            now = self.clock()
        if self.vacances:
            now = self.holiday_started_at
        # Save relative ages rather than raw monotonic timestamps to survive clock resets
        whim_history_ages = [max(0.0, now - t) for t in self.whim_history
                             if now - t < WHIM_WINDOW_SECONDS]
        last_whim_age = round(max(0.0, now - self.last_whim_at), 4) if isfinite(self.last_whim_at) else None
        last_spontaneous_age = (
            round(max(0.0, now - self.last_spontaneous_whim_at), 4)
            if isfinite(self.last_spontaneous_whim_at) else None
        )

        trait_changes_saved = {}
        cutoff = now - ROLLING_DAY_SECONDS
        for trait, q in self.trait_daily_changes.items():
            trait_changes_saved[trait] = [
                (max(0.0, now - t), d) for t, d in q if t > cutoff
            ]

        return {
            'needs': {k: round(v, 4) for k, v in self.needs.items()},
            'traits': {k: round(v, 4) for k, v in self.traits_values.items()},
            'vacances': self.vacances,
            'confidence_boost': round(self.confidence_boost, 4),
            'reinforced_activities': {k: round(v, 4) for k, v in self.reinforced_activities.items()},
            'last_activity': self.last_activity,
            'last_activity_age': (max(0.0, now - self.last_activity_at)
                                  if self.last_activity_at is not None else None),
            'recent': [(max(0.0, now - at), event) for at, event in self.recent
                       if now - at <= CAUSE_WINDOW],
            'whim_tendency': round(self.whim_tendency, 4),
            'whim_responses': [(max(0.0, now - at), delta) for at, delta in self.whim_responses
                               if now - at < ROLLING_DAY_SECONDS],
            'whim_history_ages': whim_history_ages,
            'last_whim_age': last_whim_age,
            'last_spontaneous_age': last_spontaneous_age,
            'trait_daily_changes': trait_changes_saved,
            'trait_evidence': {
                trait: [(max(0.0, now - at), event, delta) for at, event, delta in evidence
                        if now - at < TRAIT_WINDOW_SECONDS]
                for trait, evidence in self.trait_evidence.items()
            },
        }

    def restore(self, saved: Any, elapsed_seconds: float = 0.0) -> None:
        """Restore JSON state with capped offline drift and unchanged temperament.

        Invalid fields fall back individually. Negative or nonfinite elapsed times
        mean no elapsed time. Holidays freeze ages as well as values. The legacy
        numeric table projection is accepted, but cannot restore decision budgets.
        """
        self.reset()
        if isinstance(saved, str):
            try:
                saved = json.loads(saved)
            except (ValueError, TypeError):
                return
        if not isinstance(saved, dict):
            return

        now = self.clock()
        elapsed = _number(elapsed_seconds, 0.0)

        def field(name, default):
            value = saved.get(name, default)
            if isinstance(value, (list, tuple)):
                return value[0] if value else default
            return value

        self.vacances = (_number(field('vacances', 0.0), 0.0, high=1.0)
                         > PERSISTED_FLAG_THRESHOLD)
        self.holiday_started_at = now if self.vacances else None
        age_elapsed = 0.0 if self.vacances else elapsed
        for group, names, destination, prefix, defaults in (
            ('needs', NEEDS, self.needs, 'besoin_', INITIAL_NEEDS),
            ('traits', TRAITS, self.traits_values, 'trait_',
             {trait: TRAIT_BASELINE for trait in TRAITS}),
        ):
            nested = saved.get(group)
            for name in names:
                value = (nested.get(name, defaults[name]) if isinstance(nested, dict)
                         else field(name, field(prefix + name, defaults[name])))
                destination[name] = _number(value, defaults[name], high=1.0)

        self.confidence_boost = _number(
            field('confidence_boost', field('confiance_boost', 0.0)), 0.0, high=1.0)
        self.whim_tendency = _number(field('whim_tendency', WHIM_TENDENCY_DEFAULT),
                                     WHIM_TENDENCY_DEFAULT, WHIM_TENDENCY_MIN,
                                     WHIM_TENDENCY_MAX)
        responses = saved.get('whim_responses')
        if isinstance(responses, list):
            budget = MAX_WHIM_TENDENCY_CHANGE_PER_DAY
            valid = []
            for item in responses:
                if not isinstance(item, (list, tuple)) or len(item) != 2:
                    continue
                age = _number(item[0], float('inf')) + age_elapsed
                delta = _number(item[1], 0.0, high=budget)
                if age < ROLLING_DAY_SECONDS and delta > 0.0:
                    valid.append((now - age, delta))
                    budget = max(0.0, budget - delta)
            self.whim_responses.extend(sorted(valid))
        preferences = saved.get('reinforced_activities')
        if isinstance(preferences, dict):
            self.reinforced_activities = {
                k: _number(v, 0.0, high=PRAISE_PREFERENCE_MAX)
                for k, v in preferences.items() if isinstance(k, str)
            }
        activity = saved.get('last_activity')
        activity_age = _number(saved.get('last_activity_age'), float('inf')) + age_elapsed
        if isinstance(activity, str) and activity_age <= PRAISE_ACTIVITY_WINDOW_SECONDS:
            self.last_activity = activity
            self.last_activity_at = now - activity_age

        recent = saved.get('recent')
        if isinstance(recent, list):
            for item in recent[-RECENT_EVENT_LIMIT:]:
                if not isinstance(item, (tuple, list)) or len(item) != 2:
                    continue
                age = _number(item[0], float('inf')) + age_elapsed
                event = item[1]
                if isinstance(event, str) and event in EVENTS and age <= CAUSE_WINDOW:
                    self.recent.append((now - age, event))

        ages = saved.get('whim_history_ages')
        if isinstance(ages, list):
            timestamps = []
            for value in ages:
                age = _number(value, float('inf')) + age_elapsed
                if age < WHIM_WINDOW_SECONDS:
                    timestamps.append(now - age)
            self.whim_history.extend(sorted(timestamps)[-WHIM_HISTORY_LIMIT:])
        for key, attr in (('last_whim_age', 'last_whim_at'),
                          ('last_spontaneous_age', 'last_spontaneous_whim_at')):
            age = _number(saved.get(key), float('inf')) + age_elapsed
            if isfinite(age):
                setattr(self, attr, now - age)
        if self.whim_history:
            self.last_whim_at = max(self.last_whim_at, self.whim_history[-1])

        changes = saved.get('trait_daily_changes')
        if isinstance(changes, dict):
            for trait in TRAITS:
                entries = changes.get(trait)
                if not isinstance(entries, list):
                    continue
                budget = MAX_TRAIT_CHANGE_PER_DAY
                valid = []
                for item in entries:
                    if not isinstance(item, (tuple, list)) or len(item) != 2:
                        continue
                    age = _number(item[0], float('inf')) + age_elapsed
                    delta = _number(item[1], 0.0, high=budget)
                    if age < ROLLING_DAY_SECONDS and delta > 0.0:
                        valid.append((now - age, delta))
                        budget = max(0.0, budget - delta)
                self.trait_daily_changes[trait].extend(sorted(valid))

        evidence = saved.get('trait_evidence')
        if isinstance(evidence, dict):
            for trait in TRAITS:
                entries = evidence.get(trait)
                if not isinstance(entries, list):
                    continue
                valid = []
                remaining = max(0.0, self.traits_values[trait] - TRAIT_BASELINE)
                for item in entries:
                    if not isinstance(item, (list, tuple)) or len(item) != 3:
                        continue
                    age = _number(item[0], float('inf'))
                    event = item[1]
                    delta = _number(item[2], 0.0, high=remaining)
                    if (isinstance(event, str) and EVENT_TRAITS.get(event) == trait
                            and age < TRAIT_WINDOW_SECONDS and delta > 0.0):
                        valid.append((now - age, event, delta))
                        remaining = max(0.0, remaining - delta)
                self.trait_evidence[trait].extend(sorted(valid))

        self.last_tick = now
        if self.vacances:
            return
        if elapsed >= ABSENCE_NEUTRAL_AFTER:
            self.needs = {k: NEED_DEFAULT_ABSENCE_LEVEL for k in NEEDS}
            self.confidence_boost = 0.0
            self.reinforced_activities.clear()
        elif elapsed > 0.0:
            drift = min(elapsed, MAX_OFFLINE_DRIFT_SECONDS)
            for need in NEEDS:
                self.needs[need] = max(DRIFT_FLOOR,
                                       self.needs[need] - drift * DECAY_PER_SECOND[need])
            decay = elapsed * PRAISE_DECAY_PER_SECOND
            self.confidence_boost = max(0.0, self.confidence_boost - decay)
            self.reinforced_activities = {k: max(0.0, v - decay)
                                          for k, v in self.reinforced_activities.items()
                                          if v > decay}
