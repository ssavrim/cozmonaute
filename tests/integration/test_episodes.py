"""Synthetic evidence, including actual memory rows and erasure scopes."""

from copy import deepcopy
import json
import unittest

from cozmonaute.episodes import INTERPRETATION, affected_view_facts, as_fact, daily_reflection, recall_person, segment_episodes
from cozmonaute.memory import MAX_DATA_BYTES, Memoire
from support.episodes import LEA, NOE, NOW, START, event, game


class MemoryCompatibilityTests(unittest.TestCase):
    def memory(self):
        memory = Memoire(clock=lambda: NOW)
        memory.open(0x0201abcd)
        self.addCleanup(memory.close)
        return memory

    def test_actual_memoire_rows_and_json_fact_serialization(self):
        memory = self.memory()
        memory.record('visage_vu', LEA)
        memory.record('jeu_fini', LEA, {'jeu': 'cache_cache', 'gagne': False})
        self.assertTrue(memory.flush())
        rows = memory.events()
        episodes = segment_episodes(rows, now=NOW)
        reflection = daily_reflection(rows, now=NOW)
        self.assertEqual(recall_person(rows, LEA, now=NOW)['last_shared_game']['value']['game'], 'cache_cache')
        for i, view in enumerate([*episodes, reflection]):
            self.assertEqual(json.loads(json.dumps(view)), view)
            payload = as_fact(view, subject=LEA)
            memory.set_fact(predicate='test:{}'.format(i), **payload)
        self.assertTrue(memory.flush())
        facts = memory.facts(LEA)
        self.assertEqual({f['nature'] for f in facts}, {'deduction', 'interpretation'})
        self.assertTrue(all(f['preuves'] for f in facts))
        self.assertTrue(all(f['nature'] != 'observation' for f in facts))
        self.assertEqual(facts[-1]['valeur']['nature'], INTERPRETATION)

    def test_fact_payload_is_detached_and_rejects_observation(self):
        view = daily_reflection([game(1)], now=NOW)
        payload = as_fact(view, subject=LEA)
        payload['value']['sources'].append(999)
        self.assertEqual(view['sources'], [1])
        self.assertEqual(payload['evidence'], [1])
        with self.assertRaises(ValueError):
            as_fact({'nature': 'observation'})

    def test_erasing_one_person_recomputes_without_stale_games_or_names(self):
        memory = self.memory()
        for person in (LEA, NOE):
            memory.record('visage_vu', person)
            memory.record('jeu_fini', person, {'jeu': 'cache_cache', 'gagne': False})
        memory.flush()
        self.assertIsNotNone(recall_person(memory.events(), LEA, now=NOW)['last_shared_game']['value'])
        memory.erase('personne', subject=LEA)
        rows = memory.events()
        self.assertIsNone(recall_person(rows, LEA, now=NOW)['last_shared_game']['value'])
        self.assertNotIn('Léa', json.dumps(segment_episodes(rows, now=NOW), ensure_ascii=False))
        reflection = daily_reflection(rows, now=NOW, share_names=True)
        self.assertNotIn('Léa', reflection['text'])
        self.assertIn('Noé', reflection['text'])
        self.assertEqual(set(reflection['sources']), {r['id'] for r in rows if r['type'] == 'jeu_fini'})

    def test_erasing_all_people_and_everything(self):
        memory = self.memory()
        memory.record('visage_vu', LEA)
        memory.record('jeu_fini', LEA, {'jeu': 'cache_cache', 'gagne': False})
        memory.record('jeu_solo', data={'jeu': 'tap', 'gagne': True})
        memory.flush()
        memory.erase('personnes')
        episodes = segment_episodes(memory.events(), now=NOW)
        self.assertEqual(len(episodes), 1)
        self.assertEqual(episodes[0]['participants'], [])
        memory.erase('tout')
        self.assertEqual(segment_episodes(memory.events(), now=NOW), [])
        self.assertEqual(daily_reflection(memory.events(), now=NOW)['sources'], [])

    def test_period_erasure_removes_sources_and_changes_recall(self):
        clock = [START + 1]
        memory = Memoire(clock=lambda: clock[0])
        memory.open(0x0201abcd)
        self.addCleanup(memory.close)
        memory.record('visage_vu', LEA)
        memory.record('jeu_fini', LEA, {'jeu': 'cache_cache', 'gagne': False})
        clock[0] = START + 100
        memory.record('jeu_fini', NOE, {'jeu': 'feu_vert', 'gagne': True})
        memory.flush()
        old_ids = {r['id'] for r in memory.events() if r['sujet'] == LEA}
        memory.erase('avant', before=START + 50)
        rows = memory.events()
        episodes = segment_episodes(rows, now=NOW)
        self.assertFalse(old_ids.intersection(i for ep in episodes for i in ep['sources']))
        self.assertIsNone(recall_person(rows, LEA, now=NOW)['last_visit']['value'])
        self.assertNotIn('lost', daily_reflection(rows, now=NOW)['text'])


class ReviewRegressionTests(unittest.TestCase):
    memory = MemoryCompatibilityTests.memory
    def test_persisted_values_never_contain_names_even_with_display_consent(self):
        rows = [event(1, 'visage_vu', person=LEA), game(2), game(3, name='Léa')]
        views = [*segment_episodes(rows, now=NOW), recall_person(rows, LEA, now=NOW),
                 daily_reflection(rows, now=NOW, share_names=True)]
        memory = self.memory()
        for i, view in enumerate(views):
            fact = as_fact(view, subject=LEA)
            self.assertEqual(fact['subject'], LEA)
            self.assertNotIn('Léa', json.dumps(fact['value'], ensure_ascii=False))
            self.assertNotIn('personne:', json.dumps(fact['value'], ensure_ascii=False))
            memory.set_fact(predicate='view:{}'.format(i), **fact)
        memory.flush()
        self.assertEqual(len(memory.facts(LEA)), len(views))
        memory.erase('personne', subject=LEA)
        self.assertEqual(memory.facts(LEA), [])
        with self.assertRaises(ValueError):
            as_fact(views[0], subject=NOE)

    def test_personal_reflections_require_person_binding_and_multiple_people_stay_transient(self):
        single = daily_reflection([game(1)], now=NOW)
        with self.assertRaises(ValueError):
            as_fact(single)
        with self.assertRaises(ValueError):
            as_fact(single, subject='episodes')
        mixed = daily_reflection([game(1), game(2, 1, person=NOE)], now=NOW)
        with self.assertRaises(ValueError):
            as_fact(mixed, subject=LEA)
        self.assertEqual(as_fact(single, subject=LEA)['subject'], LEA)

    def test_single_person_reflection_rejects_another_person_subject(self):
        reflection = daily_reflection([game(1)], now=NOW)
        with self.assertRaises(ValueError):
            as_fact(reflection, subject=NOE)
        self.assertEqual(as_fact(reflection, subject=LEA)['subject'], LEA)
        self.assertNotIn('_person_binding', as_fact(reflection, subject=LEA)['value'])

    def test_anonymous_views_cannot_be_persisted_under_a_person(self):
        rows = [game(1, person=None), event(2, 'sommeil_debut', 100)]
        views = [*segment_episodes(rows, now=NOW), daily_reflection(rows, now=NOW),
                 daily_reflection([], now=NOW)]
        for view in views:
            with self.subTest(view=view):
                with self.assertRaises(ValueError):
                    as_fact(view, subject=LEA)
                self.assertEqual(as_fact(view, subject='episodes')['subject'], 'episodes')

    def test_retention_invalidation_uses_snapshot_before_evidence_rewrite(self):
        before = [{'predicat': 'view:visit', 'valeur': {'view_version': 1},
                   'preuves': [1, 2]}]
        after = deepcopy(before)
        after[0]['preuves'] = [2]
        self.assertEqual(affected_view_facts(before, [1]), before)
        self.assertEqual(affected_view_facts(after, [1]), [])

    def test_oversized_evidence_is_rejected_without_truncating_sources(self):
        rows = [event(i, 'visage_vu', i, LEA) for i in range(1, 2001)]
        view = segment_episodes(rows, now=NOW)[0]
        before = deepcopy(view)
        with self.assertRaises(ValueError):
            as_fact(view)
        self.assertEqual(view, before)

    def test_capped_memory_read_reports_incomplete_evidence(self):
        memory = self.memory()
        memory.record('jeu_fini', LEA, {'jeu': 'feu_vert', 'gagne': False})
        for _ in range(120):
            memory.record('jeu_fini', LEA, {'jeu': 'cache_cache', 'gagne': True})
        memory.flush()
        rows = memory.events(limit=100)
        self.assertEqual(len(rows), 100)
        answer = recall_person(rows, LEA, now=NOW, total_count=memory.count())
        self.assertFalse(answer['complete'])
        self.assertFalse(answer['recently_lost_games']['complete'])
        self.assertIsNone(answer['favourite_activity']['value'])
        self.assertLessEqual(answer['last_shared_game']['confidence'], .5)
        reflection = daily_reflection(rows, now=NOW, total_count=memory.count())
        self.assertFalse(reflection['complete'])
        self.assertTrue(reflection['text'].startswith('From my incomplete memories, '))
        self.assertIn('I played at least 100 times', reflection['text'])
        self.assertNotIn('lost', reflection['text'])
        self.assertTrue(all(not ep['complete'] for ep in segment_episodes(
            rows, now=NOW, complete=False)))
        self.assertFalse(recall_person([], LEA, now=NOW, complete=False)['complete'])

    def test_long_visit_serializes_within_memory_limits_without_moments(self):
        rows = [event(1, 'visage_vu', person=LEA)] + [game(i, i) for i in range(2, 102)]
        visit = segment_episodes(rows, now=NOW)[0]
        self.assertGreater(len(json.dumps(visit).encode()), MAX_DATA_BYTES)
        fact = as_fact(visit)
        self.assertLessEqual(len(json.dumps(fact['value'], ensure_ascii=False,
                                            separators=(',', ':')).encode()), MAX_DATA_BYTES)
        self.assertEqual(fact['evidence'], list(range(1, 102)))
        self.assertEqual(fact['value']['event_count'], 101)
        self.assertNotIn('notable_moments', fact['value'])
        memory = self.memory()
        memory.set_fact(predicate='view:visit', **fact)
        self.assertTrue(memory.flush())
        self.assertEqual(len(memory.facts(LEA)), 1)

    def test_loss_wording_for_each_game_excludes_cube_interactions(self):
        phrases = {'feu_vert': 'at Green Light', 'cache_cache': 'at Hide and Seek',
                   'reveille_moi': 'at Wake Me Up', 'suite_couleurs': 'at Color Sequence'}
        for name, phrase in phrases.items():
            with self.subTest(name=name):
                reflection = daily_reflection([game(1, name=name)], now=NOW)
                self.assertIn('I lost ' + phrase + '.', reflection['text'])
        for name in ('inspect', 'tap', 'pounce', 'push', 'carry', 'roll'):
            with self.subTest(name=name):
                self.assertNotIn('lost', daily_reflection([game(1, name=name)], now=NOW)['text'])
                self.assertEqual(recall_person([game(1, name=name)], LEA, now=NOW)[
                    'recently_lost_games']['value'], [])

    def test_period_erasure_identifies_stored_views_that_need_recomputation(self):
        clock = [START + 1]
        memory = Memoire(clock=lambda: clock[0])
        memory.open(0x0201abcd)
        self.addCleanup(memory.close)
        memory.record('jeu_fini', LEA, {'jeu': 'cache_cache', 'gagne': False})
        memory.flush()
        rows = memory.events()
        clock[0] = START + 100
        memory.set_fact(predicate='view:day', **as_fact(
            daily_reflection(rows, now=NOW), subject=LEA))
        memory.set_fact(subject=LEA, predicate='unrelated', value=1, nature='deduction',
                        source='cozmonaute', confidence=.5, evidence=[rows[0]['id']])
        memory.flush()
        facts = memory.facts(LEA)
        before = deepcopy(facts)
        memory.erase('avant', before=START + 50)
        erased = {r['id'] for r in rows} - {r['id'] for r in memory.events()}
        affected = affected_view_facts(memory.facts(LEA), erased)
        self.assertEqual([f['predicat'] for f in affected], ['view:day'])
        self.assertEqual(affected_view_facts(facts, []), [])
        self.assertEqual(facts, before)
        replacement = as_fact(daily_reflection(memory.events(), now=NOW), subject='episodes')
        memory.set_fact(predicate=affected[0]['predicat'], **replacement)
        memory.flush()
        stored = next(f for f in memory.facts('episodes') if f['predicat'] == 'view:day')
        self.assertEqual(stored['preuves'], [])
        self.assertEqual(stored['valeur']['game_count'], 0)

    def test_production_mood_and_subjectless_cube_limits_remain_honest(self):
        rows = [event(1, 'visage_vu', person=LEA), game(2, 1, person=None, name='tap'),
                event(3, 'humeur', 2, data={'spectacle': 'cadeau', 'sequence': 'rea:cadeau'})]
        self.assertTrue(all(ep['feeling'] is None for ep in segment_episodes(rows, now=NOW)))
        self.assertIsNone(recall_person(rows, LEA, now=NOW)['last_shared_game']['value'])


if __name__ == '__main__':
    unittest.main()
