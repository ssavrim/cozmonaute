"""Original-mode scheduling. All playback is acknowledged by the caller."""

import math
from collections import deque
from dataclasses import dataclass

from cozmonaute.pycozmo_ext.decision.activity import BehaviorChooser, FreeplayActivity, SelectionContext
from cozmonaute.pycozmo_ext.decision.reaction_trigger import ObjectiveTriggerParams, ReactionTrigger, ReactionTriggerManager
from cozmonaute.pycozmo_ext.decision.emotions import DecayGraph, EmotionType, Mood, Node
from cozmonaute.pycozmo_ext.decision.needs import Bracket, NeedId

from . import activities
from .episodes import FistBumpObjectives
from .state import Needs, Variants


@dataclass(frozen=True)
class Trigger:
    rank: int
    situation: str
    cooldown: float = 0
    probability: float = 1


TRIGGERS = {
    'fall': Trigger(100, 'falling'),
    'pickup': Trigger(95, 'picked_up'),
    'cliff': Trigger(90, 'cliff'),
    'shake': Trigger(85, 'robot_shaken', 1.5),
    # Cozmonaute reaction spacing, pending supervised hardware validation.
    'orientation': Trigger(80, 'on_back', 10),
    'impact': Trigger(75, 'robot_stunned', 5),
    'landing': Trigger(70, 'put_down'),
    'cube_moved': Trigger(45, 'cube', 8),
    'face': Trigger(40, 'face', 45),
    'pet': Trigger(35, 'poked', 8),
    'fist_bump': Trigger(30, 'social_glance', 45, .35),
    'hiccup': Trigger(20, 'startle', 60, .15),
}

# Family -> (existing reaction, calibrated flat score, minimum, maximum).
FAMILIES = {
    'social': ('social_glance', 1.2, 3, 9),
    'idle': ('fun', 1.0, 3, 8),
    'objects': ('cube_inspect', 1.15, 3, 10),
    'exploration': ('explore_look', 1.05, 4, 12),
    'calm': ('maintenance', .8, 5, 14),
    'games': ('game_encourage', .95, 3, 8),
    'cube_play': ('carry', 1.25, 0, 60),
    # Cozmonaute-calibrated opt-in families: eligible only when the session reports
    # them available (see OPT_IN). 'pyramid' and 'gather' are always refused with an
    # explicit reason today (docs/specs/original-engine.md); 'hiking' is a bounded,
    # longer exploration with periodic look-backs.
    'pyramid': ('pyramid', 1.1, 3, 30),
    'gather': ('gather', 1.0, 3, 30),
    'hiking': ('hiking', .9, 8, 40),
}
OPT_IN = ('pyramid', 'gather', 'hiking')
WHEEL_FAMILIES = ('exploration', 'cube_play', *OPT_IN)


class _HalfOpenRandom:
    """Adapt Random-like draws to the chooser's half-open interval."""

    def __init__(self, rng):
        self.rng = rng

    def uniform(self, low, high):
        draw = self.rng.random()
        return min(low + (high - low) * draw, math.nextafter(high, low))


@dataclass
class _ActivityCooldown:
    duration: float
    until: float | None = None


class Freeplay:
    """The fork's FreeplayActivity holds context routes but has no chooser of its own.

    We resolve those routes and let its BehaviorChooser score each eligible family.
    Session durations, cooldowns and strict-priority needs apply at clip boundaries.
    """

    COOLDOWN_BASE_S = 3
    COOLDOWN_RANGE_S = 6
    # On the charger only calm and face-directed families run, each at most
    # once per 60-120 s (Cozmonaute calibration after the 2026-12-18 capture,
    # where targetless families looped every 7-15 s on the charger).
    CHARGER_FAMILIES = frozenset(('calm', 'social'))
    CHARGER_COOLDOWN_BASE_S = 60
    CHARGER_COOLDOWN_RANGE_S = 60

    def __init__(self, clock, rng, needs):
        self.clock, self.rng, self.needs = clock, rng, needs
        self.on_charger = False
        self.activity = FreeplayActivity('cube', 'face', 'both', 'alone', None,
                                        'freeplay', 'Freeplay', 'Scoring')
        self.routes = {
            'alone': {'idle', 'exploration', 'calm', 'hiking'},
            'face': {'idle', 'exploration', 'calm', 'social', 'games', 'hiking'},
            'cube': {'idle', 'exploration', 'calm', 'objects', 'games', 'cube_play', 'pyramid', 'gather',
                     'hiking'},
            'both': set(FAMILIES),
        }
        self._half_open_rng = _HalfOpenRandom(rng)
        self.context = SelectionContext(clock=clock, rng=self._half_open_rng)
        # Cozmonaute-calibrated temporal multipliers and running bonus.
        repetition = {'nodes': [{'x': 0, 'y': .12}, {'x': 45, 'y': 1}]}
        self.scoring = BehaviorChooser('Scoring', [
            {'behaviorID': key, 'scoring': {'flatScore': config[1], 'repetitionPenalty': repetition,
                                           'runningPenalty': {'nodes': [
                                               {'x': 0, 'y': 1}, {'x': config[3], 'y': .1}]}}}
            for key, config in sorted(FAMILIES.items())
        ], score_bonus_for_current=DecayGraph([Node(0, .2), Node(12, 0)]), context=self.context)
        self.priority = BehaviorChooser('StrictPriority', ['calm'], context=self.context)
        self.current = None
        self.started_at = -math.inf
        self.cooldowns = {}
        self.excluded = None

    def cooling_down(self, family):
        state = self.cooldowns.get(family)
        if state is None or state.until is None:
            return False
        if self.clock() < state.until:
            return True
        state.duration = self._half_open_rng.uniform(
            self.COOLDOWN_BASE_S, self.COOLDOWN_BASE_S + self.COOLDOWN_RANGE_S)
        state.until = None
        return False

    def _start_cooldown(self, family):
        # Refresh an expired cooldown before using its duration again.
        self.cooling_down(family)
        state = self.cooldowns.setdefault(family, _ActivityCooldown(self.COOLDOWN_BASE_S))
        duration = state.duration
        if self.on_charger:
            duration = max(duration, self._half_open_rng.uniform(
                self.CHARGER_COOLDOWN_BASE_S, self.CHARGER_COOLDOWN_BASE_S + self.CHARGER_COOLDOWN_RANGE_S))
        state.until = self.clock() + duration

    def end(self, clean=False):
        if self.current is not None:
            self.scoring.stopped(self.current, immediate_penalty=not clean)
            if not clean:
                # A scheduled expression can restart a family during its grace period.
                # The pinned chooser leaves that previous deadline set on immediate stops.
                state = getattr(self.scoring, '_states', {}).get(self.current)
                if state is not None and hasattr(state, 'no_penalty_until'):
                    state.no_penalty_until = -math.inf
            self._start_cooldown(self.current)
            self.current = None

    def backoff(self, family, seconds):
        """Keep ``family`` out of scheduling for at least ``seconds`` (structural refusals)."""
        self.cooling_down(family)
        state = self.cooldowns.setdefault(family, _ActivityCooldown(self.COOLDOWN_BASE_S))
        state.until = max(state.until or -math.inf, self.clock() + seconds)

    def refuse(self, family):
        was_current = self.current == family
        self.end()
        if not was_current:
            self._start_cooldown(family)

    def admitted(self, family):
        if family is not None and self.current != family:
            self.end()
            self.current = family
            self.started_at = self.clock()
            self.scoring.started(family)
            self.excluded = None

    def change_family(self):
        self.excluded = self.current
        self.end()

    def choose(self, face, cube, *, unavailable=(), available=()):
        """Opt-in families (OPT_IN) are eligible only when listed in ``available``."""
        now = self.clock()
        activity = self.activity
        route = ((activity.face_and_cube_activity if cube else activity.face_only_activity) if face
                 else (activity.cube_only_activity if cube else activity.no_face_no_cube_activity))
        eligible = {key for key in sorted(self.routes[route])
                    if key not in unavailable and key != self.excluded and not self.cooling_down(key)
                    and (key not in OPT_IN or key in available)
                    and (not self.on_charger or key in self.CHARGER_FAMILIES)}
        brackets = {need: self.needs.model.bracket(need) for need in NeedId}
        critical = Bracket.CRITICAL in brackets.values()
        if brackets[NeedId.ENERGY] in (Bracket.WARNING, Bracket.CRITICAL):
            eligible.difference_update(WHEEL_FAMILIES)
        winner = self.priority.choose(SelectionContext(
            clock=self.clock, rng=self.rng, runnable=lambda key: critical and key in eligible))
        if self.current is not None and self.on_charger:
            # On the charger a family runs one clip, then rests in its long cooldown.
            eligible.discard(self.current)
            self.end(clean=True)
        if self.current is not None:
            age = now - self.started_at
            _, _, minimum, maximum = FAMILIES[self.current]
            interrupted = self.current not in eligible or (winner is not None and winner != self.current)
            if interrupted or age >= min(maximum, 60):
                eligible.discard(self.current)
                self.end(clean=not interrupted)
            elif age < minimum:
                # Before the can-end duration, keep the eligible running family.
                return self.current
        if winner in eligible:
            return winner
        self.context.runnable = eligible.__contains__
        return self.scoring.choose()


@dataclass
class Event:
    id: int
    kind: str
    situation: str
    rank: int
    expires: float
    key: tuple
    cooldown: float
    wheels: bool = False
    family: str | None = None
    words: dict | None = None
    state: str = 'received'
    ends: float = math.inf
    hold: float = 0
    retry_at: float = -math.inf
    admitted_at: float | None = None
    media_deadline: float | None = None
    received_at: float = 0.0
    # Token of the episode this event is a step of (engine/episodes.py), or None.
    episode: tuple | None = None


# Self-scheduled background expressions: never reserved while a face waits,
# and preempted by a greeting (see Policy.can_preempt).
BACKGROUND_KINDS = ('fallback', 'freeplay', 'boredom_activity', 'boredom_protest', 'sing', 'peekaboo', 'trick')
# Background families a greeting never cuts: the cube game owns the cube and wheels.
FACE_PROOF_FAMILIES = ('cube_play',)


class Policy:
    FALLBACK_RETRY_S = 5
    PLAYBACK_RETRY_S = .5
    CLIFF_MERGE_S = 6
    NEED_REQUEST_COOLDOWN_S = 300
    FEED_REQUEST_COOLDOWN_S = 120
    SING_COOLDOWN_S = 600
    PEEKABOO_COOLDOWN_S = 90
    # A proposed song or peekaboo that was not admitted retries this soon:
    # its long cooldown is committed at admission only (spec section 4).
    PROPOSAL_RETRY_S = 6
    TRICK_COOLDOWN_S = 240            # Cozmonaute calibration
    FIRST_TRICK_S = 90
    # Refusals that cannot clear within seconds: stay out of scheduling this long.
    STRUCTURAL_REFUSALS = (activities.HIGH_PLACEMENT_REFUSAL, activities.GATHER_REFUSAL)
    STRUCTURAL_BACKOFF_S = 300
    LOW_BRACKETS = (Bracket.WARNING, Bracket.CRITICAL)
    # Cozmonaute calibration after the 2026-12-18 groggy loop, not original values.
    GROGGY_CAP = 2
    GROGGY_WINDOW_S = 60
    # A greeting waits for the current clip at most this long, never 35 s.
    FACE_EXPIRY_S = 10
    BORED_AFTER_S = 30

    def __init__(self, clock, rng, journal, *, sparks=None, on_sparks=None, sparks_enabled=True):
        """``sparks``: an activities.Sparks to resume (else a fresh one). ``on_sparks(sparks, change)``
        is called after each earn or spend that changed the balance; ``change`` is e.g. '+1 face' or
        '-10 trick'. The journal stays event-based: Sparks changes go through this callback only."""
        self.clock, self.rng, self.journal = clock, rng, journal
        self.sparks = sparks if sparks is not None else activities.Sparks(sparks_enabled)
        self.sparks.enabled = self.sparks.enabled and sparks_enabled
        self.on_sparks = on_sparks
        self.next_trick = clock() + self.FIRST_TRICK_S
        self.needs = Needs(clock, rng)
        self.variants = Variants(clock, rng)
        flat = DecayGraph([Node(0, 1), Node(1, 1)])
        self.mood = Mood({key: EmotionType(key, flat, flat, clock=clock)
                          for key in ('Happy', 'Confident')}, {}, clock=clock)
        self.freeplay = Freeplay(clock, rng, self.needs)
        self.pending = []
        self.active = None
        self.serial = 0
        self.cooldowns = {}
        self.last_expression = clock()
        self.failures = deque()
        self.shakes = deque()
        self.groggy = 0
        self.groggy_times = deque()       # admissions of groggy aftermaths (GROGGY_WINDOW_S)
        self.on_charger = False
        self.next_hiccup = clock() + 15
        self.next_freeplay = clock() + 4
        self.next_fallback = -math.inf
        self.last_cliff = None
        self.last_interaction = clock()
        # Freeplay earns Sparks once per real interaction, never by itself.
        self.interaction_unrewarded = False
        self.boredom = 0
        self.need_brackets = {}
        self.need_brackets_since = {}
        self.need_requested = {}
        self.next_feed_request = -math.inf
        self.next_sing = clock() + 45
        self.next_peekaboo = clock() + 12
        self.objectives = FistBumpObjectives()

    def _earn(self, kind):
        if self.sparks.earn(kind) and self.on_sparks:
            self.on_sparks(self.sparks, f'+{self.sparks.EARN[kind]} {kind}')

    def _spend(self, action):
        if self.sparks.spend(action):
            if self.on_sparks:
                self.on_sparks(self.sparks, f'-{self.sparks.COST[action]} {action}')
            return True
        return False

    def interacted(self):
        self.last_interaction = self.clock()
        self.interaction_unrewarded = True
        self.boredom = 0
        for event in self.pending[:]:
            if event.kind.startswith('boredom') or event.kind == 'fallback' and event.situation == 'bored':
                self.pending.remove(event)
                self.refuse(event, 'interaction')

    def need_request_valid(self, event):
        need, bracket = event.key[1]
        return self.needs.model.bracket(need) == bracket

    def feeding_needed(self):
        return any(self.needs.model.bracket(need) in self.LOW_BRACKETS
                   for need in (NeedId.ENERGY, NeedId.PLAY))

    def _request_needs(self, face, feed_cube, now):
        for event in self.pending[:]:
            if event.kind == 'needs_request' and not self.need_request_valid(event):
                self.pending.remove(event)
                self.refuse(event, 'bracket_changed')
        for need in NeedId:
            bracket = self.needs.model.bracket(need)
            key = (need, bracket)
            if self.need_brackets.get(need) != bracket:
                self.need_brackets[need] = bracket
                self.need_brackets_since[key] = now
            if bracket not in self.LOW_BRACKETS:
                continue
            if need == NeedId.PLAY and not face:
                continue
            if (self.need_requested.get(key, -math.inf) >= self.need_brackets_since[key]
                    or now < self.need_requested.get(key, -math.inf) + self.NEED_REQUEST_COOLDOWN_S):
                continue
            situation = {
                NeedId.ENERGY: 'needs_energy_severe' if bracket == Bracket.CRITICAL else 'needs_energy_mild',
                NeedId.PLAY: 'face_play',
                NeedId.REPAIR: 'maintenance',
            }[need]
            self.need_requested[key] = now
            self.receive('needs_request', source=key, situation=situation, rank=24)
        if feed_cube and now >= self.next_feed_request and self.feeding_needed():
            self.next_feed_request = now + self.FEED_REQUEST_COOLDOWN_S
            self.receive('feed_request', rank=25)

    def transition(self, event, state, reason=None):
        event.state = state
        self.journal(event, state, reason)

    def receive(self, kind, *, source=None, grade='soft', situation=None, rank=10, wheels=False,
                family=None, words=None, episode=None):
        now = self.clock()
        if kind in ('face', 'cube_moved', 'cube_tap', 'tap', 'pet'):
            self.interacted()
        event, spec = self._create(kind, source, situation, rank, wheels, family, words)
        event.episode = episode
        if kind == 'cliff':
            duplicate = next((queued for queued in self.pending if queued.kind == 'cliff'), None)
            if duplicate is None and self.active and self.active.kind == 'cliff':
                duplicate = self.active
            if duplicate is not None:
                self.transition(event, 'merged', f'cliff_event_{duplicate.id}')
                return event
            if self._merge_recent_cliff(event, now):
                return event
        if kind in ('fist_bump', 'hiccup') and not self._probable(kind, spec):
            self.transition(event, 'refused', 'probability')
            return event
        if kind == 'shake':
            while self.shakes and now - self.shakes[0] > 20:
                self.shakes.popleft()
            self.shakes.append(now)
            severity = max({'soft': 0, 'medium': 1, 'hard': 2}.get(grade, 0), min(len(self.shakes) - 1, 2))
            event.situation = ('robot_shaken', 'robot_dizzy', 'robot_annoyed')[severity]
            if len(self.shakes) >= 3:
                self.groggy = max(self.groggy, severity)
            if len(self.shakes) > 3:
                self.transition(event, 'merged', 'groggy_after_repeated_shakes')
                return event
        if kind == 'landing' and self.groggy:
            groggy = self.recover()
            self.transition(event, 'merged', f'groggy_event_{groggy.id}')
            return event
        if len(self.pending) >= 64:
            lowest = min(self.pending, key=lambda item: (item.rank, item.id))
            if lowest.rank >= event.rank:
                self.refuse(event, 'queue_full')
                return event
            self.pending.remove(lowest)
            self.refuse(lowest, 'displaced_by_higher_rank')
        self.pending.append(event)
        self.transition(event, 'pending')
        return event

    def _create(self, kind, source=None, situation=None, rank=10, wheels=False, family=None, words=None):
        """A new event, journaled as received but not queued."""
        now = self.clock()
        spec = TRIGGERS.get(kind, Trigger(rank, situation or kind))
        self.serial += 1
        # Interruptive reactions must outlive a clip build or a busy media
        # channel; 4 s expired them before they could ever interrupt.
        event = Event(self.serial, kind, situation or spec.situation, spec.rank,
                      now + (10 if spec.rank >= 65 else self.FACE_EXPIRY_S if kind == 'face' else 35),
                      (kind, source), spec.cooldown, wheels, family, words, received_at=now)
        if kind == 'groggy':
            event.hold = self.rng.uniform(1.5, 3)
        self.transition(event, 'received')
        return event, spec

    def _probable(self, kind, spec):
        trigger = ReactionTrigger(kind, spec.situation, objective_triggers=[
            ObjectiveTriggerParams(kind, 0, spec.probability, 1)])
        manager = ReactionTriggerManager([trigger], SelectionContext(clock=self.clock, rng=self.rng))
        manager.objective_achieved(kind)
        return bool(manager.check())

    def _merge_recent_cliff(self, event, now):
        if event.kind == 'cliff' and self.last_cliff is not None:
            cliff_id, admitted_at = self.last_cliff
            if now - admitted_at < self.CLIFF_MERGE_S:
                self.transition(event, 'merged', f'cliff_event_{cliff_id}')
                return True
        return False

    def recover(self):
        """Queue the groggy aftermath, at most GROGGY_CAP times per GROGGY_WINDOW_S.

        Past the cap the aftermath is refused ('groggy_cap'): a loop that keeps
        regenerating grogginess (field failure 2026-12-18) ends in calm instead."""
        severity, self.groggy = self.groggy, 0
        situation = 'robot_groggy_strong' if severity == 2 else 'robot_groggy'
        if self._groggy_capped():
            # Refused before insertion: a capped aftermath never displaces a
            # queued reaction from a full queue.
            event, _ = self._create('groggy', rank=70, situation=situation)
            self.refuse(event, 'groggy_cap')
            return event
        return self.receive('groggy', rank=70, situation=situation)

    def _groggy_capped(self):
        """Admitted aftermaths in the window plus live queued ones reach the cap.

        The counter moves at admission only (see admit), so a refused, merged
        or expired aftermath never uses up the window."""
        now = self.clock()
        while self.groggy_times and now - self.groggy_times[0] > self.GROGGY_WINDOW_S:
            self.groggy_times.popleft()
        queued = sum(1 for event in self.pending if event.kind == 'groggy' and now < event.expires)
        return len(self.groggy_times) + queued >= self.GROGGY_CAP

    def outcome(self, success, *, objective=None, token=None, achieved_at=None, carrying=False,
                unsafe=False, partner=True):
        """A finished attempt. Only a typed success objective may offer a fist bump.

        ``objective`` is one of episodes.FIST_BUMP_OBJECTIVES with a unique
        ``token``; an untyped success (exploration, generic controller) offers
        nothing. Duplicates, stale successes, a carried load, an unsafe posture
        or an absent partner are refused with a journaled reason."""
        now = self.clock()
        if success:
            if objective is None:
                return None
            reason = self.objectives.check(objective, token, now if achieved_at is None else achieved_at, now,
                                           carrying=carrying, unsafe=unsafe, partner=partner)
            if reason:
                event, _ = self._create('fist_bump')
                self.transition(event, 'refused', reason)
                return event
            event = self.receive('fist_bump', words={'objective': objective, 'objective_token': token,
                                                    'achieved_at': now if achieved_at is None else achieved_at})
            if event.state == 'pending':
                # Burn the objective token only for an offer actually queued.
                self.objectives.record(objective, token, now)
            return event
        while self.failures and now - self.failures[0] > 300:
            self.failures.popleft()
        self.failures.append(now)
        if len(self.failures) in (2, 4):
            self.receive('frustration', rank=35,
                         situation='frustrated' if len(self.failures) == 2 else 'frustrated_strong')
            if len(self.failures) == 4:
                self.failures.clear()

    def advance(self):
        now = self.clock()
        if self.active and now >= self.active.ends:
            self.finish()
        for event in self.pending[:]:
            if now >= event.expires:
                self.pending.remove(event)
                reason = ('lower_rank_while_busy' if self.active and not self.can_interrupt(event)
                          else 'expired')
                self.transition(event, 'expired', reason)

    def can_interrupt(self, event):
        return event.rank >= 65 and (self.active is None or event.rank > self.active.rank)

    def can_preempt(self, event):
        """``can_interrupt``, plus a greeting cutting a background clip.

        A face never waits behind freeplay, fallback, boredom, song, peekaboo
        or trick (admission within 2 s, field 2026-12-18). It still waits for
        urgent reactions and the cube game; game, docking, safety and Stop
        owners are checked by the caller and never yield to it."""
        if self.can_interrupt(event):
            return True
        active = self.active
        return (event.kind == 'face' and active is not None and active.kind in BACKGROUND_KINDS
                and active.family not in FACE_PROOF_FAMILIES)

    def set_charger(self, on_charger):
        self.on_charger = self.freeplay.on_charger = bool(on_charger)

    def social_resting(self):
        """On the charger, a face-directed expression just ran or is cooling down."""
        return self.freeplay.current == 'social' or self.freeplay.cooling_down('social')

    def charger_eligible(self, event):
        """Whether ``event`` may still start on the charger (calm mode).

        Reactions are always eligible. Of the background expressions only
        peekaboo (outside the social cooldown) and the charger freeplay
        families, outside their own cooldown, remain."""
        if event.kind not in BACKGROUND_KINDS:
            return True
        if event.kind == 'peekaboo':
            return not self.social_resting()
        return (event.kind == 'freeplay' and event.family in self.freeplay.CHARGER_FAMILIES
                and event.situation != 'look_for_cube' and not self.freeplay.cooling_down(event.family))

    def charger_refusal(self, event):
        return 'charger_social_rest' if event.kind == 'peekaboo' else 'on_charger'

    def retarget(self, event, situation, reason):
        """Change what a reserved event will play, with the reason journaled."""
        event.situation = situation
        self.transition(event, event.state, reason)

    def face_waiting(self):
        return any(event.kind == 'face' for event in self.pending)

    def drop(self, kind, reason):
        """Refuse every pending event of ``kind`` now, with an explicit reason."""
        for event in [event for event in self.pending if event.kind == kind]:
            self.pending.remove(event)
            self.refuse(event, reason)

    def reserve(self, *, wheels, busy=False, ready=lambda event: True):
        self.advance()
        now = self.clock()
        face_waiting = self.face_waiting()
        for event in sorted(self.pending, key=lambda item: (-item.rank, item.id)):
            if self._merge_recent_cliff(event, now):
                self.pending.remove(event)
                continue
            reason = None
            if event.wheels and not wheels:
                reason = 'wheels_disabled'
            elif now < self.cooldowns.get(event.key, -math.inf):
                reason = 'cooldown'
            if reason:
                self.pending.remove(event)
                self.refuse(event, reason)
            elif self.on_charger and not self.charger_eligible(event):
                # Queued before docking: calm mode applies to the queue too.
                # No family penalty: the family did not fail, the robot docked.
                self.pending.remove(event)
                self.transition(event, 'refused', self.charger_refusal(event))
            elif face_waiting and event.kind in BACKGROUND_KINDS:
                # The greeting outranks freeplay: never hand the channel to a
                # background expression while it waits (field 2026-12-18).
                continue
            elif (now >= event.retry_at
                  and (not busy and self.active is None or self.can_preempt(event)) and ready(event)):
                self.pending.remove(event)
                self.transition(event, 'reserved')
                return event
        return None

    def requeue(self, event, reason):
        if self.clock() >= event.expires:
            self.transition(event, 'expired', reason)
        elif len(self.pending) >= 64:
            self.refuse(event, 'queue_full')
        else:
            event.retry_at = self.clock() + self.PLAYBACK_RETRY_S
            self.pending.append(event)
            self.transition(event, 'pending', reason)

    def admit(self, event, ends, member=None, *, media_grace=None):
        self.finish('interrupted_by_' + event.kind)
        now = self.clock()
        if event.cooldown:
            self.cooldowns[event.key] = now + event.cooldown
        self.variants.admit(member)
        self.last_expression = now
        self.active = event
        if event.kind == 'cliff':
            self.last_cliff = event.id, now
        if event.kind == 'groggy':
            self.groggy_times.append(now)
        event.ends = ends
        event.admitted_at = now
        # Long proposal cooldowns commit at admission only (spec section 4).
        if event.kind == 'peekaboo':
            self.next_peekaboo = max(self.next_peekaboo, now + self.PEEKABOO_COOLDOWN_S)
        elif event.kind == 'sing':
            self.next_sing = max(self.next_sing, now + self.SING_COOLDOWN_S)
        event.media_deadline = max(now, ends) + media_grace if media_grace is not None else None
        # Sparks move at admission only: never on reservation, refusal or expiry.
        if event.kind == 'trick':
            self._spend('trick')
        elif event.family and event.kind in ('freeplay', 'boredom_activity'):
            # A self-sustaining loop must not inflate the economy (92 -> 100
            # in two idle minutes on 2026-12-18): credit only after interaction.
            if self.interaction_unrewarded:
                self.interaction_unrewarded = False
                self._earn('freeplay')
        elif event.kind == 'face':
            self._earn('face')
        elif event.kind == 'cube_moved':
            self._earn('cube')
        if event.family:
            self.freeplay.admitted(event.family)
        else:
            if event.kind == 'frustration':
                self.freeplay.change_family()
            self.freeplay.end()
        if event.situation == 'bored' and self.clock() - self.last_interaction >= 30:
            self.boredom = max(1, self.boredom)
        if event.kind == 'boredom_activity':
            self.boredom = 2
        if event.kind == 'boredom_protest':
            self.boredom = 3
        latency = f'latency_ms={round((now - event.received_at) * 1000)}' if event.kind == 'face' else None
        self.transition(event, 'admitted', latency)

    def refuse(self, event, reason):
        self.transition(event, 'refused', reason)
        if event.kind == 'fallback':
            self.next_fallback = self.clock() + self.FALLBACK_RETRY_S
        if event.family:
            self.freeplay.refuse(event.family)
            if reason in self.STRUCTURAL_REFUSALS:
                self.freeplay.backoff(event.family, self.STRUCTURAL_BACKOFF_S)

    def finish(self, reason=None):
        if self.active is not None:
            event, self.active = self.active, None
            self.transition(event, 'interrupted' if reason else 'done', reason)
            if reason:
                self.freeplay.end()
            self.last_expression = self.clock()
            if not event.family:
                self.next_freeplay = self.clock()

    def cancel(self, reason):
        self.finish(reason)
        for event in self.pending:
            self.refuse(event, reason)
        self.pending.clear()
        self.freeplay.end()

    def background(self, face, cube, *, unavailable=(), cube_game=None, feed_cube=False,
                   exploration_wheels=True, localized_cubes=0, hiking=False, on_charger=False,
                   cube_seen_fresh=True, face_stable=True):
        """``localized_cubes``: distinct cubes localized within the freshness window (pyramid
        needs 3, gather 2); ``hiking``: exploration is allowed. The defaults keep both opt-in
        families out of scheduling, so callers that do not report them are unchanged.

        ``on_charger``: calm mode, only calm/face families with long cooldowns and
        no self-started background expressions (boredom still counts).
        ``cube_seen_fresh``: the camera saw a cube recently; otherwise the objects
        family looks for one instead of inspecting nothing.
        ``face_stable``: a stable face track exists (peekaboo admission evidence)."""
        now = self.clock()
        self.set_charger(on_charger)
        if self.active:
            return
        self._request_needs(face, feed_cube, now)
        # A waiting reaction (needs, cube moved) must not silence freeplay for
        # its whole 35 s expiry; an already queued background event or a
        # waiting greeting does (the face outranks freeplay).
        if any(event.kind in BACKGROUND_KINDS for event in self.pending) or self.face_waiting():
            return
        ignored = now - self.last_interaction
        if on_charger:
            # Boredom measures missing interaction, not missing activity.
            if self.boredom == 0 and not face and ignored >= self.BORED_AFTER_S:
                self.boredom = 1
            self._charger_background(face and face_stable, cube, now, unavailable, cube_seen_fresh)
            return
        if self.boredom == 1 and ignored >= 60 and now >= self.next_freeplay:
            family = 'cube_play' if cube_game else 'exploration'
            if (family not in unavailable and (cube_game or exploration_wheels)
                    and self.needs.model.bracket(NeedId.ENERGY) not in self.LOW_BRACKETS
                    and not self.freeplay.cooling_down(family)):
                self._schedule_family(family, cube_game, kind='boredom_activity')
                return
        if self.boredom in (1, 2) and ignored >= 120 and now >= self.next_fallback:
            self.next_fallback = now + 30
            self.receive('boredom_protest', situation='bored_protest')
            return
        if self.boredom == 0 and not face and ignored >= self.BORED_AFTER_S and now >= self.next_fallback:
            self.receive('fallback', situation='bored')
            self.next_freeplay = now + 4
            return
        # A refused fallback retries in 5 s; freeplay fills the gap instead
        # of leaving a silent robot meanwhile.
        if now >= self.next_hiccup:
            self.next_hiccup = now + 15
            if self.receive('hiccup').state == 'pending':
                return
        if now >= self.next_freeplay:
            self.next_freeplay = now + self.rng.uniform(2, 4)
            if face and face_stable and now >= self.next_peekaboo:
                self.next_peekaboo = now + self.PROPOSAL_RETRY_S
                self.receive('peekaboo', family='social')
                return
            if now >= self.next_sing:
                self.next_sing = now + self.PROPOSAL_RETRY_S
                self.receive('sing', family='idle')
                return
            if now >= self.next_trick and self.sparks.can_spend('trick') and not self.freeplay.cooling_down('idle'):
                self.next_trick = now + self.TRICK_COOLDOWN_S
                self.receive('trick', situation='fun', family='idle')
                return
            unavailable = set(unavailable)
            if cube_game is None:
                unavailable.add('cube_play')
            available = {name for name, ok in (('pyramid', localized_cubes >= 3),
                                               ('gather', localized_cubes >= 2),
                                               ('hiking', hiking)) if ok}
            family = self.freeplay.choose(face, cube, unavailable=unavailable, available=available)
            if family:
                self._schedule_family(family, cube_game, cube_seen_fresh=cube_seen_fresh)
                return
            # Every family cooling down or excluded: retry in 1 s, not
            # after a full cadence of silence.
            self.next_freeplay = now + 1
        # The fallback keeps its own admission and retry timing.
        if now - self.last_expression >= (20 if face else 30) and now >= self.next_fallback:
            self.receive('fallback', situation='social_glance' if face else 'bored')
            self.next_freeplay = now + 4

    def _charger_background(self, face, cube, now, unavailable, cube_seen_fresh):
        """Calm on the charger: hiccups, face play and rare calm/social families only.

        No anti-silence fallback, song, trick or boredom expression: a quiet
        charging robot is the intended state, not a silence to fill."""
        if now >= self.next_hiccup:
            self.next_hiccup = now + 15
            if self.receive('hiccup').state == 'pending':
                return
        if now < self.next_freeplay:
            return
        self.next_freeplay = now + self.rng.uniform(2, 4)
        if face and now >= self.next_peekaboo and not self.social_resting():
            self.next_peekaboo = now + self.PROPOSAL_RETRY_S
            self.receive('peekaboo', family='social')
            return
        family = self.freeplay.choose(face, cube, unavailable=set(unavailable) | {'cube_play'})
        if family:
            self._schedule_family(family, None, cube_seen_fresh=cube_seen_fresh)

    def _schedule_family(self, family, cube_game, kind='freeplay', cube_seen_fresh=True):
        situation = cube_game if family == 'cube_play' else FAMILIES[family][0]
        if family == 'objects' and not cube_seen_fresh:
            # Never inspect a cube the camera has not seen recently: look for it.
            situation = 'look_for_cube'
        self.receive(kind, situation=situation, family=family, wheels=family in WHEEL_FAMILIES)
