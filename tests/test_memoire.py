import os
from pathlib import Path
import sqlite3
import stat
import tempfile
import threading
import unittest

from cozmonaute.memoire import (EVENT_TYPES, MAX_EVENTS, Memoire, MemoryClosed, SCHEMA_VERSION, default_root,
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
        self.assertIn('mise de côté', memory.snapshot()['message'])
        self.assertEqual(memory.count(), 0)
        self.assertEqual(len(list(self.root.glob('0201abcd.invalide-*.sqlite'))), 1)

    def test_unknown_version_is_set_aside(self):
        self.root.mkdir(mode=0o700)
        db = sqlite3.connect(self.root / '0201abcd.sqlite')
        db.execute('CREATE TABLE evenements (id INTEGER)')
        db.execute('PRAGMA user_version = {}'.format(SCHEMA_VERSION + 1))
        db.close()
        memory = self.memory()
        self.assertIn('mise de côté', memory.snapshot()['message'])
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
        os.environ['XDG_DATA_HOME'] = '/data'
        self.assertEqual(default_root(), Path('/data/cozmo-console/memoire'))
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
        memory.flush()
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
                    while session.memoire.snapshot()['state'] != expected and time.monotonic() < deadline:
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


if __name__ == '__main__':
    unittest.main()
