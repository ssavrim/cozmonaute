"""Budgeted curiosity for cube skills: scores, budgets, vetoes and scripted simulator days."""
from itertools import groupby
import os
import random
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from cozmonaute.memoire import Memoire
from cozmonaute.robot import RobotSession

from cozmonaute.brain import CompanionBrain, Observation
from cozmonaute.curiosity import CubeCuriosity
from cozmonaute.goal_bandit import GoalBandit
from cozmonaute.simulateur import inject_faces
from test_outcomes import OutcomeFixture


def cube_obs(now=1000., **fields):
    base = dict(camera_ok=True, connected_cube=True, day_phase='matin')
    base.update(fields)
    return Observation(now, True, **base)


def curiosity(**kwargs):
    day = kwargs.pop('day', ['2026-12-14'])
    cur = CubeCuriosity(day_clock=lambda: day[0], **kwargs)
    cur.day = day
    return cur


STATE = 'matin/cube=connected/person=absent'


class ScoreTests(unittest.TestCase):
    def test_state_is_symbolic_and_coarse(self):
        cur = curiosity()
        self.assertEqual(cur.state(cube_obs()), STATE)
        self.assertEqual(cur.state(cube_obs(cube_seen=True, face=True, day_phase='nuit')),
                         'other/cube=seen/person=present')
        self.assertEqual(cur.state(Observation(0, True, day_phase='nuit')), 'other/cube=none/person=unknown')

    def test_novelty_fades_with_decayed_visits_and_is_bounded(self):
        cur = curiosity()
        first = cur.bonuses(cube_obs(), 0, ['look_for_cube'])['look_for_cube']
        self.assertEqual(first, (cur.NOVELTY_WEIGHT, cur.NOVELTY_WEIGHT, 0.))
        seen = []
        for _ in range(4):
            cur._apply(STATE, 'explore', 'route_finished', 'success')
            seen.append(cur.bonuses(cube_obs(), 0, ['look_for_cube'])['look_for_cube'][0])
        self.assertEqual(seen, sorted(seen, reverse=True))
        self.assertLess(seen[-1], first[0])
        self.assertGreater(seen[-1], 0)
        # Visits themselves decay, so a state not seen for a while becomes novel again.
        for _ in range(200):
            cur._apply('other/cube=none/person=unknown', 'search', 'timeout', 'failed')
        self.assertGreater(cur.bonuses(cube_obs(), 0, ['look_for_cube'])['look_for_cube'][0], .39)

    def test_only_cube_skills_are_boosted(self):
        self.assertEqual(curiosity().bonuses(cube_obs(), 0, ['explore', 'search']), {})

    def feed(self, cur, causes, goal='look_for_cube'):
        for cause in causes:
            status = 'success' if cause == 'cube_found' else 'failed'
            cur._apply(STATE, goal, cause, status)
        return cur.bonuses(cube_obs(), 0, [goal]).get(goal, (0, 0, 0))

    def test_surprise_follows_inconsistent_predictions_only(self):
        found, lost = 'cube_found', 'cube_not_found'
        mixed = self.feed(curiosity(), [found, lost, found, lost, found])
        always_found = self.feed(curiosity(), [found] * 5)
        always_lost = self.feed(curiosity(), [lost] * 5)
        self.assertGreater(mixed[2], 0)
        self.assertEqual((always_found[2], always_lost[2]), (0, 0))
        self.assertLessEqual(mixed[2], CubeCuriosity.SURPRISE_WEIGHT)
        self.assertLessEqual(mixed[0], CubeCuriosity.MAX_BONUS)
        # Too few trials: nothing yet, whatever the outcomes.
        self.assertEqual(self.feed(curiosity(), [found, lost])[2], 0)

    def test_play_cube_follows_game_status_and_ignores_aborts(self):
        cur = curiosity()
        for status in ('success', 'failed', 'success', 'failed'):
            cur._apply(STATE, 'play_cube', 'game_finished', status)
        cur._apply(STATE, 'play_cube', 'game_aborted', 'failed')
        row = cur.snapshot()['skills'][STATE + '|play_cube']
        self.assertEqual(row['n'], 4)
        self.assertGreater(row['error'], 0)

    def test_irrelevant_outcomes_do_not_teach_the_skill(self):
        cur = curiosity()
        for cause in ('stop', 'disconnected', 'revoked', 'replaced', 'erased', 'search_stopped'):
            cur._apply(STATE, 'look_for_cube', cause, 'interrupted')
        row, = cur.snapshot()['skills'].values()
        self.assertEqual((row['n'], row['unsafe']), (0, 0))

    def test_safety_stop_marks_skill_unreliable_in_that_state(self):
        for cause in ('cliff', 'picked_up', 'obstacles'):
            cur = curiosity()
            self.feed(cur, ['cube_found', 'cube_not_found', 'cube_found'])
            self.assertIn('look_for_cube', cur.bonuses(cube_obs(), 0, ['look_for_cube']))
            cur._apply(STATE, 'look_for_cube', cause, 'interrupted')
            self.assertEqual(cur.bonuses(cube_obs(), 0, ['look_for_cube']), {})
            # Another state is unaffected.
            self.assertIn('look_for_cube', cur.bonuses(cube_obs(day_phase='soiree'), 0, ['look_for_cube']))


class BudgetTests(unittest.TestCase):
    def test_session_budget_is_bounded(self):
        cur = curiosity()
        cur.COOLDOWN_S = 0
        for i in range(cur.SESSION_BUDGET):
            obs = cube_obs(now=1000. + i, day_phase=('matin', 'journee', 'soiree')[i % 3])
            self.assertTrue(cur.bonuses(obs, 0, ['look_for_cube']), i)
            cur.spend(obs)
        self.assertEqual(cur.bonuses(cube_obs(now=2000., day_phase='other'), 0, ['look_for_cube']), {})
        self.assertEqual(cur.snapshot()['session_spent'], cur.SESSION_BUDGET)

    def test_day_budget_is_bounded_and_resets_the_next_day(self):
        cur = curiosity()
        cur.COOLDOWN_S, cur.SESSION_BUDGET, cur.DAY_BUDGET = 0, 99, 2
        for i, phase in enumerate(('matin', 'soiree')):
            cur.spend(cube_obs(now=i, day_phase=phase))
        self.assertEqual(cur.bonuses(cube_obs(now=9, day_phase='journee'), 0, ['look_for_cube']), {})
        cur.day[0] = '2026-12-15'
        self.assertTrue(cur.bonuses(cube_obs(now=9, day_phase='journee'), 0, ['look_for_cube']))

    def test_cooldown_and_habituation(self):
        cur = curiosity()
        cur.spend(cube_obs(now=1000.))
        later = 1000. + cur.COOLDOWN_S
        # The same novelty never attracts twice in a row, even after the cooldown.
        self.assertEqual(cur.bonuses(cube_obs(now=later), 0, ['look_for_cube']), {})
        self.assertEqual(cur.bonuses(cube_obs(now=1100., day_phase='soiree'), 0, ['look_for_cube']), {})
        self.assertTrue(cur.bonuses(cube_obs(now=later, day_phase='soiree'), 0, ['look_for_cube']))

    def test_every_discomfort_silences_curiosity(self):
        cur = curiosity()
        calm = {}
        for name, fields in (('quiet', dict(quiet=True)), ('sleepy', dict(sleepy=True)), ('rest', dict(rest_requested=True)),
                             ('cliff', dict(cliff=True)), ('pickup', dict(picked_up=True)), ('falling', dict(falling=True)),
                             ('charger', dict(on_charger=True)), ('wheels', dict(wheels_allowed=False)),
                             ('stop', dict(gesture='stop')), ('tired', dict(needs={'repos': .59})),
                             ('upkeep', dict(needs={'entretien': .05}))):
            with self.subTest(name):
                self.assertEqual(cur.bonuses(cube_obs(**fields), 0, ['look_for_cube']), calm)
        self.assertEqual(cur.bonuses(cube_obs(), -.01, ['look_for_cube']), calm)
        self.assertTrue(cur.bonuses(cube_obs(), 0, ['look_for_cube']))

    def test_day_budget_and_scores_are_rebuilt_from_outcome_records(self):
        today, old = '2026-12-14T09:00:00.000Z', '2026-12-13T21:00:00.000Z'

        def row(at, cause, curious, state=STATE, goal='look_for_cube', status='success'):
            return {'id': 1, 'a': at, 'donnees': {'goal': goal, 'cause': cause, 'status': status,
                                                  'curiosity': {'state': state, 'curious': curious}}}
        rows = [row(today, 'cube_found', True), row(today, 'cube_not_found', True, status='failed'),
                row(old, 'cube_found', True), row(old, 'cliff', False, state='other/cube=none/person=absent',
                                                  status='interrupted'),
                {'id': 9, 'a': today, 'donnees': {'goal': 'explore'}},        # no curiosity data: ignored
                {'id': 8, 'a': today, 'donnees': {'curiosity': 'garbage'}}]
        cur = curiosity(source=lambda: rows)
        cur.DAY_BUDGET = 3
        self.assertTrue(cur.bonuses(cube_obs(day_phase='soiree'), 0, ['look_for_cube']))
        snap = cur.snapshot()
        self.assertEqual(snap['day_spent'], {'2026-12-14': 2})
        self.assertEqual(snap['session_spent'], 0)
        self.assertEqual(snap['skills'][STATE + '|look_for_cube']['n'], 3)
        self.assertEqual(snap['skills']['other/cube=none/person=absent|look_for_cube']['unsafe'], 1)
        cur.DAY_BUDGET = 2
        self.assertEqual(cur.bonuses(cube_obs(day_phase='soiree'), 0, ['look_for_cube']), {})

    def test_restart_after_window_rollover_and_first_untried_arm(self):
        with TemporaryDirectory() as root:
            m = Memoire(root)
            m.curiosity_limit = CubeCuriosity.DAY_BUDGET
            self.addCleanup(m.close)
            m.open(123)
            for _ in range(m.curiosity_limit):
                m.record('objectif_termine', data={'goal': 'look_for_cube', 'cause': 'cube_found',
                         'status': 'success', 'curiosity': {'curious': True, 'state': STATE, 'day': '2026-12-14'}})
            for _ in range(101):
                m.record('objectif_termine', data={'goal': 'react'})
            m.close()
            m.open(123)
            cur = curiosity(source=m.curiosity_history)
            policy = GoalBandit(curiosity=cur)
            obs = cube_obs(day_phase='soiree')
            choice = policy.choose(obs, 0, ['explore'])
            info = cur.predict(obs, choice.goal, choice)
            cur.observe(dict(curiosity=info, goal='explore', cause='route_finished', status='success'))
            self.assertFalse(cur.bonuses(cube_obs(now=2000, day_phase='soiree'), 0, ['look_for_cube']))
            self.assertEqual(cur.snapshot()['day_spent'], {'2026-12-14': m.curiosity_limit})
            self.assertEqual(cur.snapshot()['skills'], {})
            m.erase('tout')
            self.assertEqual(m.curiosity_history(), ())
            m.close()

    def test_erasure_never_rebuilds_from_a_draining_window(self):
        source = Mock(return_value=[])
        cur = curiosity(source=source)
        cur.reset(erased=True)
        cur.bonuses(cube_obs(), 0, ['look_for_cube'])
        source.assert_not_called()

    def test_unavailable_memory_is_retried_not_fatal(self):
        windows = iter([None, RuntimeError('closed'), []])

        def source():
            window = next(windows)
            if isinstance(window, Exception):
                raise window
            return window
        cur = curiosity(source=source)
        for _ in range(2):
            self.assertFalse(cur.bonuses(cube_obs(), 0, ['look_for_cube']))
        self.assertTrue(cur.bonuses(cube_obs(), 0, ['look_for_cube']))
        self.assertTrue(cur._replayed)


def tied_bandit(seed=0, **kwargs):
    """Both arms equally good in the context, so only curiosity can tell them apart."""
    cur = curiosity(**kwargs)
    policy = GoalBandit(seed, curiosity=cur)
    obs = cube_obs()
    for goal, cause in (('look_for_cube', 'cube_found'), ('explore', 'route_finished')):
        policy.observe(policy.choose(obs, 0, [goal]), 'success', cause)
    return policy, cur, obs


class BanditIntegrationTests(unittest.TestCase):
    def test_curiosity_breaks_a_tie_toward_the_cube_and_spends_budget(self):
        for seed in range(6):
            with self.subTest(seed=seed):
                policy, cur, obs = tied_bandit(seed)
                choice = policy.choose(obs, 0, ['explore', 'look_for_cube'])
                self.assertEqual((choice.goal, choice.curious), ('look_for_cube', True))
                self.assertEqual(choice.state, STATE)
                self.assertEqual(choice.bonus['look_for_cube'][0], cur.NOVELTY_WEIGHT / (1 + cur._visits.get(STATE, 0)) ** .5
                                 if cur._visits.get(STATE) else cur.NOVELTY_WEIGHT)
                self.assertEqual(choice.scores['look_for_cube'], choice.scores['explore'])
                self.assertEqual(cur.snapshot()['session_spent'], 0)    # a choice alone costs nothing
                info = cur.predict(obs, choice.goal, choice)             # dispatch commits the budget
                self.assertEqual(info['day'], cur.day_clock())
                self.assertEqual(cur.snapshot()['session_spent'], 1)
                self.assertEqual(policy.snapshot()['curiosity']['session_spent'], 1)

    def test_a_choice_never_dispatched_is_not_charged(self):
        policy, cur, obs = tied_bandit(0)
        self.assertTrue(policy.choose(obs, 0, ['explore', 'look_for_cube']).curious)
        self.assertEqual((cur.snapshot()['session_spent'], cur.snapshot()['day_spent']), (0, {}))

    def test_a_failed_scan_is_a_zero_reward_trial_with_or_without_curiosity(self):
        for cur in (None, curiosity()):
            policy = GoalBandit(0, curiosity=cur)
            choice = policy.choose(cube_obs(), 0, ['look_for_cube'])
            policy.observe(choice, 'failed', 'cube_not_found')
            rows = [arm for arms in policy._stats.values() for arm in arms.values()]
            self.assertEqual(rows, [{'count': 1, 'reward': 0.}])

    def test_a_clearly_better_arm_is_never_overridden(self):
        policy = GoalBandit(0, curiosity=curiosity())
        obs = cube_obs()
        policy.observe(policy.choose(obs, 0, ['look_for_cube']), 'failed', 'cliff')
        for _ in range(2):
            policy.observe(policy.choose(obs, 0, ['explore']), 'success', 'route_finished')
        choice = policy.choose(obs, 0, ['explore', 'look_for_cube'])
        self.assertEqual((choice.goal, choice.curious), ('explore', False))
        self.assertEqual(policy.curiosity.snapshot()['session_spent'], 0)

    def test_without_cube_candidates_the_stream_is_identical(self):
        def run(cur):
            policy = GoalBandit(5, curiosity=cur)
            picks = []
            for i in range(30):
                obs = cube_obs(now=i * 400., day_phase=('matin', 'journee', 'soiree')[i % 3])
                choice = policy.choose(obs, 0, ['explore', 'search'])
                picks.append((choice.goal, choice.scores))
                policy.observe(choice, 'success', 'route_finished' if choice.goal == 'explore' else 'face_detected')
            return picks
        self.assertEqual(run(None), run(curiosity()))

    def test_disabled_snapshot_has_no_curiosity_key(self):
        self.assertNotIn('curiosity', GoalBandit().snapshot())

    def test_reset_clears_curiosity(self):
        policy, cur, obs = tied_bandit()
        policy.choose(obs, 0, ['explore', 'look_for_cube'])
        policy.reset()
        self.assertEqual(policy.snapshot(), GoalBandit(curiosity=curiosity()).snapshot())

    def test_failed_scans_do_not_stay_untried_or_repeat_forever(self):
        cur = curiosity()
        policy = GoalBandit(curiosity=cur)
        obs = cube_obs()
        for _ in range(policy.MAX_RUN):
            choice = policy.choose(obs, 0, ['look_for_cube'])
            policy.observe(choice, 'failed', 'cube_not_found')
            cur._apply(choice.state, choice.goal, 'cube_not_found', 'failed')
        self.assertIsNone(policy.choose(obs, 0, ['look_for_cube']))
        self.assertEqual(cur.bonuses(obs, 0, ['look_for_cube']), {})

    def test_activation_requires_both_flags(self):
        for enabled, curious in (('0', '0'), ('0', '1'), ('1', '0'), ('1', '1')):
            with self.subTest(enabled=enabled, curious=curious), patch.dict(os.environ, {
                    'COZMONAUTE_GOAL_BANDIT': enabled, 'COZMONAUTE_CURIOSITY': curious}):
                session = RobotSession()
                try:
                    policy = session.brain.bandit
                    self.assertEqual(policy is not None, enabled == '1')
                    if policy:
                        self.assertEqual(policy.curiosity is not None, curious == '1')
                finally:
                    session.close()

    def test_unseen_arms_still_come_first(self):
        policy = GoalBandit(0, curiosity=curiosity())
        choice = policy.choose(cube_obs(), 0, ['explore', 'look_for_cube'])
        self.assertFalse(choice.curious)
        self.assertEqual(policy.curiosity.snapshot()['session_spent'], 0)


class BrainVetoTests(unittest.TestCase):
    CANDIDATES = {'explore', 'search', 'look_for_cube'}

    def brain(self):
        brain = CompanionBrain(random.Random(7), bandit=GoalBandit(curiosity=curiosity()))
        brain.start(0)
        return brain

    def test_calm_needs_cliff_and_gate_vetoes_come_before_curiosity(self):
        for fields in (dict(mood={'calme': -.45}), dict(needs={'repos': .1}), dict(quiet=True), dict(sleepy=True),
                       dict(cliff=True), dict(picked_up=True), dict(wheels_allowed=False), dict(gesture='stop'),
                       dict(battery_voltage=3.1), dict(rest_requested=True), dict(docking=True)):
            with self.subTest(fields=fields):
                brain = self.brain()
                actions = brain.step(Observation(200, True, camera_ok=True, can_explore=True,
                                                 connected_cube=True, **fields))
                self.assertIsNone(brain.goal_choice)
                self.assertEqual(brain.bandit.curiosity.snapshot()['session_spent'], 0)
                self.assertFalse(self.CANDIDATES & {a[0] for a in actions})

    def test_running_goals_and_animations_are_never_interrupted(self):
        # Exploring and a playing reaction return before any goal choice: curiosity is not even asked.
        for fields in (dict(exploring=True), dict(busy=True), dict(searching=True), dict(cube_playing=True)):
            with self.subTest(fields=fields):
                brain = self.brain()
                brain.bandit.choose = Mock(side_effect=AssertionError('curiosity consulted during a running activity'))
                actions = brain.step(Observation(200, True, camera_ok=True, can_explore=True,
                                                 connected_cube=True, **fields))
                self.assertFalse({'stop_search', 'halt', 'hand_stop'} & {a[0] for a in actions})
                self.assertIsNone(brain.goal_choice)

    def test_wanting_to_play_is_not_needed_and_not_changed(self):
        # The field context: low play desire. Curiosity must not touch needs or moods (read-only).
        brain = self.brain()
        needs, mood = {'jeu': .1, 'repos': .9}, {'envie_de_jouer': -.8}
        obs = Observation(200, True, camera_ok=True, connected_cube=True, needs=needs, mood=mood)
        brain.step(obs)
        self.assertEqual((needs, mood), ({'jeu': .1, 'repos': .9}, {'envie_de_jouer': -.8}))


class ScriptedCubeDays(OutcomeFixture, unittest.TestCase):
    """Real outcome owner, real controllers, fake transport and simulated table."""
    PHASES = ('matin', 'journee', 'matin', 'soiree')

    def window(self, phase, found, pick_up, count):
        s = self.session
        s.brain.start(self.now)
        s.motion.history.clear()
        self.now += 119
        inject_faces(s, [], at=self.now)
        self.decide(1, day_phase=phase, camera_ok=True, can_explore=True, connected_cube=True,
                    connected_cube_count=count)
        if s.cube_search is not None:
            goal = 'look_for_cube'
            if pick_up:
                s.motion.wheels('compagnon', self.client, 20, 20)
                self.sim.pick_up()
                self.client.robot_status = self.sim.status_flags()
                s.motion.state_updated()
                self.now += 1
                s._goal_tick(self.now)
                self.sim.put_down()
                self.client.robot_status = self.sim.status_flags()
            else:
                self.now += 5
                s.state_at = self.now
                s.cube_seen = {'at': self.now} if found else None
                s.cube_search.update(phase='look', step=s.CUBE_SEARCH_STEPS - 1, until=self.now)
                s._cube_search_tick(self.now)
                self.assertIsNone(s.cube_search)
            s._stop_cube_search()
        elif s.searching:
            goal = 'search'
            self.now += s.SEARCH_LIMIT
            s.state_at = self.now
            inject_faces(s, [], at=self.now)
            s._search_tick(self.now)
        else:
            goal = 'explore'
            self.assertIsNotNone(s.explore, s.brain.reason)
            self.now += 120
            s.state_at = self.now
            s._explore_tick(self.now)
        self.assertFalse(s._goals)
        self.now += 600
        return goal

    def days(self, bandit, pickup=False):
        s = self.session
        s.brain = CompanionBrain(random.Random(1), bandit=bandit)
        s.autonomy = s.camera_enabled = True
        self.client.enable_camera = Mock()
        history, revoked = [], 0
        self.curious_states = []
        outcomes = []
        for day in range(14):
            if bandit is not None and bandit.curiosity is not None:
                bandit.curiosity.day[0] = f'2026-12-{day + 1:02d}'
            for index, phase in enumerate(self.PHASES):
                goal = self.window(phase, found=(day + index) % 3 != 0, pick_up=pickup and day >= 9,
                                   count=min(3, 1 + day // 4))
                if day >= 9 and goal == 'look_for_cube':
                    pickup = False
                history.append(goal)
                s.memoire.flush()
                record = s.memoire.recent_outcomes[0]['donnees']
                self.assertEqual(record['goal'], goal)
                outcomes.append((goal, record['status'], record['cause']))
                choice = s.brain.goal_choice
                if choice and choice.curious and choice.goal == goal:
                    self.curious_states.append(choice.state)
                revoked += sum(e['revoked'] and e['stopped_by'] != 'finished' for e in s.motion.history)
        self.assertLessEqual(max(len(list(group)) for _, group in groupby(outcomes)), GoalBandit.MAX_RUN)
        return history, revoked

    def test_reactive_game_records_prediction_before_learning(self):
        s = self.session
        cur = curiosity()
        s.brain.bandit = GoalBandit(curiosity=cur)
        for status in ('completed', 'failed', 'completed'):
            slot = s._begin_goal(('play_cube',), cube_obs(cube_seen=True))
            s._end_goal(slot, status, 'game_finished')
        rows = self.outcomes('play_cube')
        self.assertEqual([r['curiosity'].get('prediction') for r in reversed(rows)], [None, 1., .5])
        skill, = cur.snapshot()['skills'].values()
        self.assertAlmostEqual(skill['error'], (1 + .25) / 2)
        self.assertEqual(cur.snapshot()['session_spent'], 0)

    def test_long_clip_keeps_its_full_reservation(self):
        from pycozmo.anim import PreprocessedClip
        s, c = self.session, self.client
        s.brain.bandit = GoalBandit(curiosity=curiosity())
        s.brain.bandit.choose = Mock(side_effect=AssertionError('roaming during playback'))
        c.enable_animations = c.play_anim_ppclip = Mock()
        s.vocalizations_enabled = False
        clip = PreprocessedClip({0: [], 12000: []})
        s._build_expression_clip = Mock(return_value=clip)
        self.assertTrue(s._try_play_companion_clip('test', None, s.brain_generation, c, False, 'bored'))
        end = self.now + 12.5
        self.assertEqual(s.companion_busy_until, end)
        for at in (end - 10, end - 1, end - .01):
            self.now = s.state_at = at
            obs = s._brain_observation(c, at)
            self.assertTrue(obs.busy)
            self.assertEqual(s.brain.step(obs), [])
            self.assertEqual(s.companion_busy_until, end)
        self.assertNotIn(('cancel',), c.commands)
        self.assertFalse(s._brain_observation(c, end).busy)

    def test_records_carry_curiosity_and_replay_to_the_same_scores(self):
        s = self.session
        cur = curiosity()
        s.brain.bandit = GoalBandit(3, curiosity=cur)
        history, revoked = self.days(s.brain.bandit)
        self.assertEqual(revoked, 0)
        self.assertIn('look_for_cube', history)
        records = s.memoire.events(kind='objectif_termine', limit=100)
        cube, = [r for r in records if r['donnees']['goal'] == 'look_for_cube'][:1]
        info = cube['donnees']['curiosity']
        self.assertTrue({'state', 'curious', 'prediction'} <= info.keys())
        self.assertNotIn('_choice', cube['donnees'])
        self.assertRegex(info['state'], r'^(matin|journee|soiree|other)/cube=\w+/person=\w+$')
        s.memoire.flush()
        rebuilt = CubeCuriosity(day_clock=cur.day_clock)
        rebuilt.replay(list(s.memoire.recent_outcomes))
        live, copy = cur.snapshot(), rebuilt.snapshot()
        self.assertEqual(live['skills'], copy['skills'])
        self.assertEqual(live['visits'], copy['visits'])

    def test_full_erasure_resets_curiosity_and_never_rebuilds(self):
        s = self.session
        cur = curiosity(source=lambda: s.memoire.recent_outcomes)
        s.brain.bandit = GoalBandit(3, curiosity=cur)
        self.days(s.brain.bandit)
        self.assertTrue(cur.snapshot()['visits'])
        s.memory_erase({'portee': 'tout'})
        self.assertEqual(cur.snapshot(), curiosity().snapshot())
        self.assertIsNone(s.brain.goal_choice)
        cur.bonuses(cube_obs(), 0, ['look_for_cube'])
        self.assertEqual(cur.snapshot()['skills'], {})

    def test_exploration_of_novel_cube_contexts_without_loops_or_revocations(self):
        baseline, before = self.days(GoalBandit(3), pickup=True)
        self.setUp_again()
        cur = curiosity()
        history, after = self.days(GoalBandit(3, curiosity=cur), pickup=True)
        # The first two windows with two cubes are new in the morning and daytime.
        self.assertEqual(baseline[16:18], ['explore', 'explore'])
        self.assertEqual(history[16:18], ['look_for_cube'] * 2)
        self.assertIn('matin/cube=connected2/person=absent', self.curious_states)
        self.assertIn('journee/cube=connected2/person=absent', self.curious_states)
        snap = cur.snapshot()
        # Bounded: per session and per simulated day.
        self.assertGreater(snap['session_spent'], 0)
        self.assertLessEqual(snap['session_spent'], cur.SESSION_BUDGET)
        self.assertTrue(all(count <= cur.DAY_BUDGET for count in snap['day_spent'].values()))
        # Curiosity changed real picks, in several novel cube contexts, and each one was paid from the budget.
        self.assertEqual(len(self.curious_states), snap['session_spent'])
        self.assertGreaterEqual(len(set(self.curious_states)), 2)
        self.assertTrue(all('cube=connected' in state for state in self.curious_states))
        self.assertNotEqual(history, baseline)
        # No repetition loop, and no extra gate revocation (the one scripted pickup is in both runs).
        self.assertEqual(before, after)
        self.assertEqual(before, 1)
        # The pickup made that skill unreliable in its context, so curiosity stopped paying for it there.
        self.assertTrue(any(row['unsafe'] for row in snap['skills'].values()))

    def setUp_again(self):
        """A fresh session and table for the second run of the same script."""
        self.session.close()
        self.clock.stop()
        self.setUp()
