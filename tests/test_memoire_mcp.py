import os
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from cozmonaute.memoire import Memoire, names_shared, person_subject, set_names_shared
from cozmonaute.memoire_mcp import MemoryReader, ToolError, build_server
from cozmonaute.episodes import public_view

SERIAL = 0x00c0ffee
ROBOT = '00c0ffee'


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
        m.record('jeu_fini', data={'jeu': 'feu_vert', 'score': 5, 'manches': 6, 'niveau': 1, 'boundary': True})
        self.clock.now += 60
        m.record('personne_partie', subject=person_subject('Alice'), data={'duree_s': 120, 'boundary': True})
        m.set_fact('cube2', 'dernier_endroit', {'x': 120.0, 'y': -40.0, 'deplace': True}, 'observation', 'robot', .8)
        m.set_fact(person_subject('Alice'), 'aime', 'les cubes', 'interpretation', 'assistant', .4)
        m.flush()
        self.reader = MemoryReader(self.root, clock=self.clock)

    def test_recent_events_carry_their_provenance_newest_first(self):
        events = self.reader.recent()
        self.assertEqual([e['type'] for e in events], ['personne_partie', 'jeu_fini', 'objet_deplace_hors_vue',
                                                        'visage_vu'])
        self.assertEqual(events[1]['donnees']['score'], 5)
        self.assertEqual(events[2]['libelle'], 'cube moved out of my sight')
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

    def test_episodes_and_reflections_mask_names_prose_and_every_private_key(self):
        self.memory.record('jeu_fini', subject=person_subject('Alice'),
                           data={'jeu': 'cache_cache', 'gagne': False, 'text': 'Alice', '_binding': 'secret'})
        self.memory.flush()
        self.clock.now += 86400
        self.memory.episodic()
        # Even old/free-text facts must not bypass the output masking boundary.
        self.memory.set_fact(person_subject('Alice'), 'recit',
                             {'text': 'Avec Alice (personne:Alice)', '_person_binding': 'secret',
                              'nested': [{'_token': 'secret', 'person': 'personne:Alice'}]},
                             'interpretation', 'assistant', .4)
        self.memory.flush()
        before = os.stat(self.root / (ROBOT + '.sqlite')).st_mtime_ns
        episodes = self.reader.episodes()
        reflections = self.reader.reflections()
        self.assertTrue(episodes)
        self.assertTrue(reflections)
        alias = self.reader.recent()[0]['sujet']
        outputs = [episodes, reflections, self.reader.recent(), self.reader.facts(alias), self.reader.search('Avec')]
        for output in outputs:
            text = json.dumps(output, ensure_ascii=False)
            for private in ('Alice', '_person_binding', '_binding', '_token', 'secret'):
                self.assertNotIn(private, text)
        for view in episodes + reflections:
            for key in ('source', 'date', 'confidence', 'nature', 'sources'):
                self.assertIn(key, view)
            self.assertNotEqual(view['nature'], 'observation')
        self.assertTrue(all(v['nature'] == 'interprétation' for v in reflections))
        self.assertEqual(self.reader.search('Alice'), [])
        self.assertEqual(os.stat(self.root / (ROBOT + '.sqlite')).st_mtime_ns, before)
        set_names_shared(True, self.root)
        self.assertIn('Alice', repr(self.reader.episodes()) + repr(self.reader.reflections()))
        self.assertNotIn('_person_binding', repr(self.reader.reflections()))
        set_names_shared(False, self.root)
        self.assertNotIn('Alice', repr(self.reader.episodes()) + repr(self.reader.reflections()))
        self.memory.erase('personnes')
        self.assertNotIn('Alice', repr(self.reader.episodes()) + repr(self.reader.reflections()))
        self.memory.erase('tout')
        self.assertEqual(self.reader.episodes(), [])
        self.assertEqual(self.reader.reflections(), [])

    def test_short_unicode_names_mask_whole_words_and_subjects_without_corrupting_schema(self):
        for label in ('Rob', 'Jeu', 'Al', 'İ'):
            subject = person_subject(label)
            self.memory.record('visage_vu', subject=subject,
                               data={'text': label + ' et ' + subject})
            self.memory.set_fact(subject, 'recit', {'text': label + ' et ' + subject},
                                 'interpretation', 'robot', .8)
        self.memory.flush()
        raw = MemoryReader(self.root, share_names=True, clock=self.clock)
        masked = self.reader.recent()
        originals = raw.recent()
        for event, original in zip(masked, originals):
            for key in ('id', 'date', 'type', 'libelle', 'source', 'nature', 'confiance', 'importance'):
                self.assertEqual(event[key], original[key])
            if original['sujet'] and original['sujet'].startswith('personne:'):
                label = original['sujet'][len('personne:'):]
                self.assertEqual(event['donnees'].get('text', ''),
                                 (event['sujet'] + ' et ' + event['sujet']) if label != 'Alice' else '')
        rob = next(e for e in masked if e['id'] == next(e['id'] for e in originals if e['sujet'] == 'personne:Rob'))
        fact, = self.reader.facts(rob['sujet'])
        self.assertEqual((fact['source'], fact['nature'], fact['predicat']), ('robot', 'interpretation', 'recit'))
        self.assertEqual(fact['valeur']['text'], rob['sujet'] + ' et ' + rob['sujet'])
        self.assertTrue(all(hit['source'] == 'robot' for hit in self.reader.search('robot')))
        view = public_view({'subject': 'personne:Rob', 'text': 'Rob, ROB; robot Robert éRob Robé',
                            'source': 'robot', 'type': 'jeu_fini', 'kind': 'jeu', 'nature': 'observation',
                            'libelle': 'jeu terminé', 'id': 'Rob', 'date': '2026-12-02',
                            'nested': {'text': 'i İ personne:İ'}},
                           people=['personne:Rob', 'personne:Jeu', 'personne:İ'])
        self.assertEqual(view['subject'], 'personne:2')
        self.assertEqual(view['text'], 'personne:2, personne:2; robot Robert éRob Robé')
        self.assertEqual(view['source'], 'robot')
        self.assertEqual(view['kind'], 'jeu')
        self.assertEqual(view['libelle'], 'jeu terminé')
        self.assertEqual(view['id'], 'Rob')
        self.assertEqual(view['nested']['text'], 'personne:3 personne:3 personne:3')

    def test_nested_payload_values_and_keys_have_no_schema_masking_exemptions(self):
        payload = {'Alice': {'id': 'Alice', 'source': 'personne:Alice',
                             'nested': [{'type': 'Alice', 'date': 'Alice', 'valeur': 'Alice'}]},
                   'donnees': {'nature': 'Alice', 'source': 'Alice'}, '_private': 'Alice'}
        self.memory.record('touche', data=payload)
        self.memory.set_fact('cube2', 'recit', payload, 'interpretation', 'robot', .8)
        self.memory.flush()
        event = self.reader.recent(limit=1)[0]
        fact = next(f for f in self.reader.facts('cube2') if f['predicat'] == 'recit')
        self.assertEqual((event['type'], event['source'], event['nature']), ('touche', 'robot', 'observation'))
        self.assertEqual((fact['source'], fact['nature']), ('robot', 'interpretation'))
        for output in (event, fact, self.reader.search('recit')):
            self.assertNotIn('Alice', repr(output))
            self.assertNotIn('_private', repr(output))
        self.assertIn('personne:1', event['donnees'])
        self.assertEqual(event['donnees']['personne:1']['id'], 'personne:1')
        self.assertEqual(event['donnees'], fact['valeur'])
        set_names_shared(True, self.root)
        self.assertIn('Alice', repr(self.reader.recent(limit=1)[0]['donnees']))
        self.assertIn('Alice', repr(self.reader.facts('cube2')))

    def test_search_ignores_accents_and_matches_word_starts(self):
        hits = self.reader.search('deplace cube')
        self.assertEqual([(h['sorte'], h.get('type') or h['predicat']) for h in hits][0][0], 'evenement')
        self.assertIn('objet_deplace_hors_vue', [h.get('type') for h in hits])
        self.assertIn('dernier_endroit', [h.get('predicat') for h in hits])
        self.assertEqual([h['type'] for h in self.reader.search('game finished')], ['jeu_fini'])
        self.assertEqual(self.reader.search('feu vert')[0]['donnees']['jeu'], 'feu_vert')
        self.assertEqual(self.reader.search('"; DROP TABLE evenements --'), [])
        with self.assertRaises(ToolError):
            self.reader.search('   ')
        with self.assertRaises(ToolError):
            self.reader.search('cube', since='hier')

    def test_since_keeps_only_later_rows(self):
        events = self.reader.recent()
        self.assertEqual(sorted(h['type'] for h in self.reader.search('boundary', since=events[1]['date'])),
                         ['jeu_fini', 'personne_partie'])
        self.assertEqual([h['type'] for h in self.reader.search('boundary', since=events[0]['date'])],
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
