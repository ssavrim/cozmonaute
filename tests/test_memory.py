import os
from pathlib import Path
import sqlite3
import stat
import tempfile
import threading
import unittest
from unittest.mock import patch

from cozmonaute.memory import (EVENT_TYPES, MAX_EVENTS, Memoire, MemoryClosed, SCHEMA_VERSION, default_root,
                                iso)

SERIAL = 0x0201abcd
DAY = 86400


class Clock:
    def __init__(self, now=1_800_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


class MemoireTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'memoire'
        self.clock = Clock()

    def memory(self, root='file', serial=SERIAL):
        memory = Memoire(self.root if root == 'file' else root, clock=self.clock)
        memory.open(serial)
        self.addCleanup(memory.close)
        return memory

    # Opening

    def test_opening_erases_what_the_removed_bandit_and_curiosity_learned(self):
        memory = self.memory()
        memory.close()
        path = self.root / '0201abcd.sqlite'
        when = iso(self.clock.now)
        with sqlite3.connect(path) as db:
            for subject, predicate in (('compagnon', 'bandit:jouer|calme'), ('compagnon', 'curiosite:visite:jeu'),
                                       ('compagnon', 'curiosite:competence:jeu|cube'), ('compagnon', 'autre'),
                                       ('cube:1', 'bandit:couleur')):
                db.execute("INSERT INTO faits (sujet, predicat, valeur, nature, source, confiance, cree_a, confirme_a)"
                           " VALUES (?, ?, '1', 'deduction', 'compagnon', .5, ?, ?)", (subject, predicate, when, when))
        memory.open(SERIAL)
        kept = sorted(tuple(row) for row in memory.db.execute('SELECT sujet, predicat FROM faits'))
        self.assertEqual(kept, [('compagnon', 'autre'), ('cube:1', 'bandit:couleur')])
        self.assertEqual(sorted(p.name for p in self.root.iterdir() if p.suffix == '.sqlite'), ['0201abcd.sqlite'])

    def create_version_one(self):
        self.root.mkdir()
        path = self.root / '0201abcd.sqlite'
        with sqlite3.connect(path) as db:
            db.executescript('''
                CREATE TABLE evenements (id INTEGER PRIMARY KEY, a TEXT NOT NULL, type TEXT NOT NULL,
                    sujet TEXT, donnees TEXT NOT NULL DEFAULT '{}', source TEXT NOT NULL, importance REAL NOT NULL);
                CREATE TABLE faits (id INTEGER PRIMARY KEY, sujet TEXT NOT NULL, predicat TEXT NOT NULL,
                    valeur TEXT NOT NULL, nature TEXT NOT NULL, source TEXT NOT NULL, confiance REAL NOT NULL,
                    cree_a TEXT NOT NULL, confirme_a TEXT NOT NULL, preuves TEXT NOT NULL DEFAULT '[]', expire_a TEXT,
                    UNIQUE (sujet, predicat));
                CREATE TABLE etats (nom TEXT PRIMARY KEY, valeur REAL NOT NULL, age REAL NOT NULL, enregistre_a TEXT NOT NULL);
                CREATE TABLE vie (id INTEGER PRIMARY KEY CHECK (id = 1), naissance_a TEXT, nom TEXT, stade TEXT,
                    stade_depuis TEXT, vacances_depuis TEXT, heure_coucher TEXT);
                CREATE TABLE jalons (id INTEGER PRIMARY KEY, a TEXT NOT NULL, type TEXT NOT NULL, sujet TEXT, texte TEXT NOT NULL);
                PRAGMA user_version = 1;
            ''')
            date = iso(self.clock())
            db.execute('INSERT INTO vie VALUES (1, ?, ?, ?, ?, NULL, ?)', (date, 'Cosmo', 'enfant', date, '21:30'))
            db.execute('INSERT INTO evenements VALUES (1, ?, ?, NULL, ?, ?, ?)', (date, 'naissance', '{}', 'robot', 1.0))
            db.execute('INSERT INTO etats VALUES (?, ?, ?, ?)', ('confiance', .4, 2, date))
            db.execute('INSERT INTO jalons VALUES (1, ?, ?, NULL, ?)', (date, 'naissance', 'Premier éveil'))
            db.execute('INSERT INTO faits VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)',
                       ('cube:1', 'couleur', '"rouge"', 'observation', 'robot', 1, date, date, '[]'))
        return path

    def test_version_one_is_migrated_in_place_with_all_its_data(self):
        path = self.create_version_one()
        inode = path.stat().st_ino
        memory = self.memory()
        self.assertEqual(path.stat().st_ino, inode)
        self.assertFalse(list(self.root.glob('*.invalide-*')))
        backup_path = path.with_suffix('.v1.sqlite')
        self.assertTrue(backup_path.exists())
        with sqlite3.connect(backup_path) as backup:
            self.assertEqual(backup.execute('PRAGMA user_version').fetchone()[0], 1)
            self.assertEqual(backup.execute('SELECT nom FROM vie').fetchone()[0], 'Cosmo')
        self.assertEqual(memory.life()['nom'], 'Cosmo')
        self.assertEqual(memory.life()['stade'], 'enfant')
        self.assertEqual(memory.life()['vacances_cumul_s'], 0)
        self.assertIsNone(memory.life()['oubli_avant'])
        self.assertEqual(memory.life()['activite_vacances_cumul_s'], 0)
        self.assertEqual(memory.count('naissance'), 1)
        self.assertEqual(memory.facts('cube:1')[0]['valeur'], 'rouge')
        self.assertEqual(memory.milestones()[0]['texte'], 'Premier éveil')
        self.assertEqual(memory.load_states()['confiance'][:2], (.4, 2))
        self.assertEqual(memory.db.execute('PRAGMA user_version').fetchone()[0], SCHEMA_VERSION)
        memory.set_life(vacances_cumul_s=12.5)
        memory.close()
        memory.open(SERIAL)
        self.assertEqual(memory.life()['vacances_cumul_s'], 12.5)

    def test_version_two_migrates_in_place_and_keeps_holiday_baseline(self):
        path = self.create_version_one()
        with sqlite3.connect(path) as db:
            Memoire._migrate_v1(db)
            db.execute('UPDATE vie SET vacances_cumul_s = 86400')
        inode = path.stat().st_ino
        memory = self.memory()
        self.assertEqual(path.stat().st_ino, inode)
        self.assertIsNone(memory.life()['oubli_avant'])
        self.assertEqual(memory.life()['activite_vacances_cumul_s'], 86400)
        self.assertEqual(memory.life()['nom'], 'Cosmo')
        self.assertEqual(memory.db.execute('PRAGMA user_version').fetchone()[0], SCHEMA_VERSION)

    def test_failed_version_one_migration_preserves_original_and_retries_next_connection(self):
        path = self.create_version_one()
        original_bytes, inode = path.read_bytes(), path.stat().st_ino
        memory = Memoire(self.root, clock=self.clock)
        self.addCleanup(memory.close)
        queries = []

        def fail(db):
            queries.extend(row[0] for row in db.execute('PRAGMA table_info(vie)'))
            # Fail after one successful ALTER too: the whole transaction must roll back.
            db.execute('ALTER TABLE vie ADD COLUMN vacances_cumul_s REAL NOT NULL DEFAULT 0')
            raise sqlite3.OperationalError('injected migration failure')

        with patch.object(memory, '_migrate_v1', side_effect=fail):
            with self.assertRaisesRegex(RuntimeError, 'injected migration failure'):
                memory.open(SERIAL)
        self.assertFalse(memory.is_open)
        self.assertEqual(memory.snapshot()['state'], 'closed')
        self.assertIn('migration', memory.snapshot()['message'])
        self.assertEqual(path.stat().st_ino, inode)
        self.assertEqual(path.read_bytes(), original_bytes)
        self.assertFalse(list(self.root.glob('*.invalide-*')))
        self.assertTrue(path.with_suffix('.v1.sqlite').exists())
        self.assertTrue(queries)
        memory.open(SERIAL)
        self.assertEqual(memory.life()['nom'], 'Cosmo')
        self.assertEqual(memory.count('naissance'), 1)
        self.assertEqual(memory.db.execute('PRAGMA user_version').fetchone()[0], SCHEMA_VERSION)

    def test_version_one_is_checked_before_migration_and_backup(self):
        path = self.create_version_one()
        memory = Memoire(self.root, clock=self.clock)
        self.addCleanup(memory.close)
        connect = sqlite3.connect
        queries = []
        def traced(*args, **kwargs):
            db = connect(*args, **kwargs)
            db.set_trace_callback(queries.append)
            return db
        with patch('cozmonaute.memory.sqlite3.connect', side_effect=traced):
            memory.open(SERIAL)
        check = queries.index('PRAGMA quick_check')
        alter = next(i for i, query in enumerate(queries) if query.startswith('ALTER TABLE'))
        self.assertLess(check, alter)
        self.assertTrue(path.with_suffix('.v1.sqlite').exists())

    def test_failed_rollback_does_not_set_aside_a_version_one_memory(self):
        path = self.create_version_one()
        original_bytes = path.read_bytes()
        memory = Memoire(self.root, clock=self.clock)
        self.addCleanup(memory.close)
        connect = sqlite3.connect

        class FailingRollback(sqlite3.Connection):
            def execute(self, sql, *args):
                if sql == 'ROLLBACK':
                    raise sqlite3.OperationalError('injected rollback failure')
                return super().execute(sql, *args)

        def failing_connect(*args, **kwargs):
            return connect(*args, **kwargs, factory=FailingRollback)

        def fail(db):
            db.execute('ALTER TABLE vie ADD COLUMN vacances_cumul_s REAL NOT NULL DEFAULT 0')
            raise sqlite3.OperationalError('injected migration failure')

        with patch('cozmonaute.memory.sqlite3.connect', side_effect=failing_connect), \
                patch.object(memory, '_migrate_v1', side_effect=fail):
            with self.assertRaisesRegex(RuntimeError, 'injected migration failure'):
                memory.open(SERIAL)
        self.assertFalse(memory.is_open)
        self.assertEqual(path.read_bytes(), original_bytes)
        self.assertFalse(list(self.root.glob('*.invalide-*')))
        memory.open(SERIAL)
        self.assertEqual(memory.life()['nom'], 'Cosmo')

    def test_failed_backup_leaves_original_and_can_be_retried(self):
        path = self.create_version_one()
        original_bytes = path.read_bytes()
        memory = Memoire(self.root, clock=self.clock)
        self.addCleanup(memory.close)
        connect = sqlite3.connect

        class FailingBackup(sqlite3.Connection):
            def backup(self, target, **kwargs):
                raise sqlite3.OperationalError('injected backup failure')

        def failing_connect(*args, **kwargs):
            return connect(*args, **kwargs, factory=FailingBackup)

        with patch('cozmonaute.memory.sqlite3.connect', side_effect=failing_connect):
            with self.assertRaisesRegex(RuntimeError, 'injected backup failure'):
                memory.open(SERIAL)
        self.assertFalse(memory.is_open)
        self.assertEqual(path.read_bytes(), original_bytes)
        self.assertFalse(path.with_suffix('.v1.sqlite').exists())
        self.assertFalse(list(self.root.glob('*.invalide-*')))
        memory.open(SERIAL)
        with sqlite3.connect(path.with_suffix('.v1.sqlite')) as backup:
            self.assertEqual(backup.execute('SELECT nom FROM vie').fetchone()[0], 'Cosmo')
            self.assertEqual(backup.execute('PRAGMA user_version').fetchone()[0], 1)

    def test_moods_and_full_needs_are_saved_atomically_in_the_same_table(self):
        memory = self.memory()
        details = {'state': {'needs': {'repos': .8}, 'whim_history_ages': [10, 20]}}
        memory.save_states({'confiance': (.2, 5), 'besoin_repos': (.8, 0), 'besoins': (0, 0)},
                           details={'besoins': details})
        memory.close()
        memory.open(SERIAL)
        self.assertEqual(memory.load_states()['confiance'][:2], (.2, 5))
        self.assertEqual(memory.load_states()['besoin_repos'][:2], (.8, 0))
        self.assertEqual(memory.state_details('besoins'), details)

    def test_in_ram_without_a_root(self):
        memory = self.memory(root=None)
        self.assertEqual(memory.snapshot(), {'state': 'memory', 'robot': '0201abcd', 'message': None})
        memory.record('touche')
        memory.flush()
        self.assertEqual(memory.count('touche'), 1)
        self.assertFalse(self.root.exists())

    def test_one_private_file_per_robot(self):
        memory = self.memory()
        memory.record('touche')
        memory.flush()
        path = self.root / '0201abcd.sqlite'
        self.assertTrue(path.exists())
        self.assertEqual(stat.S_IMODE(os.stat(self.root).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        other = self.memory(serial=0x11)
        self.assertEqual(other.count(), 0)
        self.assertEqual(memory.count(), 1)

    def test_kept_across_reopening(self):
        memory = self.memory()
        memory.record('cube_perdu', 'cube:1')
        memory.close()
        self.assertFalse(memory.is_open)
        memory.open(SERIAL)
        self.assertEqual(memory.events()[0]['sujet'], 'cube:1')

    def test_invalid_serial(self):
        memory = Memoire(self.root)
        for serial in (None, 0, -1, 2**32, '12', 1.0):
            with self.assertRaises(ValueError):
                memory.open(serial)

    def test_unreadable_file_is_set_aside(self):
        self.root.mkdir(mode=0o700)
        path = self.root / '0201abcd.sqlite'
        path.write_bytes(b'this is not a database' * 100)
        memory = self.memory()
        self.assertIn('set aside', memory.snapshot()['message'])
        self.assertEqual(memory.count(), 0)
        self.assertEqual(len(list(self.root.glob('0201abcd.invalide-*.sqlite'))), 1)

    def test_unknown_version_is_set_aside(self):
        self.root.mkdir(mode=0o700)
        db = sqlite3.connect(self.root / '0201abcd.sqlite')
        db.execute('CREATE TABLE evenements (id INTEGER)')
        db.execute('PRAGMA user_version = {}'.format(SCHEMA_VERSION + 1))
        db.close()
        memory = self.memory()
        self.assertIn('set aside', memory.snapshot()['message'])
        memory.record('touche')
        memory.flush()
        self.assertEqual(memory.count(), 1)

    def test_closed_memory_refuses(self):
        memory = Memoire(None)
        self.assertEqual(memory.snapshot()['state'], 'closed')
        with self.assertRaises(MemoryClosed):
            memory.record('touche')
        with self.assertRaises(MemoryClosed):
            memory.events()
        memory.close()

    def test_close_without_waiting_then_open_another_robot(self):
        memory = self.memory()
        memory.record('touche')
        memory.close(wait=False)
        memory.open(0x22)
        memory.record('souleve')
        memory.flush()
        self.assertEqual([e['type'] for e in memory.events()], ['souleve'])
        memory.open(SERIAL)
        self.assertEqual([e['type'] for e in memory.events()], ['touche'])

    def test_default_root(self):
        old = {k: os.environ.get(k) for k in ('COZMO_MEMORY_DIR', 'XDG_DATA_HOME')}
        self.addCleanup(lambda: [os.environ.__setitem__(k, v) if v is not None else os.environ.pop(k, None)
                                 for k, v in old.items()])
        os.environ.pop('COZMO_MEMORY_DIR', None)
        with tempfile.TemporaryDirectory() as home, patch.object(Path, 'home', return_value=Path(home)):
            os.environ['XDG_DATA_HOME'] = str(Path(home) / 'data')
            self.assertEqual(default_root(), Path(home) / 'data' / 'cozmonaute' / 'memoire')
        os.environ['COZMO_MEMORY_DIR'] = '/elsewhere'
        self.assertEqual(default_root(), Path('/elsewhere'))

    # Events

    def test_events_newest_first_with_filters(self):
        memory = self.memory()
        memory.record('touche')
        self.clock.now += 10
        memory.record('cube_perdu', 'cube:2', {'raison': 'pas revu'})
        self.clock.now += 10
        memory.record('cube_perdu', 'cube:1')
        memory.flush()
        events = memory.events()
        self.assertEqual([e['sujet'] for e in events], ['cube:1', 'cube:2', None])
        self.assertEqual(events[1]['donnees'], {'raison': 'pas revu'})
        self.assertEqual(events[0]['importance'], EVENT_TYPES['cube_perdu'])
        self.assertEqual(memory.count('cube_perdu'), 2)
        self.assertEqual(memory.count('cube_perdu', subject='cube:2'), 1)
        self.assertEqual(memory.count(since=self.clock.now - 5), 1)
        self.assertEqual(len(memory.events(limit=1)), 1)

    def test_event_validation(self):
        memory = self.memory()
        for args in (('inconnu',), ('touche', ''), ('touche', 'x' * 101), ('touche', None, {'x': 'y' * 5000}),
                     ('touche', None, {'x': float('nan')})):
            with self.assertRaises(ValueError):
                memory.record(*args)
        with self.assertRaises(ValueError):
            memory.record('touche', source='assistant')
        for limit in (0, 101, 'a'):
            with self.assertRaises(ValueError):
                memory.events(limit=limit)

    def test_writes_from_many_threads(self):
        memory = self.memory()
        threads = [threading.Thread(target=lambda: [memory.record('touche') for _ in range(50)]) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertTrue(memory.flush())
        self.assertEqual(memory.count('touche'), 400)
        self.assertEqual(memory.db.execute('PRAGMA synchronous').fetchone()[0], 1)     # NORMAL

    # Facts

    def test_facts_are_updated_in_place(self):
        memory = self.memory()
        memory.set_fact('cube:2', 'dernier_endroit', {'x': 10, 'y': 20}, 'observation', 'robot', .9)
        self.clock.now += 60
        memory.set_fact('cube:2', 'dernier_endroit', {'x': 30, 'y': 40}, 'observation', 'robot', .8, evidence=[1])
        memory.flush()
        [fact] = memory.facts('cube:2')
        self.assertEqual(fact['valeur'], {'x': 30, 'y': 40})
        self.assertEqual(fact['preuves'], [1])
        self.assertLess(fact['cree_a'], fact['confirme_a'])

    def test_an_interpretation_never_replaces_an_observation(self):
        memory = self.memory()
        memory.set_fact('cube:2', 'souvent_deplace', True, 'observation', 'robot', 1)
        memory.set_fact('cube:2', 'souvent_deplace', False, 'interpretation', 'personne', .5)
        memory.flush()
        [fact] = memory.facts('cube:2')
        self.assertEqual((fact['valeur'], fact['nature']), (True, 'observation'))
        with self.assertRaises(ValueError):
            memory.set_fact('cube:2', 'x', 1, 'observation', 'assistant', 1)

    def test_fact_validation(self):
        memory = self.memory()
        for args in ((None, 'p', 1, 'observation', 'robot', 1), ('s', '', 1, 'observation', 'robot', 1),
                     ('s', 'p', 1, 'rumeur', 'robot', 1), ('s', 'p', 1, 'observation', 'voisin', 1),
                     ('s', 'p', 1, 'observation', 'robot', 1.5)):
            with self.assertRaises(ValueError):
                memory.set_fact(*args)

    # States, life, milestones

    def test_states_replace_the_saved_ones(self):
        memory = self.memory()
        memory.save_states({'confiance': (-.4, 120.0), 'calme': (.2, 5.0)})
        memory.save_states({'confiance': (-.3, 130.0)})
        memory.flush()
        states = memory.load_states()
        self.assertEqual(list(states), ['confiance'])
        self.assertEqual(states['confiance'][:2], (-.3, 130.0))
        for bad in ({'x': (2, 0)}, {'x': (0, -1)}, {'': (0, 0)}):
            with self.assertRaises(ValueError):
                memory.save_states(bad)

    def test_birth_and_life(self):
        memory = self.memory()
        self.assertTrue(memory.is_newborn)
        memory.set_life(naissance_a=iso(self.clock()), nom='Pixel')
        memory.set_life(stade='bebe')
        memory.flush()
        self.assertFalse(memory.is_newborn)
        self.assertEqual((memory.life()['nom'], memory.life()['stade']), ('Pixel', 'bebe'))
        with self.assertRaises(ValueError):
            memory.set_life(age=3)

    def test_milestones_in_order(self):
        memory = self.memory()
        memory.add_milestone('naissance', 'Je suis né.')
        self.clock.now += 5
        memory.add_milestone('premier_visage', 'J’ai vu Alice.', 'personne:alice')
        memory.flush()
        self.assertEqual([m['type'] for m in memory.milestones()], ['naissance', 'premier_visage'])
        with self.assertRaises(ValueError):
            memory.add_milestone('fete', 'x')

    # Forgetting

    def test_forgetting(self):
        memory = self.memory()
        memory.record('touche')                                  # .2: kept 30 days
        memory.record('naissance')                               # 1.: kept a year
        memory.set_fact('cube:1', 'vu', 1, 'observation', 'robot', 1, expires=self.clock.now + DAY)
        memory.flush()
        evidence = [e['id'] for e in memory.events()]
        memory.set_fact('cube:1', 'deduit', 1, 'deduction', 'cozmonaute', .5, evidence=evidence)
        self.clock.now += 31 * DAY
        memory.forget()
        memory.flush()
        self.assertEqual([e['type'] for e in memory.events()], ['naissance'])
        [fact] = memory.facts('cube:1')
        self.assertEqual((fact['predicat'], len(fact['preuves'])), ('deduit', 1))
        self.clock.now += 400 * DAY
        memory.forget()
        memory.flush()
        self.assertEqual(memory.count(), 0)
        self.assertEqual(memory.facts('cube:1'), [])

    def test_forgetting_keeps_the_most_important_when_full(self):
        memory = self.memory(root=None)

        def fill(db):
            db.executemany('INSERT INTO evenements (a, type, sujet, donnees, source, importance)'
                           " VALUES (?, 'touche', NULL, '{}', 'robot', .2)",
                           [(iso(self.clock.now + i),) for i in range(MAX_EVENTS)])
        memory._submit(fill)
        memory.record('naissance')
        memory.forget()
        self.assertTrue(memory.flush(timeout=30))
        self.assertEqual(memory.count(), MAX_EVENTS)
        self.assertEqual(memory.count('naissance'), 1)

    # Erasing

    def _raw(self):
        data = b''
        for path in self.root.iterdir():
            data += path.read_bytes()
        return data

    def test_erase_a_person_leaves_no_trace(self):
        memory = self.memory()
        memory.record('visage_vu', 'personne:zoe-secret')
        memory.set_fact('personne:zoe-secret', 'jeu_prefere', 'reflexes', 'deduction', 'cozmonaute', .6)
        memory.add_milestone('personne', 'Zoé est venue.', 'personne:zoe-secret')
        memory.record('visage_vu', 'personne:alice')
        memory.flush()
        memory.erase('personne', 'personne:zoe-secret')
        self.assertEqual(memory.count(subject='personne:zoe-secret'), 0)
        self.assertEqual(memory.facts('personne:zoe-secret'), [])
        self.assertEqual(memory.milestones(), [])
        self.assertEqual(memory.count(subject='personne:alice'), 1)
        self.assertNotIn(b'zoe-secret', self._raw())

    def test_erase_everything_makes_a_newborn(self):
        memory = self.memory()
        memory.set_life(naissance_a=iso(self.clock()), nom='Pixel-secret')
        memory.save_states({'calme': (.1, 1.0)})
        memory.record('touche')
        memory.flush()
        memory.erase('tout')
        self.assertTrue(memory.is_newborn)
        self.assertEqual(memory.life()['oubli_avant'], iso(self.clock()))
        self.assertEqual(memory.load_states(), {})
        self.assertEqual(memory.count(), 0)
        self.assertNotIn(b'Pixel-secret', self._raw())

    def test_erase_before_a_date(self):
        memory = self.memory()
        memory.record('touche')
        self.clock.now += DAY
        memory.record('souleve')
        memory.flush()
        memory.erase('avant', before=self.clock.now - 10)
        self.assertEqual([e['type'] for e in memory.events()], ['souleve'])
        self.assertEqual(memory.life()['oubli_avant'], iso(self.clock.now - 10))

    def test_erase_validation(self):
        memory = self.memory()
        with self.assertRaises(ValueError):
            memory.erase('moitie')
        with self.assertRaises(ValueError):
            memory.erase('personne')
        with self.assertRaises(ValueError):
            memory.erase('avant')

    def test_a_late_close_only_closes_its_own_opening(self):
        memory = self.memory()
        old = memory._opening
        token = memory.open(SERIAL)
        memory.close(wait=True, token=old)
        self.assertTrue(memory.is_open)
        memory.close(wait=True, token=token)
        self.assertFalse(memory.is_open)


class SessionMemoryTests(unittest.TestCase):
    def test_opened_on_connection_and_closed_on_disconnection(self):
        import time
        from unittest.mock import patch
        from cozmonaute.robot import RobotSession
        from test_connection import FastReadyClient

        class SerialClient(FastReadyClient):
            serial_number = SERIAL

        for factory, expected in ((SerialClient, 'memory'), (FastReadyClient, 'closed')):
            session = RobotSession(client_factory=factory)
            try:
                with patch.object(session, '_start_lifecycle'):
                    session.connect()
                    deadline = time.monotonic() + 3
                    while (session.phase != 'connected' or session.memoire.snapshot()['state'] != expected) and time.monotonic() < deadline:
                        time.sleep(.01)
                    self.assertEqual(session.phase, 'connected')
                    self.assertEqual(session.memoire.snapshot()['state'], expected)
                    self.assertEqual(session.status()['memory']['state'], expected)
                    if expected == 'memory':
                        self.assertEqual(session.memoire.snapshot()['robot'], '0201abcd')
                    session._disconnect_now()
                    session.memoire.flush()
                    deadline = time.monotonic() + 3
                    while session.memoire.is_open and time.monotonic() < deadline:
                        time.sleep(.01)
                    self.assertFalse(session.memoire.is_open)
            finally:
                session.close()


class HandMemoryTests(unittest.TestCase):
    """v3 migration and erasure of local landmark-only teaching."""

    setUp = MemoireTests.setUp
    memory = MemoireTests.memory
    create_version_one = MemoireTests.create_version_one

    def template(self):
        from cozmonaute.hand_gestures import GestureClassifier
        from test_hand_gestures import demonstrations
        model = GestureClassifier()
        model.enroll('ici', demonstrations('v'), consent=True)
        return model.to_dict()

    def test_version_three_backup_precedes_schema_four_migration(self):
        path = self.create_version_one()
        with sqlite3.connect(path) as db:
            Memoire._migrate_v1(db)
            Memoire._migrate_v2(db)
        memory = self.memory()
        backup_path = path.with_suffix('.v3.sqlite')
        self.assertTrue(backup_path.exists())
        with sqlite3.connect(backup_path) as backup:
            self.assertEqual(backup.execute('PRAGMA user_version').fetchone()[0], 3)
            self.assertEqual(backup.execute('SELECT nom FROM vie').fetchone()[0], 'Cosmo')
            self.assertIsNone(backup.execute("SELECT name FROM sqlite_master WHERE name = 'modeles_mains'").fetchone())
        self.assertEqual(memory.db.execute('PRAGMA user_version').fetchone()[0], 4)
        self.assertEqual(memory.hand_templates(), [])
        self.assertEqual(memory.colour_vocabularies(), [])
        self.assertEqual(memory.life()['nom'], 'Cosmo')

    def test_failed_v3_migration_is_atomic_and_retriable(self):
        path = self.create_version_one()
        with sqlite3.connect(path) as db:
            Memoire._migrate_v1(db)
            Memoire._migrate_v2(db)
        memory = Memoire(self.root, clock=self.clock)
        self.addCleanup(memory.close)

        def fail(db):
            db.execute('CREATE TABLE modeles_mains (label TEXT)')
            raise sqlite3.OperationalError('injected migration failure')

        with patch.object(memory, '_migrate_v3', side_effect=fail):
            with self.assertRaisesRegex(RuntimeError, 'injected migration failure'):
                memory.open(SERIAL)
        with sqlite3.connect(path) as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 3)
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name = 'modeles_mains'").fetchone())
        memory.open(SERIAL)
        self.assertEqual(memory.life()['nom'], 'Cosmo')

    def test_templates_consent_restart_delete_and_erase_scopes(self):
        memory = self.memory()
        with self.assertRaisesRegex(ValueError, 'consent'):
            memory.save_hand_template('gesture', 'ici', 'personne:Alice', 'viens', self.template())
        memory.save_hand_template('gesture', 'ici', 'personne:Alice', 'viens', self.template(), consent=True)
        memory.flush()
        memory.close()
        memory.open(SERIAL)
        self.assertEqual(memory.hand_templates()[0]['action'], 'viens')
        self.assertIn('personne:Alice', memory.people())
        memory.delete_hand_template('gesture', 'ici', 'personne:Alice')
        memory.flush()
        self.assertEqual(memory.hand_templates(), [])
        import numpy as np
        from cozmonaute.colors import ColourVocabulary, sample_region
        book = ColourVocabulary()
        book.learn('rouge', sample_region(np.full((40, 40, 3), (220, 30, 30), dtype=np.uint8)))
        for scope in ('personne', 'personnes', 'avant', 'tout'):
            memory.save_hand_template('gesture', 'ici', 'personne:Alice', 'viens', self.template(), consent=True)
            memory.save_colour_vocabulary('personne:Alice', book.to_dict(), consent=True)
            memory.flush()
            memory.erase(scope, subject='personne:Alice', before=self.clock() + 1)
            self.assertEqual(memory.hand_templates(), [])
            self.assertEqual(memory.colour_vocabularies(), [])

    def test_colour_update_and_deletion_preserve_earliest_learning_date(self):
        import numpy as np
        from cozmonaute.colors import ColourVocabulary, sample_region
        memory = self.memory()
        book = ColourVocabulary()
        red = sample_region(np.full((40, 40, 3), (220, 30, 30), dtype=np.uint8))
        book.learn('rouge', red)
        memory.save_colour_vocabulary('personne:Alice', book.to_dict(), consent=True)
        memory.flush()
        created = memory.colour_vocabularies()[0]['created_at']
        cutoff = self.clock() + DAY
        self.clock.now += 2 * DAY
        book.learn('carmin', red)
        memory.save_colour_vocabulary('personne:Alice', book.to_dict(), consent=True)
        memory.flush()
        self.assertEqual(memory.colour_vocabularies()[0]['created_at'], created)
        book.forget('carmin')
        memory.save_colour_vocabulary('personne:Alice', book.to_dict(), consent=True, compact=True)
        memory.flush()
        self.assertEqual(memory.colour_vocabularies()[0]['created_at'], created)
        memory.erase('avant', before=cutoff)
        self.assertEqual(memory.colour_vocabularies(), [])

    def test_template_payload_cannot_store_image_data(self):
        memory = self.memory()
        payload = self.template()
        payload['image'] = 'forbidden'
        memory.save_hand_template('gesture', 'ici', 'personne:Alice', 'viens', payload, consent=True)
        memory.flush()
        self.assertNotIn('image', memory.hand_templates()[0]['landmarks'])

    def test_erasing_last_colour_removes_its_owner_without_erasing_other_people(self):
        import numpy as np
        from cozmonaute.colors import ColourVocabulary, sample_region
        memory = self.memory()
        book = ColourVocabulary()
        book.learn('rouge', sample_region(np.full((40, 40, 3), (220, 30, 30), dtype=np.uint8)))
        for owner in ('personne:Alice', 'personne:Bob'):
            memory.save_colour_vocabulary(owner, book.to_dict(), consent=True)
        memory.flush()
        self.assertEqual(memory.people(), ['personne:Alice', 'personne:Bob'])
        book.forget('rouge')
        memory.save_colour_vocabulary('personne:Alice', book.to_dict(), consent=True, compact=True)
        memory.flush()
        self.assertEqual(memory.people(), ['personne:Bob'])
        self.assertEqual([r['owner'] for r in memory.colour_vocabularies()], ['personne:Bob'])


if __name__ == '__main__':
    unittest.main()


class MotorLearningMemoryTests(unittest.TestCase):
    def test_raw_evidence_survives_reopen_and_does_not_add_a_table(self):
        from cozmonaute.body_learning import BodyObservation, BodyTrial, LearningState
        memory = Memoire()
        memory.open(1234)
        self.addCleanup(memory.close)
        learning = LearningState()
        learning.body.observe(BodyTrial('head', 0., 6., 1.2), BodyObservation(head_deg=6.), at=1)
        state = {'learning': learning.to_dict()}
        memory.save_motor_learning(state)
        memory.flush()
        self.assertEqual(memory.load_motor_learning(), state)
        self.assertEqual(memory.db.execute('PRAGMA user_version').fetchone()[0], SCHEMA_VERSION)
        memory.erase('tout')
        self.assertIsNone(memory.load_motor_learning())

    def test_chunks_replace_atomically_without_old_tail(self):
        memory = Memoire()
        memory.open(1234)
        self.addCleanup(memory.close)
        state = {'mesures': ['é’' * 1500 for _ in range(10)]}
        memory.save_motor_learning(state)
        memory.flush()
        self.assertEqual(memory.load_motor_learning(), state)
        state = {'mesures': []}
        memory.save_motor_learning(state)
        memory.flush()
        self.assertEqual(memory.load_motor_learning(), state)

    def test_evidence_is_reloaded_from_the_robot_file(self):
        with tempfile.TemporaryDirectory() as root:
            memory = Memoire(root=root)
            memory.open(SERIAL)
            saved = {'learning': {'version': 1, 'body': []}}
            memory.save_motor_learning(saved)
            memory.flush()
            memory.close()
            reopened = Memoire(root=root)
            try:
                reopened.open(SERIAL)
                self.assertEqual(reopened.load_motor_learning(), saved)
            finally:
                reopened.close()


class VoiceMemoryTests(unittest.TestCase):
    def test_learned_names_are_only_in_maskable_subjects(self):
        from dataclasses import asdict
        from cozmonaute.memory import person_subject, set_names_shared
        from cozmonaute.memory_mcp import MemoryReader
        from cozmonaute.speech_development import Vocabulary, expose_word
        from cozmonaute.vocalizations import Personality
        with tempfile.TemporaryDirectory() as root:
            memory = Memoire(root)
            self.addCleanup(memory.close)
            memory.open(SERIAL)
            person = person_subject('Alice')
            vocabulary = expose_word(Vocabulary(), 'Alice', category='name', person_id=person)
            memory.save_voice(asdict(Personality()), vocabulary.to_dict())
            self.assertTrue(memory.flush())
            fact, = memory.facts(person)
            self.assertEqual(set(fact['valeur']), {'exposures', 'first_use', 'last_use', 'repetitions'})
            self.assertNotIn('Alice', repr(fact['valeur']))
            self.assertEqual(Vocabulary.from_dict(memory.load_voice()['vocabulary']), vocabulary)
            set_names_shared(False, root)
            reader = MemoryReader(root)
            results = reader.search('vocabulaire')
            self.assertTrue(results)
            facts = reader.facts(results[0]['sujet']) + reader.facts('voix')
            self.assertNotIn('alice', repr(facts + results).casefold())
            self.assertEqual(reader.search('Alice'), [])

    def test_corrupt_voice_recovery_and_future_versions_keep_writer_alive(self):
        from dataclasses import asdict
        from cozmonaute.speech_development import Vocabulary, expose_word
        from cozmonaute.vocalizations import Personality
        memory = Memoire(None)
        self.addCleanup(memory.close)
        memory.open(SERIAL)
        personality = asdict(Personality())
        vocabulary = expose_word(Vocabulary(), 'cube').to_dict()
        memory.save_voice(personality, vocabulary)
        self.assertTrue(memory.flush())
        # Include malformed objects, non-objects and invalid JSON in old facts.
        for index, value in enumerate(({}, [], {'category': 'word'})):
            memory.set_fact('voix', f'vocabulaire_vocal:{index:05d}', value,
                            'observation', 'cozmonaute', 1.)
        memory.flush()
        with memory.lock:
            memory.db.execute("UPDATE faits SET valeur = 'invalid json' WHERE predicat = 'vocabulaire_vocal:00002'")
        with self.assertRaises(ValueError):
            memory.load_voice()
        memory.save_voice(personality, vocabulary)
        self.assertTrue(memory.flush())
        self.assertEqual(memory.load_voice()['vocabulary'], vocabulary)

        def fail(db):
            db.execute('BEGIN')
            db.execute("DELETE FROM faits WHERE sujet = 'voix'")
            raise ValueError('injected non-SQL failure')
        memory._submit(fail)
        self.assertTrue(memory.flush())
        self.assertFalse(memory.db.in_transaction)
        self.assertEqual(memory.load_voice()['vocabulary'], vocabulary)

        future = {'version': 99, 'unknown_state': ['keep']}
        memory.set_fact('voix', 'identite_vocale', future, 'observation', 'cozmonaute', 1.)
        memory.flush()
        with self.assertRaisesRegex(ValueError, 'version'):
            memory.load_voice()
        memory.save_voice(personality, Vocabulary().to_dict())
        memory.record('touche')
        self.assertTrue(memory.flush())
        self.assertFalse(memory.db.in_transaction)
        self.assertEqual(next(f['valeur'] for f in memory.facts('voix')
                              if f['predicat'] == 'identite_vocale'), future)
        self.assertEqual(memory.count('touche'), 1)
        self.assertTrue(any(f['predicat'].startswith('vocabulaire_vocal:') for f in memory.facts('voix')))

    def test_voice_dates_follow_words_and_erasure_keeps_only_recent_learning(self):
        from dataclasses import asdict
        from cozmonaute.speech_development import Vocabulary, expose_word
        from cozmonaute.vocalizations import Personality
        from cozmonaute.memory import person_subject
        clock = Clock()
        memory = Memoire(None, clock=clock)
        self.addCleanup(memory.close)
        memory.open(SERIAL)
        person = person_subject('Alice')
        vocabulary = expose_word(Vocabulary(), 'cube')
        vocabulary = expose_word(vocabulary, 'Alice', category='name', person_id=person)
        personality = asdict(Personality(330, .9))
        learned_at = iso(clock())
        memory.save_voice(personality, vocabulary.to_dict(), False)
        memory.flush()
        cutoff = clock() + DAY
        clock.now += 2 * DAY
        vocabulary = expose_word(vocabulary, 'cube')
        # Renaming a person changes the person subject, the sole source of names.
        vocabulary = Vocabulary(tuple(w for w in vocabulary.words if w.category != 'name'))
        renamed = person_subject('Aline')
        vocabulary = expose_word(vocabulary, 'Aline', category='name', person_id=renamed)
        vocabulary = expose_word(vocabulary, 'rouge', category='colour')
        vocabulary = Vocabulary(tuple(reversed(vocabulary.words)))
        memory.save_voice(personality, vocabulary.to_dict(), False)
        memory.flush()
        dates = {fact['valeur'].get('text', subject.split(':', 1)[-1]): fact['cree_a']
                 for subject in ('voix', person, renamed) for fact in memory.facts(subject)
                 if fact['predicat'].startswith('vocabulaire_vocal:')}
        self.assertEqual(dates, {'cube': learned_at, 'Aline': iso(clock()), 'rouge': iso(clock())})
        memory.erase('avant', before=cutoff)
        saved = memory.load_voice()
        self.assertEqual(saved['personality'], personality)
        self.assertFalse(saved['enabled'])
        kept = Vocabulary.from_dict(saved['vocabulary'])
        self.assertEqual({word.text for word in kept.words}, {'rouge', 'Aline'})
        memory.save_voice(personality, kept.to_dict(), False)
        memory.flush()
        self.assertEqual(Vocabulary.from_dict(memory.load_voice()['vocabulary']), kept)

    def test_identity_vocabulary_reopen_and_person_erasure(self):
        from dataclasses import asdict
        from cozmonaute.speech_development import Vocabulary, expose_word
        from cozmonaute.vocalizations import Personality
        from cozmonaute.memory import person_subject
        with tempfile.TemporaryDirectory() as root:
            memory = Memoire(root)
            self.addCleanup(memory.close)
            memory.open(SERIAL)
            vocabulary = Vocabulary()
            for _ in range(4):
                vocabulary = expose_word(vocabulary, 'Alice', category='name', person_id=person_subject('Alice'))
            vocabulary = expose_word(vocabulary, 'cube')
            personality = asdict(Personality(330, .9))
            memory.save_voice(personality, vocabulary.to_dict(), False)
            memory.flush()
            memory.close()
            memory.open(SERIAL)
            saved = memory.load_voice()
            self.assertEqual(saved['version'], 1)
            self.assertEqual(saved['personality'], personality)
            self.assertEqual(saved['vocabulary'], vocabulary.to_dict())
            self.assertFalse(saved['enabled'])
            memory.erase('personne', subject=person_subject('Alice'))
            self.assertEqual([word['text'] for word in memory.load_voice()['vocabulary']['words']], ['cube'])
            memory.erase('tout')
            self.assertIsNone(memory.load_voice())

    def test_large_vocabulary_uses_bounded_individual_facts(self):
        from cozmonaute.speech_development import Vocabulary, expose_word
        from cozmonaute.vocalizations import Personality
        from dataclasses import asdict
        with tempfile.TemporaryDirectory() as root:
            memory = Memoire(root)
            self.addCleanup(memory.close)
            memory.open(SERIAL)
            vocabulary = Vocabulary()
            for i in range(100):
                vocabulary = expose_word(vocabulary, 'mot' + chr(97 + i // 26) + chr(97 + i % 26))
            memory.save_voice(asdict(Personality()), vocabulary.to_dict())
            memory.flush()
            self.assertEqual(Vocabulary.from_dict(memory.load_voice()['vocabulary']), vocabulary)
