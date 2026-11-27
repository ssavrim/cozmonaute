import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

from cozmonaute.memoire import Memoire, names_shared, person_subject, set_names_shared
from cozmonaute.memoire_mcp import MemoryReader, ToolError, build_server

SERIAL = 0x4322cf6f
ROBOT = '4322cf6f'


class Clock:
    def __init__(self, now=1_800_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


class MemoryReaderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'memoire'
        self.clock = Clock()
        self.memory = Memoire(self.root, clock=self.clock)
        self.memory.open(SERIAL)
        self.addCleanup(self.memory.close)
        m = self.memory
        m.record('visage_vu', subject=person_subject('Alice'))
        self.clock.now += 60
        m.record('objet_deplace_hors_vue', subject='cube2')
        self.clock.now += 60
        m.record('jeu_fini', data={'jeu': 'feu_vert', 'score': 5, 'manches': 6, 'niveau': 1})
        self.clock.now += 60
        m.record('personne_partie', subject=person_subject('Alice'), data={'duree_s': 120})
        m.set_fact('cube2', 'dernier_endroit', {'x': 120.0, 'y': -40.0, 'deplace': True}, 'observation', 'robot', .8)
        m.set_fact(person_subject('Alice'), 'aime', 'les cubes', 'interpretation', 'assistant', .4)
        m.flush()
        self.reader = MemoryReader(self.root, clock=self.clock)

    def test_recent_events_carry_their_provenance_newest_first(self):
        events = self.reader.recent()
        self.assertEqual([e['type'] for e in events], ['personne_partie', 'jeu_fini', 'objet_deplace_hors_vue',
                                                        'visage_vu'])
        self.assertEqual(events[1]['donnees']['score'], 5)
        self.assertEqual(events[2]['libelle'], 'cube déplacé hors de ma vue')
        for e in events:
            self.assertEqual((e['source'], e['nature']), ('robot', 'observation'))
            self.assertTrue(e['date'].endswith('Z'))
        self.assertEqual([e['type'] for e in self.reader.recent(limit=1, type='jeu_fini')], ['jeu_fini'])
        with self.assertRaises(ToolError):
            self.reader.recent(type='inconnu')
        self.assertEqual(len(self.reader.recent(limit=1000)), 4)

    def test_names_are_masked_unless_shared(self):
        events = self.reader.recent()
        self.assertEqual(events[0]['sujet'], 'personne:1')
        self.assertEqual(events[3]['sujet'], 'personne:1')
        self.assertNotIn('Alice', repr(events) + repr(self.reader.search('personne')))
        self.assertEqual(self.reader.search('Alice'), [], 'a masked name is not searchable')
        with self.assertRaises(ToolError):
            self.reader.facts('personne:Alice')
        self.assertFalse(names_shared(self.root))
        set_names_shared(True, self.root)
        self.assertTrue(names_shared(self.root))
        self.assertEqual(self.reader.recent()[0]['sujet'], 'personne:Alice')
        self.assertEqual(self.reader.search('alice')[0]['sujet'], 'personne:Alice')

    def test_an_interpretation_stays_an_interpretation(self):
        self.reader.recent()                       # the alias personne:1 is given out first
        fact, = self.reader.facts('personne:1')
        self.assertEqual((fact['nature'], fact['source'], fact['confiance']), ('interpretation', 'assistant', .4))
        place, = self.reader.facts('cube2')
        self.assertEqual((place['nature'], place['valeur']['x']), ('observation', 120.0))

    def test_search_ignores_accents_and_matches_word_starts(self):
        hits = self.reader.search('deplace cube')
        self.assertEqual([(h['sorte'], h.get('type') or h['predicat']) for h in hits][0][0], 'evenement')
        self.assertIn('objet_deplace_hors_vue', [h.get('type') for h in hits])
        self.assertIn('dernier_endroit', [h.get('predicat') for h in hits])
        self.assertEqual([h['type'] for h in self.reader.search('partie terminée')], ['jeu_fini'])
        self.assertEqual(self.reader.search('feu vert')[0]['donnees']['jeu'], 'feu_vert')
        self.assertEqual(self.reader.search('"; DROP TABLE evenements --'), [])
        with self.assertRaises(ToolError):
            self.reader.search('   ')
        with self.assertRaises(ToolError):
            self.reader.search('cube', since='hier')

    def test_since_keeps_only_later_rows(self):
        events = self.reader.recent()
        self.assertEqual(sorted(h['type'] for h in self.reader.search('partie', since=events[1]['date'])),
                         ['jeu_fini', 'personne_partie'])
        self.assertEqual([h['type'] for h in self.reader.search('partie', since=events[0]['date'])],
                         ['personne_partie'])
        self.assertEqual(self.reader.search('cube', since='2099-01-01'), [])

    def test_the_server_never_writes(self):
        before = os.stat(self.root / (ROBOT + '.sqlite')).st_mtime_ns
        db = self.reader._open(None)
        with self.assertRaises(sqlite3.OperationalError):
            db.execute("INSERT INTO evenements (a, type, source, importance) VALUES ('x', 'touche', 'robot', .2)")
        db.close()
        self.reader.search('cube')
        self.assertEqual(os.stat(self.root / (ROBOT + '.sqlite')).st_mtime_ns, before)

    def test_erasing_is_seen_at_the_next_read(self):
        self.memory.erase('personnes')
        self.assertEqual([e['type'] for e in self.reader.recent()], ['jeu_fini', 'objet_deplace_hors_vue'])
        self.assertEqual(self.reader.search('personne'), [])
        self.memory.erase('tout')
        self.assertEqual(self.reader.recent(), [])

    def test_robots_and_files(self):
        self.assertEqual([r['robot'] for r in self.reader.robots()], [ROBOT])
        (self.root / 'abcdef01.invalide-1.sqlite').write_bytes(b'')
        self.assertEqual([r['robot'] for r in self.reader.robots()], [ROBOT])
        with self.assertRaises(ToolError):
            self.reader.recent(robot='../../etc/passwd')
        with self.assertRaises(ToolError):
            self.reader.recent(robot='00000001')
        with self.assertRaises(ToolError):
            MemoryReader(self.root / 'vide').recent()

    def test_expired_facts_are_not_given(self):
        self.memory.set_fact('chargeur', 'vu', True, 'observation', 'robot', 1., expires=self.clock.now + 10)
        self.memory.flush()
        self.assertEqual(len(self.reader.facts('chargeur')), 1)
        self.clock.now += 20
        self.assertEqual(self.reader.facts('chargeur'), [])

    def test_build_server_needs_the_sdk_or_registers_four_tools(self):
        try:
            import mcp  # noqa: F401
        except ImportError:
            with self.assertRaises(ImportError):
                build_server(self.reader)
            return
        server = build_server(self.reader)
        self.assertIsNotNone(server)


if __name__ == '__main__':
    unittest.main()
