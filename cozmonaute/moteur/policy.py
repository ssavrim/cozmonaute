"""Original-mode scheduling. All playback is acknowledged by the caller."""

import math
from collections import deque
from dataclasses import dataclass

from pycozmo.activity import BehaviorChooser, FreeplayActivity, SelectionContext
from pycozmo.behavior import ObjectiveTriggerParams, ReactionTrigger, ReactionTriggerManager
from pycozmo.emotions import DecayGraph, EmotionType, Mood, Node
from pycozmo.needs import Bracket, NeedId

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
    'landing': Trigger(70, 'put_down'),
    'cube_moved': Trigger(45, 'cube', 8),
    'face': Trigger(40, 'face', 45),
    'fist_bump': Trigger(30, 'face_play', 45, .35),
    'hiccup': Trigger(20, 'startle', 60, .15),
}

# Family -> (existing reaction, flat score, minimum, maximum).
FAMILIES = {
    'social': ('social_glance', 1.2, 3, 9),
    'idle': ('fun', 1.0, 3, 8),
    'objects': ('cube_inspect', 1.15, 3, 10),
    'exploration': ('explore_look', 1.05, 4, 12),
    'calm': ('maintenance', .8, 5, 14),
    'games': ('game_encourage', .95, 3, 8),
}


class Freeplay:
    """The fork's FreeplayActivity holds context routes but has no chooser of its own.

    We resolve those routes and let its BehaviorChooser score each eligible family.
    Session durations, cooldowns and strict-priority needs apply at clip boundaries.
    """

    def __init__(self, clock, rng, needs):
        self.clock, self.rng, self.needs = clock, rng, needs
        self.activity = FreeplayActivity('cube', 'face', 'both', 'alone', None,
                                        'freeplay', 'Freeplay', 'Scoring')
        self.routes = {
            'alone': {'idle', 'exploration', 'calm'},
            'face': {'idle', 'exploration', 'calm', 'social', 'games'},
            'cube': {'idle', 'exploration', 'calm', 'objects', 'games'},
            'both': set(FAMILIES),
        }
        self.context = SelectionContext(clock=clock, rng=rng)
        repetition = {'nodes': [{'x': 0, 'y': .12}, {'x': 45, 'y': 1}]}
        self.scoring = BehaviorChooser('Scoring', [
            {'behaviorID': key, 'scoring': {'flatScore': config[1], 'repetitionPenalty': repetition,
                                           'runningPenalty': {'nodes': [
                                               {'x': 0, 'y': 1}, {'x': config[3], 'y': .1}]}}}
            for key, config in FAMILIES.items()
        ], score_bonus_for_current=DecayGraph([Node(0, .2), Node(12, 0)]), context=self.context)
        self.priority = BehaviorChooser('StrictPriority', ['calm'], context=self.context)
        self.current = None
        self.started_at = -math.inf
        self.cooldowns = {}
        self.excluded = None

    def end(self):
        if self.current is not None:
            self.scoring.stopped(self.current)
            self.cooldowns[self.current] = self.clock() + self.rng.uniform(3, 9)
            self.current = None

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

    def choose(self, face, cube, *, unavailable=()):
        now = self.clock()
        activity = self.activity
        route = ((activity.face_and_cube_activity if cube else activity.face_only_activity) if face
                 else (activity.cube_only_activity if cube else activity.no_face_no_cube_activity))
        eligible = {key for key in self.routes[route] if key not in unavailable and key != self.excluded
                    and self.cooldowns.get(key, -math.inf) <= now}
        brackets = {need: self.needs.model.bracket(need) for need in NeedId}
        critical = Bracket.CRITICAL in brackets.values()
        if brackets[NeedId.ENERGY] in (Bracket.WARNING, Bracket.CRITICAL):
            eligible.discard('exploration')
        winner = self.priority.choose(SelectionContext(
            clock=self.clock, rng=self.rng, runnable=lambda key: critical and key in eligible))
        if self.current is not None:
            age = now - self.started_at
            _, _, minimum, maximum = FAMILIES[self.current]
            if (self.current not in eligible or age >= min(maximum, 60)
                    or winner is not None and winner != self.current):
                self.end()
            elif age < minimum:
                return self.current
        if winner is not None:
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


class Policy:
    FALLBACK_RETRY_S = 5
    PLAYBACK_RETRY_S = .5
    CLIFF_MERGE_S = 6

    def __init__(self, clock, rng, journal):
        self.clock, self.rng, self.journal = clock, rng, journal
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
        self.next_hiccup = clock() + 15
        self.next_freeplay = clock() + 4
        self.next_fallback = -math.inf
        self.last_cliff = None

    def transition(self, event, state, reason=None):
        event.state = state
        self.journal(event, state, reason)

    def receive(self, kind, *, source=None, grade='soft', situation=None, rank=10, wheels=False,
                family=None, words=None):
        now = self.clock()
        spec = TRIGGERS.get(kind, Trigger(rank, situation or kind))
        self.serial += 1
        event = Event(self.serial, kind, situation or spec.situation, spec.rank,
                      now + (4 if spec.rank >= 65 else 35), (kind, source), spec.cooldown,
                      wheels, family, words)
        if kind == 'groggy':
            event.hold = self.rng.uniform(1.5, 3)
        self.transition(event, 'received')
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
        severity, self.groggy = self.groggy, 0
        return self.receive('groggy', rank=70, situation='robot_groggy_strong' if severity == 2 else 'robot_groggy')

    def outcome(self, success):
        now = self.clock()
        if success:
            self.receive('fist_bump')
            return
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

    def reserve(self, *, wheels, busy=False, ready=lambda event: True):
        self.advance()
        now = self.clock()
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
            elif (now >= event.retry_at
                  and (not busy and self.active is None or self.can_interrupt(event)) and ready(event)):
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

    def admit(self, event, ends, member=None):
        self.finish('interrupted_by_' + event.kind)
        now = self.clock()
        if event.cooldown:
            self.cooldowns[event.key] = now + event.cooldown
        self.variants.admit(member)
        self.last_expression = now
        self.active = event
        if event.kind == 'cliff':
            self.last_cliff = event.id, now
        event.ends = ends
        if event.family:
            self.freeplay.admitted(event.family)
        else:
            if event.kind == 'frustration':
                self.freeplay.change_family()
            self.freeplay.end()
        self.transition(event, 'admitted')

    def refuse(self, event, reason):
        self.transition(event, 'refused', reason)
        if event.kind == 'fallback':
            self.next_fallback = self.clock() + self.FALLBACK_RETRY_S
        if event.family:
            self.freeplay.end()
            self.freeplay.cooldowns[event.family] = self.clock() + self.rng.uniform(3, 9)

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

    def background(self, face, cube, *, unavailable=()):
        now = self.clock()
        if self.active:
            return
        if now - self.last_expression >= (20 if face else 30):
            if now >= self.next_fallback and not any(event.kind == 'fallback' for event in self.pending):
                self.receive('fallback', situation='social_glance' if face else 'bored')
                self.next_freeplay = now + 4
            return
        if self.pending:
            return
        if now >= self.next_hiccup:
            self.next_hiccup = now + 15
            if self.receive('hiccup').state == 'pending':
                return
        if now >= self.next_freeplay:
            self.next_freeplay = now + self.rng.uniform(3, 6)
            family = self.freeplay.choose(face, cube, unavailable=unavailable)
            if family:
                self.receive('freeplay', situation=FAMILIES[family][0], family=family,
                             wheels=family == 'exploration')
