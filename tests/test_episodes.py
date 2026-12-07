"""Synthetic evidence, including actual memory rows and erasure scopes."""

from copy import deepcopy
from datetime import datetime, timezone
import itertools
import json
import unittest
from zoneinfo import ZoneInfo

from cozmonaute.episodes import (DEDUCTION, INTERPRETATION, PROVISIONAL_EPISODE_GAP_S,
                                 PROVISIONAL_RECENT_LOSS_S, affected_view_facts, as_fact, daily_reflection,
                                 recall_person, segment_episodes)
from cozmonaute.memoire import MAX_DATA_BYTES, Memoire, iso


DAY = 86400
START = datetime(2026, 12, 2, tzinfo=timezone.utc).timestamp()
LEA = 'personne:Léa'
NOE = 'personne:Noé'
NOW = START + 12 * 3600


def event(ident, kind, seconds=0, person=None, data=None, **extra):
    return {'id': ident, 'kind': kind, 'subject': person, 'data': data or {},
            'at': iso(START + seconds), 'source': 'robot', 'nature': 'observation', **extra}


def game(ident, seconds=0, person=LEA, name='cache_cache', won=False, shared=True):
    data = {'jeu': name}
    if won is not None:
        data['gagne'] = won
    return event(ident, 'jeu_fini' if shared else 'jeu_solo', seconds, person, data)


class SegmentationTests(unittest.TestCase):
    def episodes(self, rows, **kwargs):
        return segment_episodes(rows, now=NOW, **kwargs)

    def test_visit_contains_participants_games_and_provenance(self):
        rows = [event(1, 'visage_vu', 0, LEA), game(2, 10),
                event(3, 'personne_partie', 20, LEA)]
        visit, played = self.episodes(rows)
        self.assertEqual(visit['kind'], 'visite')
        self.assertEqual(visit['participants'], [LEA])
        self.assertEqual(visit['activities'], ['visite', 'cache_cache'])
        self.assertEqual(visit['sources'], [1, 2, 3])
        self.assertEqual(played['kind'], 'jeu')
        self.assertEqual(played['outcome'], 'lost')
        for episode in (visit, played):
            self.assertEqual(episode['nature'], DEDUCTION)
            self.assertEqual(episode['source'], 'cozmonaute')
            self.assertEqual([m['id'] for m in episode['notable_moments']], episode['sources'])

    def test_repeated_games_are_distinct_episodes(self):
        games = self.episodes([game(1), game(2, 1)])
        self.assertEqual([g['sources'] for g in games], [[1], [2]])

    def test_gap_boundary_and_explicit_departure(self):
        rows = [event(1, 'visage_vu', 0, LEA), event(2, 'visage_vu', 10, LEA),
                event(3, 'personne_partie', 11, LEA), event(4, 'visage_vu', 12, LEA),
                event(5, 'visage_vu', 23, LEA)]
        self.assertEqual([ep['sources'] for ep in self.episodes(rows, gap_seconds=10)],
                         [[1, 2, 3], [4], [5]])

    def test_unrelated_activity_does_not_keep_visit_alive(self):
        rows = [event(1, 'visage_vu', 0, LEA), game(2, 8, person=NOE),
                event(3, 'visage_vu', 16, LEA)]
        visits = [ep for ep in self.episodes(rows, gap_seconds=10) if ep['kind'] == 'visite']
        self.assertEqual([v['sources'] for v in visits], [[1], [3]])

    def test_overlapping_people_do_not_get_each_others_games(self):
        rows = [event(1, 'visage_vu', 0, LEA), event(2, 'visage_vu', 1, NOE), game(3, 2, NOE)]
        visits = [ep for ep in self.episodes(rows) if ep['kind'] == 'visite']
        self.assertEqual(visits[0]['sources'], [1])
        self.assertEqual(visits[1]['sources'], [2, 3])

    def test_anonymous_departure_closes_all_visits(self):
        rows = [event(1, 'visage_vu', 0, LEA), event(2, 'visage_vu', 1, NOE),
                event(3, 'personne_partie', 2), event(4, 'visage_vu', 3, LEA)]
        self.assertEqual([ep['sources'] for ep in self.episodes(rows)], [[1, 3], [2, 3], [4]])

    def test_game_does_not_inherit_person_from_nearby_face(self):
        rows = [event(1, 'visage_vu', 0, LEA), game(2, 1, person=None)]
        played = next(ep for ep in self.episodes(rows) if ep['kind'] == 'jeu')
        self.assertEqual(played['participants'], [])
        self.assertIsNone(recall_person(rows, LEA, now=NOW)['last_shared_game']['value'])

    def test_learning_grouping_and_explicit_boundaries(self):
        rows = [event(1, 'apprentissage_debut', 0, LEA), event(2, 'competence', 1, LEA),
                event(3, 'apprentissage_fin', 2, LEA), event(4, 'competence', 3, LEA),
                event(5, 'competence', 3 + PROVISIONAL_EPISODE_GAP_S + 1, LEA)]
        episodes = self.episodes(rows)
        self.assertEqual([ep['sources'] for ep in episodes], [[1, 2, 3], [4], [5]])
        self.assertTrue(all(ep['activities'] == ['apprentissage'] for ep in episodes))

    def test_sleep_requires_explicit_evidence(self):
        self.assertEqual(self.episodes([event(1, 'retour_chargeur')]), [])
        episodes = self.episodes([event(1, 'sommeil_debut', 0, LEA), event(2, 'sommeil_fin', 120)])
        self.assertEqual(episodes[0]['kind'], 'sommeil')
        self.assertEqual(episodes[0]['sources'], [1, 2])
        self.assertEqual(episodes[0]['participants'], [])
        self.assertEqual(episodes[0]['ended_at'], iso(START + 120))

    def test_explicit_sleep_can_span_a_night_but_not_unbounded_silence(self):
        rows = [event(1, 'sommeil_debut'), event(2, 'sommeil_fin', 8 * 3600)]
        self.assertEqual([ep['sources'] for ep in self.episodes(rows)], [[1, 2]])
        self.assertEqual([ep['sources'] for ep in self.episodes(rows, sleep_gap_seconds=3600)], [[1], [2]])

    def test_outcome_requires_a_boolean_not_a_score_or_truthy_text(self):
        for data in ({'jeu': 'feu_vert', 'score': 10}, {'jeu': 'feu_vert', 'gagne': 'false'},
                     {'jeu': 'feu_vert', 'gagne': 1}):
            with self.subTest(data=data):
                ep = self.episodes([event(1, 'jeu_fini', data=data)])[0]
                self.assertEqual(ep['outcome'], 'shared')
        self.assertIsNone(self.episodes([game(1, won=None, shared=False)])[0]['outcome'])

    def test_feeling_uses_only_recorded_mood_values(self):
        rows = [game(1, 10), event(2, 'humeur', 11, data={'humeur': 'calme', 'valeur': -.7})]
        feeling = self.episodes(rows)[0]['feeling']
        self.assertEqual(feeling['label'], 'restless')
        self.assertEqual(feeling['sources'], [2])
        self.assertEqual(feeling['nature'], DEDUCTION)
        self.assertLessEqual(feeling['confidence'], .5)
        self.assertIsNone(self.episodes([game(1)])[0]['feeling'])

    def test_latest_valid_mood_value_wins_and_neutral_stays_neutral(self):
        rows = [game(1, 10), event(2, 'humeur', 11, data={'calme': -.8}),
                event(3, 'humeur', 12, data={'calme': .01}),
                event(4, 'humeur', 13, data={'calme': float('nan')})]
        feeling = self.episodes(rows)[0]['feeling']
        self.assertEqual(feeling['label'], 'neutral')
        self.assertEqual(feeling['sources'], [3])

    def test_gift_mood_does_not_imply_a_feeling(self):
        rows = [game(1), event(2, 'humeur', 1, data={'spectacle': 'cadeau'})]
        self.assertIsNone(self.episodes(rows)[0]['feeling'])

    def test_malformed_mood_name_is_ignored(self):
        rows = [game(1), event(2, 'humeur', 1, data={'humeur': ['calme'], 'valeur': .7})]
        self.assertIsNone(self.episodes(rows)[0]['feeling'])

    def test_mood_cannot_cross_person_or_large_gap(self):
        rows = [game(1), event(2, 'humeur', 1, NOE, {'calme': .7}),
                event(3, 'humeur', 5000, data={'calme': .9})]
        self.assertEqual(self.episodes(rows)[0]['sources'], [1])

    def test_interpretations_deductions_and_future_rows_are_not_observations(self):
        rows = [game(1), event(2, 'jeu_fini', nature=INTERPRETATION),
                event(3, 'visage_vu', person=LEA, nature='deduction'),
                game(4, NOW - START + 1)]
        self.assertEqual([ep['sources'] for ep in self.episodes(rows)], [[1]])

    def test_input_order_deduplication_and_non_mutation(self):
        rows = [event(1, 'visage_vu', person=LEA), game(2, 10),
                event(3, 'humeur', 11, data={'confiance': .6})]
        original = deepcopy(rows)
        expected = self.episodes(rows)
        for permutation in itertools.permutations(rows):
            self.assertEqual(self.episodes(list(permutation) + [rows[1]]), expected)
        self.assertEqual(rows, original)

    def test_conflicting_ids_are_discarded_regardless_of_order(self):
        rows = [game(1), game(1, won=True), game(2, 1)]
        for permutation in itertools.permutations(rows):
            self.assertEqual([ep['sources'] for ep in self.episodes(permutation)], [[2]])

    def test_malformed_rows_and_unknown_sources_are_ignored(self):
        rows = [None, {}, event(True, 'visage_vu'), event(2, 'unknown'),
                event(3, 'visage_vu', at='nonsense'), event(4, 'visage_vu', at=float('inf')),
                event(5, 'visage_vu', source='assistant'), game(6)]
        self.assertEqual([ep['sources'] for ep in self.episodes(rows)], [[6]])

    def test_invalid_windows_are_rejected(self):
        for value in (-1, float('nan'), float('inf'), True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.episodes([], gap_seconds=value)


class RecallTests(unittest.TestCase):
    def recall(self, rows, person=LEA, **kwargs):
        return recall_person(rows, person, now=NOW, **kwargs)

    def test_last_shared_game_ignores_solo_other_people_and_future(self):
        rows = [game(1, 0), game(2, 10, name='feu_vert', won=True),
                game(3, 20, shared=False), game(4, 30, person=NOE), game(5, DAY)]
        answer = self.recall(rows)['last_shared_game']
        self.assertEqual(answer['value'], {'game': 'feu_vert', 'outcome': 'won', 'at': iso(START + 10)})
        self.assertEqual(answer['sources'], [2])
        self.assertEqual(answer['nature'], DEDUCTION)

    def test_recent_losses_window_boundary_and_person(self):
        cutoff = NOW - START - PROVISIONAL_RECENT_LOSS_S
        rows = [game(1, cutoff - 1), game(2, cutoff), game(3, 0, won=True),
                game(4, 10), game(5, 20, person=NOE), game(6, 30, won=None)]
        answer = self.recall(rows)['recently_lost_games']
        self.assertEqual(answer['sources'], [4, 2])
        self.assertEqual([v['game'] for v in answer['value']], ['cache_cache', 'cache_cache'])
        self.assertEqual(self.recall(rows, recent_seconds=1)['recently_lost_games']['value'], [])

    def test_frequency_is_a_weak_preference_proxy_with_competing_evidence(self):
        rows = [game(1), game(2, 10), game(3, 20, name='feu_vert', won=True)]
        answer = self.recall(rows)['favourite_activity']
        self.assertEqual(answer['value'], 'cache_cache')
        self.assertEqual(answer['count'], 2)
        self.assertEqual(answer['total'], 3)
        self.assertEqual(answer['sources'], [1, 2, 3])
        self.assertEqual(answer['basis'], 'recorded_frequency')
        self.assertLessEqual(answer['confidence'], .75)

    def test_one_game_or_a_tie_cannot_establish_a_favourite(self):
        for rows in ([game(1)], [game(1), game(2, name='feu_vert')],
                     [game(1), game(2), game(3, name='feu_vert'), game(4, name='feu_vert')]):
            with self.subTest(rows=rows):
                self.assertIsNone(self.recall(rows)['favourite_activity']['value'])

    def test_last_visit_age_uses_face_evidence_and_injected_time(self):
        rows = [event(1, 'visage_vu', 100, LEA), game(2, 200),
                event(3, 'personne_partie', 300, LEA), event(4, 'visage_vu', 400, NOE)]
        answer = self.recall(rows)['last_visit']
        self.assertEqual(answer['sources'], [1])
        self.assertEqual(answer['value']['ago_seconds'], NOW - START - 100)
        self.assertEqual(self.recall(rows, 'Léa'), self.recall(rows))

    def test_mood_does_not_change_game_date_or_age(self):
        rows = [game(1, 100), event(2, 'humeur', 101, data={'calme': .4})]
        self.assertEqual(self.recall(rows)['last_shared_game']['value']['at'], iso(START + 100))
        self.assertEqual(self.recall(rows)['last_shared_game']['sources'], [1])

    def test_unknowns_have_zero_confidence_and_no_sources(self):
        answer = self.recall([])
        for key in ('last_shared_game', 'favourite_activity', 'last_visit', 'recently_lost_games'):
            self.assertEqual(answer[key]['confidence'], 0.)
            self.assertEqual(answer[key]['sources'], [])
        self.assertIsNone(answer['last_shared_game']['value'])
        self.assertEqual(answer['recently_lost_games']['value'], [])


class ReflectionTests(unittest.TestCase):
    def reflection(self, rows, **kwargs):
        return daily_reflection(rows, now=NOW, **kwargs)

    def test_french_summary_has_counts_outcome_nature_and_sources(self):
        rows = [event(1, 'visage_vu', 0, LEA), game(2, 10, name='feu_vert', won=True), game(3, 20)]
        reflection = self.reflection(rows, share_names=True)
        self.assertEqual(reflection['text'], 'Today, I played twice with Léa and I lost at Hide and Seek.')
        self.assertEqual(reflection['nature'], INTERPRETATION)
        self.assertEqual(reflection['sources'], [2, 3])

    def test_names_are_masked_by_default_in_entire_serialized_result(self):
        result = self.reflection([game(1), game(2, 1, NOE)])
        serialized = json.dumps(result, ensure_ascii=False)
        self.assertNotIn('Léa', serialized)
        self.assertNotIn('Noé', serialized)
        self.assertIn('with person 1', result['text'])
        self.assertIn('with person 2', result['text'])
        self.assertEqual(result['sources'], [1, 2])

    def test_name_consent_must_be_boolean_true(self):
        for consent in (False, None, 'true', 1):
            with self.subTest(consent=consent):
                self.assertNotIn('Léa', self.reflection([game(1)], share_names=consent)['text'])

    def test_unknown_game_text_cannot_leak_a_person_or_invent_a_loss_label(self):
        reflection = self.reflection([game(1, name='Léa est formidable')])
        self.assertNotIn('Léa', reflection['text'])
        self.assertNotIn('lost', reflection['text'])
        self.assertEqual(reflection['sources'], [1])

    def test_anonymous_group_and_solo_games_do_not_inherit_names(self):
        rows = [event(1, 'visage_vu', person=LEA), game(2, 1, person=None),
                game(3, 2, person=LEA, shared=False)]
        reflection = self.reflection(rows, share_names=True)
        self.assertNotIn('Léa', reflection['text'])
        self.assertIn('at a shared game', reflection['text'])
        self.assertIn('on my own', reflection['text'])

    def test_missing_result_does_not_imply_a_loss(self):
        reflection = self.reflection([game(1, won=None)])
        self.assertNotIn('lost', reflection['text'])
        self.assertNotIn('won', reflection['text'])

    def test_only_selected_days_game_evidence_is_counted(self):
        rows = [game(1, -1), game(2, 0), game(3, DAY), event(4, 'humeur', 1, data={'calme': .7})]
        reflection = self.reflection(rows)
        self.assertIn('once', reflection['text'])
        self.assertEqual(reflection['sources'], [2])
        yesterday = self.reflection(rows, day='2026-12-01')
        self.assertTrue(yesterday['text'].startswith('On 2026-12-01, '))
        self.assertEqual(yesterday['sources'], [1])

    def test_local_day_uses_injected_timezone(self):
        rows = [game(1, -1800)]
        self.assertEqual(self.reflection(rows)['sources'], [])
        self.assertEqual(self.reflection(rows, tz=ZoneInfo('Europe/Paris'))['sources'], [1])

    def test_empty_day_is_lack_of_evidence_not_inactivity(self):
        reflection = self.reflection([])
        self.assertEqual(reflection['text'], "Today, I don't have enough memories to summarize this day.")
        self.assertEqual(reflection['confidence'], 0.)
        self.assertEqual(reflection['sources'], [])
        self.assertNotIn('done nothing', reflection['text'])

    def test_visit_and_synthetic_learning_sleep_wording_is_limited_to_evidence(self):
        seen = self.reflection([event(1, 'visage_vu', person=LEA)], share_names=True)
        self.assertEqual(seen['text'], 'Today, I saw Léa.')
        learned = self.reflection([event(2, 'apprentissage_debut')])
        self.assertIn('learning session was recorded', learned['text'])
        self.assertNotIn('learned', learned['text'])
        slept = self.reflection([event(3, 'sommeil_debut')])
        self.assertIn('a sleep beginning was recorded', slept['text'])
        self.assertNotIn('slept', slept['text'])

    def test_mood_on_next_day_does_not_invent_a_learning_session(self):
        rows = [event(1, 'competence', -1), event(2, 'humeur', 1, data={'calme': .5})]
        self.assertEqual(self.reflection(rows)['sources'], [])
        self.assertNotIn('learning', self.reflection(rows)['text'])

    def test_determinism_and_no_input_mutation(self):
        rows = [event(1, 'visage_vu', person=LEA), game(2, 10), game(3, 20, won=True)]
        before = deepcopy(rows)
        for permutation in itertools.permutations(rows):
            self.assertEqual(self.reflection(permutation), self.reflection(rows))
            self.assertEqual(recall_person(permutation, LEA, now=NOW), recall_person(rows, LEA, now=NOW))
        self.assertEqual(rows, before)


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


class ReflectionLanguageTests(unittest.TestCase):
    def test_reflection_keeps_original_french_wording(self):
        from cozmonaute import i18n
        self.addCleanup(i18n.set_language, 'en')
        i18n.set_language('fr')
        rows = [game(1, 10), game(2, 20, won=True)]
        reflection = daily_reflection(rows, now=NOW, share_names=True)
        self.assertEqual(reflection['text'],
                         'Aujourd’hui, j’ai joué deux fois avec Léa et j’ai perdu au Cache-cache.')


if __name__ == '__main__':
    unittest.main()
