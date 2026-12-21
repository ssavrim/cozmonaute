"""Synthetic evidence, including actual memory rows and erasure scopes."""

from copy import deepcopy
import itertools
import json
import unittest
from zoneinfo import ZoneInfo

from cozmonaute.episodes import DEDUCTION, INTERPRETATION, PROVISIONAL_EPISODE_GAP_S, PROVISIONAL_RECENT_LOSS_S, daily_reflection, recall_person, segment_episodes
from cozmonaute.memory import iso
from support.episodes import LEA, NOE, NOW, START, event, game


DAY = 86400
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
