"""Scripted companion days with the real outcome owner and a fake transport."""
from collections import Counter
from itertools import groupby
import random
import unittest
from unittest.mock import Mock

from cozmonaute import i18n
from cozmonaute.brain import CompanionBrain, Observation
from cozmonaute.goal_bandit import GoalBandit
from cozmonaute.simulateur import inject_faces
from test_outcomes import OutcomeFixture


class PolicyTests(unittest.TestCase):
    def test_disabled_matches_main_trace(self):
        # Recorded with main (1ce5c74) before adding the bandit argument.
        brain = CompanionBrain(random.Random(1), bandit=None)
        brain.start(0)
        actions = []
        for now in (200, 201, 202, 203, 260, 261, 262, 360, 361):
            obs = Observation(now, True, camera_ok=True, can_explore=now < 203,
                              connected_cube=now < 203, searching=now == 203)
            actions.append(brain.step(obs))
            self.assertIsNone(brain.goal_choice)
        self.assertEqual(actions, [
            [('look_for_cube',)], [('explore',)], [('search',)], [],
            [('react', 'bored')], [], [], [('search',)], [('react', 'bored')],
        ])

    def test_disabled_keeps_idle_wandering_during_exploration_cooldown(self):
        # Second main trace: the last walk comes from idle life.
        brain = CompanionBrain(random.Random(1), bandit=None)
        brain.start(0)
        self.assertEqual(brain.step(Observation(21, True, can_explore=True)), [('explore',)])
        self.assertEqual(brain.step(Observation(31, True, can_explore=True)), [])
        self.assertGreater(brain.next_explore_at, 41)
        self.assertEqual(brain.step(Observation(41, True, can_explore=True)), [('explore',)])

    def test_unrelated_outcomes_leave_counts_and_run_untouched(self):
        policy = GoalBandit()
        choice = policy.choose(Observation(100, True), 0, ['explore'])
        policy.observe(choice, 'success', 'route_finished')
        before = policy.snapshot()
        for cause in ('stop', 'companion_stopped', 'disconnected', 'erased', 'controller_error',
                      'replaced', 'suppressed', 'not_started', 'revoked', 'unknown'):
            for status in ('interrupted', 'failed'):
                with self.subTest(status=status, cause=cause):
                    policy.observe(choice, status, cause)
                    self.assertEqual(policy.snapshot(), before)

    def test_single_arm_limit_and_snapshot(self):
        policy = GoalBandit()
        obs = Observation(100, True)
        for _ in range(policy.MAX_RUN):
            choice = policy.choose(obs, 0, ['explore'])
            policy.observe(choice, 'failed', 'obstacles')
        self.assertIsNone(policy.choose(obs, 0, ['explore']))
        snapshot = policy.snapshot()
        self.assertEqual(snapshot['contexts'][choice.context]['explore'], {'count': 3, 'reward': -3})
        snapshot['contexts'].clear()
        self.assertTrue(policy.snapshot()['contexts'])

    def test_vetoes(self):
        for fields in (dict(mood={'calme': -.45}), dict(mood={'calme': -.8}), dict(needs={'repos': .1}), dict(quiet=True),
                       dict(day_phase='nuit'), dict(cliff=True), dict(picked_up=True),
                       dict(wheels_allowed=False), dict(gesture='stop'), dict(battery_voltage=3.1)):
            with self.subTest(fields=fields):
                brain = CompanionBrain(random.Random(7), bandit=GoalBandit())
                brain.start(0)
                actions = brain.step(Observation(200, True, camera_ok=True, can_explore=True,
                                                 connected_cube=True, **fields))
                self.assertIsNone(brain.goal_choice)
                self.assertFalse({'explore', 'search', 'look_for_cube'} & {a[0] for a in actions})

    def test_refused_candidates_are_never_scored(self):
        brain = CompanionBrain(random.Random(1), bandit=GoalBandit(42))
        brain.start(0)
        refused = {goal: {'refused': True} for goal in ('explore', 'look_for_cube')}
        actions = brain.step(Observation(200, True, camera_ok=True, can_explore=True, connected_cube=True,
                                         whim_available=True, whims=refused))
        self.assertEqual(actions, [('search',)])
        self.assertEqual(brain.goal_choice.scores, {'search': 'new'})

    def test_seed_and_cooldowns(self):
        def run(seed):
            brain = CompanionBrain(random.Random(1), bandit=GoalBandit(seed))
            brain.start(0)
            actions = brain.step(Observation(200, True, camera_ok=True, can_explore=True, connected_cube=True))
            choice = brain.goal_choice
            self.assertEqual(set(choice.scores), {'look_for_cube', 'search', 'explore'})
            self.assertEqual(actions, [(choice.goal,)])
            self.assertEqual('seek_cube' in brain.memory.last, choice.goal == 'look_for_cube')
            self.assertEqual(brain.search_attempts, int(choice.goal == 'search'))
            self.assertEqual(brain.next_explore_at > 200, choice.goal == 'explore')
            return choice
        self.assertEqual(run(42), run(42))
        run(0)
        run(1)


class ScriptedDays(OutcomeFixture, unittest.TestCase):
    def test_search_detection_without_bandit_records_success_once(self):
        s = self.session
        s.brain.bandit = None
        s.autonomy = s.camera_enabled = True
        self.client.enable_camera = Mock()
        self.now += 119
        inject_faces(s, [], at=self.now)
        self.decide(1, camera_ok=True)
        self.assertTrue(s.searching)
        inject_faces(s, [(80, 60, 50, 50)], at=self.now)
        s._search_tick(self.now)
        result, = self.outcomes('search')
        self.assertEqual((result['status'], result['cause']), ('success', 'face_detected'))

    def test_full_erasure_resets_policy_and_pending_choice(self):
        s = self.session
        s.brain.bandit = policy = GoalBandit(42)
        obs = Observation(100, True, face=True, people=(('Alex', 2, None),))
        choice = policy.choose(obs, 0, ['search'])
        policy.observe(choice, 'success', 'face_detected')
        self.assertIn('person=known', choice.context)
        self.explore()
        self.assertIsNotNone(s.brain.goal_choice)
        s.memory_erase({'portee': 'tout'})
        s._stop_companion('cleanup')
        self.assertIsNone(s.brain.goal_choice)
        self.assertEqual(policy.snapshot(), GoalBandit(42).snapshot())

    def test_french_journal_only_shows_matching_scores(self):
        self.addCleanup(i18n.set_language, i18n.language())
        i18n.set_language('fr')
        s = self.session
        policy = GoalBandit()
        obs = Observation(100, True)
        policy.observe(policy.choose(obs, 0, ['explore']), 'success', 'route_finished')
        choice = policy.choose(obs, 0, ['search', 'explore'])
        s.goal_journal.offer('explore', [], None, 0, choice)
        s.goal_journal.offer('search', [], None, 0, choice)
        s.goal_journal.pending.join()
        line, = [row['message'] for row in s.event_journal.records() if 'UCB' in row['message']]
        self.assertIn('Scores UCB', line)
        self.assertIn('explore=0.750, search=non essayé', line)
        self.assertNotIn(choice.context, line)

    def test_cliff_overrides_result_once_and_scores_stay_out_of_storage(self):
        s = self.session
        s.brain.bandit = policy = GoalBandit()
        self.explore()
        s.goal_journal.pending.join()
        line, = [row['message'] for row in s.event_journal.records() if 'UCB' in row['message']]
        self.assertIn('UCB scores: explore=untried', line)
        self.assertNotIn('person=', line)
        s.motion.wheels('compagnon', self.client, 20, 20)
        self.sim.place_robot(self.sim.world.table.x_max - 30, 100)
        self.sim.world.drive(20, 20)
        self.sim.advance(1)
        self.client.robot_status = self.sim.status_flags()
        s.motion.state_updated()
        s.command('stop', {})
        s._goal_tick(self.now)
        result, = self.outcomes('explore')
        self.assertNotIn('_choice', result)
        self.assertEqual(policy.snapshot()['last'], ('explore', 'interrupted', 'cliff'))
        arms, = policy.snapshot()['contexts'].values()
        self.assertEqual(arms['explore'], {'count': 1, 'reward': -1})
        self.assertTrue(s.motion.stop_latched)

    def days(self, policy):
        s = self.session
        s.brain = CompanionBrain(random.Random(1), bandit=policy)
        s.autonomy = s.camera_enabled = True
        self.client.enable_camera = Mock()
        counts = Counter()
        history = []
        revoked = 0
        for day in range(16):
            for phase in ('matin', 'soiree'):
                # Independent awake windows, same session and learned counts.
                s.brain.start(self.now)
                s.motion.history.clear()
                self.now += 119
                inject_faces(s, [], at=self.now)
                self.decide(1, day_phase=phase, camera_ok=True, can_explore=True)
                morning = phase == 'matin'
                if s.searching:
                    goal = 'search'
                    self.now += 1 if morning else s.SEARCH_LIMIT
                    s.state_at = self.now
                    inject_faces(s, [(80, 60, 50, 50)] if morning else [], at=self.now)
                    s._search_tick(self.now)
                else:
                    goal = 'explore'
                    self.assertIsNotNone(s.explore, (day, phase, s.brain.reason))
                    if morning:
                        s.motion.wheels('compagnon', self.client, 20, 20)
                        self.sim.pick_up()
                        self.client.robot_status = self.sim.status_flags()
                        s.motion.state_updated()
                    self.now += 120
                    s.state_at = self.now
                    s._explore_tick(self.now)
                    self.sim.put_down()
                    self.client.robot_status = self.sim.status_flags()
                self.assertFalse(s._goals)
                counts[phase, goal] += 1
                history.append(goal)
                revoked += sum(entry['revoked'] and entry['stopped_by'] != 'finished' for entry in s.motion.history)
        return counts, history, revoked

    def test_ab(self):
        baseline, _, before = self.days(None)
        policy = GoalBandit(42)
        learned, history, after = self.days(policy)
        self.assertEqual(baseline['matin', 'explore'], 16)
        self.assertGreaterEqual(learned['matin', 'search'], 12)
        self.assertGreaterEqual(learned['soiree', 'explore'], 12)
        self.assertLessEqual(after, before)
        self.assertLessEqual(max(len(list(group)) for _, group in groupby(history)), policy.MAX_RUN)
        stats = policy.snapshot()['contexts']
        self.assertEqual(len(stats), 2)
        self.assertEqual(sum(row['count'] for arms in stats.values() for row in arms.values()), 32)
        for context, arms in stats.items():
            preferred = 'search' if context.startswith('matin/') else 'explore'
            self.assertGreater(arms[preferred]['reward'], 0)
            self.assertLess(arms['explore' if preferred == 'search' else 'search']['reward'], 0)
