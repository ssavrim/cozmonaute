"""Unit tests for cozmonaute/expression.py (pure expression module)."""
import random
import unittest

from cozmonaute.expression import (
    AVOID_LAST_N,
    DEFAULT_STAGE,
    MAX_AMPLITUDE_FACTOR,
    MAX_EYE_OPENNESS_OFFSET,
    MAX_EYE_SCALE_OFFSET,
    MAX_FREQ_FACTOR,
    MAX_PAUSE_MS,
    MAX_PITCH_OFFSET,
    MAX_SPEED_FACTOR,
    MAX_TONE_DURATION_MS,
    MIN_AMPLITUDE_FACTOR,
    MIN_EYE_OPENNESS_OFFSET,
    MIN_EYE_SCALE_OFFSET,
    MIN_FREQ_FACTOR,
    MIN_PAUSE_MS,
    MIN_PITCH_OFFSET,
    MIN_SPEED_FACTOR,
    MIN_TONE_DURATION_MS,
    Anticipation,
    Outcome,
    VariantChooser,
    choose_variant,
    ease,
    get_anticipation,
    get_outcome,
    interpolate_face,
    modulate_parameters,
    transition_face,
    wordless_voice_pattern,
)


class VariantChooserTests(unittest.TestCase):
    def test_single_variant_always_chosen(self):
        chooser = VariantChooser(rng=random.Random(42))
        for _ in range(5):
            self.assertEqual(chooser.choose('test_situation', ['only_one']), 'only_one')

    def test_never_repeats_last_variant_with_two_variants(self):
        chooser = VariantChooser(rng=random.Random(42))
        variants = ['var_a', 'var_b']
        history = [chooser.choose('sit', variants) for _ in range(20)]
        for prev, curr in zip(history, history[1:]):
            self.assertNotEqual(prev, curr, "Two consecutive choices must never be identical.")

    def test_avoids_last_n_variants(self):
        chooser = VariantChooser(rng=random.Random(123), avoid_n=AVOID_LAST_N)
        variants = ['v1', 'v2', 'v3', 'v4', 'v5']
        history = []
        for _ in range(100):
            chosen = chooser.choose('sit', variants)
            history.append(chosen)

        # 1. Never repeats the immediate last choice
        for prev, curr in zip(history, history[1:]):
            self.assertNotEqual(prev, curr)

        # 2. Variants outside the last N are chosen significantly more often
        # than variants within the last N due to the avoidance penalty.
        inside_last_n_count = 0
        outside_last_n_count = 0
        for i in range(AVOID_LAST_N, len(history)):
            recent = history[i - AVOID_LAST_N:i]
            if history[i] in recent:
                inside_last_n_count += 1
            else:
                outside_last_n_count += 1

        self.assertGreater(
            outside_last_n_count,
            inside_last_n_count * 2,
            f"Outside count ({outside_last_n_count}) should strongly exceed inside count ({inside_last_n_count})",
        )

    def test_deterministic_given_rng(self):
        variants = ['alpha', 'beta', 'gamma', 'delta']
        c1 = VariantChooser(rng=random.Random(999))
        c2 = VariantChooser(rng=random.Random(999))
        seq1 = [c1.choose('sit', variants) for _ in range(30)]
        seq2 = [c2.choose('sit', variants) for _ in range(30)]
        self.assertEqual(seq1, seq2)

    def test_weighted_by_moods(self):
        # High envie_de_jouer should favor play variants
        variants = ['cube_play', 'cube_inspect', 'cube_wait']
        # High wish to play
        chooser_play = VariantChooser(rng=random.Random(10))
        counts_play = {'cube_play': 0, 'cube_inspect': 0, 'cube_wait': 0}
        for _ in range(60):
            v = chooser_play.choose('sit', variants, moods={'envie_de_jouer': 1.0})
            counts_play[v] += 1

        # Low wish to play
        chooser_calm = VariantChooser(rng=random.Random(10))
        counts_low = {'cube_play': 0, 'cube_inspect': 0, 'cube_wait': 0}
        for _ in range(60):
            v = chooser_calm.choose('sit', variants, moods={'envie_de_jouer': -1.0})
            counts_low[v] += 1

        self.assertGreater(counts_play['cube_play'], counts_low['cube_play'])

    def test_weighted_by_stage(self):
        variants = ['danse_win', 'bebe_doux', 'bebe_gazouille']
        # Baby stage should favor baby variants over danse_win
        chooser_bebe = VariantChooser(rng=random.Random(7))
        counts = {'danse_win': 0, 'bebe_doux': 0, 'bebe_gazouille': 0}
        for _ in range(60):
            v = chooser_bebe.choose('sit', variants, stage='bebe')
            counts[v] += 1
        baby_total = counts['bebe_doux'] + counts['bebe_gazouille']
        self.assertGreater(baby_total, counts['danse_win'] * 2)

    def test_functional_choose_variant_and_history(self):
        history = {'sit': ['v1', 'v2']}
        chosen = choose_variant('sit', ['v1', 'v2', 'v3'], history=history, rng=random.Random(1))
        self.assertIn(chosen, ('v1', 'v3'))
        self.assertNotEqual(chosen, 'v2', "Immediate last choice 'v2' must never be chosen.")
        self.assertEqual(history['sit'][-1], chosen)

    def test_reset_history(self):
        chooser = VariantChooser()
        chooser.choose('s1', ['a', 'b'])
        chooser.choose('s2', ['x', 'y'])
        self.assertIn('s1', chooser.history)
        self.assertIn('s2', chooser.history)
        chooser.reset('s1')
        self.assertNotIn('s1', chooser.history)
        self.assertIn('s2', chooser.history)
        chooser.reset()
        self.assertEqual(chooser.history, {})


class ParameterModulationTests(unittest.TestCase):
    def test_modulation_returns_all_expected_keys(self):
        params = modulate_parameters()
        expected_keys = {
            'speed_factor',
            'amplitude_factor',
            'pitch_offset',
            'eye_scale_offset',
            'eye_openness_offset',
            'pause_ms',
        }
        self.assertEqual(set(params.keys()), expected_keys)

    def test_all_parameters_strictly_within_safe_bounds(self):
        # Test with extreme combinations of inputs
        extreme_moods = [
            {'confiance': 2.0, 'envie_de_jouer': 2.0, 'sociabilite': 2.0, 'calme': 2.0},
            {'confiance': -2.0, 'envie_de_jouer': -2.0, 'sociabilite': -2.0, 'calme': -2.0},
            {'confiance': 0.0, 'envie_de_jouer': -1.0, 'sociabilite': 1.0, 'calme': -1.0},
        ]
        for stage in ('bebe', 'enfant', 'adulte', 'unknown'):
            for moods in extreme_moods:
                for seed in range(5):
                    rng = random.Random(seed)
                    p = modulate_parameters(moods=moods, stage=stage, rng=rng, vary=True)
                    self.assertGreaterEqual(p['speed_factor'], MIN_SPEED_FACTOR)
                    self.assertLessEqual(p['speed_factor'], MAX_SPEED_FACTOR)
                    self.assertGreaterEqual(p['amplitude_factor'], MIN_AMPLITUDE_FACTOR)
                    self.assertLessEqual(p['amplitude_factor'], MAX_AMPLITUDE_FACTOR)
                    self.assertGreaterEqual(p['pitch_offset'], MIN_PITCH_OFFSET)
                    self.assertLessEqual(p['pitch_offset'], MAX_PITCH_OFFSET)
                    self.assertGreaterEqual(p['eye_scale_offset'], MIN_EYE_SCALE_OFFSET)
                    self.assertLessEqual(p['eye_scale_offset'], MAX_EYE_SCALE_OFFSET)
                    self.assertGreaterEqual(p['eye_openness_offset'], MIN_EYE_OPENNESS_OFFSET)
                    self.assertLessEqual(p['eye_openness_offset'], MAX_EYE_OPENNESS_OFFSET)
                    self.assertGreaterEqual(p['pause_ms'], MIN_PAUSE_MS)
                    self.assertLessEqual(p['pause_ms'], MAX_PAUSE_MS)

    def test_deterministic_with_injected_rng(self):
        rng1 = random.Random(42)
        p1 = modulate_parameters(moods={'envie_de_jouer': 0.5}, stage='adulte', rng=rng1, vary=True)
        rng2 = random.Random(42)
        p2 = modulate_parameters(moods={'envie_de_jouer': 0.5}, stage='adulte', rng=rng2, vary=True)
        self.assertEqual(p1, p2)

    def test_variation_produces_different_values(self):
        p1 = modulate_parameters(rng=random.Random(10), vary=True)
        p2 = modulate_parameters(rng=random.Random(20), vary=True)
        self.assertNotEqual(p1, p2)

    def test_stage_bebe_characteristics(self):
        # Baby: slower tempo (0.8x), lower amplitude (0.9x), higher pitch (+3 st), larger eyes
        p_bebe = modulate_parameters(stage='bebe', vary=False)
        p_adulte = modulate_parameters(stage='adulte', vary=False)
        self.assertLess(p_bebe['speed_factor'], p_adulte['speed_factor'])
        self.assertLess(p_bebe['amplitude_factor'], p_adulte['amplitude_factor'])
        self.assertGreater(p_bebe['pitch_offset'], p_adulte['pitch_offset'])
        self.assertGreater(p_bebe['eye_scale_offset'], p_adulte['eye_scale_offset'])
        self.assertGreater(p_bebe['pause_ms'], p_adulte['pause_ms'])

    def test_low_confidence_adds_pause(self):
        p_wary = modulate_parameters(moods={'confiance': -0.8}, vary=False)
        p_normal = modulate_parameters(moods={'confiance': 0.5}, vary=False)
        self.assertGreater(p_wary['pause_ms'], p_normal['pause_ms'])


class TransitionTests(unittest.TestCase):
    def test_easing_curves_bounds_and_endpoints(self):
        curves = ['linear', 'in', 'out', 'in_out', 'back_out', 'elastic_out', 'step']
        for c in curves:
            self.assertAlmostEqual(ease(0.0, curve=c), 0.0, places=3)
            self.assertAlmostEqual(ease(1.0, curve=c), 1.0, places=3)

        # Monotonicity of in_out
        prev = 0.0
        for i in range(1, 11):
            t = i / 10.0
            val = ease(t, curve='in_out')
            self.assertGreaterEqual(val, prev)
            prev = val

        # back_out overshoots > 1.0 around t=0.7
        overshoot = any(ease(i / 20.0, curve='back_out') > 1.0 for i in range(1, 20))
        self.assertTrue(overshoot)

    def test_interpolate_face_numeric_and_booleans(self):
        f0 = {'lid': 0.0, 'height': 1.0, 'dark': False}
        f1 = {'lid': 0.8, 'height': 1.4, 'dark': True}

        # Halfway linear
        mid = interpolate_face(f0, f1, 0.5, curve='linear')
        self.assertAlmostEqual(mid['lid'], 0.4, places=3)
        self.assertAlmostEqual(mid['height'], 1.2, places=3)
        self.assertTrue(mid['dark'])

        quarter = interpolate_face(f0, f1, 0.25, curve='linear')
        self.assertFalse(quarter['dark'])

    def test_interpolate_nested_left_right(self):
        f0 = {'left': {'lid': 0.0}, 'right': {'lid': 0.2}}
        f1 = {'left': {'lid': 1.0}, 'right': {'lid': 0.8}}
        mid = interpolate_face(f0, f1, 0.5, curve='linear')
        self.assertAlmostEqual(mid['left']['lid'], 0.5, places=3)
        self.assertAlmostEqual(mid['right']['lid'], 0.5, places=3)

    def test_transition_face_keyframes_continuity(self):
        prev = {'lid': 0.1, 'look': -0.5}
        next_ = {'lid': 0.9, 'look': 0.5}
        frames = transition_face(prev, next_, duration_ms=150, fps=30)

        self.assertGreaterEqual(len(frames), 2)
        # Check first frame at 0 ms
        t0, f0 = frames[0]
        self.assertEqual(t0, 0)
        self.assertAlmostEqual(f0['lid'], 0.1, places=3)
        self.assertAlmostEqual(f0['look'], -0.5, places=3)

        # Check last frame at 150 ms
        t_end, f_end = frames[-1]
        self.assertEqual(t_end, 150)
        self.assertAlmostEqual(f_end['lid'], 0.9, places=3)
        self.assertAlmostEqual(f_end['look'], 0.5, places=3)

        # Check intermediate continuity (no backward jump)
        for (_, f_a), (_, f_b) in zip(frames, frames[1:]):
            self.assertLessEqual(f_a['lid'], f_b['lid'])


class AnnounceResultTests(unittest.TestCase):
    def test_anticipation_helpers(self):
        anticipation = get_anticipation('chercher_cube')
        self.assertIsInstance(anticipation, Anticipation)
        self.assertIn('face', anticipation.__dict__)
        self.assertGreater(anticipation.head_deg, 0.0)
        self.assertIsNotNone(anticipation.phrase)

        # Generic fallback
        unknown = get_anticipation('unknown_intent')
        self.assertIsInstance(unknown, Anticipation)

    def test_outcome_helpers(self):
        success = get_outcome('chercher_cube', True)
        self.assertIsInstance(success, Outcome)
        self.assertEqual(success.reaction, 'cube_seen')
        self.assertEqual(success.mood_event, 'cube_retrouve')

        failure = get_outcome('chercher_cube', False)
        self.assertEqual(failure.reaction, 'cube_lost')
        self.assertEqual(failure.mood_event, 'cube_perdu')

        # Test tuple unpacking
        reaction, event = get_outcome('jouer', True)
        self.assertEqual(reaction, 'cube_win')
        self.assertEqual(event, 'jeu_gagne')

        r_fail, e_fail = get_outcome('jouer', 'failure')
        self.assertEqual(r_fail, 'cube_sad')
        self.assertEqual(e_fail, 'jeu_perdu')

        # Test charger
        r_chg, e_chg = get_outcome('aller_chargeur', True)
        self.assertEqual(r_chg, 'placed_on_charger')
        self.assertEqual(e_chg, 'retour_chargeur_reussi')


class WordlessVoiceTests(unittest.TestCase):
    def test_seven_distinct_emotions(self):
        emotions = ('joie', 'curiosite', 'surprise', 'tristesse', 'colere', 'peur', 'fatigue')
        patterns = {}
        for em in emotions:
            pat = wordless_voice_pattern(em)
            self.assertTrue(len(pat) >= 2, f"Pattern for {em} should have at least 2 segments.")
            for freq_factor, dur_ms in pat:
                self.assertGreaterEqual(freq_factor, MIN_FREQ_FACTOR)
                self.assertLessEqual(freq_factor, MAX_FREQ_FACTOR)
                self.assertGreaterEqual(dur_ms, MIN_TONE_DURATION_MS)
                self.assertLessEqual(dur_ms, MAX_TONE_DURATION_MS)
            patterns[em] = pat

        # Verify emotions produce distinct patterns
        for i, em1 in enumerate(emotions):
            for em2 in emotions[i + 1:]:
                self.assertNotEqual(patterns[em1], patterns[em2], f"{em1} and {em2} should have distinct patterns.")

    def test_english_alias_and_intention_mapping(self):
        pat_joy = wordless_voice_pattern('joy')
        pat_joie = wordless_voice_pattern('joie')
        self.assertEqual(pat_joy, pat_joie)

        pat_play = wordless_voice_pattern('jouer')
        self.assertEqual(pat_play, pat_joie)

    def test_from_mood_dict(self):
        # Very low confidence -> fear pattern
        pat_fear = wordless_voice_pattern({'confiance': -0.8})
        self.assertEqual(pat_fear, wordless_voice_pattern('peur'))

        # High playfulness -> joy pattern
        pat_joy = wordless_voice_pattern({'envie_de_jouer': 0.8})
        self.assertEqual(pat_joy, wordless_voice_pattern('joie'))

    def test_stage_bebe_tone_modulation(self):
        pat_adulte = wordless_voice_pattern('joie', stage='adulte')
        pat_bebe = wordless_voice_pattern('joie', stage='bebe')

        for (f_adulte, _), (f_bebe, _) in zip(pat_adulte, pat_bebe):
            self.assertGreater(f_bebe, f_adulte, "Baby voice should have higher frequency factors.")


if __name__ == '__main__':
    unittest.main()
