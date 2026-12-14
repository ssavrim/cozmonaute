"""Synthetic colour tests; real camera lighting remains a robot validation task."""
import copy
import json
import unittest

import numpy as np

from cozmonaute.couleurs import (
    ColourSample, ColourVocabulary, correct_frame, estimate_constancy,
    rgb_to_lab, sample_region,
)


BOX = (112, 72, 208, 168)
RED = (.82, .12, .10)
GREEN = (.10, .72, .16)
BLUE = (.10, .18, .82)
LIGHTS = ((1., 1., 1.), (1.18, .96, .78), (.78, .98, 1.18), (.48, .48, .48))


def scene(colour=RED, light=(1., 1., 1.)):
    frame = np.full((240, 320, 3), .64)
    x1, y1, x2, y2 = BOX
    frame[y1:y2, x1:x2] = colour
    return np.clip(frame * np.array(light), 0, 1)


def sample(colour=RED, light=(1., 1., 1.)):
    return sample_region(scene(colour, light), BOX)


class ConstancyTests(unittest.TestCase):
    def test_lab_reference_points(self):
        lab = rgb_to_lab(np.array([[[0., 0., 0.], [1., 1., 1.], [1., 0., 0.]]]))
        np.testing.assert_allclose(lab[0, 0], [0, 0, 0], atol=.001)
        np.testing.assert_allclose(lab[0, 1], [100, 0, 0], atol=.001)
        np.testing.assert_allclose(lab[0, 2], [53.24, 80.09, 67.20], atol=.02)

    def test_estimates_and_correction_reduce_warm_cool_cast(self):
        reference = sample_region(scene(), BOX, constancy=False)
        for light in LIGHTS[1:3]:
            with self.subTest(light=light):
                frame = scene(light=light)
                estimate = estimate_constancy(frame)
                self.assertNotEqual(estimate.method, 'identity')
                self.assertEqual(len(estimate.gray_world), 3)
                self.assertEqual(len(estimate.white_patch), 3)
                raw = sample_region(frame, BOX, constancy=False)
                corrected = sample_region(frame, BOX)
                self.assertLess(np.linalg.norm(np.array(corrected.lab[1:]) - reference.lab[1:]),
                                np.linalg.norm(np.array(raw.lab[1:]) - reference.lab[1:]))
                self.assertTrue(all(.5 <= x <= 2 for x in estimate.gains))

    def test_uniform_saturated_and_black_scene_are_not_whitened(self):
        for colour in (RED, (0, 0, 0), (1, 1, 1)):
            frame = np.broadcast_to(colour, (32, 32, 3)).astype(float)
            self.assertEqual(estimate_constancy(frame).method, 'identity')
            np.testing.assert_allclose(correct_frame(frame), frame)

    def test_correction_does_not_mutate_and_uint8_is_supported(self):
        frame = np.round(scene() * 255).astype(np.uint8)
        before = frame.copy()
        corrected = correct_frame(frame)
        np.testing.assert_array_equal(frame, before)
        self.assertEqual(corrected.shape, frame.shape)
        self.assertTrue(np.all((corrected >= 0) & (corrected <= 1)))
        self.assertEqual(sample_region(frame, BOX).kind, 'chromatic')

    def test_robust_white_patch_ignores_tiny_specular_outlier(self):
        frame = scene(light=LIGHTS[1])
        before = estimate_constancy(frame)
        frame[0, 0] = 1
        np.testing.assert_allclose(estimate_constancy(frame).gains, before.gains, atol=.003)


class SamplingTests(unittest.TestCase):
    def test_central_default_and_half_horizontal_chroma(self):
        frame = scene()
        # Simulate decoded 4:2:2 RGB pairs: no subpixel chroma assumption.
        frame[:, 1::2] = frame[:, ::2]
        self.assertEqual(sample_region(frame).kind, 'chromatic')
        np.testing.assert_allclose(sample_region(frame).lab, sample_region(frame, BOX).lab)

    def test_median_resists_minority_contamination(self):
        frame = scene()
        clean = sample_region(frame, BOX, constancy=False)
        frame[72:90, 112:208] = BLUE
        dirty = sample_region(frame, BOX, constancy=False)
        np.testing.assert_allclose(clean.lab, dirty.lab)
        self.assertGreater(dirty.purity, .8)
        self.assertLess(dirty.purity, 1)

    def test_unsaturated_black_grey_white(self):
        for value, expected in ((.07, 'noir'), (.5, 'gris'), (.92, 'blanc')):
            with self.subTest(expected=expected):
                observed = sample((value,) * 3)
                self.assertEqual(observed.kind, expected)
                self.assertLess(observed.chroma, .01)

    def test_invalid_images_boxes_and_statistics(self):
        for frame in (np.zeros((5, 5)), np.zeros((0, 2, 3)),
                      np.full((5, 5, 3), np.nan), np.full((5, 5, 3), 1.1),
                      np.ones((5, 5, 3), dtype=np.int32)):
            with self.subTest(shape=frame.shape), self.assertRaises(ValueError):
                sample_region(frame)
        for box in ((-1, 0, 20, 20), (1, 1, 1, 10), (0, 0, 321, 100),
                    (0, 0, 2, 2), (0., 0, 10, 10)):
            with self.subTest(box=box), self.assertRaises(ValueError):
                sample_region(scene(), box)
        with self.assertRaises(ValueError):
            ColourSample((50, float('nan'), 0), 10, 'chromatic', 0, 1, 20)


class VocabularyTests(unittest.TestCase):
    def setUp(self):
        self.vocab = ColourVocabulary()

    def test_learn_one_and_recognize_all_synthetic_lighting(self):
        for name, colour in (('rouge', RED), ('vert', GREEN), ('bleu', BLUE),
                             ('jaune', (.85, .78, .10))):
            self.assertTrue(self.vocab.learn(name, sample(colour)).accepted)
        for light in LIGHTS:
            for name, colour in (('rouge', RED), ('vert', GREEN), ('bleu', BLUE),
                                 ('jaune', (.85, .78, .10))):
                with self.subTest(name=name, light=light):
                    result = self.vocab.recognize(sample(colour, light))
                    self.assertEqual(result.name, name, result.reason)
                    self.assertGreater(result.confidence, .1)

    def test_reject_unsaturated_chromatic_and_wrong_achromatic(self):
        for value in (.05, .5, .92):
            result = self.vocab.learn('rouge', sample((value,) * 3))
            self.assertFalse(result.accepted)
            self.assertIn('saturated', result.reason)
        for name, colour in (('blanc', RED), ('noir', (.9,) * 3), ('gris', (.04,) * 3)):
            self.assertFalse(self.vocab.learn(name, sample(colour)).accepted)
        self.assertEqual(self.vocab.names, ())

    def test_learn_and_recognize_achromatic_separately(self):
        for name, value in (('noir', .05), ('gris', .5), ('blanc', .92)):
            self.assertTrue(self.vocab.learn(name, sample((value,) * 3)).accepted)
        for name, value in (('noir', .08), ('gris', .54), ('blanc', .90)):
            self.assertEqual(self.vocab.recognize(sample((value,) * 3)).name, name)
        self.assertFalse(self.vocab.recognize(sample(RED)).accepted)

    def test_close_names_and_inconsistent_same_name_are_rejected(self):
        self.vocab.learn('rouge', sample())
        before = self.vocab.to_dict()
        result = self.vocab.learn('écarlate', sample((.80, .13, .11)))
        self.assertFalse(result.accepted)
        self.assertIn('close', result.reason)
        self.assertIn('rouge', result.reason)
        self.assertFalse(self.vocab.learn('rouge', sample(BLUE)).accepted)
        self.assertEqual(self.vocab.to_dict(), before)

    def test_confidence_increases_with_consistent_samples_sessions_and_lighting(self):
        self.vocab.learn('rouge', sample(), session_id='premier jour')
        first = self.vocab.confidence('rouge')
        self.vocab.learn('rouge', [sample()] * 4, session_id='premier jour')
        repeated = self.vocab.confidence('rouge')
        self.assertGreater(repeated, first)
        # Hold colour statistics constant to isolate independent evidence.
        s = sample()
        changed_light = ColourSample(s.lab, s.chroma, s.kind, s.dispersion,
                                     s.purity, s.pixels, (1.2, 1., .8))
        other = ColourVocabulary.from_dict(self.vocab.to_dict())
        self.vocab.learn('rouge', s, session_id='premier jour')
        other.learn('rouge', changed_light, session_id='deuxième jour')
        self.assertGreater(other.confidence('rouge'), self.vocab.confidence('rouge'))
        for light in LIGHTS:
            self.assertTrue(other.learn('rouge', sample(light=light), session_id=str(light)).accepted)
        self.assertGreater(other.confidence('rouge'), first)
        self.assertLessEqual(other.confidence('rouge'), 1)

    def test_batch_rejection_is_atomic(self):
        self.vocab.learn('rouge', sample())
        before = self.vocab.to_dict()
        result = self.vocab.learn('bleu', [sample(BLUE), sample(RED)])
        self.assertFalse(result.accepted)
        self.assertEqual(self.vocab.to_dict(), before)

    def test_heterogeneous_region_is_rejected(self):
        frame = scene()
        frame[72:120, 112:208] = BLUE
        mixed = sample_region(frame, BOX)
        self.assertFalse(self.vocab.learn('violet', mixed).accepted)
        self.assertFalse(self.vocab.recognize(mixed).accepted)

    def test_unknown_and_ambiguous_colours(self):
        self.assertFalse(self.vocab.recognize(sample()).accepted)
        # A perceptual feature midpoint should be rejected between prototypes.
        left = ColourSample((50, 45, 0), 45, 'chromatic', 0, 1, 100)
        right = ColourSample((50, 35, 28), 45, 'chromatic', 0, 1, 100)
        self.assertTrue(self.vocab.learn('rouge', left).accepted)
        self.assertTrue(self.vocab.learn('orange', right).accepted)
        middle = ColourSample((50, 42, 14), float(np.hypot(42, 14)), 'chromatic', 0, 1, 100)
        result = self.vocab.recognize(middle)
        self.assertFalse(result.accepted)
        self.assertIn('unsure', result.reason)
        self.assertFalse(self.vocab.recognize(sample(BLUE)).accepted)

    def test_names_progression_and_erase(self):
        self.assertEqual(self.vocab.stage, 'aucune_couleur')
        self.vocab.learn('  ROUGE  ', sample())
        self.assertEqual(self.vocab.names, ('rouge',))
        self.assertEqual(self.vocab.stage, 'premiere_couleur_reconnue')
        self.vocab.confirm_found_elsewhere('rouge')
        self.assertEqual(self.vocab.stage, 'couleur_retrouvee_ailleurs')
        self.assertTrue(self.vocab.forget('ROUGE'))
        self.assertFalse(self.vocab.forget('rouge'))
        self.assertEqual(self.vocab.stage, 'aucune_couleur')
        self.assertEqual(self.vocab.to_dict()['colours'], {})
        self.assertTrue(self.vocab.learn('grise', sample((.5,) * 3)).accepted)
        self.assertEqual(self.vocab.names, ('gris',))
        for name in ('', 'x' * 61, 12, 'rouge123'):
            with self.assertRaises(ValueError):
                self.vocab.learn(name, sample())
        with self.assertRaises(ValueError):
            self.vocab.learn('rouge', [])


class FindAndPersistenceTests(unittest.TestCase):
    def vocabulary(self):
        vocab = ColourVocabulary()
        for name, colour in (('rouge', RED), ('vert', GREEN), ('bleu', BLUE)):
            vocab.learn(name, [sample(colour)] * 3, session_id='jour 1')
        return vocab

    def test_find_in_clutter_and_lighting_including_last_border(self):
        vocab = self.vocabulary()
        for light in LIGHTS:
            with self.subTest(light=light):
                frame = np.full((240, 320, 3), .64)
                frame[10:70, 5:65] = BLUE
                frame[80:150, 100:190] = GREEN
                frame[176:240, 256:320] = RED
                frame *= np.array(light)
                result = vocab.find_again(frame, 'rouge')
                self.assertIsNotNone(result.box, result.reason)
                x1, y1, x2, y2 = result.box
                self.assertGreaterEqual(x1, 240)
                self.assertGreaterEqual(y1, 160)
                self.assertGreater(result.score, .1)
                self.assertEqual(vocab.stage, 'premiere_couleur_reconnue')

    def test_no_match_and_scan_parameters(self):
        vocab = self.vocabulary()
        self.assertIsNone(vocab.find_again(scene(BLUE), 'rouge').box)
        self.assertIsNone(vocab.find_again(scene(), 'mauve').box)
        for kwargs in ({'step': 0}, {'window': 1}, {'window': 400}, {'step': 1.5}):
            with self.assertRaises(ValueError):
                vocab.find_again(scene(), 'rouge', **kwargs)

    def test_round_trip_statistics_only_detached_and_preserves_progress(self):
        vocab = self.vocabulary()
        vocab.confirm_found_elsewhere('rouge')
        data = vocab.to_dict()
        encoded = json.dumps(data, ensure_ascii=False, allow_nan=False)
        self.assertLess(len(encoded), 4000)
        self.assertNotIn('jour 1', encoded)
        loaded = ColourVocabulary.from_dict(json.loads(encoded))
        self.assertEqual(loaded.to_dict(), data)
        self.assertEqual(loaded.stage, vocab.stage)
        self.assertEqual(loaded.recognize(sample()), vocab.recognize(sample()))
        data['colours']['rouge']['mean'][0] = 900
        self.assertEqual(loaded.to_dict(), vocab.to_dict())
        loaded.learn('rouge', sample(), session_id='jour 2')
        self.assertNotEqual(loaded.to_dict(), vocab.to_dict())

    def test_invalid_serialization_is_rejected(self):
        data = self.vocabulary().to_dict()
        for field, value in (('count', 0), ('count', True), ('mean', [1, 2]),
                             ('mean', [float('nan')] * 4), ('m2', [-1] * 4),
                             ('kind', 'purple'), ('found_elsewhere', 1),
                             ('sessions', ['raw user name']), ('lightings', [[0, 10, 10]])):
            bad = copy.deepcopy(data)
            bad['colours']['rouge'][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                ColourVocabulary.from_dict(bad)
        for bad in ({}, {'version': 999, 'colours': {}}, {'version': True, 'colours': {}}, None):
            with self.assertRaises(ValueError):
                ColourVocabulary.from_dict(bad)


if __name__ == '__main__':
    unittest.main()
