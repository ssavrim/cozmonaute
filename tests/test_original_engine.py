"""Synthetic policy and session checks for the original engine."""

import ast
import math
import random
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from pycozmo.anim import AnimationGroupMember
from pycozmo.emotions import DecayGraph, Node
from pycozmo.needs import Bracket, NeedId

from cozmonaute.engine.policy import FAMILIES, Freeplay, Policy, TRIGGERS
from cozmonaute.protection import Refusal
from cozmonaute.reactions import TriggerLibrary
from cozmonaute.reaction_ledger import Pending
from cozmonaute.robot import RobotSession
from support.robot import FakeRobot, place


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.journal = []
        self.policy = Policy(lambda: self.now, random.Random(4),
                             lambda e, state, reason: self.journal.append((e.id, state, reason)))

    def trace(self, event):
        return [(state, reason) for ident, state, reason in self.journal if ident == event.id]

    def test_boredom_escalates_and_interaction_resets_it(self):
        p = self.policy
        p.next_hiccup = math.inf
        self.now = 30
        p.background(False, False)
        self.run_event(p.pending[0])
        self.assertEqual(p.boredom, 1)
        self.now = 60
        p.background(False, True, cube_game='carry')
        event = p.pending[0]
        self.assertEqual((event.kind, event.family, event.situation, event.wheels),
                         ('boredom_activity', 'cube_play', 'carry', True))
        self.run_event(event)
        self.assertEqual(p.boredom, 2)
        self.now = 120
        p.background(False, False)
        self.assertEqual(p.pending[0].situation, 'bored_protest')
        self.run_event(p.pending[0])
        self.assertEqual(p.boredom, 3)
        p.receive('cube_moved', source=5)
        self.assertEqual(p.boredom, 0)
        self.assertEqual(p.last_interaction, self.now)

    def test_need_requests_follow_brackets_and_play_needs_face(self):
        p = self.policy
        levels = p.needs.model.levels
        levels.update({NeedId.ENERGY: 35, NeedId.PLAY: 30, NeedId.REPAIR: 10})
        p.background(False, True, feed_cube=True)
        self.assertEqual({e.situation for e in p.pending}, {'needs_energy_mild', 'maintenance', 'feed_request'})
        mild = next(e for e in p.pending if e.situation == 'needs_energy_mild')
        levels[NeedId.ENERGY] = 10
        self.now = 1
        p.background(True, True, feed_cube=True)
        self.assertIn(('refused', 'bracket_changed'), self.trace(mild))
        self.assertEqual({e.situation for e in p.pending},
                         {'needs_energy_severe', 'face_play', 'maintenance', 'feed_request'})
        for event in p.pending[:]:
            p.pending.remove(event)
        p.background(True, True, feed_cube=True)
        self.assertFalse(any(e.kind in ('needs_request', 'feed_request') for e in p.pending))

    def test_idle_peekaboo_and_song_schedule_and_song_has_no_motor_tracks(self):
        from cozmonaute.reactions import REACTIONS
        from cozmonaute.sequence_catalog import SequenceCatalog

        p = self.policy
        p.next_hiccup = math.inf
        self.now = 12
        p.background(True, False)
        self.assertEqual(p.pending[0].kind, 'peekaboo')
        self.run_event(p.pending[0])
        self.assertEqual(p.next_peekaboo, 102)
        self.now = p.last_expression = 45
        p.interacted()
        p.background(False, False)
        self.assertEqual(p.pending[0].kind, 'sing')
        self.assertLess(p.next_sing, 645)
        self.run_event(p.pending[0])
        self.assertEqual(p.next_sing, 645)
        song = SequenceCatalog().sequence(REACTIONS['sing'].fallback)
        self.assertEqual(set(song['tracks']), {'face', 'sound'})

    def run_event(self, event, duration=1):
        p = self.policy
        self.assertIs(p.reserve(wheels=True), event)
        p.admit(event, self.now + duration)
        self.now += duration
        p.advance()

    def test_rank_and_preemption(self):
        p = self.policy
        self.assertEqual([item.rank for item in TRIGGERS.values()], [100, 95, 90, 85, 80, 75, 70, 45, 40, 35, 30, 20])
        current = p.receive('freeplay', situation='fun', family='idle')
        self.assertIs(p.reserve(wheels=True), current)
        p.admit(current, 120)
        cube = p.receive('cube_moved', source=1)
        self.assertIsNone(p.reserve(wheels=True))
        self.assertEqual(cube.state, 'pending')
        lower = p.receive('lower', rank=64)
        threshold = p.receive('threshold', rank=65)
        fall = p.receive('fall')
        self.assertIs(p.reserve(wheels=True), fall)
        p.admit(fall, 2)
        self.assertEqual(self.trace(current)[-1], ('interrupted', 'interrupted_by_fall'))
        self.assertIsNone(p.reserve(wheels=True))
        self.now = 2
        self.run_event(threshold)
        self.run_event(lower)
        self.run_event(cube)

    def test_contact_ranks_and_shared_situation_cooldowns(self):
        for kind, cooldown, next_situation in (('orientation', 10, 'on_left'),
                                                ('impact', 5, 'robot_stunned'),
                                                ('pet', 8, 'touch_annoyed')):
            with self.subTest(kind=kind):
                self.setUp()
                p = self.policy
                freeplay = p.receive('freeplay', situation='fun', family='idle')
                p.admit(p.reserve(wheels=False), 30)
                event = p.receive(kind)
                if kind == 'pet':
                    self.assertIsNone(p.reserve(wheels=False))
                    p.finish()
                self.assertIs(p.reserve(wheels=False), event)
                p.admit(event, 1)
                if kind != 'pet':
                    self.assertEqual(self.trace(freeplay)[-1], ('interrupted', 'interrupted_by_' + kind))
                self.now = cooldown - .1
                repeat = p.receive(kind, situation=next_situation)
                self.assertIsNone(p.reserve(wheels=False))
                self.assertEqual(self.trace(repeat)[-1], ('refused', 'cooldown'))
                self.now = cooldown
                eligible = p.receive(kind, situation=next_situation)
                self.assertIs(p.reserve(wheels=False), eligible)

    def test_every_event_has_trace_through_merge_overflow_and_expiry(self):
        p = self.policy
        face = p.receive('face')
        self.run_event(face)
        self.assertEqual([state for state, _ in self.trace(face)],
                         ['received', 'pending', 'reserved', 'admitted', 'done'])
        p.groggy = 2
        landing = p.receive('landing')
        self.assertEqual(self.trace(landing)[-1], ('merged', f'groggy_event_{landing.id + 1}'))
        events = [p.receive('extra') for _ in range(66)]
        active = p.reserve(wheels=True)
        p.admit(active, self.now + 100)
        self.now += 36
        p.advance()
        p.cancel('stop')
        for event in [landing, active, *events]:
            self.assertIn(event.state, ('merged', 'interrupted', 'refused', 'expired'))
        self.assertIn(('expired', 'lower_rank_while_busy'), self.trace(events[0]))
        self.assertIn(('refused', 'queue_full'), self.trace(events[-1]))

    def test_cooldown_only_at_admission_and_per_cube(self):
        p = self.policy
        one = p.receive('cube_moved', source=1)
        self.assertIs(p.reserve(wheels=True), one)
        member = AnimationGroupMember('clip', 1, 60, 'Default')
        self.assertIs(p.variants.choose([member], 'Default', 0), member)
        p.refuse(one, 'motion_gate:cliff')
        self.assertEqual(p.cooldowns, {})
        self.assertEqual(p.variants.cooldowns, {})
        self.run_event(p.receive('cube_moved', source=1))
        repeat = p.receive('cube_moved', source=1)
        self.run_event(p.receive('cube_moved', source=2))
        self.assertEqual(self.trace(repeat)[-1], ('refused', 'cooldown'))
        self.run_event(p.receive('face'))
        repeat_face = p.receive('face')
        self.assertIsNone(p.reserve(wheels=True))
        self.assertEqual(self.trace(repeat_face)[-1], ('refused', 'cooldown'))
        self.now += 45
        self.run_event(p.receive('face'))

    def test_shake_grades_cooldown_and_groggy(self):
        p = self.policy
        for situation in ('robot_shaken', 'robot_dizzy', 'robot_annoyed'):
            event = p.receive('shake')
            self.assertEqual(event.situation, situation)
            self.run_event(event, 1.5)
        extra = p.receive('shake')
        self.assertEqual(self.trace(extra)[-1], ('merged', 'groggy_after_repeated_shakes'))
        landing = p.receive('landing')
        self.assertEqual(landing.state, 'merged')
        groggy = p.reserve(wheels=True)
        self.assertEqual(groggy.situation, 'robot_groggy_strong')
        self.assertGreaterEqual(groggy.hold, 1.5)
        self.assertLessEqual(groggy.hold, 3)

    def test_groggy_aftermath_is_capped_per_window(self):
        p = self.policy
        # A refused aftermath does not use up the window: the counter moves at admission.
        self.now = 0
        p.groggy = 2
        lost = p.recover()
        p.pending.remove(lost)
        p.refuse(lost, 'motion_gate:stop_latched')
        events = []
        for at in (1, 10, 20):
            self.now = at
            p.groggy = 2
            events.append(p.recover())
            if events[-1].state == 'pending':
                self.run_event(events[-1])
        self.assertEqual([e.state for e in events], ['done', 'done', 'refused'])
        self.assertEqual(self.trace(events[2])[-1], ('refused', 'groggy_cap'))
        self.assertEqual(p.groggy, 0)
        self.now = 62
        p.groggy = 1
        self.assertEqual(p.recover().state, 'pending')
        # One queued and one admitted already fill the window.
        p.groggy = 1
        self.assertEqual(p.recover().state, 'refused')

    def test_capped_groggy_is_refused_before_a_full_queue_evicts(self):
        p = self.policy
        for at in (0, 5):
            self.now = at
            p.groggy = 2
            self.run_event(p.recover())
        queued = [p.receive('freeplay', source=i, situation='fun') for i in range(64)]
        self.assertEqual(len(p.pending), 64)
        p.groggy = 2
        capped = p.recover()
        self.assertEqual(self.trace(capped), [('received', None), ('refused', 'groggy_cap')])
        self.assertEqual(p.pending, queued)
        self.assertTrue(all(event.state == 'pending' for event in queued))
        self.assertEqual(len(p.groggy_times), 2)

    def test_charger_mode_is_calm_with_long_cooldowns_and_no_targetless_loop(self):
        """Field 2026-12-18: maintenance/cube_inspect/game_encourage/fun every 7-15 s on the charger."""
        p = self.policy
        admitted = []
        for tick in range(0, 2400):
            self.now = tick / 10
            p.advance()
            p.background(False, True, feed_cube=True, on_charger=True)
            event = p.reserve(wheels=True)
            if event is not None:
                admitted.append((self.now, event.kind, event.family))
                p.admit(event, self.now + 2)
        families = [(at, family) for at, kind, family in admitted if family]
        self.assertTrue(families)
        self.assertEqual({family for _, family in families}, {'calm'})
        self.assertFalse([kind for _, kind, _ in admitted if kind in ('fallback', 'sing', 'trick',
                                                                     'boredom_protest', 'boredom_activity')])
        starts = [at for at, _ in families]
        self.assertTrue(all(b - a >= 60 for a, b in zip(starts, starts[1:])), starts)
        self.assertEqual(p.sparks.balance, 0)
        # Boredom still measures the missing interaction.
        self.assertEqual(p.boredom, 1)
        self.assertFalse(p.freeplay.CHARGER_FAMILIES & {'objects', 'games', 'idle'})

    def test_freeplay_earns_sparks_only_after_real_interaction(self):
        p = self.policy
        for at in (0, 10):
            self.now = at
            self.run_event(p.receive('freeplay', situation='fun', family='idle'))
        self.assertEqual(p.sparks.balance, 0)
        p.receive('pet')
        p.pending.clear()
        self.run_event(p.receive('freeplay', situation='fun', family='idle'))
        self.run_event(p.receive('freeplay', situation='maintenance', family='calm'))
        self.assertEqual(p.sparks.balance, 1)

    def test_objects_family_inspects_only_a_fresh_cube(self):
        p = self.policy
        for fresh, situation in ((False, 'look_for_cube'), (True, 'cube_inspect')):
            p.pending.clear()
            p._schedule_family('objects', None, cube_seen_fresh=fresh)
            self.assertEqual(p.pending[0].situation, situation)

    def test_scored_chooser_is_what_background_freeplay_uses(self):
        p = self.policy
        p.next_hiccup = math.inf
        p.next_freeplay = 0
        p.next_sing = p.next_trick = math.inf
        scoring = p.freeplay.scoring
        original = type(scoring).choose
        calls = []

        def choose(chooser, *args):
            result = original(chooser, *args)
            calls.append((chooser, result))
            return result

        with patch.object(type(scoring), 'choose', autospec=True, side_effect=choose):
            p.background(False, False)
        # Strict priority first (needs are fine: nothing), then the scored chooser decides.
        self.assertEqual([chooser for chooser, _ in calls], [p.freeplay.priority, scoring])
        self.assertEqual((p.pending[-1].kind, p.pending[-1].family), ('freeplay', calls[-1][1]))

    def test_probabilistic_triggers(self):
        p = self.policy
        for kind in ('fist_bump', 'hiccup'):
            states = {p.receive(kind).state for _ in range(20)}
            self.assertEqual(states, {'pending', 'refused'})

    def test_freeplay_scoring_repetition_needs_and_cap(self):
        freeplay = self.policy.freeplay
        self.assertEqual(freeplay.choose(True, False, unavailable=('exploration',)), 'social')
        freeplay.admitted('social')
        self.now += 1
        self.assertEqual(freeplay.choose(True, False), 'social')
        freeplay.end()
        self.assertEqual(freeplay.scoring._score(sorted(FAMILIES).index('social')),
                         FAMILIES['social'][1] * .12)
        self.assertNotEqual(freeplay.choose(True, False), 'social')
        self.policy.needs.model.levels[NeedId.ENERGY] = 0
        self.assertEqual(freeplay.choose(True, False), 'calm')
        self.policy.needs.feed()
        self.now += 10
        freeplay.admitted('idle')
        self.now += 60
        with patch.dict(FAMILIES, idle=('fun', 1, 80, 120)):
            self.assertIsNone(freeplay.choose(False, False, unavailable=('calm', 'exploration')))
            self.assertIsNone(freeplay.current)

    def test_freeplay_half_open_noise_and_sorted_ties(self):
        rng = Mock(spec=random.Random)
        rng.random.return_value = 1.0
        with patch.dict(FAMILIES, idle=('fun', .5, 3, 8),
                        exploration=('explore_look', .5, 4, 12),
                        calm=('maintenance', 0, 5, 14)):
            freeplay = Freeplay(lambda: self.now, rng, self.policy.needs)
            self.assertEqual(freeplay.choose(False, False), 'exploration')
        self.assertEqual(rng.random.call_count, 2)
        self.assertEqual(freeplay.context.rng.uniform(0, .1), math.nextafter(.1, 0))
        rng.random.return_value = 0
        self.assertEqual(freeplay.context.rng.uniform(0, .1), 0)

    def test_freeplay_running_bonus_and_floor_after_minimum(self):
        rng = Mock(spec=random.Random)
        rng.random.return_value = 0
        freeplay = Freeplay(lambda: self.now, rng, self.policy.needs)
        freeplay.admitted('idle')
        self.now = 3
        self.assertEqual(freeplay.choose(False, False, unavailable=('exploration',)), 'idle')
        scores = dict(freeplay.scoring._final_scores())
        self.assertAlmostEqual(scores['idle'], (1 - .9 * 3 / 8) + .2 * (1 - 3 / 12) + .1)
        # The shipped graph is nonnegative, so exercise the floor with a synthetic graph.
        freeplay.scoring.score_bonus_for_current = DecayGraph([Node(0, -2)])
        self.assertEqual(freeplay.choose(False, False, unavailable=('exploration',)), 'calm')
        self.assertEqual(dict(freeplay.scoring._final_scores())['idle'], .01)
        self.assertEqual(rng.random.call_count, 4)  # Only calm draws noise.

    def test_freeplay_clean_stop_suppresses_repetition_for_one_second(self):
        for clean in (True, False):
            with self.subTest(clean=clean):
                self.now = 0
                freeplay = Freeplay(lambda: self.now, random.Random(4), self.policy.needs)
                freeplay.admitted('idle')
                self.now = 8
                if clean:
                    freeplay.choose(False, False)
                else:
                    freeplay.end()
                freeplay.context.runnable = lambda family: family == 'idle'
                index = sorted(FAMILIES).index('idle')
                self.assertAlmostEqual(freeplay.scoring._score(index), 1 if clean else .12)
                self.now = 8.99
                if clean:
                    self.assertEqual(freeplay.scoring._score(index), 1)
                self.now = 9
                self.assertAlmostEqual(freeplay.scoring._score(index), .12 + .88 / 45)

    def test_freeplay_interruption_clears_previous_clean_stop_grace(self):
        freeplay = self.policy.freeplay
        freeplay.admitted('idle')
        freeplay.end(clean=True)
        self.now = .5
        freeplay.admitted('idle')
        freeplay.refuse('idle')
        self.assertAlmostEqual(freeplay.scoring._score(sorted(FAMILIES).index('idle')), .12)

    def test_freeplay_cooldown_redraws_once_at_expiry_per_family(self):
        rng = Mock(spec=random.Random)
        rng.random.side_effect = [.5, 1]
        freeplay = Freeplay(lambda: self.now, rng, self.policy.needs)
        freeplay.admitted('idle')
        freeplay.end()
        self.now = 2.99
        self.assertTrue(freeplay.cooling_down('idle'))
        self.assertFalse(freeplay.cooling_down('calm'))
        rng.random.assert_not_called()
        self.now = 3
        self.assertFalse(freeplay.cooling_down('idle'))
        self.assertFalse(freeplay.cooling_down('idle'))
        rng.random.assert_called_once_with()
        freeplay.refuse('idle')
        self.now = 8.99
        self.assertTrue(freeplay.cooling_down('idle'))
        self.now = 9
        self.assertFalse(freeplay.cooling_down('idle'))
        self.assertEqual(rng.random.call_count, 2)
        self.assertEqual(freeplay.cooldowns['idle'].duration, math.nextafter(9, 3))

    def test_anti_silence(self):
        for face, threshold in [(True, 20), (False, 30)]:
            self.now = 0
            p = Policy(lambda: self.now, random.Random(4), lambda *_: None)
            p.next_hiccup = p.next_freeplay = 100
            self.now = threshold - .01
            p.background(face, False)
            self.assertFalse(p.pending)
            self.now = threshold
            p.background(face, False)
            self.assertEqual(p.reserve(wheels=True).kind, 'fallback')

    def test_refused_fallback_has_separate_retry_delay(self):
        p = self.policy
        self.now = 30
        attempts = []
        for tick in range(151):
            self.now = 30 + tick / 10
            p.background(False, False)
            event = p.reserve(wheels=True)
            if event:
                attempts.append((event.kind, self.now))
                p.refuse(event, 'motion_gate:battery')
        # The fallback itself still retries every 5 s, but freeplay fills
        # the gaps instead of leaving the robot silent meanwhile.
        self.assertEqual([at for kind, at in attempts if kind == 'fallback'], [30, 35, 40, 45])
        self.assertTrue(any(kind != 'fallback' for kind, _ in attempts))
        self.assertEqual(p.last_expression, 0)
        self.assertFalse(p.cooldowns)

    def test_waiting_reaction_does_not_silence_freeplay(self):
        p = self.policy
        p.next_hiccup = math.inf
        p.receive('cube_moved', source=1)
        self.now = 4
        p.background(True, False)
        self.assertEqual([event.kind for event in p.pending], ['cube_moved', 'freeplay'])
        p.background(True, False)
        self.assertEqual(len(p.pending), 2)

    def test_waiting_face_outranks_and_holds_freeplay(self):
        """Field 2026-12-18: greetings expired behind a continuous freeplay loop."""
        p = self.policy
        p.next_hiccup = math.inf
        queued = p.receive('freeplay', situation='fun', family='idle')
        self.now = 1
        face = p.receive('face')
        self.assertEqual(face.expires - self.now, Policy.FACE_EXPIRY_S)
        # Not ready yet (e.g. ordinary handling): freeplay is held, not reserved.
        self.assertIsNone(p.reserve(wheels=True, ready=lambda event: event.kind != 'face'))
        self.assertEqual(queued.state, 'pending')
        self.now = 1.2
        p.background(True, False)
        self.assertEqual([event.kind for event in p.pending], ['freeplay', 'face'])
        self.now = 1.5
        self.assertIs(p.reserve(wheels=True), face)
        p.admit(face, self.now + 1)
        self.assertEqual(self.journal[-1], (face.id, 'admitted', 'latency_ms=500'))
        # A lost face is refused explicitly, never left to expire silently.
        lost = p.receive('face', source='other')
        p.drop('face', 'face_lost')
        self.assertEqual(self.trace(lost)[-1], ('refused', 'face_lost'))

    def test_face_preempts_an_active_background_clip_within_two_seconds(self):
        p = self.policy
        p.next_hiccup = math.inf
        for kind, family, situation in (('freeplay', 'idle', 'fun'), ('freeplay', 'objects', 'look_for_cube'),
                                        ('sing', None, 'sing'), ('trick', None, 'fun')):
            with self.subTest(kind=kind, situation=situation):
                self.now += 100
                clip = p.receive(kind, family=family, situation=situation)
                self.assertIs(p.reserve(wheels=True), clip)
                p.admit(clip, self.now + 8)
                self.now += .1
                face = p.receive('face', source=self.now)
                p.cooldowns.clear()
                self.now += .1
                # Channel busy with the background clip: the greeting still goes now.
                self.assertIs(p.reserve(wheels=True, busy=True), face)
                p.admit(face, self.now + 1)
                self.assertEqual(self.trace(clip)[-1], ('interrupted', 'interrupted_by_face'))
                self.assertLessEqual(self.now - face.received_at, 2)
                self.assertEqual(self.journal[-1], (face.id, 'admitted', 'latency_ms=100'))
                p.finish()
        # Never an urgent reaction or the cube game.
        for kind, family, situation in (('landing', None, None), ('freeplay', 'cube_play', 'carry')):
            with self.subTest(kind=kind, family=family):
                self.now += 100
                p.cooldowns.clear()
                active = p.receive(kind, family=family, situation=situation)
                self.assertIs(p.reserve(wheels=True), active)
                p.admit(active, self.now + 8)
                face = p.receive('face', source=self.now)
                p.cooldowns.clear()
                self.assertFalse(p.can_preempt(face))
                self.assertIsNone(p.reserve(wheels=True, busy=True))
                p.pending.clear()
                p.finish()

    def test_charger_refuses_queued_background_and_rests_peekaboo_with_social(self):
        p = self.policy
        p.next_hiccup = math.inf
        song = p.receive('sing')
        idle = p.receive('freeplay', situation='fun', family='idle')
        calm = p.receive('freeplay', situation='maintenance', family='calm')
        p.set_charger(True)
        self.assertIs(p.reserve(wheels=True), calm)
        self.assertEqual(self.trace(song)[-1], ('refused', 'on_charger'))
        self.assertEqual(self.trace(idle)[-1], ('refused', 'on_charger'))
        # A refusal for docking is no family failure: idle keeps no penalty.
        self.assertFalse(p.freeplay.cooling_down('idle'))
        # A social clip just ran on the charger: peekaboo waits out its long cooldown.
        p.pending.clear()
        social = p.receive('freeplay', situation='social_glance', family='social')
        self.assertIs(p.reserve(wheels=True), social)
        p.admit(social, self.now + 2)
        self.now += 3
        p.advance()
        p.next_peekaboo = p.next_freeplay = 0
        p.background(True, False, on_charger=True)
        self.assertFalse([event for event in p.pending if event.kind == 'peekaboo'])
        p.pending.clear()
        queued = p.receive('peekaboo', family='social')
        p.reserve(wheels=True)
        self.assertEqual(self.trace(queued)[-1], ('refused', 'charger_social_rest'))
        self.assertTrue(p.freeplay.cooling_down('social'))
        cooldown = p.freeplay.cooldowns['social'].until
        self.assertGreaterEqual(cooldown - self.now, 60 - 3)
        self.now = cooldown
        p.next_peekaboo = p.next_freeplay = 0
        p.background(True, False, on_charger=True)
        self.assertEqual([event.kind for event in p.pending], ['peekaboo'])

    def test_urgent_event_outlives_a_busy_media_channel(self):
        p = self.policy
        shake = p.receive('shake')
        self.assertEqual(shake.expires - self.now, 10)

    def test_variants_are_weighted_and_respect_mood_angle_repeat_and_cooldown(self):
        library = TriggerLibrary(Path('.'), ())
        library._groups = {'synthetic': [
            {'Name': 'high', 'Mood': 'Happy', 'UseHeadAngle': True, 'HeadAngleMin_Deg': 15,
             'HeadAngleMax_Deg': 35, 'Weight': 200},
            {'Name': 'zero', 'Mood': 'Happy', 'Weight': 0, 'Cooldown_s': 4},
            {'Name': 'default', 'CooldownTime_Sec': 10},
        ]}
        members = library.members(('synthetic',))
        variants = self.policy.variants
        self.assertEqual(variants.choose(members, 'Sad', None).name, 'default')
        self.assertEqual(variants.choose(members, 'Happy', 0).name, 'zero')
        head = math.radians(20)
        pick = variants.choose(members, 'Happy', head)
        self.assertEqual(pick.name, 'high')
        self.assertEqual(variants.cooldowns, {})
        variants.admit(pick)
        self.assertEqual(variants.cooldowns[pick.name], 60)
        self.now = 61
        self.assertEqual(variants.choose(members, 'Happy', head).name, 'zero')
        self.assertEqual(variants.choose([pick], 'Happy', head).name, 'high')
        default = next(member for member in members if member.name == 'default')
        self.assertEqual(variants.choose([pick, default], 'Happy', head).name, 'default')

    def test_needs_offline_cap_and_mood_thresholds(self):
        p = self.policy
        needs = p.needs
        self.assertTrue(all(needs.model.bracket(n) is Bracket.FULL for n in NeedId))
        needs.update(False)
        self.now = 9 * 3600
        needs.update(False)
        self.assertAlmostEqual(needs.model.level(NeedId.ENERGY), 73)
        self.assertIs(needs.model.bracket(NeedId.ENERGY), Bracket.NORMAL)
        self.now += 3600
        needs.update(True)
        self.assertAlmostEqual(needs.model.level(NeedId.ENERGY), 73)
        self.now += 80 * 60
        needs.update(True)
        self.assertIs(needs.model.bracket(NeedId.PLAY), Bracket.WARNING)
        self.now += 800000
        needs.update(True)
        self.assertTrue(all(needs.model.bracket(n) is Bracket.CRITICAL for n in NeedId))
        needs.feed()
        self.assertIs(needs.model.bracket(NeedId.PLAY), Bracket.FULL)
        self.assertIs(needs.model.bracket(NeedId.ENERGY), Bracket.FULL)
        self.assertEqual(needs.model.num_damaged_parts, 0)
        for happy, confident, expected in ((.33, -.29, 'Default'), (.331, 0, 'Happy'),
                                             (-.33, 0, 'Default'), (-.331, 0, 'Sad'),
                                             (.9, -.291, 'Sad')):
            p.mood.emotion_types['Happy'].set(happy)
            p.mood.emotion_types['Confident'].set(confident)
            self.assertEqual(p.mood.simple_mood(), expected)

    def test_frustration_changes_family_and_refuses_wheels(self):
        p = self.policy
        p.freeplay.admitted('idle')
        for _ in range(2):
            p.outcome(False)
        minor = p.reserve(wheels=True)
        self.assertEqual(minor.situation, 'frustrated')
        p.admit(minor, 2)
        self.assertEqual(p.freeplay.excluded, 'idle')
        self.now = 2
        for _ in range(2):
            p.outcome(False)
        major = p.reserve(wheels=True)
        self.assertEqual(major.situation, 'frustrated_strong')
        wheel = p.receive('freeplay', family='exploration', situation='explore_look', wheels=True)
        self.assertIsNone(p.reserve(wheels=False))
        self.assertEqual(self.trace(wheel)[-1], ('refused', 'wheels_disabled'))


class SessionTests(unittest.TestCase):
    def test_one_decision_point_always_runs_the_engine(self):
        s = RobotSession()
        try:
            self.assertIsNotNone(s.moteur)
            with patch.object(s, '_moteur_tick') as original, patch.object(s, '_retry_reactions') as retry:
                s._brain_tick(0)
                retry.assert_called_once_with(0)
                original.assert_called_once_with(0)
        finally:
            s.close()

    def test_no_reference_to_client_driving_brain(self):
        root = Path(__file__).resolve().parents[1] / 'cozmonaute'
        for path in root.rglob('*.py'):
            source = path.read_text()
            self.assertNotIn('pycozmo.brain', source)
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, ast.ImportFrom) and node.module == 'pycozmo':
                    self.assertNotIn('brain', [alias.name for alias in node.names])

    @patch.dict('os.environ', {'COZMONAUTE_SPARKS': '0'})
    def test_original_uses_gate_and_stop_cancels_queue(self):
        s = RobotSession(companion_wheels=False)
        try:
            with s.lock:
                c = s.client = FakeRobot()
                c.enable_animations = lambda enabled: None
                c.play_anim_ppclip = lambda clip: c.commands.append(("clip", clip))
                s.phase, s.lifecycle = 'connected', 'awake'
                s.state_at = now = time.monotonic()
                s.brain.start(now)
                s._moteur_body(c, now)
                c.robot_status = 8
                voltage = c.battery_voltage
                s.moteur.needs.feed()
                self.assertEqual(c.battery_voltage, voltage)
                self.assertFalse(hasattr(s.brain, 'step'), 'legacy policy must not exist')
                with patch.object(s.motion, 'play_clip', wraps=s.motion.play_clip) as play:
                    with patch.object(s.motion, 'play_clip', return_value=Refusal('cliff', 'test')):
                        s._brain_tick(now)
                    self.assertIsNone(s.moteur.active)
                    self.assertFalse(s.moteur.cooldowns)
                    pickup = s.moteur.receive('pickup')
                    s._brain_tick(now)
                    play.assert_called_once()
                    self.assertEqual(play.call_args.args[0], 'secousse')
                    self.assertEqual(pickup.state, 'admitted')
                    self.assertEqual(s.moteur.active.kind, 'pickup')
                    s.last_face_seen_at = now
                    pending = s.moteur.receive('face')
                    wheels = s.moteur.receive('freeplay', family='exploration', situation='explore_look', wheels=True)
                    s._brain_tick(now)
                    self.assertEqual(pending.state, 'pending')
                    self.assertEqual(wheels.state, 'refused')
                    play.assert_called_once()
                    s.command('stop', {})
                    self.assertTrue(s.motion.stop_latched)
                    self.assertEqual(pending.state, 'refused')
                    self.assertIsNone(s.moteur.active)
                    s._brain_tick(now)
                    play.assert_called_once()
        finally:
            s.close()

class OriginalRegressionTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict('os.environ', {'COZMONAUTE_SPARKS': '0'})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.s = s = RobotSession()
        self.addCleanup(s.close)
        self.c = c = FakeRobot()
        c.enable_animations = Mock()
        c.play_anim_ppclip = Mock()
        c.enable_procedural_face = Mock()
        c.enable_camera = Mock()
        # RobotSession may start a monitor. Keep manual ticks deterministic.
        s.lock.acquire()
        self.addCleanup(s.lock.release)
        s.client, s.phase, s.lifecycle = c, 'connected', 'awake'
        s.vocalizations_enabled = False
        self.now = s.state_at = time.monotonic()
        s.brain.start(self.now)
        s.moteur.next_hiccup = s.moteur.next_freeplay = math.inf

    def tick(self, offset=0):
        with patch.object(self.s, '_connect_available_cube'):
            self.s.state_at = self.now + offset
            self.s._brain_tick(self.now + offset)

    def sample_body(self, offset, accel, flags=0, gyro=(0, 0, 0)):
        self.s.state_at = self.now + offset
        self.c.robot_status = flags
        with patch.object(self.s, '_accel', return_value=accel), patch.object(self.s, '_gyro', return_value=gyro):
            self.s._moteur_body(self.c, self.s.state_at)

    def pending(self, kind):
        return [event for event in self.s.moteur.pending if event.kind == kind]

    def test_orientation_debounces_once_until_stably_upright(self):
        upright, left, right = (0, 0, 9810), (0, 9810, 0), (0, -9810, 0)
        self.sample_body(0, upright)
        self.sample_body(.25, left)
        self.sample_body(.5, right)
        self.sample_body(.75, right)
        self.assertEqual(self.pending('orientation'), [])
        self.sample_body(1, right)
        self.sample_body(2, left)
        self.sample_body(2.25, left)
        self.sample_body(3, upright)
        self.sample_body(3.25, left)
        self.sample_body(4, upright)
        self.sample_body(4.5, upright)
        self.sample_body(5, left)
        self.sample_body(5.5, left)
        self.assertEqual([e.situation for e in self.pending('orientation')], ['on_right', 'on_left'])

    def test_orientation_suppressed_by_handling_charger_and_self_righting(self):
        left = (0, 9810, 0)
        for i, flags in enumerate((8, 0x20, 0x1000)):
            self.sample_body(i, left, flags)
            self.sample_body(i + .5, left, flags)
        self.s.self_righting.active = True
        self.sample_body(3, left)
        self.sample_body(3.5, left)
        self.sample_body(4, left)
        self.assertEqual(self.pending('orientation'), [])
        self.s.self_righting.active = False
        self.sample_body(4.5, left)
        self.sample_body(5, left)
        event, = self.pending('orientation')
        self.s.self_righting.active = True
        self.assertTrue(self.s._moteur_playback_blocked(event, self.c, self.now + 5))
        self.s.self_righting.active = False
        with patch.object(self.s, '_try_play_companion_clip') as play:
            self.s._moteur_play(event, self.c, self.s.brain_generation, False)
        self.assertTrue(play.call_args.kwargs['still'])

    def test_pet_owns_touch_playback_and_updates_interaction(self):
        s = self.s
        s.moteur.boredom = 2
        s.companion_busy_until = self.now + 20
        with patch.object(s, '_companion_react') as legacy:
            s._note_touch(self.now, gentle=True)
            s._note_touch(self.now + 1, gentle=True)
            s._note_touch(self.now + 2)
            legacy.assert_not_called()
        self.assertEqual([e.situation for e in self.pending('pet')], ['touch_happy', 'poked', 'touch_annoyed'])
        with patch.object(s, '_try_play_companion_clip'):
            self.tick(2)
        self.assertEqual(s.moteur.boredom, 0)

    def test_impact_body_sample_and_stop_cancel_all_contact_reactions(self):
        self.sample_body(0, (0, 0, 14000), 0x8000)
        self.assertEqual(self.pending('impact'), [])
        self.sample_body(.25, (0, 0, 14000))
        self.sample_body(.5, (0, 0, 14000))
        self.sample_body(.75, (0, -9810, 0))
        self.sample_body(1.25, (0, -9810, 0))
        self.s._note_touch(self.now + 1.25)
        events = [event for kind in ('impact', 'orientation', 'pet') for event in self.pending(kind)]
        self.assertEqual([e.situation for e in events], ['robot_stunned', 'on_right', 'poked'])
        self.s.command('stop', {})
        self.assertTrue(self.s.motion.stop_latched)
        self.assertEqual([e.state for e in events], ['refused'] * 3)
        self.assertFalse(self.s.moteur.pending)

    def test_media_watchdog_releases_active_and_admits_pending_event(self):
        s, p = self.s, self.s.moteur
        media = self.c.anim_controller = Mock(queue=None, playing_animation=True,
                                             streaming_animation=False, playing_audio=False)
        with patch.object(p, 'clock', return_value=self.now) as clock, \
                patch.object(s, '_event') as journal, \
                patch('cozmonaute.session.engine.threading.Thread') as thread:
            active = p.receive('cube_moved', source=1)
            p.admit(p.reserve(wheels=False), self.now + 1, media_grace=s.MOTEUR_MEDIA_GRACE_S)
            pending = p.receive('cube_moved', source=2)
            clock.return_value = active.media_deadline - .05
            self.tick(clock.return_value - self.now)
            self.assertIs(p.active, active)
            self.assertEqual(active.ends, active.media_deadline)
            self.assertEqual(pending.state, 'pending')
            thread.assert_not_called()

            clock.return_value = active.media_deadline
            self.tick(clock.return_value - self.now)
            self.assertEqual(active.state, 'interrupted')
            journal.assert_any_call(
                f'{active.id} cube_moved/cube cube=1 interrupted (watchdog/media_busy_timeout)',
                category='robot.engine')
            self.assertIsNone(p.active)
            self.assertEqual(pending.state, 'reserved')
            self.assertFalse(s._moteur_playback_blocked(pending, self.c, clock.return_value))
            self.assertTrue(media.playing_animation)
            with patch.object(s, '_try_play_companion_clip',
                              side_effect=lambda *a, on_admitted, **kw: on_admitted()):
                s._moteur_play(*thread.call_args.kwargs['args'])
            self.assertIs(p.active, pending)

    def test_media_watchdog_unblocks_idle_scheduling_once_per_episode(self):
        s, p = self.s, self.s.moteur
        s.companion_busy_until = math.inf
        with patch.object(p, 'clock', return_value=self.now) as clock, \
                patch.object(s, '_event') as journal, patch.object(p, 'background') as background, \
                patch('cozmonaute.session.engine.threading.Thread'):
            pending = p.receive('cube_moved')
            self.tick()
            self.assertEqual(pending.state, 'pending')
            background.assert_not_called()
            timeout = s.MOTEUR_IDLE_MEDIA_TIMEOUT_S
            for offset in (timeout, timeout + 1):
                clock.return_value = self.now + offset
                self.tick(offset)
            self.assertEqual(pending.state, 'reserved')
            self.assertFalse(s._moteur_playback_blocked(pending, self.c, clock.return_value))
            background.assert_called_once()
            watchdog = ('watchdog/media_busy_timeout (no active event)',)
            self.assertEqual(journal.call_args_list.count(
                unittest.mock.call(*watchdog, category='robot.engine')), 1)

            s.companion_busy_until = 0
            self.tick(timeout + 1)
            s.companion_busy_until = math.inf
            self.assertTrue(s._moteur_playback_blocked(pending, self.c, clock.return_value))

    def test_media_watchdog_preserves_long_clip_estimate(self):
        s, p = self.s, self.s.moteur
        clip_end = self.now + 24
        with patch.object(p, 'clock', return_value=self.now) as clock, \
                patch('cozmonaute.session.engine.threading.Thread') as thread:
            event = p.receive('cube_moved')
            self.tick()
            s.companion_busy_until = clip_end
            with patch.object(s, '_try_play_companion_clip',
                              side_effect=lambda *a, on_admitted, **kw: on_admitted()):
                s._moteur_play(*thread.call_args.kwargs['args'])
            self.assertEqual(event.media_deadline, clip_end + s.MOTEUR_MEDIA_GRACE_S)
            for offset in (4, 21, 23):
                clock.return_value = self.now + offset
                self.tick(offset)
                self.assertIs(p.active, event)
                self.assertEqual(event.ends, clip_end)
            clock.return_value = clip_end
            self.tick(24)
            self.assertEqual(event.state, 'done')

    def test_media_watchdog_does_not_truncate_feed_window(self):
        s, p = self.s, self.s.moteur
        p.needs.model.levels.update({NeedId.PLAY: 10, NeedId.ENERGY: 10})
        s.cube_connections[1] = {'color': 'green'}
        event = p.receive('feed_request')
        p.reserve(wheels=True)
        p.admit(event, self.now + 1, media_grace=s.MOTEUR_MEDIA_GRACE_S)
        s._moteur_open_feed(event, self.now)
        self.assertIsNone(event.media_deadline)
        s.companion_busy_until = math.inf
        with patch.object(p, 'clock', return_value=self.now + 10):
            self.tick(10)
        self.assertIs(p.active, event)
        self.assertIsNotNone(s._moteur_feed)

    def test_shake_interrupts_unowned_media_and_soft_owners(self):
        s, p = self.s, self.s.moteur
        # A greeting clip no moteur event owns, plus a face search: the
        # shake used to wait behind media_busy until it expired.
        s.companion_busy_until = self.now + 30
        s.searching = True
        s.face_follow_until = self.now + 30
        event = p.receive('shake')
        self.assertFalse(s._moteur_playback_blocked(event, self.c, self.now))
        with patch.object(s, '_moteur_play') as play:
            self.tick()
        self.assertEqual(event.state, 'reserved')
        play.assert_called_once()
        self.assertFalse(s.searching)
        self.assertEqual(s.face_follow_until, 0.0)
        ordinary = p.receive('cube_moved', source=1)
        self.assertTrue(s._moteur_playback_blocked(ordinary, self.c, self.now))
        # Hard owners never yield, even to an interruptive reaction.
        with patch.object(s, 'docking', {'run': True}):
            self.assertTrue(s._moteur_playback_blocked(event, self.c, self.now))
            self.assertTrue(s._moteur_activity_busy(self.now, interruptible=True))

    def test_cube_glance_stale_frame_and_top_marker(self):
        from types import SimpleNamespace
        s = self.s
        place(self.c)
        self.c.head_angle = SimpleNamespace(radians=math.radians(20))
        s.camera_enabled = True
        s.raw_image = object()
        s.raw_image_at = self.now
        s.cube_glance_next = s.cube_watch_next = 0.0
        with patch.object(s, '_marker_catalog_loaded', return_value=object()), \
                patch.object(s.motion, 'head', return_value=None) as head:
            s._cube_watch_tick(self.now)
            head.assert_called_once()
            self.assertAlmostEqual(head.call_args.args[2], math.radians(-12))
            self.assertEqual(s.cube_glance_next, self.now + 6)
            self.assertGreater(s.cube_glance_until, self.now + 3)
            # Head still up before the glance lands: no marker detection.
            s.cube_watch_next = 0.0
            with patch('cozmonaute.session.cube_activities.threading.Thread') as thread:
                s._cube_watch_tick(self.now + 0.1)
                thread.assert_not_called()
            self.assertEqual(s.look_recent[-1], 'head_too_high')
            # A stale frame is never re-detected.
            self.c.head_angle.radians = math.radians(-12)
            s.raw_image_at = self.now - 5
            s.cube_watch_next = 0.0
            with patch('cozmonaute.session.cube_activities.threading.Thread') as thread, \
                    patch.object(s, '_camera_activity') as wake:
                s._cube_watch_tick(self.now)
                thread.assert_not_called()
                wake.assert_called_once()
            self.assertEqual(s.look_recent[-1], 'stale_image')
        # Top marker alone still counts as a sighting, even when the slow
        # detection makes the frame stale by the time it returns.
        sighting = SimpleNamespace(kind='cube', name='MARKER_LIGHTCUBEJ_TOP', x_mm=120.0,
                                   y_mm=10.0, normals=(), distance_mm=120.0)
        image = SimpleNamespace(width=320, height=240)
        with patch('cozmonaute.perception.detect_markers',
                   return_value={'observations': [{'match': {'name': sighting.name, 'accepted': True},
                                                   'corners_xy': [[0, 0], [1, 0], [1, 1], [0, 1]]}]}), \
                patch('cozmonaute.perception.sightings', return_value=[sighting]):
            # origin set: the world model must not receive the top marker.
            s._watch_cubes(image, (0, 0, 0), -12, False, origin=1, observed_at=self.now - 2)
        self.assertEqual(s.look_recent[-1], 'seen_top')
        self.assertEqual(s.cube_seen['xy'], (120.0, 10.0))
        self.assertEqual(s.cube_seen['normals'], ())

    def test_feed_admission_target_shake_and_stop_restore_light(self):
        s, p = self.s, self.s.moteur
        p.needs.model.levels.update({NeedId.PLAY: 10, NeedId.ENERGY: 10})
        s.cube_connections.update({1: {'color': 'green'}, 2: {'color': 'red'}})
        event = p.receive('feed_request')
        p.reserve(wheels=True)
        p.admit(event, self.now + 1)
        s._moteur_open_feed(event, self.now)
        self.assertEqual(s.cube_connections[1]['color'], 'blue')
        cooldown = s.brain.CUBE_COOLDOWN
        s.cube_shake_until.update({1: self.now - 1 + cooldown, 2: self.now + 1 + cooldown})
        s._moteur_feed_tick(self.now + 2)
        self.assertIsNotNone(s._moteur_feed)
        self.assertEqual(p.needs.model.level(NeedId.ENERGY), 10)
        s.cube_shake_until[1] = self.now + 3 + cooldown
        s._moteur_feed_tick(self.now + 4)
        self.assertIsNone(s._moteur_feed)
        self.assertEqual(s.cube_connections[1]['color'], 'green')
        self.assertIs(p.needs.model.bracket(NeedId.ENERGY), Bracket.FULL)
        self.assertIs(p.needs.model.bracket(NeedId.PLAY), Bracket.FULL)
        self.assertIn('feed_success', [e.kind for e in p.pending])
        p.needs.model.levels[NeedId.PLAY] = 10
        event = p.receive('feed_request', rank=25)
        p.reserve(wheels=True)
        p.admit(event, self.now + 5)
        s._moteur_open_feed(event, self.now + 4)
        s.command('stop', {})
        self.assertIsNone(s._moteur_feed)
        self.assertEqual(s.cube_connections[1]['color'], 'green')
        self.assertEqual(p.needs.model.level(NeedId.PLAY), 10)

    def test_peekaboo_requires_face_at_reservation_and_playback(self):
        s, p = self.s, self.s.moteur
        event = p.receive('peekaboo')
        with patch.object(s, '_face_in_view', return_value=False):
            self.tick()
            self.assertEqual(event.state, 'pending')
            self.assertTrue(s._moteur_playback_blocked(event, self.c, self.now))
        with patch.object(s, '_face_in_view', return_value=True):
            self.assertFalse(s._moteur_playback_blocked(event, self.c, self.now))

    def test_feed_times_out_or_closes_when_cube_connection_is_replaced(self):
        s, p = self.s, self.s.moteur
        p.needs.model.levels[NeedId.PLAY] = 10
        for replace_cube in (False, True):
            with self.subTest(replace_cube=replace_cube):
                s.cube_connections[1] = {'color': 'red'}
                event = p.receive('feed_request')
                p.reserve(wheels=True)
                p.admit(event, self.now + 1)
                s._moteur_open_feed(event, self.now)
                if replace_cube:
                    s.cube_connections[1] = {'color': 'green'}
                s._moteur_feed_tick(self.now + (1 if replace_cube else 20))
                self.assertIsNone(s._moteur_feed)
                self.assertIsNone(p.active)
                self.assertEqual(s.cube_connections[1]['color'], 'green' if replace_cube else 'red')
                self.assertEqual(p.needs.model.level(NeedId.PLAY), 10)

    def test_autonomous_cube_reservation_requires_fresh_sighting_and_gate_admission(self):
        s, p = self.s, self.s.moteur
        place(self.c)
        event = p.receive('freeplay', family='cube_play', situation='carry', wheels=True)
        self.tick()
        self.assertEqual(event.state, 'pending')
        s.cube_seen = {'at': self.now, 'xy': (250, 0), 'name': 'MARKER_LIGHTCUBEI_FRONT'}
        with patch.object(s, '_navigation_pose', return_value=Mock(x_mm=0, y_mm=0, heading_rad=0)):
            self.tick()
        self.assertEqual(event.state, 'reserved')
        self.assertEqual(s.cube_play.game, 'carry')
        self.assertIsNone(p.active)
        s._moteur_cube_motion(Refusal('edge', 'test'))
        self.assertEqual(event.state, 'refused')
        self.assertIsNone(s.cube_play)
        roll = p.receive('freeplay', family='cube_play', situation='roll', wheels=True)
        with patch.object(s, '_navigation_pose', return_value=Mock(x_mm=0, y_mm=0, heading_rad=0)):
            self.tick()
        s._moteur_cube_motion(Mock())
        self.assertIs(p.active, roll)
        s.command('stop', {})
        self.assertIsNone(s.cube_play)
        self.assertIsNone(p.active)

    def start_carry(self, game='carry'):
        s = self.s
        place(self.c)
        self.c.set_lift_height = Mock()
        self.c.move_lift = Mock()
        s.cube_seen = {'at': self.now, 'xy': (250, 0), 'name': 'MARKER_LIGHTCUBEI_FRONT'}
        pose = Mock(x_mm=0, y_mm=0, heading_rad=0, origin_id=1)
        with patch.object(s, '_navigation_pose', return_value=pose):
            self.assertIsNone(s._start_cube_play(self.c, self.now, game=game))

    def test_cube_game_result_is_counted_once_even_when_the_reaction_is_deferred(self):
        s, p = self.s, self.s.moteur
        self.start_carry()
        s.companion_busy_until = self.now + 5
        with patch.object(p, 'outcome') as outcome, patch.object(s.besoins, 'apply') as needs:
            s._companion_react('cube_sad', self.c, self.now)
            item = s.reactions.pending.pop()
            self.assertTrue(item.cube_game)
            s.cube_play, s.companion_busy_until = None, 0
            with patch.object(s, '_play_companion_clip'), patch('threading.Thread'):
                s._companion_react('cube_sad', self.c, self.now, pending=item)
        outcome.assert_not_called()
        needs.assert_not_called()

    def test_autonomous_carry_respects_unlocks_and_explore_setting(self):
        s, p = self.s, self.s.moteur
        place(self.c)
        s.cube_seen = {'at': self.now, 'xy': (250, 0), 'name': 'MARKER_LIGHTCUBEI_FRONT'}
        pose = Mock(x_mm=0, y_mm=0, heading_rad=0, origin_id=1)
        event = p.receive('freeplay', family='cube_play', situation='carry', wheels=True)
        with patch.object(s, '_navigation_pose', return_value=pose):
            for unlocked, explore in ((('tap',), True), (('carry',), False), (('roll',), True)):
                s.stage_behavior, s.companion_explore = Mock(unlocked_games=unlocked), explore
                self.tick()
                self.assertIsNone(s.cube_play, (unlocked, explore))
            s.stage_behavior, s.companion_explore = Mock(unlocked_games=('carry',)), True
            self.tick()
        self.assertEqual(event.state, 'reserved')
        self.assertEqual(s.cube_play.game, 'carry')

    def test_own_cube_movement_does_not_reset_boredom(self):
        s, p = self.s, self.s.moteur
        self.start_carry()
        s.cube_connections[1] = {'type': 'LIGHTCUBE1', 'color': 'off'}
        p.boredom, p.last_interaction = 2, self.now - 100
        s.cube_pending_moves[1] = self.now
        s.cube_signal_at = self.now
        s._moteur_absorb_own_cube()
        self.tick()
        self.assertEqual((p.boredom, s.cube_pending_moves), (2, {}))
        s.cube_pending_moves[1] = self.now + 5
        s._stop_cube_play('interrupted')
        self.assertNotIn(1, s.cube_pending_moves)

    def test_tap_in_feed_window_does_not_start_a_game(self):
        from pycozmo.protocol_encoder import ObjectTapped

        s = self.s
        s.cube_connections[1] = {'type': 'LIGHTCUBE2', 'color': 'blue'}
        with patch.object(s, '_prepare_game') as prepare:
            s._moteur_feed = Mock()
            s._on_cube_signal(self.c, ObjectTapped(timestamp=1, object_id=1))
            prepare.assert_not_called()
            s._moteur_feed = None
            s._on_cube_signal(self.c, ObjectTapped(timestamp=2, object_id=1))
            prepare.assert_not_called()

    def test_interrupted_carry_puts_the_cube_down_but_not_after_stop(self):
        s = self.s
        for stop in (False, True):
            with self.subTest(stop=stop):
                self.start_carry()
                s.cube_carried = True
                if stop:
                    s.command('stop', {})
                else:
                    s._stop_cube_play('interrupted')
                self.assertTrue(s.cube_carried)
                self.assertEqual(s.cube_put_down_due, not stop)
                # A held robot waits; a grounded one lowers the lift, unless Stop intervened.
                self.c.robot_status = 8
                s._put_down_tick(self.now)
                self.assertIsNone(s.put_down_run)
                self.c.robot_status = 0
                self.c.set_lift_height.reset_mock()
                with patch.object(s, '_navigation_pose', return_value=None):
                    s._put_down_tick(self.now)
                    if stop:
                        self.assertIsNone(s.put_down_run)
                        self.c.set_lift_height.assert_not_called()
                    else:
                        self.c.set_lift_height.assert_called_once()
                        s._put_down_tick(s.put_down_run['until'])
                        self.assertFalse(s.cube_carried)

    def test_stack_rejects_other_frame_and_keeps_firmware_disabled(self):
        from cozmonaute.cube_stacks import CubePosition

        s = self.s
        pose = Mock(x_mm=0, y_mm=0, heading_rad=0, origin_id=1)
        frame = (s.pose_reference, pose.origin_id)
        first, second = 'LIGHTCUBE1', 'LIGHTCUBE2'
        s.world.seen(first, (180, 0), 1, 180, self.now)
        s.world.seen(second, (280, 0), 1, 280, self.now)
        top = CubePosition(first, (180, 0, 0), 2, 0, self.now, frame)
        base = CubePosition(second, (280, 0, 0), 2, 0, self.now, (s.pose_reference, 2))
        s.world.camera_positions.update({first: top, second: base})
        with patch.object(s, '_navigation_pose', return_value=pose), patch.object(s, '_start_fw_dock') as dock:
            self.assertEqual(s._start_cube_play(self.c, self.now, game='stack'), 'Show Cozmo two separate cubes first.')
            s.world.camera_positions[second] = CubePosition(second, (280, 0, 0), 2, 0, self.now, frame)
            self.assertIn('identity of the cube placed high is not guaranteed',
                          s._start_cube_play(self.c, self.now, game='stack'))
            dock.assert_not_called()
        self.assertIsNone(s.cube_play)

    def test_battery_refusal_backs_off_after_playback_attempt(self):
        s = self.s
        engine = s.moteur
        engine.last_expression = self.now - 30
        self.c.battery_voltage = 3.0

        def run_worker(*, target, args, **kwargs):
            return Mock(start=lambda: target(*args))

        with patch('cozmonaute.session.engine.threading.Thread', side_effect=run_worker), \
                patch.object(s.motion, 'play_clip', return_value=Refusal('battery', 'test')) as play, \
                patch.object(s, '_event') as journal:
            self.tick()
            for offset in (.1, .2, .3, 1, 2):
                self.tick(offset)
            play.assert_called_once()
            journal.assert_any_call('1 fallback/bored refused (motion_gate:battery)', category='robot.engine')
            self.assertFalse(engine.cooldowns)
            self.assertIsNone(engine.active)

    def test_legacy_queue_plays_expires_and_refuses_with_trace(self):
        s = self.s
        s.companion_busy_until = self.now + .1
        s._companion_react('cube_colour', self.c, self.now)
        self.assertEqual([item.situation for item in s.reactions.pending], ['cube_colour'])
        s.reactions.pending.append(Pending('robot_greeting', self.now - 3, self.now, None, s.brain_generation))
        s.reactions.pending.append(Pending('game_finish_win', self.now, self.now + 2, None, s.brain_generation - 1))
        with patch('cozmonaute.session.clips.threading.Thread') as thread, patch.object(s, '_event') as event:
            self.tick(.2)
            worker = thread.call_args.kwargs
            self.assertEqual(worker['args'][5], 'cube_colour')
            with patch.object(s, '_try_play_companion_clip', return_value=True):
                worker['target'](*worker['args'], **worker['kwargs'])
            event.assert_any_call('cube_colour played', category='robot.reaction')
            event.assert_any_call('robot_greeting expired', category='robot.reaction')
            event.assert_any_call('game_finish_win refused:superseded', category='robot.reaction')
        self.assertFalse(s.reactions.pending)

    def test_game_retry_retains_legacy_context(self):
        s = self.s
        s.game = Mock(active=True, state='waking')
        context = s.game_generation, s.game.state
        item = Pending('game_body_wake', self.now, self.now + 2, None, s.brain_generation, context)
        s.reactions.pending.append(item)
        with patch.object(s, '_companion_react') as react:
            self.tick()
            react.assert_called_once_with(item.situation, self.c, self.now, None, pending=item)
        s.game = Mock(active=False)

    def test_activity_owners_block_exploration_and_freeplay(self):
        s = self.s
        s.companion_wheels = s.companion_explore = True
        event = s.moteur.receive('freeplay', situation='explore_look', family='exploration', wheels=True)
        with patch.object(s, '_start_explore') as explore, patch.object(s.moteur, 'background') as background:
            for slot in ('searching', 'escape_lease', 'cube_play', 'cube_search', 'put_down_run',
                         'fw_dock', 'learning_trial'):
                with self.subTest(slot=slot), patch.object(s, slot, True):
                    self.tick()
                    self.assertEqual(event.state, 'pending')
            s.escape.steps.append(object())
            self.tick()
            s.escape.steps.clear()
            with patch.object(s, '_preparing_game', return_value=True):
                self.tick()
            explore.assert_not_called()
            background.assert_not_called()
            self.tick()
            explore.assert_called_once()

    def test_search_started_during_clip_build_keeps_media_ownership(self):
        s = self.s
        event = s.moteur.receive('freeplay', situation='fun', family='idle')
        with patch('cozmonaute.session.engine.threading.Thread') as thread:
            self.tick()
        self.assertEqual(event.state, 'reserved')
        worker = thread.call_args.kwargs
        with patch.object(s, 'searching', True), patch.object(s.motion, 'play_clip') as play:
            worker['target'](*worker['args'])
            play.assert_not_called()
        self.assertEqual(event.state, 'pending')
        self.assertIsNone(s.moteur.active)

    def test_user_search_takes_over_admitted_exploration_and_keeps_sweeping(self):
        s, c = self.s, self.c
        place(c)
        c.set_lift_height = Mock()
        s.companion_wheels = s.companion_explore = True
        engine = s.moteur
        event = engine.receive('freeplay', situation='explore_look', family='exploration', wheels=True)
        self.tick()
        s.explore.pause_until = self.now
        s._explore_tick(self.now)
        self.assertEqual(event.state, 'admitted')
        self.assertEqual(s.motion.origin, 'compagnon')

        s.autonomy = s.camera_enabled = True
        s.vision = Mock()
        s.face_time = self.now
        s.command('search', {'enabled': True})
        now = s.search_started
        c.commands.clear()
        s._search_tick(now)
        s._explore_tick(now)
        self.assertIsNone(s.explore)
        self.assertEqual(event.state, 'interrupted')
        self.assertEqual(s.motion.origin, 'interface')
        self.assertAlmostEqual(s.drive_deadline, now + .6)
        s._drive_deadline_tick(now + .61)
        s.state_at = s.face_time = time.monotonic()
        s._search_tick(now + 1.25)
        self.assertTrue(s.searching)
        self.assertTrue(s.search_wheels_active)
        self.assertEqual(s.search_step, 2)
        self.assertEqual(c.commands.count(('drive', -25, 25)), 2)
        self.assertFalse(engine.failures)

    def test_raw_cliff_on_charger_keeps_landing_pending_until_expiry(self):
        s, c = self.s, self.c
        c.robot_status = 0x5000
        clock = Mock(return_value=self.now)
        with patch.object(s.moteur, 'clock', clock), patch.object(s, '_near_charger', return_value=True), \
                patch.object(s, '_event') as journal, patch.object(s, '_moteur_play') as play:
            event = s.moteur.receive('landing', situation='put_down')
            for tick in range(101):
                clock.return_value = self.now + tick / 10
                self.tick(tick / 10)
            play.assert_not_called()
        self.assertEqual([call.args[0].split()[2] for call in journal.call_args_list
                          if call.kwargs.get('category') == 'robot.engine'],
                         ['received', 'pending', 'expired'])
        self.assertEqual(event.state, 'expired')

    def test_groggy_mood_follows_admitted_recovery(self):
        s = self.s
        with patch.object(s, '_mood_event') as mood:
            for severity, expected in ((1, 'secoue_apres'), (2, 'secoue_fort')):
                with self.subTest(severity=severity):
                    s._moteur_groggy_mood_at = -math.inf
                    s.moteur.groggy = severity
                    event = s.moteur.recover()
                    self.tick()
                    self.assertEqual(event.state, 'admitted')
                    mood.assert_called_once_with(expected, apply_needs=False)
                    mood.reset_mock()
                    s.moteur.finish()
                    s.companion_busy_until = 0

    def test_own_groggy_head_track_never_regenerates_grogginess(self):
        """Field 2026-12-18: the groggy head track read as a shake; 82 severe dizzy spells."""
        from types import SimpleNamespace
        from test_shake_detector import head_track
        s, c = self.s, self.c
        for flags, label in ((0x1000 | 0x2000, 'on charger'), (0, 'on the table')):
            with self.subTest(label):
                s.shake_detector.reset()
                s.robot_shaken_at = None
                s._shake_motion_until = s._companion_body_until = self.now + 10
                c.robot_status = flags
                for at, accel, gyro in head_track(self.now):
                    c.accel = SimpleNamespace(**dict(zip('xyz', accel)))
                    c.gyro = SimpleNamespace(**dict(zip('xyz', gyro)))
                    s._detect_robot_shake(c, at)
                self.assertIsNone(s.robot_shaken_at)
                self.assertFalse(s.shake_detector.still_shaking)

    def test_charger_blinds_shake_onset_until_lifted(self):
        from types import SimpleNamespace
        s, c = self.s, self.c
        s._shake_motion_until = s._companion_body_until = 0
        s.motion.body_until = -math.inf

        def shake(flags):
            s.shake_detector.reset()
            s.robot_shaken_at = None
            c.robot_status = flags
            for i in range(50):
                quiet = i < 10  # seeds the gravity reference
                c.accel = SimpleNamespace(x=0 if quiet else (-1) ** i * 18000, y=0, z=9810)
                c.gyro = SimpleNamespace(x=0 if quiet else 5, y=0, z=0)
                with patch.object(s, '_brain_tick'):
                    s._detect_robot_shake(c, self.now + i * .03)
            return s.robot_shaken_at

        self.assertIsNotNone(shake(0))
        self.assertIsNone(shake(0x1000))
        self.assertIsNotNone(shake(0x1000 | 0x8))

    def test_groggy_mood_hit_at_most_once_per_minute(self):
        s = self.s
        with patch.object(s, '_mood_event') as mood, \
                patch('cozmonaute.session.engine.time.monotonic', return_value=self.now):
            for _ in range(2):
                s.moteur.groggy = 2
                s.moteur.recover()
                self.tick()
                s.moteur.finish()
                s.companion_busy_until = 0
        self.assertEqual([call.args[0] for call in mood.call_args_list if call.args[0].startswith('secoue')],
                         ['secoue_fort'])

    def test_look_for_cube_lowers_the_head_and_requests_a_look(self):
        from types import SimpleNamespace
        s, c = self.s, self.c
        s.camera_enabled = True
        s._marker_catalog = object()
        c.head_angle = SimpleNamespace(radians=math.radians(-6.6))
        s.cube_connections[7] = {'type': 'Block_LIGHTCUBE2'}
        event = s.moteur.receive('freeplay', situation='look_for_cube', family='objects')
        s.moteur.pending.remove(event)
        with patch.object(s.motion, 'head', return_value=None) as head:
            s._moteur_look_for_cube(event, c, self.now)
        self.assertAlmostEqual(head.call_args.args[2], math.radians(-12))
        self.assertEqual(event.state, 'admitted')
        self.assertTrue(s.cube_look_wanted)
        self.assertGreater(s.cube_glance_until, self.now)
        s._episode_cancel('test')
        refused = s.moteur.receive('freeplay', situation='look_for_cube', family='objects')
        s.moteur.pending.remove(refused)
        with patch.object(s.motion, 'head', return_value=Refusal('stop_latched', 'test')):
            s._moteur_look_for_cube(refused, c, self.now)
        self.assertEqual(refused.state, 'refused')

    def test_session_schedules_look_for_cube_without_fresh_sighting(self):
        s = self.s
        s.cube_seen = {'at': self.now - 263, 'xy': (100, 0), 'name': 'x', 'distance': 134, 'normals': ()}
        with patch.object(s.moteur, 'background', wraps=s.moteur.background) as background:
            self.tick()
        self.assertFalse(background.call_args.kwargs['cube_seen_fresh'])
        s.cube_seen['at'] = self.now - 5
        with patch.object(s.moteur, 'background') as background:
            self.tick()
        self.assertTrue(background.call_args.kwargs['cube_seen_fresh'])

    def test_slow_detection_of_a_fresh_frame_is_not_stale(self):
        """Field 2026-12-18: 20/20 'stale_image' while image_age_s was 0.02."""
        from types import SimpleNamespace
        s = self.s
        image = SimpleNamespace(width=320, height=240)
        with patch('cozmonaute.perception.detect_markers', return_value={'observations': []}), \
                patch('cozmonaute.perception.sightings', return_value=[]), \
                patch('cozmonaute.session.cube_activities.time.monotonic', return_value=self.now + 1.5):
            # Fresh at dispatch, 1.5 s of detection on a small CPU.
            s._watch_cubes(image, (0, 0, 0), -12, False, observed_at=self.now - .02, dispatched_at=self.now)
            self.assertEqual(s.look_recent[-1], 'no_marker_candidate')
            self.assertEqual(s.cube_look_timing, {'frame_age_s': .02, 'detect_s': 1.5})
            # Already old when handed to the detector: that one is stale.
            s._watch_cubes(image, (0, 0, 0), -12, False, observed_at=self.now - 1, dispatched_at=self.now)
            self.assertEqual(s.look_recent[-1], 'stale_image')

    def test_glance_lowers_a_mid_head_to_the_table_target(self):
        from types import SimpleNamespace
        s = self.s
        place(self.c)
        self.c.head_angle = SimpleNamespace(radians=math.radians(-6.6))
        s.camera_enabled = True
        s.raw_image = object()
        s.raw_image_at = self.now
        s.cube_glance_next = s.cube_watch_next = 0.0
        with patch.object(s, '_marker_catalog_loaded', return_value=object()), \
                patch.object(s.motion, 'head', return_value=None) as head:
            s._cube_watch_tick(self.now)
        self.assertAlmostEqual(head.call_args.args[2], math.radians(-12))
        # Already at the target: no glance, a normal look instead.
        self.c.head_angle.radians = math.radians(-12)
        s.cube_glance_next = s.cube_watch_next = 0.0
        with patch.object(s, '_marker_catalog_loaded', return_value=object()), \
                patch.object(s.motion, 'head', return_value=None) as head, \
                patch('cozmonaute.session.cube_activities.threading.Thread') as thread:
            s._cube_watch_tick(self.now)
        head.assert_not_called()
        thread.assert_called_once()

    def test_charger_calm_status(self):
        s = self.s
        self.sample_body(0, (0, 0, 9810), flags=0x1000)
        self.sample_body(.5, (0, 0, 9810), flags=0x1000)
        status = s._moteur_charger_status(self.now + 2)
        self.assertTrue(status['active'])
        self.assertEqual(status['families'], ['calm', 'social'])
        self.assertFalse(status['auto_exit'])
        self.sample_body(1, (0, 0, 9810), flags=0)
        self.sample_body(1.5, (0, 0, 9810), flags=0)
        self.assertFalse(s._moteur_charger_status(self.now + 2)['active'])

    def test_retreat_completion_merges_with_recent_cliff_expression(self):
        s, c = self.s, self.c
        clock = Mock(return_value=self.now)
        with patch.object(s.moteur, 'clock', clock), patch.object(s, '_event') as journal:
            cliff = s.moteur.receive('cliff')
            s.moteur.admit(s.moteur.reserve(wheels=True), self.now + 1)
            clock.return_value = self.now + 3
            s.moteur.advance()
            self.assertEqual(cliff.state, 'done')
            s._run_retreat_commands(c, [('done', 'safe')], clock.return_value)
            self.assertFalse(s.moteur.pending)
            journal.assert_any_call('2 cliff/cliff merged (cliff_event_1)', category='robot.engine')
            clock.return_value = self.now + s.moteur.CLIFF_MERGE_S + .001
            self.assertEqual(s.moteur.receive('cliff').state, 'pending')

    def test_charger_seed_stop_resume_and_flicker(self):
        s, c = self.s, self.c
        c.robot_status = 0x1000
        with patch.object(s.moteur, 'receive', wraps=s.moteur.receive) as receive:
            self.tick()
            s.command('stop', {})
            self.tick(.1)
            s.command('resume', {})
            s.brain.start(self.now + .2)
            self.tick(.2)
            for offset, flag in ((.3, 0), (.4, 0x1000), (.5, 0), (.6, 0x1000)):
                c.robot_status = flag
                self.tick(offset)
            receive.assert_not_called()
            # A sustained disconnect and reconnect establishes a new contact.
            c.robot_status = 0
            self.tick(.7)
            self.tick(1.1)
            c.robot_status = 0x1000
            with patch.object(s.moteur, 'reserve', return_value=None):
                self.tick(1.2)
                self.tick(1.6)
                c.robot_status = 0
                self.tick(1.7)
                self.tick(2.1)
                c.robot_status = 0x1000
                self.tick(2.2)
                self.tick(2.6)
            receive.assert_called_once_with('landing', situation='placed_on_charger')

    def test_put_down_survives_flicker_during_release(self):
        s, c = self.s, self.c
        with patch.object(s.moteur, 'reserve', return_value=None):
            c.robot_status = 8
            self.tick()
            c.robot_status = 0x1000
            self.tick(.1)
            self.assertFalse(s.moteur.pending)
            c.robot_status = 0
            self.tick(.2)
        self.assertEqual([(e.kind, e.situation) for e in s.moteur.pending], [('landing', 'put_down')])

    def test_pickup_applies_legacy_mood_once_per_edge(self):
        s = self.s
        with patch.object(s, '_mood_event') as mood, patch.object(s.moteur, 'reserve', return_value=None):
            self.tick()
            self.c.robot_status = 8
            self.tick(.1)
            self.tick(.2)
            mood.assert_called_once_with('souleve', apply_needs=True)
            self.assertEqual(s.moteur.pending[0].kind, 'pickup')

    def test_first_face_commits_milestone_and_submits_at_cooldown(self):
        s = self.s
        s.life = {'stade': 'adulte'}
        s.first_face_pending = True
        s.last_face_seen_at = self.now
        with patch.object(s.memoire, 'add_milestone') as milestone, \
                patch('cozmonaute.session.engine.threading.Thread') as thread:
            self.tick()
            args = thread.call_args.kwargs['args']
            self.assertEqual(args[0].situation, 'first_face')
            self.assertTrue(s.first_face_pending)
            with patch.object(s, '_try_play_companion_clip',
                              side_effect=lambda *a, on_admitted, **kw: on_admitted()):
                s._moteur_play(*args)
            self.assertFalse(s.first_face_pending)
            self.assertEqual(milestone.call_args.args[0], 'premier_visage')
            thread.reset_mock()
            s.last_face_seen_at = self.now + 6
            with patch.object(s.moteur, 'background'):
                self.tick(6)
            thread.assert_not_called()
            self.assertFalse(s.moteur.pending)

    def test_stale_face_is_refused_fast_and_fist_bump_waits_and_expires(self):
        s = self.s
        face = s.moteur.receive('face')
        with patch.object(s.moteur, '_probable', return_value=True):
            bump = s.moteur.receive('fist_bump')
        with patch('cozmonaute.session.engine.threading.Thread') as thread:
            self.tick()
            # No face seen recently: the greeting is refused now, not after 35 s.
            self.assertEqual([face.state, bump.state], ['refused', 'pending'])
            with patch.object(s.moteur, 'clock', return_value=self.now + 36), \
                    patch.object(s.moteur, 'background'):
                self.tick(36)
            self.assertEqual(bump.state, 'expired')
            thread.assert_not_called()

    def test_recent_face_admitted_after_glimpse_and_preempts_unstarted_freeplay(self):
        s = self.s
        build = s.moteur.receive('freeplay', situation='fun', family='idle')
        s.moteur.pending.remove(build)
        s.moteur.transition(build, 'reserved')
        s._moteur_build = build
        # Glimpsed 2 s ago: out of the 1.2 s in-view window, still greeted.
        s.last_face_seen_at = self.now - 2
        face = s.moteur.receive('face')
        with patch('cozmonaute.session.engine.threading.Thread') as thread, \
                patch.object(s.moteur, 'background'):
            self.tick()
        self.assertEqual(build.state, 'refused')
        self.assertIs(s._moteur_build, face)
        self.assertEqual(thread.call_args.kwargs['args'][0], face)

    def _admit_background(self, kind='freeplay', family='idle', situation='fun'):
        s = self.s
        clip = s.moteur.receive(kind, family=family, situation=situation)
        self.assertIs(s.moteur.reserve(wheels=True), clip)
        s.moteur.admit(clip, time.monotonic() + 8, media_grace=s.MOTEUR_MEDIA_GRACE_S)
        s.companion_busy_until = time.monotonic() + 8     # the clip holds the media channel
        return clip

    def test_face_just_after_freeplay_starts_is_admitted_within_two_seconds(self):
        """Review 2026-12-18: an active freeplay clip (or a 3.4 s look_for_cube) held the greeting back."""
        from pycozmo.anim import PreprocessedClip
        s, c = self.s, self.c
        c.cancel_anim = Mock()
        for situation, family in (('fun', 'idle'), ('look_for_cube', 'objects')):
            with self.subTest(situation=situation):
                s.moteur.cooldowns.clear()
                s._moteur_face_due = 0
                s._moteur_face_greeted = False   # each subtest starts with a new arrival
                clip = self._admit_background(family=family, situation=situation)
                # A face appears just after the clip started.
                s.last_face_seen_at = time.monotonic()
                with patch('cozmonaute.session.engine.threading.Thread') as thread, \
                        patch.object(s.moteur, 'background'):
                    self.tick(time.monotonic() - self.now)
                face = thread.call_args.kwargs['args'][0]
                self.assertEqual((face.kind, face.state), ('face', 'reserved'))
                with patch.object(s, '_build_expression_clip', return_value=PreprocessedClip({0: []})), \
                        patch.object(s.motion, 'play_clip', return_value=None):
                    s._moteur_play(*thread.call_args.kwargs['args'])
                self.assertEqual(face.state, 'admitted')
                self.assertEqual(clip.state, 'interrupted')
                c.cancel_anim.assert_called()
                self.assertLess(face.admitted_at - face.received_at, 2)
                s.moteur.finish()
                s.companion_busy_until = 0
                c.cancel_anim.reset_mock()

    def test_face_waits_behind_an_urgent_reaction_clip(self):
        s = self.s
        landing = s.moteur.receive('landing')
        self.assertIs(s.moteur.reserve(wheels=True), landing)
        s.moteur.admit(landing, time.monotonic() + 8)
        s.companion_busy_until = time.monotonic() + 8
        s.last_face_seen_at = time.monotonic()
        with patch('cozmonaute.session.engine.threading.Thread') as thread, \
                patch.object(s.moteur, 'background'):
            self.tick(time.monotonic() - self.now)
        thread.assert_not_called()
        self.assertIs(s.moteur.active, landing)
        self.assertEqual([event.kind for event in s.moteur.pending], ['face'])

    def test_cube_inspect_rechecks_freshness_at_reservation_and_playback(self):
        s, c = self.s, self.c
        from types import SimpleNamespace
        c.head_angle = SimpleNamespace(radians=0.0)
        s.camera_enabled = True
        s._marker_catalog = object()
        s.cube_connections[7] = {'type': 'Block_LIGHTCUBE2'}
        s.cube_seen = {'at': time.monotonic(), 'xy': (100, 0), 'name': 'x', 'distance': 134, 'normals': ()}
        # Queued fresh, reserved after the sighting expired: look for the cube.
        queued = s.moteur.receive('freeplay', situation='cube_inspect', family='objects')
        s.cube_seen['at'] = time.monotonic() - 30
        with patch('cozmonaute.session.engine.threading.Thread') as thread, \
                patch.object(s.moteur, 'background'), \
                patch.object(s.motion, 'head', return_value=None) as head:
            self.tick(time.monotonic() - self.now)
        thread.assert_not_called()
        self.assertEqual((queued.situation, queued.state), ('look_for_cube', 'admitted'))
        self.assertAlmostEqual(head.call_args.args[2], math.radians(-12))
        s._episode_cancel('test')
        s.moteur.cooldowns.clear()
        s.cube_seen['at'] = time.monotonic()
        # Reserved fresh, invalidated while the clip was being built.
        built = s.moteur.receive('freeplay', situation='cube_inspect', family='objects')
        with patch('cozmonaute.session.engine.threading.Thread') as thread, \
                patch.object(s.moteur, 'background'):
            self.tick(time.monotonic() - self.now)
        self.assertIs(thread.call_args.kwargs['args'][0], built)
        s.cube_seen = None
        with patch.object(s, '_build_expression_clip') as build, \
                patch.object(s.motion, 'play_clip') as play:
            s._moteur_play(*thread.call_args.kwargs['args'])
        play.assert_not_called()
        self.assertEqual((built.state, built.situation), ('pending', 'cube_inspect'))
        built.retry_at = -math.inf
        with patch('cozmonaute.session.engine.threading.Thread') as thread, \
                patch.object(s.moteur, 'background'), \
                patch.object(s.motion, 'head', return_value=None):
            self.tick(time.monotonic() - self.now)
        thread.assert_not_called()
        self.assertEqual((built.situation, built.state), ('look_for_cube', 'admitted'))

    def test_docked_with_face_refuses_pre_queued_song_and_rests_peekaboo(self):
        s, c = self.s, self.c
        s.moteur.next_sing = s.moteur.next_trick = math.inf
        song = s.moteur.receive('sing')
        building = s.moteur.receive('trick', situation='fun')
        s.moteur.pending.remove(building)
        s.moteur.transition(building, 'reserved')
        s._moteur_build = building
        # A social clip just played: social is resting.
        s.moteur.freeplay.admitted('social')
        s.moteur.next_peekaboo = s.moteur.next_freeplay = 0
        s.last_face_seen_at = time.monotonic()
        s._moteur_face_due = math.inf
        c.robot_status = 0x1000
        with patch('cozmonaute.session.engine.threading.Thread') as thread, \
                patch.object(s, '_event') as journal:
            self.tick(time.monotonic() - self.now)
            self.tick(time.monotonic() - self.now + .5)
        self.assertEqual(song.state, 'refused')
        self.assertEqual(building.state, 'refused')
        # Only calm-mode work may be in flight now (a calm family clip).
        self.assertIn(getattr(s._moteur_build, 'family', None), (None, 'calm'))
        lines = [call.args[0] for call in journal.call_args_list]
        self.assertIn(f'{song.id} sing/sing refused (on_charger)', lines)
        self.assertIn(f'{building.id} trick/fun refused (on_charger)', lines)
        self.assertFalse([event for event in s.moteur.pending if event.kind == 'peekaboo'])
        started = [call.kwargs['args'][0] for call in thread.call_args_list]
        self.assertFalse([event for event in started if event.kind in ('sing', 'trick', 'peekaboo')])
        # Playback recheck: a song reserved before docking never starts after it.
        late = s.moteur.receive('sing')
        s.moteur.pending.remove(late)
        s.moteur.transition(late, 'reserved')
        s._moteur_build = late
        with patch.object(s, '_build_expression_clip'), patch.object(s.motion, 'play_clip') as play:
            s._moteur_play(late, c, s.brain_generation, True)
        play.assert_not_called()
        self.assertEqual(late.state, 'pending')

    def test_look_for_cube_detects_only_a_frame_taken_after_the_head_lowered(self):
        from types import SimpleNamespace
        s, c = self.s, self.c
        place(c)
        c.head_angle = SimpleNamespace(radians=math.radians(20))
        s.camera_enabled = True
        s.raw_image = object()
        s.raw_image_at = self.now
        s.raw_image_head = math.radians(20)
        s._marker_catalog = object()
        s.cube_connections[7] = {'type': 'Block_LIGHTCUBE2'}
        event = s.moteur.receive('freeplay', situation='look_for_cube', family='objects')
        s.moteur.pending.remove(event)
        with patch.object(s.motion, 'head', return_value=None):
            s._moteur_look_for_cube(event, c, self.now)
        with patch.object(s, '_marker_catalog_loaded', return_value=object()), \
                patch.object(s.motion, 'head', return_value=None), \
                patch.object(s, '_camera_activity'), \
                patch('cozmonaute.session.cube_activities.threading.Thread') as thread:
            # Head still travelling: no look yet, the request stays armed.
            s._cube_watch_tick(self.now + .1)
            # Settled, but the newest frame predates the lowering.
            s._cube_watch_tick(self.now + .9)
            thread.assert_not_called()
            self.assertTrue(s.cube_look_wanted)
            # A frame captured after the head came down: detected.
            c.head_angle.radians = s.raw_image_head = math.radians(-12)
            s.raw_image_at = self.now + .85
            s._cube_watch_tick(self.now + .9)
            thread.assert_called_once()
            self.assertAlmostEqual(thread.call_args.kwargs['args'][2], -12)
            self.assertTrue(thread.call_args.kwargs['args'][3])
            # A frame that never comes gives up explicitly, not with a head-up look.
            thread.reset_mock()
            s.cube_watch_worker = None
            s._episode_cancel('test')
            retry = s.moteur.receive('freeplay', situation='look_for_cube', family='objects')
            s.moteur.pending.remove(retry)
            s._moteur_look_for_cube(retry, c, self.now + 10)
            c.head_angle.radians = s.raw_image_head = math.radians(20)
            s._cube_watch_tick(self.now + 11.9)
            thread.assert_not_called()
            self.assertEqual(s.look_recent[-1], 'stale_image')
            self.assertFalse(s.cube_look_wanted)

    def test_session_events_replenish_needs_without_changing_battery(self):
        s = self.s
        model = s.moteur.needs.model
        voltage = self.c.battery_voltage
        model.levels.update(dict.fromkeys(NeedId, 0))
        s._mood_event('visage_vu')
        self.assertGreater(model.level(NeedId.PLAY), 0)
        self.assertEqual(model.level(NeedId.ENERGY), 0)
        self.c.robot_status = 0x2000
        self.tick()
        self.tick(s.MOTEUR_CHARGE_INTERVAL_S)
        self.assertGreater(model.level(NeedId.ENERGY), 0)
        s._remember('jeu_fini', data={'jeu': 'test', 'gagne': True})
        self.assertIs(model.bracket(NeedId.PLAY), Bracket.FULL)
        self.assertIs(model.bracket(NeedId.ENERGY), Bracket.FULL)
        s._mood_event('entretien')
        self.assertIs(model.bracket(NeedId.REPAIR), Bracket.FULL)
        self.assertEqual(model.num_damaged_parts, 0)
        self.assertEqual(self.c.battery_voltage, voltage)
