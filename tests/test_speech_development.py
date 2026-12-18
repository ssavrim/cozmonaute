"""Pure speech progression, factual vocabulary and playback bookkeeping."""
from copy import deepcopy
import json
import random
import unittest

from cozmonaute import i18n, speech_development as p
from cozmonaute.life import Experience


def learned(text, category='word', person_id=None):
    vocabulary = p.Vocabulary()
    count = p.NAME_MIN_EXPOSURES if category == 'name' else p.WORD_MIN_EXPOSURES
    for _ in range(count):
        vocabulary = p.expose_word(vocabulary, text, category=category, person_id=person_id)
    return vocabulary


class ProgressionTests(unittest.TestCase):
    def test_stages_require_life_age_and_experience(self):
        rich = Experience(100, 100, 100)
        self.assertEqual(p.speech_stage('bebe', 100, rich), p.SPEECH_BABILLAGE)
        self.assertEqual(p.speech_stage('enfant', p.WORDS_MIN_DAYS - .01, rich), p.SPEECH_BABILLAGE)
        self.assertEqual(p.speech_stage('adulte', 100), p.SPEECH_BABILLAGE)
        self.assertEqual(p.speech_stage('enfant', p.WORDS_MIN_DAYS, Experience(p.WORDS_MIN_EXPERIENCE)), p.SPEECH_MOTS_SIMPLES)
        self.assertEqual(p.speech_stage('enfant', p.NAMES_MIN_DAYS, Experience(p.NAMES_MIN_EXPERIENCE)), p.SPEECH_PRENOMS)
        self.assertEqual(p.speech_stage('enfant', 100, rich), p.SPEECH_PRENOMS)
        self.assertEqual(p.speech_stage('adulte', p.SENTENCES_MIN_DAYS, Experience(p.SENTENCES_MIN_EXPERIENCE)), p.SPEECH_PHRASES_COURTES)

    def test_each_experience_boundary(self):
        for days, minimum, expected in ((p.WORDS_MIN_DAYS, p.WORDS_MIN_EXPERIENCE, p.SPEECH_BABILLAGE),
                                        (p.NAMES_MIN_DAYS, p.NAMES_MIN_EXPERIENCE, p.SPEECH_MOTS_SIMPLES),
                                        (p.SENTENCES_MIN_DAYS, p.SENTENCES_MIN_EXPERIENCE, p.SPEECH_PRENOMS)):
            self.assertEqual(p.speech_stage('adulte', days, Experience(minimum - 1)), expected)
        self.assertEqual(p.speech_stage('adulte', p.NAMES_MIN_DAYS - .01, Experience(100)), p.SPEECH_MOTS_SIMPLES)
        self.assertEqual(p.speech_stage('adulte', p.SENTENCES_MIN_DAYS - .01, Experience(100)), p.SPEECH_PRENOMS)

    def test_unknown_life_stage_is_conservative(self):
        self.assertEqual(p.speech_stage('unknown', 100, Experience(100)), p.SPEECH_BABILLAGE)
        with self.assertRaises(ValueError):
            p.speech_stage('adulte', float('nan'))


class VocabularyTests(unittest.TestCase):
    def test_exposures_and_no_input_mutation(self):
        original = p.Vocabulary()
        vocabulary = original
        for count in range(1, p.WORD_MIN_EXPOSURES + 1):
            vocabulary = p.expose_word(vocabulary, 'cube')
            self.assertEqual(vocabulary.words[0].exposures, count)
            self.assertEqual(vocabulary.words[0].sayable, count >= p.WORD_MIN_EXPOSURES)
            self.assertIsNone(vocabulary.words[0].first_use)
        self.assertEqual(original.words, ())

    def test_event_sources(self):
        vocabulary = p.Vocabulary()
        events = [{'type': 'game_played', 'game': 'feu_vert'},
                  {'type': 'colour_learned', 'colour': 'bleu'},
                  {'type': 'gesture_learned', 'gesture': 'salut'},
                  {'type': 'sign_learned', 'sign': 'stop'},
                  {'type': 'person_met', 'person_id': 'p1', 'name': 'Éloïse'},
                  {'type': 'tired'}]
        for event in events:
            before = deepcopy(event)
            vocabulary = p.observe_event(vocabulary, event)
            self.assertEqual(event, before)
        self.assertEqual([w.text for w in vocabulary.words], ['feu vert', 'bleu', 'salut', 'stop', 'Éloïse', 'dormir'])
        self.assertTrue(all(w.exposures == 1 for w in vocabulary.words))

    def test_unknown_facts_are_not_learned(self):
        vocabulary = p.Vocabulary()
        for event in ({'type': 'heard_speech', 'text': 'je comprends'},
                      {'type': 'game_played', 'game': 'imaginary'},
                      {'type': 'colour_learned', 'colour': 'imaginary'}):
            self.assertIs(p.observe_event(vocabulary, event), vocabulary)

    def test_normalization_and_identity(self):
        vocabulary = p.expose_word(p.Vocabulary(), ' BLEU ', category='colour')
        vocabulary = p.expose_word(vocabulary, 'bleu', category='colour')
        self.assertEqual(len(vocabulary.words), 1)
        self.assertEqual(vocabulary.words[0].exposures, 2)
        for person in ('1', '2'):
            vocabulary = p.expose_word(vocabulary, 'Jean', category='name', person_id=person)
        self.assertEqual(len(vocabulary.words), 3)
        self.assertEqual(p.expose_word(p.Vocabulary(), "Anne'Claire").words[0].text, 'anne’claire')

    def test_rename_resets_name_learning(self):
        vocabulary = learned('Jean', 'name', '1')
        vocabulary = p.expose_word(vocabulary, 'Paul', category='name', person_id='1')
        self.assertEqual(len(vocabulary.words), 1)
        self.assertFalse(vocabulary.words[0].sayable)
        self.assertEqual(vocabulary.words[0].text, 'Paul')

    def test_multiword_names_are_learned_from_person_events(self):
        vocabulary = p.Vocabulary()
        event = {'type': 'person_met', 'person_id': 'p1', 'name': " Jean Pierre d'Anjou "}
        for count in range(1, p.NAME_MIN_EXPOSURES + 1):
            vocabulary = p.observe_event(vocabulary, event)
            self.assertEqual(len(vocabulary.words), 1)
            word = vocabulary.words[0]
            self.assertEqual(word.text, 'Jean Pierre d’Anjou')
            self.assertEqual(word.exposures, count)
            self.assertEqual(word.sayable, count >= p.NAME_MIN_EXPOSURES)
        self.assertEqual(event['name'], " Jean Pierre d'Anjou ")

    def test_person_names_reject_markup_and_control_characters(self):
        for name in ('', 'Jean <Pierre>', 'Jean\nPierre', 'Jean\tPierre', 'Jean Pierre!', 'A' * 61):
            with self.subTest(name=name), self.assertRaises(ValueError):
                p.observe_event(p.Vocabulary(), {'type': 'person_met', 'person_id': 'p1', 'name': name})

    def test_labels_cannot_inject_sentences_or_markup(self):
        for text in ('je comprends', '<speak>', '', 'cube!', 'bonjour\nami'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                p.expose_word(p.Vocabulary(), text)
        with self.assertRaises(ValueError):
            p.expose_word(p.Vocabulary(), 'Jean', category='name')


class PlannerTests(unittest.TestCase):
    def plan(self, vocabulary, situation, stage=p.SPEECH_PHRASES_COURTES, **kwargs):
        return p.plan_utterance(vocabulary, situation, stage, rng=random.Random(1), **kwargs)

    def test_baby_babbles_without_leaking_words(self):
        result = self.plan(learned('bonjour'), 'greeting', p.SPEECH_BABILLAGE)
        self.assertEqual(result.kind, 'babbling')
        self.assertEqual(result.text, '')
        self.assertTrue(p.BABBLE_MIN_SYLLABLES <= result.syllables <= p.BABBLE_MAX_SYLLABLES)

    def test_wordless_emotions_available_at_every_age(self):
        for stage in p.SPEECH_STAGES:
            for situation, emotion in p.EMOTIONS.items():
                with self.subTest(stage=stage, situation=situation):
                    result = self.plan(p.Vocabulary(), situation, stage)
                    self.assertEqual(result.emotion, emotion)
        self.assertEqual(self.plan(p.Vocabulary(), 'unrecognized').emotion, 'curiosité')

    def test_single_words_require_exposures(self):
        vocabulary = p.Vocabulary()
        for count in range(p.WORD_MIN_EXPOSURES):
            result = self.plan(vocabulary, 'hungry_for_play', p.SPEECH_MOTS_SIMPLES)
            self.assertEqual(result.kind, 'vocalization')
            vocabulary = p.observe_event(vocabulary, {'type': 'hungry_for_play'})
        result = self.plan(vocabulary, 'hungry_for_play', p.SPEECH_MOTS_SIMPLES)
        self.assertEqual((result.kind, result.text), ('word', 'jouer'))

    def test_names_require_known_identity_exposures_and_stage(self):
        vocabulary = p.Vocabulary()
        for count in range(p.NAME_MIN_EXPOSURES + 1):
            for known in ((), ('other',), ('p1',)):
                for stage in p.SPEECH_STAGES:
                    result = self.plan(vocabulary, 'greeting', stage, person_id='p1', known_people=known)
                    allowed = count >= p.NAME_MIN_EXPOSURES and known == ('p1',) and stage in p.SPEECH_STAGES[2:]
                    self.assertEqual('Éloïse' in result.text, allowed)
            vocabulary = p.expose_word(vocabulary, 'Éloïse', category='name', person_id='p1')

    def test_colour_is_only_the_supplied_observed_colour(self):
        vocabulary = learned('bleu', 'colour')
        self.assertEqual(self.plan(vocabulary, 'colour_found', colour='rouge').kind, 'vocalization')
        self.assertEqual(self.plan(vocabulary, 'colour_found').kind, 'vocalization')
        self.assertEqual(self.plan(vocabulary, 'colour_found', colour='bleu').text, 'Oh, bleu !')

    def test_multiword_names_keep_stage_identity_and_exposure_gates(self):
        vocabulary = p.Vocabulary()
        for count in range(p.NAME_MIN_EXPOSURES + 1):
            for stage in p.SPEECH_STAGES:
                for known in ((), ('other',), ('p1',)):
                    with self.subTest(count=count, stage=stage, known=known):
                        result = self.plan(vocabulary, 'greeting', stage,
                                           person_id='p1', known_people=known)
                        allowed = (count >= p.NAME_MIN_EXPOSURES and
                                   stage in p.SPEECH_STAGES[2:] and known == ('p1',))
                        self.assertEqual('Jean Pierre' in result.text, allowed)
            vocabulary = p.observe_event(vocabulary, {'type': 'person_met', 'person_id': 'p1',
                                                       'name': 'Jean Pierre'})
        echo = self.plan(vocabulary, 'new_word', p.SPEECH_PRENOMS,
                         known_people=('p1',), new_word_key='name:p1')
        self.assertEqual(echo.text, 'Jean Pierre ?')
        self.assertTrue(echo.question_tone)

    def test_short_french_templates_are_honest(self):
        for situation, word in p.SITUATION_WORDS.items():
            result = self.plan(learned(word), situation)
            self.assertEqual(result.kind, 'sentence')
            self.assertNotIn('comprend', result.text.casefold())
            self.assertNotIn("'", result.text)
            self.assertLess(len(result.text.split()), 8)
        self.assertEqual(self.plan(learned('dormir'), 'tired').text, 'J’ai envie de dormir.')

    def test_tentative_repeat_once_and_only_after_sayable(self):
        vocabulary = learned('cube')
        key = vocabulary.words[0].key
        first = self.plan(vocabulary, 'new_word', p.SPEECH_MOTS_SIMPLES, new_word_key=key)
        self.assertTrue(first.repetition)
        self.assertTrue(first.question_tone)
        self.assertTrue(first.tentative)
        self.assertEqual(first.text, 'cube ?')
        self.assertIsNone(vocabulary.words[0].first_use)
        used = p.record_use(vocabulary, first, 12)
        self.assertFalse(self.plan(used, 'new_word', p.SPEECH_MOTS_SIMPLES, new_word_key=key).repetition)
        self.assertTrue(used.words[0].repeated)
        below = p.expose_word(p.Vocabulary(), 'cube')
        self.assertFalse(self.plan(below, 'new_word', new_word_key=key).repetition)

    def test_repeat_name_cannot_bypass_known_person_or_stage(self):
        vocabulary = learned('Alice', 'name', '1')
        key = vocabulary.words[0].key
        for stage, known in ((p.SPEECH_MOTS_SIMPLES, ('1',)), (p.SPEECH_PRENOMS, ())):
            self.assertFalse(self.plan(vocabulary, 'new_word', stage, known_people=known, new_word_key=key).repetition)

    def test_repetition_is_sometimes_not_always(self):
        vocabulary = learned('cube')
        results = [p.plan_utterance(vocabulary, 'new_word', p.SPEECH_MOTS_SIMPLES,
                                  rng=random.Random(seed), new_word_key='word:cube').repetition for seed in range(30)]
        self.assertIn(True, results)
        self.assertIn(False, results)

    def test_seeded_sequences_are_identical(self):
        def sequence():
            rng = random.Random(23)
            return [p.plan_utterance(p.Vocabulary(), 'greeting', p.SPEECH_BABILLAGE, rng=rng) for _ in range(30)]
        self.assertEqual(sequence(), sequence())
        self.assertGreater(len({u.syllables for u in sequence()}), 1)

    def test_seeded_repetition_and_plans_preserve_snapshot(self):
        vocabulary = learned('cube')
        before = vocabulary.to_dict()
        def sequence():
            rng = random.Random(17)
            return [p.plan_utterance(vocabulary, 'new_word', p.SPEECH_MOTS_SIMPLES,
                                    rng=rng, new_word_key='word:cube') for _ in range(25)]
        self.assertEqual(sequence(), sequence())
        self.assertEqual(vocabulary.to_dict(), before)
        self.assertTrue(any(u.repetition for u in sequence()))
        self.assertTrue(any(not u.repetition for u in sequence()))

    def test_unknown_stage_cannot_unlock_language(self):
        result = self.plan(learned('bonjour'), 'greeting', 'unknown')
        self.assertEqual(result.kind, 'babbling')
        self.assertEqual(result.text, '')

    def test_stop_wins_without_rng_or_memory_changes(self):
        rng = random.Random(4)
        before = rng.getstate()
        vocabulary = learned('cube')
        result = p.plan_utterance(vocabulary, 'greeting', p.SPEECH_PRENOMS,
                                  rng=rng, stopped=True, new_word_key='word:cube')
        self.assertEqual(result.kind, 'silence')
        self.assertEqual(rng.getstate(), before)
        self.assertEqual(p.record_use(vocabulary, result, 10), vocabulary)

    def test_usage_timestamps_and_no_self_teaching(self):
        vocabulary = learned('bonjour')
        utterance = self.plan(vocabulary, 'greeting')
        first = p.record_use(vocabulary, utterance, 10)
        last = p.record_use(first, utterance, 20)
        self.assertIsNone(vocabulary.words[0].first_use)
        self.assertEqual((last.words[0].first_use, last.words[0].last_use), (10, 20))
        self.assertEqual(last.words[0].exposures, p.WORD_MIN_EXPOSURES)
        with self.assertRaises(ValueError):
            p.record_use(last, utterance, float('inf'))


class SerializationTests(unittest.TestCase):
    def test_round_trip_with_used_words_names_and_repetition(self):
        vocabulary = learned('cube')
        utterance = p.plan_utterance(vocabulary, 'new_word', p.SPEECH_MOTS_SIMPLES,
                                    rng=random.Random(1), new_word_key='word:cube')
        vocabulary = p.record_use(vocabulary, utterance, 123.5)
        for _ in range(p.NAME_MIN_EXPOSURES):
            vocabulary = p.expose_word(vocabulary, 'Éloïse Marie', category='name', person_id='1')
        payload = vocabulary.to_dict()
        decoded = json.loads(json.dumps(payload, ensure_ascii=False, allow_nan=False))
        self.assertEqual(p.Vocabulary.from_dict(decoded), vocabulary)
        payload['words'][0]['exposures'] += 1
        changed = p.Vocabulary.from_dict(json.loads(json.dumps(payload)))
        self.assertNotEqual(changed, vocabulary)
        self.assertEqual(changed.words[0].exposures, p.WORD_MIN_EXPOSURES + 1)
        self.assertEqual(vocabulary.words[0].exposures, p.WORD_MIN_EXPOSURES)
        self.assertEqual(p.Vocabulary.from_dict(p.Vocabulary().to_dict()), p.Vocabulary())

    def test_missing_extra_and_malformed_memory_fields_raise_value_error(self):
        valid = learned('cube').to_dict()
        extra = deepcopy(valid)
        extra['words'][0]['unexpected'] = True
        missing = deepcopy(valid)
        del missing['words'][0]['text']
        missing_default = deepcopy(valid)
        del missing_default['words'][0]['repeated']
        for payload in (extra, missing, missing_default, {'version': p.SERIALIZATION_VERSION},
                        {'version': p.SERIALIZATION_VERSION, 'words': None},
                        {'version': p.SERIALIZATION_VERSION, 'words': [None]}, None):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                p.Vocabulary.from_dict(payload)

    def test_bad_version_and_corrupt_records_rejected(self):
        for version in (0, 2, True, '1', None):
            with self.assertRaises(ValueError):
                p.Vocabulary.from_dict({'version': version, 'words': []})
        valid = learned('cube').to_dict()
        for field, value in (('exposures', -1), ('exposures', True), ('category', 'unknown'),
                             ('first_use', 10), ('repeated', True), ('text', 'je comprends')):
            payload = deepcopy(valid)
            payload['words'][0][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                p.Vocabulary.from_dict(payload)
        valid['words'] *= 2
        with self.assertRaises(ValueError):
            p.Vocabulary.from_dict(valid)


class FrenchMessageTests(unittest.TestCase):
    def test_validation_errors_are_translated(self):
        i18n.set_language('fr')
        self.addCleanup(i18n.set_language, 'en')
        with self.assertRaisesRegex(ValueError, 'Un seul mot est attendu'):
            p._lexeme('deux mots')


if __name__ == '__main__':
    unittest.main()
