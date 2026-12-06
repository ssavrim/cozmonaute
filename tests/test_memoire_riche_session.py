"""Episodic evidence through the session, including privacy and erasure."""
import json
from pathlib import Path
import random
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from cozmonaute.brain import CompanionBrain, Observation
from cozmonaute.episodes import daily_reflection, public_view
from cozmonaute.memoire import Memoire, person_subject, set_names_shared
from cozmonaute.memoire_mcp import MemoryReader
from cozmonaute.robot import RobotSession


class RichMemorySessionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now = 1_800_000_000.
        self.memory = Memoire(Path(tmp.name), clock=lambda: self.now)
        self.session = RobotSession(memoire=self.memory)
        self.session.closed.set()
        self.session.watchdog.join(timeout=1)
        self.session.memory_worker.join(timeout=1)
        self.addCleanup(self.session.close)
        self.memory.open(0x1234)
        self.person = person_subject('Alice')

    def record_visit_game(self, game='feu_vert', won=True):
        self.memory.record('visage_vu', subject=self.person)
        self.now += 60
        self.memory.record('jeu_fini', subject=self.person, data={'jeu': game, 'gagne': won})
        self.memory.flush()
        self.now += 3600

    def greeting(self, info):
        brain = CompanionBrain(random.Random(1))
        brain.start(0)
        observation = Observation(now=1, link_ok=True, face=True, known_people=1,
                                  people=(('Alice', info['visits'], info['last_game']),),
                                  recall={'Alice': info['recall']})
        return brain, brain.step(observation)

    def test_visit_reads_previous_evidence_before_recording_the_new_visit(self):
        self.record_visit_game()
        s = self.session
        s.face_name = 'Alice'
        s._memory_presence(True, time.monotonic())
        info = s._familiar('Alice')
        self.assertEqual(info['visits'], 1)
        self.assertGreater(info['recall']['last_visit']['value']['ago_seconds'], 3600)
        brain, actions = self.greeting(info)
        self.assertIn(('react', 'face_known_replay', {'nom': 'Alice', 'jeu': 'Feu vert'}), actions)
        self.assertIn('dernière visite', brain.reason)
        self.assertIn('réussi', brain.reason)

    def test_recent_loss_suppresses_legacy_replay_even_after_a_later_win(self):
        self.record_visit_game(won=False)
        self.record_visit_game(won=True)
        brain, actions = self.greeting(self.session._read_familiarity('Alice'))
        self.assertNotIn('face_known_replay', repr(actions))
        self.assertIn('j’évite les jeux perdus récemment', brain.reason)

    def test_recall_reads_evidence_and_count_under_the_same_memory_lock(self):
        self.record_visit_game()
        original_events, original_count = self.memory.events, self.memory.count

        def events(**kwargs):
            if kwargs.get('limit') == 100:
                self.assertTrue(self.memory.lock._is_owned())
            return original_events(**kwargs)

        def count(*args, **kwargs):
            if not args:
                self.assertTrue(self.memory.lock._is_owned())
            return original_count(*args, **kwargs)

        with patch.object(self.memory, 'events', side_effect=events), \
                patch.object(self.memory, 'count', side_effect=count):
            self.assertTrue(self.session._read_familiarity('Alice')['recall']['last_visit'])

    def test_reflection_stays_transient_until_day_ends_then_is_stored_once_with_sources(self):
        self.record_visit_game(won=False)
        views = self.session._rich_memory_view()
        reflection, = views['reflections']
        self.assertEqual(reflection['nature'], 'interprétation')
        self.assertEqual(reflection['source'], 'cozmonaute')
        self.assertTrue(reflection['sources'])
        self.assertNotIn('_person_binding', repr(views))
        self.assertNotIn('Alice', json.dumps(views))
        self.assertTrue(reflection['transient'])
        self.assertEqual(self.memory.facts(self.person), [])
        self.session._refresh_memory_snapshot()
        self.assertEqual(self.session.status()['memory']['reflections'], [reflection])
        self.memory.record('jeu_fini', subject=self.person, data={'jeu': 'cache_cache', 'gagne': True})
        self.memory.flush()
        again, = self.session._rich_memory_view()['reflections']
        self.assertEqual(again['game_count'], 2)
        self.assertTrue(set(reflection['sources']) < set(again['sources']))
        self.assertEqual(self.memory.facts(self.person), [])
        self.now += 86400
        stored, = self.session._rich_memory_view()['reflections']
        self.assertNotIn('transient', stored)
        self.assertEqual(stored['sources'], again['sources'])
        fact, = self.memory.facts(self.person)
        self.assertEqual((fact['nature'], fact['preuves']), ('interpretation', stored['sources']))
        self.assertNotIn('Alice', repr(fact['valeur']))
        self.assertEqual(self.session._rich_memory_view()['reflections'], [stored])
        self.assertEqual(self.memory.facts(self.person), [fact])
        self.assertEqual(self.memory.count(kind='jeu_fini'), 2)
        # Facts never become event evidence for recall.
        self.assertEqual(self.session._read_familiarity('Alice')['recall']['last_shared_game']['value']['game'], 'cache_cache')

    def test_every_private_key_is_removed_recursively_at_output_boundaries(self):
        self.record_visit_game()
        internal = daily_reflection(self.memory.events(limit=100), now=self.now)
        self.assertIn('_person_binding', internal)
        with patch.object(self.memory, 'episodic', return_value={
                'episodes': [{'_private': 'Alice', 'participants': [self.person],
                              'nested': {'_secret': 'x', 'text': 'Alice et personne:Alice'}}],
                'reflections': [internal]}):
            self.session._refresh_memory_snapshot()
            outputs = [self.session._rich_memory_view(), self.session.memory_view()['reflections'],
                       self.session.status()['memory']]
        for output in outputs:
            self.assertNotIn('Alice', repr(output))
            self.assertNotIn('_person_binding', repr(output))
            self.assertNotIn('_private', repr(output))
            self.assertNotIn('_secret', repr(output))
        self.assertEqual(public_view({'_binding': 'x', 'nested': [{'_x': 1, 'ok': 2}]}, share_names=True),
                         {'nested': [{'ok': 2}]})

    def test_status_uses_only_detached_masked_snapshot_without_taking_memory_lock(self):
        self.record_visit_game()
        original = self.memory.episodic

        def compute(**kwargs):
            self.assertFalse(self.session.lock._is_owned())
            return original(**kwargs)

        with patch.object(self.memory, 'episodic', side_effect=compute):
            self.session._refresh_memory_snapshot()
        held, release, done = threading.Event(), threading.Event(), threading.Event()

        def hold_memory():
            with self.memory.lock:
                held.set()
                release.wait(2)

        holder = threading.Thread(target=hold_memory)
        holder.start()
        self.assertTrue(held.wait(1))
        results = []

        def poll_status():
            results.append(self.session.status()['memory'])
            done.set()

        try:
            with patch.object(self.memory, 'episodic', side_effect=AssertionError('status recomputed memory')), \
                    patch.object(self.memory, 'snapshot', side_effect=AssertionError('status took memory lock')):
                poller = threading.Thread(target=poll_status)
                poller.start()
                self.assertTrue(done.wait(1), 'status must not wait for SQLite')
                poller.join(1)
        finally:
            release.set()
            holder.join(2)
        self.assertNotIn('Alice', repr(results))
        self.assertNotIn('_person_binding', repr(results))
        results[0]['episodes'].clear()
        self.assertTrue(self.session.status()['memory']['episodes'])
        self.memory.erase('tout')
        self.assertEqual(self.session.status()['memory']['episodes'], [])
        self.assertEqual(self.session.status()['memory']['reflections'], [])

    def test_memory_worker_logs_each_failure_and_watchdog_keeps_ticking(self):
        self.record_visit_game()
        self.session.closed.clear()
        attempted, safety_tick = threading.Event(), threading.Event()
        errors = []

        def fail(**kwargs):
            errors.append(threading.current_thread().name)
            if len(errors) >= 2:
                attempted.set()
            raise ValueError('bad derived view')

        with patch.object(self.session, 'MEMORY_REFRESH_PERIOD_S', .01), \
                patch.object(self.memory, 'episodic', side_effect=fail), \
                patch.object(self.session, '_edge_tick', side_effect=lambda now: safety_tick.set()), \
                self.assertLogs('cozmonaute.robot', level='ERROR') as logs:
            worker = threading.Thread(target=self.session._memory_refresh_loop, name='test-memory')
            watchdog = threading.Thread(target=self.session._watchdog, name='test-watchdog')
            worker.start()
            watchdog.start()
            try:
                self.assertTrue(attempted.wait(1))
                self.assertTrue(safety_tick.wait(1))
                self.assertTrue(watchdog.is_alive())
            finally:
                self.session.closed.set()
                worker.join(1)
                watchdog.join(1)
        self.assertTrue(all(name == 'test-memory' for name in errors))
        self.assertEqual(len(logs.records), len(errors))

    def test_status_reports_memory_errors_immediately_even_when_life_is_paused(self):
        from cozmonaute.memoire import MigrationError
        from types import SimpleNamespace
        self.record_visit_game()
        self.session._refresh_memory_snapshot()
        self.session.life_paused = True
        self.memory.close()
        self.session.status()  # Cache the closed state before a failed reopening.
        with patch.object(self.memory, '_connect', side_effect=MigrationError('test')):
            self.session._read_memory(SimpleNamespace(serial_number=0x1234), 0)
        status = self.session.status()['memory']
        self.assertEqual(status['state'], 'closed')
        self.assertIn('Migration de la mémoire impossible', status['message'])
        self.memory.message = 'Écriture en mémoire impossible : test'
        self.assertEqual(self.session.status()['memory']['message'], self.memory.message)

    def test_revoking_name_sharing_rejects_a_concurrent_refresh_with_old_consent(self):
        self.record_visit_game()
        set_names_shared(True, self.memory.root)
        self.session._refresh_memory_snapshot()
        self.assertIn('Alice', repr(self.session.status()['memory']))
        computed, release = threading.Event(), threading.Event()
        original = self.session._rich_memory_view

        def delayed_view(**kwargs):
            view = original(**kwargs)
            if threading.current_thread() is worker:
                computed.set()
                release.wait(2)
            return view

        worker = threading.Thread(target=self.session._refresh_memory_snapshot)

        def change_consent(shared, root):
            worker.start()
            self.assertTrue(computed.wait(1))
            set_names_shared(shared, root)

        with patch.object(self.session, '_rich_memory_view', side_effect=delayed_view), \
                patch.object(self.session, '_refresh_memory_safely'), \
                patch('cozmonaute.memoire.set_names_shared', side_effect=change_consent):
            try:
                self.session.memory_share({'noms': False})
            finally:
                release.set()
                worker.join(2)
        self.assertNotIn('Alice', repr(self.session.status()['memory']))
        self.session._refresh_memory_snapshot()
        self.assertTrue(self.session.status()['memory']['episodes'])
        self.assertNotIn('Alice', repr(self.session.status()['memory']))

    def test_person_period_total_and_retention_remove_derived_claims(self):
        for scope in ('personne', 'avant', 'tout', 'retention'):
            with self.subTest(scope=scope):
                self.memory.erase('tout')
                self.record_visit_game()
                self.now += 86400
                self.assertTrue(self.session._rich_memory_view()['reflections'])
                self.assertTrue(self.memory.facts(self.person))
                if scope == 'retention':
                    self.now += 400 * 86400
                    self.memory.forget()
                    self.memory.flush()
                else:
                    kwargs = {'subject': self.person} if scope == 'personne' else {'before': self.now} if scope == 'avant' else {}
                    self.memory.erase(scope, **kwargs)
                self.assertEqual(self.memory.facts(self.person), [])
                self.assertEqual(self.session._rich_memory_view(), {'episodes': [], 'reflections': []})
                reader = MemoryReader(self.memory.root, clock=lambda: self.now)
                self.assertEqual(reader.episodes(), [])
                self.assertEqual(reader.reflections(), [])

    def test_period_erasure_invalidates_newer_reflection_if_any_old_source_was_removed(self):
        self.record_visit_game()
        cutoff = self.now - 3599
        self.record_visit_game(game='cache_cache')
        self.now += 86400
        self.session._rich_memory_view()
        self.assertTrue(self.memory.facts(self.person))
        self.memory.erase('avant', before=cutoff)
        self.assertEqual(self.memory.facts(self.person), [])
        # Remaining game may be summarized again, without the erased visit id.
        remaining = {e['id'] for e in self.memory.events(limit=100)}
        for reflection in self.session._rich_memory_view()['reflections']:
            self.assertTrue(set(reflection['sources']) <= remaining)

    def test_erasure_during_computation_cannot_resurrect_a_reflection(self):
        self.record_visit_game()
        self.now += 86400
        original = daily_reflection

        def erase_while_computing(*args, **kwargs):
            reflection = original(*args, **kwargs)
            self.memory.erase('tout')
            return reflection

        with patch('cozmonaute.episodes.daily_reflection', side_effect=erase_while_computing):
            self.assertEqual(self.memory.episodic(), {'episodes': [], 'reflections': []})
        self.memory.flush()
        self.assertEqual(self.memory.facts(self.person), [])
        self.assertEqual(self.memory.count(), 0)

    def test_snapshot_read_while_async_erasure_is_queued_cannot_write_old_evidence_back(self):
        self.record_visit_game()
        self.now += 86400
        with self.memory.lock:
            self.memory.erase('tout', wait=False)
            self.memory.episodic(wait=False)
        self.memory.flush()
        self.assertEqual(self.memory.facts(self.person), [])
        self.assertEqual(self.memory.episodic(), {'episodes': [], 'reflections': []})

    def test_cache_is_bounded_and_invalidated_after_erasure_and_robot_change(self):
        for _ in range(110):
            self.memory.record('visage_vu', subject=self.person)
        self.memory.flush()
        with patch('cozmonaute.episodes.segment_episodes', wraps=__import__('cozmonaute.episodes', fromlist=['segment_episodes']).segment_episodes) as segment:
            self.memory.episodic()
            self.memory.episodic()
            self.assertEqual(sum(call.kwargs.get('total_count') == 110 for call in segment.call_args_list), 1)
            self.assertTrue(all(len(call.args[0]) <= 100 for call in segment.call_args_list))
        self.assertFalse(self.session._rich_memory_view()['episodes'][0]['complete'])
        self.memory.erase('tout')
        self.assertEqual(self.memory.episodic()['episodes'], [])
        self.memory.open(0x5678)
        self.assertEqual(self.memory.episodic(), {'episodes': [], 'reflections': []})


if __name__ == '__main__':
    unittest.main()
