import json
import unittest

from cozmonaute.besoins import (
    ABSENCE_NEUTRAL_AFTER,
    Besoins,
    CAUSE_WINDOW,
    DECAY_ENTRETIEN_PER_SECOND,
    DECAY_JEU_PER_SECOND,
    DECAY_PER_SECOND,
    DECAY_REPOS_PER_SECOND,
    DRIFT_FLOOR,
    EVENTS,
    EVENT_TRAITS,
    INITIAL_NEEDS,
    LABELS,
    LABELS_TRAITS,
    MAX_OFFLINE_DRIFT_SECONDS,
    MAX_TRAIT_CHANGE_PER_DAY,
    MAX_WHIMS_PER_HOUR,
    MAX_WHIM_TENDENCY_CHANGE_PER_DAY,
    MIN_WHIM_INTERVAL_SECONDS,
    NEED_DEFAULT_ABSENCE_LEVEL,
    NEED_DEPLETED_THRESHOLD,
    NEED_LOW_THRESHOLD,
    NEED_MAX,
    NEED_MIN,
    NEEDS,
    PRAISE_CONFIDENCE_BOOST,
    PRAISE_DECAY_PER_SECOND,
    PRAISE_PREFERENCE_BOOST,
    PRAISE_PREFERENCE_MAX,
    PRAISE_ACTIVITY_WINDOW_SECONDS,
    ROLLING_DAY_SECONDS,
    SAFETY_ACTIVITIES,
    SPONTANEOUS_INTERVAL_MAX,
    SPONTANEOUS_INTERVAL_MIN,
    TRAIT_ALIASES,
    TRAIT_BASELINE,
    TRAIT_CHANGE_PER_EVENT,
    TRAIT_EXPLANATIONS,
    TRAIT_MAX,
    TRAIT_MIN,
    TRAIT_REVERSION_RATE_PER_SECOND,
    TRAIT_WINDOW_SECONDS,
    TRAITS,
    WHIM_TENDENCY_DEFAULT,
    WHIM_TENDENCY_MAX,
    WHIM_TENDENCY_MIN,
    WHIM_TENDENCY_STEP,
    Whim,
)


class Clock:
    def __init__(self, now: float = 1000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now


class BesoinsTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock(1000.0)
        self.wall = Clock(1_800_000_000.0)
        self.b = Besoins(clock=self.clock, wall=self.wall)

    # Initial state and constants

    def test_initial_values_and_constants(self):
        self.assertEqual(self.b.values(), INITIAL_NEEDS)
        self.assertEqual(self.b.traits(), {t: TRAIT_BASELINE for t in TRAITS})
        self.assertFalse(self.b.vacances)
        self.assertEqual(self.b.confidence(), 0.0)
        self.assertEqual(self.b.apply('unknown_event'), {})
        self.assertIsNone(self.b.cause('repos'))
        self.assertIsNone(self.b.cause('curieux'))

    def test_labels_and_naming(self):
        self.assertEqual(set(LABELS.keys()), set(NEEDS))
        self.assertEqual(LABELS['repos'], 'Repos')
        self.assertEqual(LABELS['jeu'], 'Jeu')
        self.assertEqual(LABELS['entretien'], 'Entretien')
        self.assertEqual(set(LABELS_TRAITS.keys()), set(TRAITS))

    # Needs updates and recovery

    def test_needs_recovery_and_depletion_events(self):
        diff = self.b.apply('activite_longue')
        self.assertIn('repos', diff)
        self.assertLess(diff['repos'], 0)
        self.assertAlmostEqual(self.b.values()['repos'], 0.75)
        self.assertAlmostEqual(self.b.values()['entretien'], 0.95)

        diff_sleep = self.b.apply('sommeil_chargeur')
        self.assertIn('repos', diff_sleep)
        self.assertGreater(diff_sleep['repos'], 0)
        self.assertAlmostEqual(self.b.values()['repos'], 1.0)

        self.b.needs['jeu'] = 0.5
        diff_play = self.b.apply('jeu_gagne')
        self.assertIn('jeu', diff_play)
        self.assertAlmostEqual(diff_play['jeu'], 0.3)
        self.assertAlmostEqual(self.b.values()['jeu'], 0.8)

        self.b.needs['entretien'] = 0.4
        diff_clean = self.b.apply('nettoyage')
        self.assertIn('entretien', diff_clean)
        self.assertAlmostEqual(diff_clean['entretien'], 0.4)
        self.assertAlmostEqual(self.b.values()['entretien'], 0.8)

    def test_needs_clamped_to_min_and_max(self):
        self.b.apply('sommeil_chargeur')
        self.assertEqual(self.b.values()['repos'], 1.0)

        for _ in range(10):
            self.b.apply('activite_longue')
        self.assertEqual(self.b.values()['repos'], NEED_MIN)

    def test_reset_restores_initial_state(self):
        self.b.needs['repos'] = 0.2
        self.b.traits_values['joueur'] = 0.8
        self.b.confidence_boost = 0.5
        self.b.whim_tendency = 0.7
        self.b.partir_en_vacances()

        self.b.reset()
        self.assertEqual(self.b.values(), INITIAL_NEEDS)
        self.assertEqual(self.b.traits(), {t: TRAIT_BASELINE for t in TRAITS})
        self.assertEqual(self.b.confidence(), 0.0)
        self.assertEqual(self.b.whim_tendency, WHIM_TENDENCY_DEFAULT)
        self.assertFalse(self.b.vacances)

    # Time decay and progression

    def test_natural_decay_over_time(self):
        self.clock.now += 3600.0
        new_values = self.b.tick(self.clock.now)

        expected_repos = 1.0 - 3600.0 * DECAY_REPOS_PER_SECOND
        expected_jeu = 1.0 - 3600.0 * DECAY_JEU_PER_SECOND
        expected_entretien = 1.0 - 3600.0 * DECAY_ENTRETIEN_PER_SECOND

        self.assertAlmostEqual(new_values['repos'], expected_repos, places=3)
        self.assertAlmostEqual(new_values['jeu'], expected_jeu, places=3)
        self.assertAlmostEqual(new_values['entretien'], expected_entretien, places=3)

    def test_tick_with_no_elapsed_time_changes_nothing(self):
        val_before = self.b.values()
        val_after = self.b.tick(self.clock.now)
        self.assertEqual(val_before, val_after)

    # Holidays (K6)

    def test_holidays_freezes_drift_even_with_no_tick_during_holiday(self):
        # Enter holiday mode
        self.b.partir_en_vacances()
        self.assertTrue(self.b.vacances)

        # 10 days pass without any call to tick()
        self.clock.now += 86400.0 * 10

        # Leave holiday mode
        self.b.rentrer_de_vacances(now=self.clock.now)
        self.assertFalse(self.b.vacances)

        # The first tick after leaving holiday mode must not drop needs
        val_after_return = self.b.tick(self.clock.now)
        self.assertEqual(val_after_return, INITIAL_NEEDS)

        # Normal drift resumes from now onwards
        self.clock.now += 3600.0
        val_after_hour = self.b.tick(self.clock.now)
        expected_repos = 1.0 - 3600.0 * DECAY_REPOS_PER_SECOND
        self.assertAlmostEqual(val_after_hour['repos'], expected_repos, places=3)

    def test_holiday_mode_freezes_apply_praise_and_whims(self):
        self.b.partir_en_vacances()

        # Events do not change needs or traits during holidays
        diff = self.b.apply('activite_longue')
        self.assertEqual(diff, {})
        self.assertEqual(self.b.values(), INITIAL_NEEDS)

        # Praise does not change confidence or traits during holidays
        conf = self.b.praise('dance')
        self.assertEqual(conf, 0.0)
        self.assertEqual(self.b.traits()['affectueux'], TRAIT_BASELINE)

        # Whims are disabled during holidays
        self.b.needs['repos'] = 0.1
        w = self.b.whim('explore', now=self.clock.now)
        self.assertIsNone(w)

    def test_restore_during_holidays_ignores_elapsed_time(self):
        self.b.needs['repos'] = 0.8
        self.b.partir_en_vacances()
        saved = self.b.saved()

        other = Besoins(clock=Clock(2000.0), wall=self.wall)
        other.restore(saved, elapsed_seconds=3600.0 * 10)
        self.assertTrue(other.vacances)
        self.assertAlmostEqual(other.values()['repos'], 0.8)

    # Cause explanations (K1)

    def test_cause_explains_depletion_and_recovery_with_french_typography(self):
        self.b.apply('activite_longue')
        self.b.apply('activite_longue')
        self.b.apply('activite_longue')

        cause_repos = self.b.cause('repos')
        self.assertEqual(cause_repos, '3 longues activités')
        self.assertNotIn("'", cause_repos)

        # Single event grammar
        self.b.reset()
        self.b.apply('activite_longue')
        self.assertEqual(self.b.cause('repos'), '1 longue activité')

        # Outside CAUSE_WINDOW, returns None
        self.clock.now += CAUSE_WINDOW + 1.0
        self.assertIsNone(self.b.cause('repos'))

    def test_cause_explains_recovery_events(self):
        self.b.needs['repos'] = 0.8
        self.b.apply('sommeil_chargeur')
        self.assertEqual(self.b.cause('repos'), '1 sommeil sur le chargeur')

        self.b.apply('jeu_gagne')
        self.b.apply('jeu_gagne')
        self.assertEqual(self.b.cause('jeu'), '2 parties gagnées')

    def test_cause_filters_strictly_by_sign_independent_of_event_order(self):
        # Order 1: restoring event then depleting event leaves repos low (< 0.8)
        b1 = Besoins(clock=self.clock, wall=self.wall)
        b1.needs['repos'] = 0.05
        b1.apply('sommeil_chargeur')   # +0.4 -> 0.45
        b1.apply('activite_longue')    # -0.25 -> 0.20
        self.assertLess(b1.values()['repos'], NEED_DEPLETED_THRESHOLD)
        # Must strictly explain with the depleting event, NEVER with restoring event
        self.assertEqual(b1.cause('repos'), '1 longue activité')

        # Order 2: depleting event then restoring event leaves repos low (< 0.8)
        b2 = Besoins(clock=self.clock, wall=self.wall)
        b2.needs['repos'] = 0.05
        b2.apply('activite_longue')    # -0.25 -> 0.0
        b2.apply('sieste')             # +0.3 -> 0.3
        self.assertLess(b2.values()['repos'], NEED_DEPLETED_THRESHOLD)
        self.assertEqual(b2.cause('repos'), '1 longue activité')

        # When need is high (>= 0.8), explain with restoring event even if depleting event present
        b3 = Besoins(clock=self.clock, wall=self.wall)
        b3.needs['repos'] = 0.70
        b3.apply('activite_longue')    # -0.25 -> 0.45
        b3.apply('sommeil_chargeur')   # +0.4 -> 0.85
        self.assertGreaterEqual(b3.values()['repos'], NEED_DEPLETED_THRESHOLD)
        self.assertEqual(b3.cause('repos'), '1 sommeil sur le chargeur')

    def test_alias_names_in_cause(self):
        self.b.apply('activite_longue')
        self.assertEqual(self.b.cause('energie'), '1 longue activité')
        self.assertEqual(self.b.cause('energy'), '1 longue activité')

    # Whims (K2, PERS-06)

    def test_safety_and_brain_recovery_activities_never_blocked_by_whims(self):
        # Even with totally depleted needs and extreme agitation, safety and recovery never blocked
        self.b.needs['repos'] = 0.0
        self.b.needs['jeu'] = 0.0
        self.b.needs['entretien'] = 0.0
        moods = {'calme': -1.0, 'envie_de_jouer': -1.0}

        brain_actions = (
            'recharge', 'find_charger', 'leave_charger', 'sleep',
            'back_away', 'halt', 'stop_search', 'stop', 'arret',
            'chargeur', 'repos', 'dormir',
        )
        for act in brain_actions:
            whim = self.b.whim(act, moods=moods, now=self.clock.now, person_present=True)
            self.assertIsNone(whim, f"Action '{act}' must never be blocked by whims")

        for act in SAFETY_ACTIVITIES:
            whim = self.b.whim(act, moods=moods, now=self.clock.now, person_present=True)
            self.assertIsNone(whim, f"Safety action '{act}' must never be blocked by whims")

    def test_whim_triggers_when_rest_is_low(self):
        self.b.needs['repos'] = 0.1
        w = self.b.whim('explore', now=self.clock.now)
        self.assertIsNotNone(w)
        self.assertTrue(w.refused)
        self.assertEqual(w.preference, 'repos')
        self.assertIn('fatigué', w.reason)
        self.assertNotIn("'", w.reason)

        # Recovery actions are not refused even when rest is low
        self.assertIsNone(self.b.whim('recharge', now=self.clock.now + 1000.0))
        self.assertIsNone(self.b.whim('sleep', now=self.clock.now + 1000.0))
        self.assertIsNone(self.b.whim('find_charger', now=self.clock.now + 1000.0))

    def test_whim_triggers_when_play_need_is_low(self):
        self.b.needs['jeu'] = 0.1
        w = self.b.whim('explore', now=self.clock.now)
        self.assertIsNotNone(w)
        self.assertTrue(w.refused)
        self.assertEqual(w.preference, 'jeu')
        self.assertIn('jouer', w.reason)
        self.assertNotIn("'", w.reason)

    def test_whim_triggers_when_maintenance_is_low(self):
        self.b.needs['entretien'] = 0.1
        w = self.b.whim('explore', now=self.clock.now)
        self.assertIsNotNone(w)
        self.assertTrue(w.refused)
        self.assertEqual(w.preference, 'entretien')
        self.assertIn('entretien', w.reason)
        self.assertNotIn("'", w.reason)

    def test_whim_triggers_when_mood_is_agitated(self):
        w = self.b.whim('explore', moods={'calme': -0.6}, now=self.clock.now)
        self.assertIsNotNone(w)
        self.assertTrue(w.refused)
        self.assertEqual(w.preference, 'calme')
        self.assertIn('agité', w.reason)
        self.assertNotIn("'", w.reason)

    def test_whim_triggers_when_mood_dislikes_play(self):
        w = self.b.whim('play', moods={'envie_de_jouer': -0.5}, now=self.clock.now)
        self.assertIsNotNone(w)
        self.assertTrue(w.refused)
        self.assertEqual(w.preference, 'repos')
        self.assertIn('Pas envie de jouer pour l’instant', w.reason)
        self.assertNotIn("'", w.reason)

    def test_spontaneous_attention_whim_requires_presence(self):
        self.b.whim_tendency = 0.8
        t = self.clock.now + 5000.0

        # Without person present, spontaneous whim NEVER fires
        w_nobody = self.b.whim('explore', now=t, person_present=False)
        self.assertIsNone(w_nobody)

        # With person present, spontaneous whim fires
        w_present = self.b.whim('explore', now=t, person_present=True)
        self.assertIsNotNone(w_present)
        self.assertFalse(w_present.refused)
        self.assertEqual(w_present.preference, 'attention')
        self.assertIn('Petite envie d’attention spontanée', w_present.reason)
        self.assertNotIn("'", w_present.reason)

    def test_spontaneous_whims_scale_continuously_with_tendency(self):
        # 1. At default tendency (0.4), spontaneous whims ARE active and fire after ~2443s
        b_def = Besoins(clock=Clock(1000.0))
        self.assertEqual(b_def.whim_tendency, WHIM_TENDENCY_DEFAULT)
        # Call too early (< interval of ~2443s)
        self.assertIsNone(b_def.whim('explore', now=1000.0 + 1000.0, person_present=True))
        # Call after continuous interval (~2500s)
        w_def = b_def.whim('explore', now=1000.0 + 2500.0, person_present=True)
        self.assertIsNotNone(w_def)
        self.assertEqual(w_def.preference, 'attention')

        # 2. At maximum tendency (0.8), interval is 900s
        b_max = Besoins(clock=Clock(1000.0))
        b_max.whim_tendency = 0.8
        self.assertIsNone(b_max.whim('explore', now=1000.0 + 800.0, person_present=True))
        w_max = b_max.whim('explore', now=1000.0 + 901.0, person_present=True)
        self.assertIsNotNone(w_max)

        # 3. At minimum tendency (0.1), interval is 3600s
        b_min = Besoins(clock=Clock(1000.0))
        b_min.whim_tendency = 0.1
        self.assertIsNone(b_min.whim('explore', now=1000.0 + 3500.0, person_present=True))
        w_min = b_min.whim('explore', now=1000.0 + 3601.0, person_present=True)
        self.assertIsNotNone(w_min)

    def test_whims_are_bounded_in_frequency(self):
        self.b.needs['repos'] = 0.1
        t = self.clock.now

        # 1st whim allowed
        w1 = self.b.whim('explore', now=t)
        self.assertIsNotNone(w1)

        # Immediate follow-up blocked by minimum interval
        w_too_soon = self.b.whim('explore', now=t + 10.0)
        self.assertIsNone(w_too_soon)

        # 2nd whim after MIN_WHIM_INTERVAL_SECONDS
        t += MIN_WHIM_INTERVAL_SECONDS + 1.0
        w2 = self.b.whim('explore', now=t)
        self.assertIsNotNone(w2)

        # 3rd whim after another interval
        t += MIN_WHIM_INTERVAL_SECONDS + 1.0
        w3 = self.b.whim('explore', now=t)
        self.assertIsNotNone(w3)

        # 4th whim within 1 hour blocked by MAX_WHIMS_PER_HOUR
        t += MIN_WHIM_INTERVAL_SECONDS + 1.0
        w4 = self.b.whim('explore', now=t)
        self.assertIsNone(w4)

        # After 1 hour from 1st whim, allowed again
        t += 3600.0
        w5 = self.b.whim('explore', now=t)
        self.assertIsNotNone(w5)

    def test_whim_persistence_across_clock_jump_or_reboot(self):
        self.clock.now = 100_000.0
        self.b.needs['repos'] = 0.1
        w_init = self.b.whim('explore', now=self.clock.now)
        self.assertIsNotNone(w_init)
        saved = self.b.saved()

        # Simulate reboot where monotonic clock starts at 5.0 (much smaller than 100_000.0)
        new_clock = Clock(5.0)
        other = Besoins(clock=new_clock, wall=self.wall)
        # 100 seconds elapsed offline
        other.restore(saved, elapsed_seconds=100.0)

        # Since only 100s elapsed since last whim, MIN_WHIM_INTERVAL_SECONDS (900s) must still block
        self.assertIsNone(other.whim('explore', now=5.0))

        # But after 801 more seconds (total 901s since whim), it must NOT be blocked!
        w_restored = other.whim('explore', now=5.0 + 801.0)
        self.assertIsNotNone(w_restored)

    def test_whim_tendency_adapts_to_responses(self):
        initial = self.b.whim_tendency

        self.b.apply('caprice_cede')
        self.assertAlmostEqual(self.b.whim_tendency, initial + WHIM_TENDENCY_STEP)

        self.b.apply('caprice_ignore')
        self.b.apply('caprice_ignore')
        self.assertAlmostEqual(self.b.whim_tendency, initial - WHIM_TENDENCY_STEP)

        for _ in range(20):
            self.clock.now += ROLLING_DAY_SECONDS
            for _ in range(50):
                self.b.apply('caprice_ignore')
        self.assertEqual(self.b.whim_tendency, WHIM_TENDENCY_MIN)

        for _ in range(20):
            self.clock.now += ROLLING_DAY_SECONDS
            for _ in range(50):
                self.b.apply('caprice_cede')
        self.assertEqual(self.b.whim_tendency, WHIM_TENDENCY_MAX)

    def test_whim_object_access_and_truthiness(self):
        whim = Whim(refused=True, reason='Un petit caprice', preference='attention')
        self.assertTrue(bool(whim))
        self.assertEqual(whim['refused'], True)
        self.assertEqual(whim.get('reason'), 'Un petit caprice')
        self.assertEqual(whim.to_dict()['preference'], 'attention')

    # Praise (K3, PERS-07)

    def test_praise_boosts_confidence_and_reinforces_activity(self):
        self.b.record_activity('find_cube')
        boost = self.b.praise()

        self.assertAlmostEqual(boost, PRAISE_CONFIDENCE_BOOST)
        self.assertAlmostEqual(self.b.confidence(), PRAISE_CONFIDENCE_BOOST)
        self.assertAlmostEqual(self.b.activity_preference('find_cube'), PRAISE_PREFERENCE_BOOST)

        # Praise event via apply('bravo')
        self.b.record_activity('dance')
        self.b.apply('bravo')
        self.assertAlmostEqual(self.b.activity_preference('dance'), PRAISE_PREFERENCE_BOOST)
        self.assertAlmostEqual(self.b.confidence(), PRAISE_CONFIDENCE_BOOST * 2)

        # Praise decays over time
        self.clock.now += 900.0
        self.b.tick(self.clock.now)
        self.assertLess(self.b.confidence(), PRAISE_CONFIDENCE_BOOST * 2)
        self.assertLess(self.b.activity_preference('dance'), PRAISE_PREFERENCE_BOOST)

    def test_one_praise_gives_one_count_and_one_increment(self):
        # 1 praise via apply('bravo')
        self.b.apply('bravo')
        self.assertEqual(len(self.b.recent), 1)
        self.assertAlmostEqual(self.b.traits()['affectueux'], TRAIT_BASELINE + TRAIT_CHANGE_PER_EVENT)
        self.assertEqual(self.b.cause('affectueux'), 'Nourri par 1 félicitation')

        # 1 praise via apply('felicitation')
        self.b.reset()
        self.b.apply('felicitation')
        self.assertEqual(len(self.b.recent), 1)
        self.assertAlmostEqual(self.b.traits()['affectueux'], TRAIT_BASELINE + TRAIT_CHANGE_PER_EVENT)
        self.assertEqual(self.b.cause('affectueux'), 'Nourri par 1 félicitation')

    def test_praise_clamped_to_max(self):
        for _ in range(10):
            self.b.praise('dance')
        self.assertEqual(self.b.confidence(), 1.0)
        self.assertEqual(self.b.activity_preference('dance'), PRAISE_PREFERENCE_MAX)

    # Temperament (K4, PERS-03)

    def test_temperament_traits_evolve_slowly_clamped_to_daily_limit(self):
        self.assertEqual(self.b.traits()['joueur'], TRAIT_BASELINE)

        # 10 events add 10 * 0.005 = 0.05 (exactly MAX_TRAIT_CHANGE_PER_DAY)
        for _ in range(10):
            self.b.apply('partie_jouee')
        self.assertAlmostEqual(self.b.traits()['joueur'], TRAIT_BASELINE + MAX_TRAIT_CHANGE_PER_DAY)

        # 50 more events in the same day add NOTHING (strictly clamped to MAX_TRAIT_CHANGE_PER_DAY)
        for _ in range(50):
            self.b.apply('partie_jouee')
        self.assertAlmostEqual(self.b.traits()['joueur'], TRAIT_BASELINE + MAX_TRAIT_CHANGE_PER_DAY)

        # After 1 rolling day passes, new changes can be accepted
        self.clock.now += ROLLING_DAY_SECONDS + 1.0
        self.b.apply('partie_jouee')
        self.assertGreater(self.b.traits()['joueur'], TRAIT_BASELINE + MAX_TRAIT_CHANGE_PER_DAY)

    def test_all_event_traits_recorded_and_explained_with_exact_strings(self):
        # Exploration
        self.b.apply('exploration')
        self.assertEqual(self.b.cause('curieux'), 'Nourri par 1 exploration')
        self.b.apply('exploration')
        self.assertEqual(self.b.cause('curieux'), 'Nourri par 2 explorations')

        # Caresse
        self.b.apply('caresse')
        self.assertEqual(self.b.cause('affectueux'), 'Nourri par 1 caresse')

        # Secousse
        self.b.apply('secousse')
        self.assertEqual(self.b.cause('prudent'), 'Nourri par 1 secousse')

        # Outside CAUSE_WINDOW, cause returns None when nothing recently fed it
        self.clock.now += CAUSE_WINDOW + 1.0
        self.assertIsNone(self.b.cause('curieux'))
        self.assertIsNone(self.b.cause('affectueux'))

    def test_temperament_aliases(self):
        self.b.apply('exploration')
        self.assertEqual(self.b.cause('bold'), 'Nourri par 1 exploration')
        self.assertEqual(self.b.cause('curieux'), 'Nourri par 1 exploration')

    def test_temperament_reversion_over_long_time(self):
        # Boost trait
        for _ in range(10):
            self.b.apply('partie_jouee')
        self.assertGreater(self.b.traits()['joueur'], TRAIT_BASELINE)

        # Over 20 days without reinforcement, traits slowly regress towards baseline
        self.clock.now += 86400.0 * 20
        self.b.tick(self.clock.now)
        self.assertAlmostEqual(self.b.traits()['joueur'], TRAIT_BASELINE, places=2)

    # Persistence & Absence without guilt (K5, K6)

    def test_serialization_and_deserialization(self):
        self.b.needs['repos'] = 0.6
        self.b.needs['jeu'] = 0.8
        self.b.traits_values['curieux'] = 0.7
        self.b.record_activity('sing')
        self.b.praise()

        saved = self.b.saved()
        json_str = json.dumps(saved)
        self.assertIsInstance(json_str, str)

        other = Besoins(clock=Clock(2000.0), wall=self.wall)
        other.restore(json_str, elapsed_seconds=0.0)

        self.assertAlmostEqual(other.values()['repos'], 0.6)
        self.assertAlmostEqual(other.values()['jeu'], 0.8)
        self.assertAlmostEqual(other.traits()['curieux'], 0.7)
        self.assertAlmostEqual(other.activity_preference('sing'), PRAISE_PREFERENCE_BOOST)

    def test_restore_preserves_zero_values(self):
        # A legitimate 0.0 must NOT be replaced by 1.0 or baseline
        other = Besoins(clock=self.clock, wall=self.wall)
        other.restore({'repos': 0.0, 'jeu': 0.0, 'entretien': 0.0})
        self.assertEqual(other.values()['repos'], 0.0)
        self.assertEqual(other.values()['jeu'], 0.0)
        self.assertEqual(other.values()['entretien'], 0.0)

    def test_restore_caps_drift_without_punishment_and_enforces_floor(self):
        # Start from 0.25 (just above DRIFT_FLOOR of 0.2)
        self.b.needs['repos'] = 0.25
        saved = self.b.saved()

        # Away for 5 hours: drift is capped to 2 hours (decay = 2 * 0.25 = 0.5)
        # 0.25 - 0.5 = -0.25, which MUST be clamped to DRIFT_FLOOR (0.2)
        other = Besoins(clock=Clock(2000.0), wall=self.wall)
        other.restore(saved, elapsed_seconds=5 * 3600.0)

        self.assertEqual(other.values()['repos'], DRIFT_FLOOR)
        self.assertEqual(other.traits()['curieux'], TRAIT_BASELINE)

    def test_restore_after_24h_absence_starts_from_neutral_level(self):
        self.b.needs['repos'] = 0.2
        self.b.needs['jeu'] = 0.1
        saved = self.b.saved()

        other = Besoins(clock=Clock(2000.0), wall=self.wall)
        other.restore(saved, elapsed_seconds=ABSENCE_NEUTRAL_AFTER + 100.0)

        for need in NEEDS:
            self.assertEqual(other.values()[need], NEED_DEFAULT_ABSENCE_LEVEL)

    def test_restore_bad_data_falls_back_cleanly(self):
        other = Besoins(clock=self.clock, wall=self.wall)
        for bad in (None, '', '[1]', 123, {}, {'needs': 'invalid'}, {'traits': None}):
            other.restore(bad)
            self.assertEqual(other.values(), INITIAL_NEEDS)

    def test_to_states_and_from_states_memory_table_format(self):
        self.b.needs['repos'] = 0.85
        self.b.needs['jeu'] = 0.90
        self.b.traits_values['joueur'] = 0.65
        self.b.partir_en_vacances()

        states = self.b.to_states()
        # Verify format accepted by Memoire.save_states: {name: (value in [-1,1], age >= 0)}
        for name, (val, age) in states.items():
            self.assertIsInstance(name, str)
            self.assertGreaterEqual(val, -1.0)
            self.assertLessEqual(val, 1.0)
            self.assertGreaterEqual(age, 0.0)

        other = Besoins(clock=self.clock, wall=self.wall)
        other.from_states(states)
        self.assertAlmostEqual(other.values()['repos'], 0.85)
        self.assertAlmostEqual(other.values()['jeu'], 0.90)
        self.assertAlmostEqual(other.traits()['joueur'], 0.65)
        self.assertTrue(other.vacances)

    def test_every_event_definition_has_typographic_apostrophes(self):
        for name, (effects, (singular, plural)) in EVENTS.items():
            self.assertNotIn("'", singular, f"ASCII quote in singular for {name}")
            self.assertNotIn("'", plural, f"ASCII quote in plural for {name}")
        for trait, explanation in TRAIT_EXPLANATIONS.items():
            self.assertNotIn("'", explanation, f"ASCII quote in trait explanation for {trait}")

    def test_all_events_affect_valid_needs(self):
        for name, (effects, _) in EVENTS.items():
            for need in effects:
                self.assertIn(need, NEEDS, f"Invalid need {need} in event {name}")

    def test_explicit_time_without_system_clock(self):
        b = Besoins()
        b.tick(3600.0)
        self.assertEqual(b.values()['repos'], 0.75)
        b.apply('activite_longue')
        self.assertEqual(b.cause('repos'), '1 longue activité')
        b.record_activity('explore')
        b.apply('bravo')
        self.assertEqual(b.activity_preference('explore'), PRAISE_PREFERENCE_BOOST)

    def test_backward_and_nonfinite_ticks_do_not_double_decay(self):
        self.b.tick(self.clock.now + 100.0)
        before = self.b.values()
        for value in (self.clock.now, float('nan'), float('inf'), 'invalid'):
            self.assertEqual(self.b.tick(value), before)
        self.assertEqual(self.b.tick(self.clock.now + 100.0), before)

    def test_every_need_recovers_from_zero_and_restores_availability(self):
        self.b.needs = {name: 0.0 for name in NEEDS}
        self.assertEqual(self.b.availability(), 0.0)
        for _ in range(5):
            for event in ('sommeil_chargeur', 'partie_jouee', 'nettoyage'):
                self.b.apply(event)
        self.assertEqual(self.b.values(), INITIAL_NEEDS)
        self.assertEqual(self.b.availability(), 1.0)

    def test_care_is_never_refused_even_with_conflicting_needs(self):
        for activity in ('entretien', 'nettoyage', 'étalonnage', 'reparation'):
            with self.subTest(activity=activity):
                self.b.needs = {name: 0.0 for name in NEEDS}
                self.assertIsNone(self.b.whim(activity, {'calme': -1.0},
                                               person_present=True))

    def test_stop_has_no_punishment_or_decision_budget_effect(self):
        self.b.apply('partie_jouee')
        before = self.b.saved()
        self.assertEqual(self.b.apply('stop'), {})
        self.assertIsNone(self.b.whim(' STOP ', {'calme': -1.0}, person_present=True))
        self.assertEqual(self.b.saved(), before)

    def test_praise_only_associates_a_recent_activity(self):
        self.b.record_activity('dance')
        self.clock.now += PRAISE_ACTIVITY_WINDOW_SECONDS
        self.b.apply('bravo')
        self.assertEqual(self.b.activity_preference('dance'), PRAISE_PREFERENCE_BOOST)
        self.clock.now += 0.01
        self.b.apply('bravo')
        self.assertEqual(self.b.activity_preference('dance'), PRAISE_PREFERENCE_BOOST)
        self.assertEqual(self.b.confidence(), 2 * PRAISE_CONFIDENCE_BOOST)

    def test_restore_preserves_praise_window_and_explanations(self):
        self.b.apply('activite_longue')
        self.b.record_activity('dance')
        saved = json.loads(json.dumps(self.b.saved(), allow_nan=False))
        other = Besoins()
        other.restore(saved, elapsed_seconds=2.0)
        self.assertEqual(other.cause('repos'), '1 longue activité')
        other.apply('bravo')
        self.assertEqual(other.activity_preference('dance'), PRAISE_PREFERENCE_BOOST)
        other.restore(saved, elapsed_seconds=PRAISE_ACTIVITY_WINDOW_SECONDS + 1.0)
        other.apply('bravo')
        self.assertEqual(other.activity_preference('dance'), 0.0)

    def test_restore_keeps_daily_trait_budget_after_clock_reset(self):
        for _ in range(100):
            self.b.apply('partie_jouee')
        other = Besoins()
        other.restore(json.loads(json.dumps(self.b.saved())), elapsed_seconds=10.0)
        before = other.traits()
        for _ in range(100):
            other.apply('partie_jouee')
        self.assertEqual(other.traits(), before)

    def test_absence_does_not_change_temperament(self):
        for _ in range(10):
            self.b.apply('caresse')
        before = self.b.traits()
        for elapsed in (1.0, MAX_OFFLINE_DRIFT_SECONDS, 30 * ROLLING_DAY_SECONDS):
            other = Besoins()
            other.restore(self.b.saved(), elapsed)
            self.assertEqual(other.traits(), before)

    def test_holidays_freeze_praise_age_causes_and_daily_budgets(self):
        self.b.record_activity('dance')
        self.b.praise()
        for _ in range(100):
            self.b.apply('partie_jouee')
        self.b.partir_en_vacances()
        before = self.b.saved()
        self.clock.now += 30 * ROLLING_DAY_SECONDS
        self.b.tick(self.clock.now)
        self.assertEqual(self.b.saved(), before)
        other = Besoins()
        other.restore(before, 100 * ROLLING_DAY_SECONDS)
        other.rentrer_de_vacances()
        traits = other.traits()
        other.apply('partie_jouee')
        self.assertEqual(other.traits(), traits)
        other.apply('bravo')
        self.assertEqual(other.activity_preference('dance'), 2 * PRAISE_PREFERENCE_BOOST)
        self.b.rentrer_de_vacances()
        self.assertEqual(self.b.saved()['recent'], before['recent'])

    def test_restore_malformed_fields_stays_finite_and_json_serializable(self):
        broken = {
            'needs': {'repos': float('nan'), 'jeu': float('inf'), 'entretien': []},
            'traits': {'curieux': float('-inf')},
            'vacances': 'false',
            'confidence_boost': {},
            'whim_tendency': 'broken',
            'reinforced_activities': {'dance': 20, 'sing': -10, 'bad': float('nan')},
            'last_activity': [],
            'recent': [None, {}, [0, []], [0, 'not_an_event']],
            'whim_history_ages': [None, float('nan'), float('inf')],
            'trait_daily_changes': {'joueur': [None, {}, [], [0, -1], [0, float('nan')]]},
        }
        for elapsed in ('invalid', None, float('nan'), float('inf'), -1.0):
            with self.subTest(elapsed=elapsed):
                self.b.restore(broken, elapsed)
                self.assertFalse(self.b.vacances)
                self.assertEqual(self.b.values(), INITIAL_NEEDS)
                self.assertEqual(self.b.activity_preference('dance'), PRAISE_PREFERENCE_MAX)
                self.assertEqual(self.b.activity_preference('sing'), 0.0)
                json.dumps(self.b.saved(), allow_nan=False)

    def test_trait_evidence_lasts_fourteen_active_days_and_is_explainable(self):
        self.b.apply('exploration')
        self.clock.now += TRAIT_WINDOW_SECONDS - 1.0
        self.b.tick(self.clock.now)
        self.assertGreater(self.b.traits()['curieux'], TRAIT_BASELINE)
        self.assertEqual(self.b.trait_cause('curieux'), 'Nourri par 1 exploration')
        saved = self.b.saved()
        other = Besoins()
        other.restore(saved, 30 * ROLLING_DAY_SECONDS)
        self.assertEqual(other.traits(), self.b.traits())
        self.assertEqual(other.trait_cause('curieux'), self.b.trait_cause('curieux'))
        other.tick(1.0)
        self.assertEqual(other.traits()['curieux'], TRAIT_BASELINE)
        self.assertIsNone(other.trait_cause('curieux'))

    def test_trait_weights_are_relative_bounded_and_neutral_when_equal(self):
        self.assertEqual(self.b.trait_weights(), {trait: 1.0 for trait in TRAITS})
        for _ in range(100):
            self.b.apply('exploration')
        weights = self.b.trait_weights()
        self.assertGreater(weights['curieux'], weights['joueur'])
        self.assertAlmostEqual(sum(weights.values()) / len(TRAITS), 1.0)
        for weight in weights.values():
            self.assertGreaterEqual(weight, 0.75)
            self.assertLessEqual(weight, 1.25)

    def test_whim_response_adaptation_is_slow_reversible_and_survives_reload(self):
        for _ in range(100):
            self.b.apply('caprice_ignore')
        self.assertAlmostEqual(self.b.whim_tendency,
                               WHIM_TENDENCY_DEFAULT - MAX_WHIM_TENDENCY_CHANGE_PER_DAY)
        other = Besoins()
        other.restore(self.b.saved())
        before = other.whim_tendency
        for _ in range(100):
            other.apply('caprice_ignore')
        self.assertAlmostEqual(other.whim_tendency, before)
        other.tick(20 * ROLLING_DAY_SECONDS)
        self.assertEqual(other.whim_tendency, WHIM_TENDENCY_DEFAULT)

    def test_arbitrary_physical_protection_action_bypasses_whims(self):
        self.b.needs = {name: 0.0 for name in NEEDS}
        before = self.b.saved()
        self.assertIsNone(self.b.whim('new_protection_action', {'calme': -1.0},
                                      person_present=True, safety=True))
        self.assertEqual(self.b.saved(), before)

    def test_temperament_reverses_when_care_changes_over_weeks(self):
        for _ in range(7):
            for _ in range(20):
                self.b.apply('partie_jouee')
            self.clock.now += ROLLING_DAY_SECONDS
            self.b.tick(self.clock.now)
        self.assertGreater(self.b.trait_weights()['joueur'], self.b.trait_weights()['curieux'])
        for _ in range(21):
            for _ in range(20):
                self.b.apply('exploration')
            before = self.b.traits()
            self.clock.now += ROLLING_DAY_SECONDS
            self.b.tick(self.clock.now)
            for trait, value in self.b.traits().items():
                self.assertLessEqual(abs(value - before[trait]), MAX_TRAIT_CHANGE_PER_DAY + 1e-6)
        self.assertGreater(self.b.trait_weights()['curieux'], self.b.trait_weights()['joueur'])
        self.assertEqual(self.b.traits()['joueur'], TRAIT_BASELINE)

    def test_trait_daily_budget_expires_at_exact_boundary(self):
        for _ in range(100):
            self.b.apply('exploration')
        before = self.b.traits()['curieux']
        self.clock.now += ROLLING_DAY_SECONDS
        self.b.tick(self.clock.now)
        self.b.apply('exploration')
        self.assertAlmostEqual(self.b.traits()['curieux'], before + TRAIT_CHANGE_PER_EVENT)

    def test_holidays_preserve_whim_cooldown_and_frozen_explanations(self):
        self.b.needs['repos'] = 0.1
        self.b.apply('activite_longue')
        self.b.whim('explore')
        self.b.partir_en_vacances()
        self.clock.now += 30 * ROLLING_DAY_SECONDS
        self.b.tick(self.clock.now)
        self.assertEqual(self.b.cause('repos'), '1 longue activité')
        other = Besoins()
        other.restore(self.b.saved(), 30 * ROLLING_DAY_SECONDS)
        other.rentrer_de_vacances()
        self.assertIsNone(other.whim('explore'))
        other.tick(MIN_WHIM_INTERVAL_SECONDS)
        self.assertIsNotNone(other.whim('explore'))


if __name__ == '__main__':
    unittest.main()
