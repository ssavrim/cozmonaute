"""Synthetic policy and session checks for the original engine."""

import math
import random
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from pycozmo.anim import AnimationGroupMember
from pycozmo.emotions import DecayGraph, Node
from pycozmo.needs import Bracket, NeedId

from cozmonaute.engine.policy import FAMILIES, Freeplay, Policy, TRIGGERS
from cozmonaute.reactions import TriggerLibrary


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


