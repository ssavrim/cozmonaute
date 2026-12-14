"""Associated history is bounded and independent of autonomous choices."""
from copy import deepcopy
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

from cozmonaute import i18n
from cozmonaute.goal_reasons import MAX_CITED, cited_outcomes, goal_journal_line
import test_outcomes


def row(ident, goal='explore', status='success', cause='exploration_finished', **extra):
    return {'id': ident, 'donnees': {'goal': goal, 'status': status, 'cause': cause, **extra}}


class PureReasonTests(unittest.TestCase):
    def test_no_history(self):
        self.assertEqual(goal_journal_line('explore', []), 'Goal explore: no earlier outcome recorded')

    def test_cites_three_newest_matching_records_only(self):
        rows = [row(9, goal='search'), row(8, status='failed', cause='stop'), row(7), row(6), row(5)]
        self.assertEqual([r['id'] for r in cited_outcomes(rows, 'explore')], [8, 7, 6])
        text = goal_journal_line('explore', rows)
        self.assertIn('records #8, #7, #6', text)
        self.assertIn('1 failed', text)
        self.assertIn('latest failed (stop requested)', text)
        self.assertEqual(MAX_CITED, 3)

    def test_deterministic_and_ignores_malformed_rows(self):
        rows = [{'id': 'x', 'donnees': {'goal': 'explore', 'status': 'success'}}, row(4, status='bogus'),
                {'donnees': None}, row(3)]
        self.assertEqual(goal_journal_line('explore', rows), goal_journal_line('explore', list(rows)))
        self.assertIn('records #3', goal_journal_line('explore', rows))

    def test_reaction_goals_match_their_reaction(self):
        rows = [row(2, goal='react', reaction='cube_gone'), row(1, goal='react', reaction='attention')]
        self.assertIn('records #1', goal_journal_line('react', rows, reaction='attention'))
        self.assertIn('react/attention', goal_journal_line('react', rows, reaction='attention'))

    def test_unsafe_tokens_never_leak(self):
        text = goal_journal_line('Bad Goal', [row(1, goal='Bad Goal')])
        self.assertIn('unknown', text)

    def test_bounded_scan_and_no_false_absence(self):
        def source():
            yield from (row(i, goal='search') for i in range(101, 1, -1))
            self.fail('read beyond window')
        self.assertEqual(cited_outcomes(source(), 'explore'), [])
        rows = [row(i, goal='search') for i in range(101, 1, -1)] + [row(1)]
        self.assertIn('no match among the last 100', goal_journal_line('explore', rows))

    def test_french_labels_and_unknown_cause(self):
        self.addCleanup(i18n.set_language, i18n.language())
        i18n.set_language('fr')
        text = goal_journal_line('explore', [row(1, status='interrupted', cause='picked_up')])
        self.assertIn('interrompu (soulevé)', text)
        self.assertIn('cause inconnue', goal_journal_line('explore', [row(1, cause='alice')]))


class JournalGoalTests(test_outcomes.OutcomeFixture, unittest.TestCase):
    def goal_lines(self):
        self.session.goal_journal.pending.join()
        return [r['message'] for r in self.session.event_journal.records() if r['message'].startswith(('Goal ', 'Objectif '))]

    def test_first_goal_has_no_citation_then_next_cites_stored_outcome(self):
        s = self.session
        self.explore()
        first, = self.goal_lines()
        self.assertIn('no earlier outcome recorded', first)
        s._end_goal('explore', 'completed', 'exploration_finished')
        s.memoire.flush()
        stored, = s.memoire.events(kind='objectif_termine')
        self.decide(21, can_explore=True)
        lines = self.goal_lines()
        self.assertEqual(len(lines), 2)
        self.assertIn('records #%d' % stored['id'], lines[1])
        self.assertIn('1 succeeded', lines[1])
        self.assertIn('latest success (exploration finished)', lines[1])
        self.assertTrue(set(map(int, re.findall(r'#(\d+)', lines[1]))) <= {stored['id']})

    def test_interrupted_outcome_is_cited_after_restart(self):
        s = self.session
        s.memoire.close()
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        s.memoire.root = Path(directory.name)
        s.memoire.open(1234)
        self.explore()
        s._interrupt_goals('picked_up')
        s.memoire.flush()
        stored, = s.memoire.events(kind='objectif_termine')
        s.memoire.close()
        s.memoire.open(1234)           # simulated restart: records persist
        self.decide(21, can_explore=True)
        self.assertIn('records #%d' % stored['id'], self.goal_lines()[-1])
        self.assertIn('latest interrupted (picked up)', self.goal_lines()[-1])

    def test_same_decision_with_and_without_matching_history(self):
        s = self.session
        initial = deepcopy(s.brain)
        now = self.now
        results = []
        for _ in range(2):
            self.now = now
            s.brain = deepcopy(initial)
            with patch.object(s.brain, 'step', wraps=s.brain.step) as step:
                with patch.object(s, '_begin_goal', wraps=s._begin_goal) as begin:
                    self.decide(21, can_explore=True)
                    step.assert_called_once()
                    results.append(([call.args[0] for call in begin.call_args_list], s.brain.state,
                                    s.brain.next_explore_at, s.explore is not None, s.motion.active))
            s._end_goal('explore', 'failed', 'obstacles')
            s.explore = None
            self.assertTrue(s.memoire.flush())
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[0][0], [('explore',)])
        first, second = self.goal_lines()
        self.assertIn('no earlier outcome', first)
        self.assertIn('latest failed (obstacles)', second)

    def test_committed_window_matches_sqlite_with_tied_timestamps(self):
        m = self.session.memoire
        with patch.object(m, 'clock', return_value=m.clock()):
            m.record('objectif_termine', data=row(1)['donnees'])
            for i in range(100):
                m.record('objectif_termine', data=row(i, goal='search')['donnees'])
            self.assertTrue(m.flush())
        self.assertEqual([r['id'] for r in m.recent_outcomes],
                         [r['id'] for r in m.events(limit=100, kind='objectif_termine')])
        self.decide(21, can_explore=True)
        self.assertIn('no match among the last 100', self.goal_lines()[0])

    def test_erasure_invalidates_history(self):
        m = self.session.memoire
        m.record('objectif_termine', data=row(1)['donnees'])
        self.assertTrue(m.flush())
        self.assertTrue(m.recent_outcomes)
        m.erase('tout')
        self.assertEqual(m.recent_outcomes, ())

    def test_snapshot_precedes_step_and_never_copies_reason(self):
        s = self.session
        step = s.brain.step

        def decide(obs):
            s.memoire.record('objectif_termine', data=row(1)['donnees'])
            s.memoire.flush()
            actions = step(obs)
            s.brain.reason = 'Hello Alice'
            return actions

        with patch.object(s.brain, 'step', decide):
            self.decide(21, can_explore=True)
        self.assertEqual(self.goal_lines(), ['Goal explore: no earlier outcome recorded'])

    def test_continuity_cube_count_changes_reaction_outcome_alone_does_not(self):
        s = self.session
        m = s.memoire
        with TemporaryDirectory() as directory:
            m.close()
            m.root = Path(directory)
            m.open(1234)
            s.cube_connections[1] = {'type': 'LIGHTCUBE1'}
            for count in (1, 2, 3):
                self.now += 30
                s.world.cubes['LIGHTCUBE1'].seen_at = self.now - 20
                s.world.cubes['LIGHTCUBE1'].displaced = False
                s._world_cube_moved(1, self.now)
                self.assertEqual(s.world_taken['count'], count)
                self.decide(0, cube_tapped=True, cube_taken=s.world_taken['count'])
                self.assertEqual(s._companion_react.call_args.args[0], 'cube' if count == 1 else 'cube_again')
                self.assertTrue(m.flush())
                m.close()
                m.open(1234)
                if count == 2:
                    prior = m.events(kind='objectif_termine')[0]
                    self.assertEqual(prior['donnees']['reaction'], 'cube_again')
            line = self.goal_lines()[-1]
            self.assertIn('cube taken 3 times this week', line)
            self.assertIn('records #%d' % prior['id'], line)
            # Counterfactual: keep the cited history but remove the repeated-move input.
            self.decide(30, cube_tapped=True, cube_taken=1)
            self.assertEqual(s._companion_react.call_args.args[0], 'cube')
            m.close()

    def test_memory_errors_do_not_abort_goals(self):
        s = self.session
        with patch.object(s.memoire, 'events', side_effect=sqlite3.OperationalError('busy')):
            s.memoire.forget()
            self.assertTrue(s.memoire.flush())
            self.decide(21, can_explore=True)
            self.assertIsNotNone(s.explore)
            self.assertIn('history unavailable', self.goal_lines()[0])
        with patch.object(s.memoire, 'record', side_effect=sqlite3.OperationalError('busy')):
            s._interrupt_goals('stop')
        self.assertFalse(s._goals)

    def test_busy_memory_does_not_delay_goal_annotation(self):
        s = self.session
        entered, release = threading.Event(), threading.Event()

        def hold_lock():
            with s.memoire.lock:
                entered.set()
                release.wait(2)

        thread = threading.Thread(target=hold_lock)
        thread.start()
        try:
            self.assertTrue(entered.wait(1))
            start = time.perf_counter()
            self.decide(21, can_explore=True)
            self.assertLess(time.perf_counter() - start, .05)
            self.assertIsNotNone(s.explore)
            self.assertIn('no earlier outcome', self.goal_lines()[0])
        finally:
            release.set()
            thread.join()

    def test_broken_sink_does_not_disable_future_annotations(self):
        s = self.session
        with patch.object(s.event_journal, 'emit', side_effect=ValueError('closed')):
            s.goal_journal.offer('search', (), None, 0)
            self.assertEqual(self.goal_lines(), [])
        self.decide(21, can_explore=True)
        self.assertEqual(len(self.goal_lines()), 1)

    def test_blocked_formatter_and_full_queue_never_delay_control(self):
        s = self.session
        entered, release = threading.Event(), threading.Event()

        def block(*args):
            entered.set()
            release.wait(2)
            raise RuntimeError('broken formatter')

        with patch('cozmonaute.goal_reasons.goal_journal_line', block):
            try:
                s.goal_journal.offer('search', (), None, 0)
                self.assertTrue(entered.wait(1))
                start = time.perf_counter()
                for _ in range(1000):
                    s.goal_journal.offer('search', (), None, 0)
                self.decide(21, can_explore=True)
                self.assertLess(time.perf_counter() - start, .05)
                self.assertIsNotNone(s.explore)
                self.assertTrue(s.goal_journal.pending.full())
            finally:
                release.set()
                s.goal_journal.pending.join()
        self.assertEqual(self.goal_lines(), [])

    def test_suppressed_goal_is_not_journalled_as_started(self):
        s = self.session
        s.self_right_back = True
        self.decide(21, can_explore=True)
        self.assertEqual(self.goal_lines(), [])

    def test_without_memory_reason_still_journalled(self):
        s = self.session
        s.memoire.close()
        self.decide(21, can_explore=True)
        self.assertIn('history unavailable', self.goal_lines()[0])
