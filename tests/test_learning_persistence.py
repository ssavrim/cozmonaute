"""Persistence and erasure of the bandit and curiosity state (#62): per robot, with provenance, never unsafe."""
import json
import random
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from cozmonaute.brain import CompanionBrain, Observation
from cozmonaute.curiosity import CubeCuriosity
from cozmonaute.goal_bandit import GoalBandit
from cozmonaute.memoire import Memoire, LEARNING_SUBJECT, LEARNING_TTL_DAYS, from_iso
from test_outcomes import OutcomeFixture

CTX = 'matin/home=0/rest=ok/person=absent/cube=0/connected=1/calm=normal'
STATE = 'matin/cube=connected/person=absent'
CANDIDATES = ['explore', 'look_for_cube']


def obs(now=1000., **fields):
    return Observation(now, True, **{'camera_ok': True, 'connected_cube': True, 'day_phase': 'matin', **fields})


def taught(curious=False, seed=3):
    """A bandit that has lived: look_for_cube pays, explore ended on a cliff."""
    day = ['2026-12-14']
    bandit = GoalBandit(seed, curiosity=CubeCuriosity(day_clock=lambda: day[0]) if curious else None)
    for _ in range(3):
        choice = bandit.choose(obs(), 0, CANDIDATES)
        bandit._rng = random.Random(seed)
        for goal, status, cause in (('look_for_cube', 'success', 'cube_found'), ('explore', 'interrupted', 'cliff')):
            choice = type(choice)(CTX, goal, {})
            bandit.observe(choice, status, cause)
    if curious:
        for _ in range(4):
            bandit.curiosity._apply(STATE, 'look_for_cube', 'cube_found', 'success')
        bandit.curiosity._apply(STATE, 'look_for_cube', 'cube_not_found', 'failed')
    return bandit


def stored(m):
    m.flush()
    return {row['predicat']: row for row in m._read('SELECT * FROM faits WHERE sujet = ?', (LEARNING_SUBJECT,))}


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.dir = TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.now = [1_800_000_000.]
        self.m = Memoire(self.dir.name, clock=lambda: self.now[0])
        self.m.open(0x1234)
        self.addCleanup(self.m.close)

    def test_facts_carry_nature_source_confidence_and_expiry(self):
        self.m.save_companion_learning(taught(True).export())
        rows = stored(self.m)
        self.assertIn('bandit:' + CTX, rows)
        self.assertIn(f'curiosite:visite:{STATE}', rows)
        self.assertIn(f'curiosite:competence:{STATE}|look_for_cube', rows)
        for row in rows.values():
            self.assertEqual((row['nature'], row['source'], row['preuves']), ('deduction', 'cozmonaute', '[]'))
            self.assertTrue(0 < row['confiance'] <= 1)
            self.assertAlmostEqual(from_iso(row['expire_a']) - from_iso(row['confirme_a']),
                                   LEARNING_TTL_DAYS * 86400, delta=1)

    def test_state_is_stored_per_robot_serial(self):
        self.m.save_companion_learning(taught().export())
        self.m.flush()
        self.m.open(0x9999)
        self.assertEqual(self.m.load_companion_learning(), {})
        self.m.open(0x1234)
        self.assertIn('bandit:' + CTX, self.m.load_companion_learning())

    def test_unchanged_entries_keep_their_date_and_so_expire(self):
        bandit = taught()
        self.m.save_companion_learning(bandit.export())
        self.m.flush()
        first = stored(self.m)['bandit:' + CTX]['expire_a']
        self.now[0] += 86400 * 10
        self.m.save_companion_learning(bandit.export())
        self.assertEqual(stored(self.m)['bandit:' + CTX]['expire_a'], first)
        self.now[0] += 86400 * 25                     # 35 days after the last change
        self.assertEqual(self.m.load_companion_learning(), {})        # stale: skipped
        self.m.open(0x1234)                           # and forgotten when the memory opens
        self.assertEqual(stored(self.m), {})

    def test_removed_entries_are_deleted(self):
        self.m.save_companion_learning(taught(True).export())
        self.m.save_companion_learning({})
        self.assertEqual(stored(self.m), {})

    def test_untrusted_rows_make_the_whole_state_untrusted(self):
        for change in ("nature = 'observation'", "source = 'assistant'", "valeur = 'not json'",
                       "confirme_a = '2999-01-01T00:00:00.000Z'", "expire_a = '2999-01-01T00:00:00.000Z'",
                       "confirme_a = 'yesterday'", 'confiance = 7'):
            with self.subTest(change=change):
                self.m.save_companion_learning(taught().export())
                self.m.flush()
                self.m._submit(lambda db, change=change: db.execute(f'UPDATE faits SET {change} WHERE sujet = ?',
                                                                    (LEARNING_SUBJECT,)))
                self.m.flush()
                self.assertIsNone(self.m.load_companion_learning())

    def test_invalid_entries_are_refused(self):
        for entries in ({'autre:x': (1, .5)}, {'bandit:x': (1, 2)}, {'bandit:' + 'x' * 100: (1, .5)}):
            with self.assertRaises(ValueError):
                self.m.save_companion_learning(entries)

    def test_the_memory_file_is_readable_read_only_by_the_mcp_view(self):
        self.m.save_companion_learning(taught().export())
        self.m.flush()
        db = sqlite3.connect(f'file:{self.m.path}?mode=ro', uri=True)
        self.addCleanup(db.close)
        row = db.execute('SELECT nature, source FROM faits WHERE sujet = ?', (LEARNING_SUBJECT,)).fetchone()
        self.assertEqual(row, ('deduction', 'cozmonaute'))


class PolicyRestoreTests(unittest.TestCase):
    def test_roundtrip_reproduces_scores_and_curiosity(self):
        old = taught(True)
        new = GoalBandit(3, curiosity=CubeCuriosity(day_clock=lambda: '2026-12-14'))
        self.assertTrue(new.restore(json.loads(json.dumps(old.export()))))
        self.assertEqual(new.snapshot()['contexts'], old.snapshot()['contexts'])
        self.assertEqual(new.snapshot()['curiosity']['skills'], old.snapshot()['curiosity']['skills'])
        self.assertEqual(new.snapshot()['curiosity']['visits'], old.snapshot()['curiosity']['visits'])

    def test_past_experience_changes_the_decision_but_never_an_empty_memory(self):
        control = GoalBandit(5)
        before = control.choose(obs(), 0, CANDIDATES)
        self.assertEqual(set(before.scores.values()), {'new'})
        self.assertFalse(before.remembered)
        restored = GoalBandit(5)
        restored.restore(taught().export())
        after = restored.choose(obs(), 0, CANDIDATES)
        self.assertTrue(after.remembered)
        self.assertNotEqual(after.scores, before.scores)
        # look_for_cube paid, explore ended on a cliff: the remembered scores decide, not the dice.
        self.assertEqual(after.goal, 'look_for_cube')
        self.assertGreater(after.scores['look_for_cube'], after.scores['explore'])
        # An empty memory, or one with nothing for this context, is the control: Phase 0 scoring.
        empty = GoalBandit(5)
        self.assertFalse(empty.restore({}))
        self.assertEqual(empty.choose(obs(), 0, CANDIDATES), before)
        elsewhere = GoalBandit(5)
        elsewhere.restore(taught().export())
        far = elsewhere.choose(obs(day_phase='soiree'), 0, CANDIDATES)
        self.assertEqual(set(far.scores.values()), {'new'})
        self.assertFalse(far.remembered)

    def test_corrupt_state_degrades_to_phase_zero(self):
        good = taught(True).export()
        rows = {'bandit:' + CTX: ({'explore': {'count': 2, 'reward': 1.}}, 1)}
        corruptions = [
            {**good, 'bandit:' + CTX: ({'look_for_cube': {'count': -1, 'reward': 0.}}, 1)},
            {**good, 'bandit:' + CTX: ({'look_for_cube': {'count': 2, 'reward': 9.}}, 1)},
            {**good, 'bandit:' + CTX: ({'look_for_cube': {'count': 2, 'reward': float('nan')}}, 1)},
            {**good, 'bandit:' + CTX: ({'look_for_cube': {'count': True, 'reward': 1.}}, 1)},
            {**good, 'bandit:' + CTX: ({'self_destruct': {'count': 2, 'reward': 1.}}, 1)},
            {**good, 'bandit:' + CTX: ([1, 2], 1)},
            {**good, 'bandit:' + CTX: ({'look_for_cube': 3}, 1)},
            {**good, 'bandit:garbage': ({'explore': {'count': 2, 'reward': 1.}}, 1)},
            {**rows, 'bandit:' + CTX.replace('matin', 'minuit'): rows['bandit:' + CTX]},
        ]
        for items in corruptions:
            with self.subTest(items=items):
                bandit = GoalBandit(5)
                self.assertFalse(bandit.restore(items))
                self.assertEqual(bandit.snapshot()['contexts'], {})
                self.assertEqual(bandit.choose(obs(), 0, CANDIDATES), GoalBandit(5).choose(obs(), 0, CANDIDATES))

    def test_corrupt_curiosity_falls_back_to_the_outcome_records(self):
        good = taught(True).export()
        for key, value in ((f'curiosite:visite:{STATE}', -3), (f'curiosite:visite:{STATE}', 'many'),
                           ('curiosite:visite:matin/cube=lava/person=absent', 1.),
                           (f'curiosite:competence:{STATE}|fly', {'n': 1, 'p': .5, 'error': 0, 'unsafe': 0}),
                           (f'curiosite:competence:{STATE}|look_for_cube', {'n': 1, 'p': 7, 'error': 0, 'unsafe': 0}),
                           (f'curiosite:competence:{STATE}|look_for_cube', {'n': 1})):
            with self.subTest(key=key, value=value):
                cur = CubeCuriosity(day_clock=lambda: '2026-12-14')
                self.assertFalse(cur.restore({**good, key: (value, 1)}))
                self.assertEqual(cur.snapshot()['visits'], {})
                self.assertEqual(cur.snapshot()['skills'], {})
                self.assertFalse(cur._restored)

    def test_restored_curiosity_is_not_counted_twice_by_the_records(self):
        old = taught(True).curiosity
        new = CubeCuriosity(day_clock=old.day_clock, source=lambda: [
            {'id': 1, 'a': '2026-12-14T00:00:00.000Z', 'donnees': {
                'goal': 'look_for_cube', 'cause': 'cube_found', 'status': 'success',
                'curiosity': {'state': STATE, 'curious': True, 'day': '2026-12-14'}}}])
        self.assertTrue(new.restore(old.export()))
        new.bonuses(obs(), 0, ['look_for_cube'])
        self.assertEqual(new.snapshot()['skills'], old.snapshot()['skills'])
        self.assertEqual(new.snapshot()['visits'], old.snapshot()['visits'])
        self.assertEqual(new.snapshot()['day_spent'], {'2026-12-14': 1})   # the budget still comes from records

    def test_vetoes_stay_first_with_a_restored_state(self):
        for fields in (dict(mood={'calme': -.45}), dict(needs={'repos': .1}), dict(quiet=True), dict(sleepy=True),
                       dict(cliff=True), dict(picked_up=True), dict(wheels_allowed=False), dict(gesture='stop'),
                       dict(battery_voltage=3.1), dict(rest_requested=True), dict(docking=True)):
            with self.subTest(fields=fields):
                bandit = GoalBandit(5, curiosity=CubeCuriosity())
                bandit.restore(taught(True).export())
                brain = CompanionBrain(random.Random(7), bandit=bandit)
                brain.start(0)
                actions = brain.step(Observation(200, True, camera_ok=True, can_explore=True,
                                                 connected_cube=True, **fields))
                self.assertIsNone(brain.goal_choice)
                self.assertFalse({'explore', 'look_for_cube', 'search'} & {a[0] for a in actions})


class SessionTests(OutcomeFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        s = self.session
        self.dir = TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        s.memoire.close()
        s.memoire = Memoire(self.dir.name)
        s.memoire.open(1234)
        s.brain.bandit = GoalBandit(3, curiosity=CubeCuriosity())

    def live(self, goal='search', status='completed', cause='face_detected'):
        s = self.session
        observation = obs(self.now)
        s.brain.goal_choice = s.brain.bandit.choose(observation, 0, [goal])
        slot = s._begin_goal((goal,), observation)
        s._end_goal(slot, status, cause)
        s.memoire.flush()

    def restart(self):
        s = self.session
        s.memoire.close()
        s.memoire.open(1234)
        s._restore_companion_learning()

    def test_outcomes_are_persisted_and_survive_a_restart(self):
        s = self.session
        self.live()
        self.assertEqual({k for k in stored(s.memoire) if k.startswith('bandit:')},
                         {'bandit:' + next(iter(s.brain.bandit.snapshot()['contexts']))})
        before = s.brain.bandit.snapshot()['contexts']
        s.brain.bandit.reset()
        self.assertEqual(s.brain.bandit.snapshot()['contexts'], {})
        self.restart()
        self.assertEqual(s.brain.bandit.snapshot()['contexts'], before)
        choice = s.brain.bandit.choose(obs(self.now), 0, ['search', 'explore'])
        self.assertTrue(choice.remembered)

    def test_the_connection_restores_the_state_and_an_empty_memory_restores_nothing(self):
        s = self.session
        self.live()
        s.brain.bandit.reset()
        s.client.serial_number = 1234
        s._read_memory(s.client, s.connection_generation)
        self.assertTrue(s.brain.bandit.snapshot()['contexts'])
        s.client.serial_number = 4321                    # another robot, another file: nothing to remember
        s._read_memory(s.client, s.connection_generation)
        self.assertEqual(s.brain.bandit.snapshot()['contexts'], {})

    def test_journal_line_says_when_earlier_sessions_count(self):
        from cozmonaute.goal_reasons import GoalJournal
        events = []
        journal = Mock(emit=lambda *a: events.append(a[-1]))
        self.live()
        self.restart()
        choice = self.session.brain.bandit.choose(obs(self.now), 0, ['search'])
        gj = GoalJournal(journal)
        gj.offer('search', [], None, 0, choice)
        gj.pending.join()
        self.assertTrue(any('earlier sessions' in e for e in events), events)

    def test_corrupt_stored_state_starts_from_phase_zero(self):
        s = self.session
        self.live()
        s.memoire._submit(lambda db: db.execute("UPDATE faits SET valeur = '{\"search\":{\"count\":-5}}'"))
        s.memoire.flush()
        self.restart()
        self.assertEqual(s.brain.bandit.snapshot()['contexts'], {})
        self.assertIsNone(s.brain.goal_choice)

    def test_full_erasure_removes_every_trace_and_nothing_comes_back(self):
        s = self.session
        self.live()
        self.assertTrue(stored(s.memoire))
        s.memory_erase({'portee': 'tout'})
        s.memoire.flush()
        self.assertEqual(stored(s.memoire), {})
        self.assertEqual(s.brain.bandit.snapshot()['contexts'], {})
        self.assertEqual(s.brain.bandit.snapshot()['curiosity']['visits'], {})
        self.assertEqual(s.memoire._read('SELECT * FROM faits'), [])
        self.restart()
        self.assertEqual(s.brain.bandit.snapshot()['contexts'], {})
        self.live()                                      # learning starts again from zero after the erasure
        self.assertEqual(sum(row['count'] for arms in s.brain.bandit.snapshot()['contexts'].values()
                             for row in arms.values()), 1)

    def test_erasure_of_old_memories_keeps_exactly_what_the_memory_holds(self):
        s = self.session
        self.live()
        s.memoire.flush()
        s.memoire._submit(lambda db: db.execute("UPDATE faits SET cree_a = '2020-01-01T00:00:00.000Z'"))
        s.memoire.flush()
        s.memory_erase({'portee': 'avant', 'avant': '2010-01-01'})      # older than that: untouched
        self.assertTrue(s.brain.bandit.snapshot()['contexts'])
        s.memory_erase({'portee': 'avant', 'avant': '2999-01-01'})
        s.memoire.flush()
        self.assertEqual(stored(s.memoire), {})
        self.assertEqual(s.brain.bandit.snapshot()['contexts'], {})

    def test_erasing_a_person_leaves_the_companion_state(self):
        s = self.session
        self.live()
        s.memoire.erase('personnes')
        self.assertTrue(stored(s.memoire))

    def test_disabled_policy_stores_and_restores_nothing(self):
        s = self.session
        s.brain.bandit = None
        s._save_companion_learning()
        s._restore_companion_learning()
        self.assertEqual(stored(s.memoire), {})
        self.assertIsNone(s.brain.goal_choice)

    def test_a_failing_store_never_blocks_the_outcome_owner(self):
        s = self.session
        s.memoire.save_companion_learning = Mock(side_effect=RuntimeError('disk'))
        self.live()                                      # no exception, the outcome record is still written
        self.assertTrue(s.memoire.events(kind='objectif_termine'))

    # --- cross review #62 ---------------------------------------------------------------------
    def goal_in_flight(self, kind='search'):
        s = self.session
        s.brain.goal_choice = s.brain.bandit.choose(obs(self.now), 0, [kind])
        return s._goals.pop(s._begin_goal((kind,), obs(self.now)))

    def test_a_goal_in_flight_during_a_full_erasure_is_not_learned(self):
        s = self.session
        data = self.goal_in_flight()
        s.memory_erase({'portee': 'tout'})
        s._record_goal(data, 'completed', 'face_detected')      # its owner finishes after the erasure
        s.memoire.flush()
        self.assertEqual(s.brain.bandit.snapshot()['contexts'], {})
        self.assertEqual(stored(s.memoire), {})

    def test_a_goal_in_flight_during_a_date_erasure_does_not_write_back(self):
        s = self.session
        self.live()
        s.memoire._submit(lambda db: db.execute("UPDATE faits SET cree_a = '2020-01-01T00:00:00.000Z'"))
        data = self.goal_in_flight()
        s.memory_erase({'portee': 'avant', 'avant': '2999-01-01'})
        s._record_goal(data, 'completed', 'face_detected')
        s.memoire.flush()
        self.assertEqual(stored(s.memoire), {})
        self.assertEqual(s.brain.bandit.snapshot()['contexts'], {})

    def test_date_erasure_does_not_bring_curiosity_back_from_the_records(self):
        s = self.session
        slot = s._begin_goal(('look_for_cube',), obs(self.now))
        s._end_goal(slot, 'completed', 'cube_found')
        s.memoire.flush()
        s.memory_erase({'portee': 'avant', 'avant': '2999-01-01'})
        s.memoire.flush()
        s._end_goal(s._begin_goal(('look_for_cube',), obs(self.now)), 'completed', 'cube_found')
        self.assertEqual(s.brain.bandit.snapshot()['curiosity']['visits'], {STATE: 1.})
        self.assertEqual(s.brain.bandit.curiosity.snapshot()['skills'][f'{STATE}|look_for_cube']['n'], 1)

    def test_the_largest_possible_state_is_stored_and_a_failure_is_announced(self):
        s = self.session
        arms = {'explore': {'count': 1, 'reward': 0.}}
        full = {f'bandit:{p}/home={h}/rest={r}/person={q}/cube={c}/connected={k}/calm={a}': (arms, .1)
                for p in ('matin', 'journee', 'soiree', 'other') for h in '01' for r in ('low', 'ok')
                for q in ('absent', 'unknown', 'known', 'present') for c in '01' for k in '01' for a in ('high', 'normal')}
        states = [f'{p}/cube={c}/person={q}' for p in ('matin', 'journee', 'soiree', 'other')
                  for c in ('seen', 'recent', 'connected', 'connected2', 'connected3', 'none')
                  for q in ('present', 'absent', 'unknown')]
        full.update({f'curiosite:visite:{x}': (1., .1) for x in states})
        full.update({f'curiosite:competence:{x}|{k}': ({'n': 1, 'p': .5, 'error': 0., 'unsafe': 0}, .1)
                     for x in states for k in ('look_for_cube', 'play_cube')})
        self.assertEqual(len(full), 728)
        s.memoire.save_companion_learning(full)
        self.assertEqual(len(stored(s.memoire)), 728)
        s.brain.bandit.export = Mock(side_effect=lambda: {f'bandit:{i}': (1, .1) for i in range(5000)})
        s._event = Mock()
        s._save_companion_learning()
        s._save_companion_learning()
        s._event.assert_called_once()                     # announced, once per session

    def test_a_reconnection_keeps_the_session_guard_rails(self):
        s = self.session
        c = s.brain.bandit.curiosity
        c.spend(obs(self.now))
        c._replayed = True
        self.live()
        run, last = s.brain.bandit._run, s.brain.bandit._last
        s._restore_companion_learning()                   # what a reconnection does
        self.assertEqual(c._session_spent, 1)
        self.assertEqual(sum(c._day_spent.values()), 1)
        self.assertIsNotNone(c._last_state)
        self.assertEqual((s.brain.bandit._run, s.brain.bandit._last), (run, last))

    def test_disabled_curiosity_keeps_the_stored_curiosity_state(self):
        s = self.session
        slot = s._begin_goal(('look_for_cube',), obs(self.now))
        s._end_goal(slot, 'completed', 'cube_found')
        s.memoire.flush()
        kept = {k for k in stored(s.memoire) if k.startswith('curiosite:')}
        self.assertTrue(kept)
        s.brain.bandit = GoalBandit(3)                   # curiosity switched off
        self.live()
        self.assertEqual({k for k in stored(s.memoire) if k.startswith('curiosite:')}, kept)
        s._restore_companion_learning()
        self.assertTrue(any(k.startswith('bandit:') for k in stored(s.memoire)))


if __name__ == '__main__':
    unittest.main()
