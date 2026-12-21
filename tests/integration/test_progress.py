import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from cozmonaute.progress import LocalProgress, UnsupportedProfile, fresh_progress, validate_progress


def results(score, elapsed=250):
    return [{'round': i, 'outcome': 'hit' if i <= score else 'miss',
             'elapsed_ms': elapsed if i <= score else None} for i in range(1, 7)]


class ProgressTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.path = Path(self.root.name) / 'progress.json'

    def store(self, path=None):
        store = LocalProgress(path)
        self.addCleanup(store.close)
        return store

    def test_automatic_progression_needs_two_consecutive_completed_games_and_is_bounded(self):
        store = self.store()
        store.record(0, results(6), True)
        self.assertEqual(store.snapshot()['level'], 0)
        store.record(0, results(5), True)
        self.assertEqual(store.snapshot()['level'], 1)
        store.record(1, results(2), True)
        store.record(1, results(3), True)
        self.assertEqual(store.snapshot()['down_streak'], 0)
        store.record(1, results(0), True)
        store.record(1, results(1), True)
        self.assertEqual(store.snapshot()['level'], 0)
        for _ in range(2): store.record(0, results(0), True)
        self.assertEqual(store.snapshot()['level'], 0)
        for _ in range(10):
            store.record(store.snapshot()['level'], results(6), True)
        self.assertEqual(store.snapshot()['level'], 3)
        validate_progress(store.data)

    def test_manual_games_keep_automatic_level_and_break_adaptation_streak(self):
        store = self.store()
        store.record(0, results(5), True)
        store.record(3, results(6, 100), False)
        store.record(0, results(5), True)
        self.assertEqual(store.snapshot()['level'], 0)
        self.assertEqual(store.snapshot()['levels'][3]['best_ms'], 100)
        self.assertEqual(store.snapshot()['played'], 3)

    def test_history_is_bounded_records_are_by_level_and_snapshots_are_isolated(self):
        store = self.store()
        for _ in range(35): store.record(0, results(3), False)
        store.record(1, results(4, 160), False)
        self.assertEqual(len(store.snapshot()['recent']), 30)
        self.assertEqual(store.snapshot()['levels'][0]['best_score'], 3)
        self.assertEqual(store.snapshot()['levels'][1]['best_score'], 4)
        value = store.snapshot(); value['levels'][0]['best_score'] = 6
        self.assertEqual(store.snapshot()['levels'][0]['best_score'], 3)
        validate_progress(store.data)

    def test_partial_invalid_or_nonfinite_results_are_never_recorded(self):
        store = self.store()
        bad_round = results(6); bad_round[2]['round'] = 1
        bad_outcome = results(6); bad_outcome[2]['outcome'] = 'cancelled'
        for value in (results(6)[:5], bad_round, bad_outcome, results(6, float('nan')), results(6, float('inf')), results(6, True)):
            with self.assertRaises(ValueError): store.record(0, value, True)
        self.assertEqual(store.snapshot()['played'], 0)
        # Timing is rounded to tenths of a millisecond; a hit can round to 3200.
        store.record(0, results(6, 3200), False)

    def test_round_trip_and_backup_contain_only_own_bounded_progress(self):
        store = self.store(self.path)
        self.assertFalse(self.path.exists())
        store.record(0, results(5), True); self.assertTrue(store.flush())
        first = self.path.read_bytes()
        store.record(0, results(6, 200), True); self.assertTrue(store.flush())
        self.assertEqual(Path(str(self.path) + '.bak').read_bytes(), first)
        store.close()
        reloaded = self.store(self.path)
        self.assertEqual(reloaded.snapshot()['level'], 1)
        self.assertEqual(reloaded.snapshot()['played'], 2)
        self.assertEqual(reloaded.snapshot()['storage'], 'saved')
        self.assertEqual(set(json.loads(first)), set(fresh_progress()))

    def test_corrupt_or_missing_primary_recovers_backup_and_never_backs_up_corruption(self):
        backup = Path(str(self.path) + '.bak')
        backup.write_text(json.dumps(fresh_progress()))
        for raw in (None, b'{broken'):
            if raw is None:
                self.path.unlink(missing_ok=True)
            else:
                self.path.write_bytes(raw)
            store = self.store(self.path)
            self.assertTrue(store.snapshot()['recovered'])
            store.record(0, results(5), True)
            self.assertTrue(store.flush(timeout=10), store.snapshot())
            self.assertEqual(json.loads(backup.read_bytes())['played'], 0)
            store.close()

    def test_flush_timeout_reports_pending_and_worker_can_finish_same_revision(self):
        store = self.store(self.path)
        entered, release = threading.Event(), threading.Event()
        from cozmonaute.progress import _atomic_write

        def blocked_write(path, payload):
            entered.set()
            if not release.wait(10):
                raise OSError('test writer was not released')
            return _atomic_write(path, payload)

        with patch('cozmonaute.progress._atomic_write', side_effect=blocked_write):
            try:
                store.record(0, results(5), True)
                self.assertTrue(entered.wait(1))
                self.assertFalse(store.flush(timeout=.01))
                self.assertEqual(store.snapshot()['storage'], 'pending')
                self.assertEqual(store._attempted, 0)
                self.assertFalse(self.path.exists())
            finally:
                release.set()
                self.assertTrue(store.flush(timeout=10), store.snapshot())
        self.assertEqual(store.snapshot()['storage'], 'saved')
        self.assertEqual(json.loads(self.path.read_text())['played'], 1)

    def test_invalid_files_and_newer_primary_are_preserved_without_downgrade(self):
        backup = Path(str(self.path) + '.bak')
        backup.write_text(json.dumps(fresh_progress()))
        future = fresh_progress(); future['version'] = 2
        self.path.write_text(json.dumps(future))
        original = self.path.read_bytes()
        store = self.store(self.path)
        self.assertEqual(store.snapshot()['storage'], 'blocked')
        store.record(0, results(5), True)
        self.assertFalse(store.flush())
        self.assertEqual(self.path.read_bytes(), original)
        store.close()
        self.path.write_text('{bad'); backup.write_text('null')
        broken = self.store(self.path)
        self.assertEqual(broken.snapshot()['storage'], 'blocked')
        self.assertEqual(self.path.read_text(), '{bad')
        self.assertEqual(backup.read_text(), 'null')

    def test_second_writer_cannot_overwrite_active_profile(self):
        first = self.store(self.path)
        other = self.store(self.path)
        self.assertEqual(other.snapshot()['storage'], 'blocked')
        first.record(0, results(6), True); self.assertTrue(first.flush())
        other.record(0, results(0), True)
        self.assertEqual(json.loads(self.path.read_text())['recent'][0]['score'], 6)
        first.close()
        next_store = self.store(self.path)
        self.assertEqual(next_store.snapshot()['played'], 1)

    def test_write_failure_keeps_old_file_and_next_game_can_retry(self):
        store = self.store(self.path)
        store.record(0, results(5), True); self.assertTrue(store.flush())
        previous = self.path.read_bytes()
        with patch('cozmonaute.progress.os.replace', side_effect=OSError('disk unavailable')):
            store.record(0, results(6), True)
            self.assertFalse(store.flush())
            self.assertEqual(store.snapshot()['storage'], 'error')
            self.assertEqual(self.path.read_bytes(), previous)
            self.assertFalse(list(self.path.parent.glob('.progress-*')))
        store.record(1, results(3), True); self.assertTrue(store.flush())
        self.assertEqual(json.loads(self.path.read_text())['played'], 3)

    def test_slow_disk_does_not_block_memory_updates_or_snapshots(self):
        store = self.store(self.path)
        entered, release, second_done = threading.Event(), threading.Event(), threading.Event()
        from cozmonaute.progress import _atomic_write
        def slow(path, payload):
            entered.set()
            if not release.wait(2): raise OSError('test timeout')
            return _atomic_write(path, payload)
        with patch('cozmonaute.progress._atomic_write', side_effect=slow):
            thread = None
            try:
                store.record(0, results(5), True)
                self.assertTrue(entered.wait(1))
                def second():
                    store.record(0, results(6), True)
                    store.snapshot()
                    second_done.set()
                thread = threading.Thread(target=second, daemon=True); thread.start()
                self.assertTrue(second_done.wait(.5))
                self.assertEqual(store.snapshot()['storage'], 'pending')
            finally:
                release.set()
                if thread is not None: thread.join(timeout=1)
                self.assertTrue(store.flush())
        self.assertEqual(json.loads(self.path.read_text())['played'], 2)

    def test_strict_schema_rejects_oversize_unknown_duplicate_and_inconsistent_data(self):
        for raw in ('x' * 32769, '{"version":1,"version":1}', '[' * 1100 + '0' + ']' * 1100):
            self.path.write_text(raw)
            store = self.store(self.path)
            self.assertEqual(store.snapshot()['storage'], 'blocked')
        for key, value in (('played', True), ('level', -1), ('levels', []), ('recent', [None])):
            data = fresh_progress(); data[key] = value
            with self.assertRaises(ValueError): validate_progress(data)
        data = fresh_progress(); data['private_name'] = 'secret'
        with self.assertRaises(ValueError): validate_progress(data)
        data = fresh_progress(); data['version'] = 0
        with self.assertRaises(UnsupportedProfile): validate_progress(data)

    def test_huge_integer_time_is_rejected_without_crashing_or_touching_file(self):
        data = fresh_progress()
        data['played'] = 1
        data['levels'][0] = {'played': 1, 'best_score': 1, 'best_ms': 10**1000}
        data['recent'] = [{'level': 0, 'score': 1, 'best_ms': 10**1000, 'automatic': True}]
        self.path.write_text(json.dumps(data))
        original = self.path.read_bytes()
        store = self.store(self.path)
        self.assertEqual(store.snapshot()['storage'], 'blocked')
        self.assertEqual(self.path.read_bytes(), original)
