"""Unit tests for cozmonaute/life.py (life-and-time module).

Tests stage transitions, no regression, day phases across midnight and bedtime,
birthdays on month ends and leap years, idempotent milestone computation,
holidays freezing time, absence levels, and life journal formatting.
"""
from copy import deepcopy
from datetime import datetime, time as dttime, timedelta, timezone
import unittest

from cozmonaute.life import (
    ABSENCE_INTENSE_DAYS,
    ABSENCE_NEUTRAL_HOURS,
    ABSENCE_REUNION_DAYS,
    ABSENCE_WARM_DAYS,
    ANNIVERSARY_WEEK_DAYS,
    BEHAVIOR_ADULTE_GAMES,
    BEHAVIOR_BEBE_GAMES,
    BEHAVIOR_ENFANT_GAMES,
    DAY,
    DEFAULT_BEDTIME,
    HOUR,
    MILESTONE_TYPES,
    PHASE_JOURNEE,
    PHASE_MATIN,
    PHASE_NUIT,
    PHASE_SOIREE,
    REUNION_LEVEL_CHALEUREUX,
    REUNION_LEVEL_INTENSE,
    REUNION_LEVEL_NONE,
    REUNION_LEVEL_RETROUVAILLES,
    SPEECH_BABILLAGE,
    SPEECH_MOTS_SIMPLES,
    SPEECH_PHRASES_COURTES,
    STAGE_ADULTE_MIN_DAYS,
    STAGE_ADULTE_MIN_GAMES,
    STAGE_ADULTE_MIN_SKILLS,
    STAGE_ADULTE_MIN_VISITS,
    STAGE_ENFANT_MIN_DAYS,
    STAGE_ENFANT_MIN_GAMES,
    STAGE_ENFANT_MIN_SKILLS,
    STAGE_ENFANT_MIN_VISITS,
    STADE_ADULTE,
    STADE_BEBE,
    STADE_ENFANT,
    AbsenceResult,
    DayPhase,
    Experience,
    Milestone,
    StageBehavior,
    StageResult,
    add_months,
    compute_age,
    compute_age_days,
    compute_stage,
    derive_vocabulary,
    effective_needs_duration,
    end_holidays,
    clamp_bedtime_hour,
    MIN_BEDTIME_HOUR,
    MAX_BEDTIME_HOUR,
    get_unlocked_games,
    get_unlocked_tricks,
    is_valid_bedtime,
    compute_day_phase,
    determine_stage,
    due_milestones,
    effective_absence_duration,
    effective_time_with_holidays,
    explain_next_stage_needs,
    format_age,
    format_iso,
    format_life_journal,
    get_stage_behavior,
    handle_absence,
    is_in_time_interval,
    is_on_holidays,
    parse_timestamp,
    to_datetime,
)


class TestAgeAndFormatting(unittest.TestCase):
    def test_compute_age_and_days(self):
        birth = '2026-01-01T00:00:00.000Z'
        now = '2026-01-04T12:00:00.000Z'
        age_s = compute_age(birth, now)
        self.assertAlmostEqual(age_s, 3.5 * DAY)
        self.assertAlmostEqual(compute_age_days(birth, now), 3.5)

    def test_compute_age_none_birth(self):
        self.assertEqual(compute_age(None, 1000.0), 0.0)
        self.assertEqual(compute_age_days(None, 1000.0), 0.0)

    def test_format_age(self):
        self.assertEqual(format_age(1800), 'less than an hour')
        self.assertEqual(format_age(3600), '1 hour')
        self.assertEqual(format_age(7200), '2 hours')
        self.assertEqual(format_age(DAY), '1 day')
        self.assertEqual(format_age(5 * DAY), '5 days')
        # Check typographic apostrophe
        self.assertNotIn('’', format_age(1800))
        self.assertNotIn("'", format_age(1800))


class TestStageTransitionsAndNoRegression(unittest.TestCase):
    def test_bebe_initial_remains_bebe(self):
        res = determine_stage(age_days=0.0, current_stage=STADE_BEBE)
        self.assertEqual(res.stage, STADE_BEBE)
        self.assertEqual(res.next_stage, STADE_ENFANT)
        self.assertIn('of age', res.explanation)
        self.assertIn('visit', res.explanation)
        self.assertIn('game', res.explanation)
        self.assertEqual(res.needs['skills'], STAGE_ENFANT_MIN_SKILLS)
        self.assertNotIn('skill', res.explanation)

    def test_bebe_age_only_insufficient(self):
        # Age is enough (5 days > 3), but experience is lacking
        res = determine_stage(age_days=5.0, current_stage=STADE_BEBE, visits=0, games=0, skills=0)
        self.assertEqual(res.stage, STADE_BEBE)
        self.assertEqual(res.needs['days'], 0.0)
        self.assertEqual(res.needs['visits'], STAGE_ENFANT_MIN_VISITS)
        self.assertIn('visit', res.explanation)

    def test_bebe_experience_only_insufficient(self):
        # Experience is enough, but age is only 1 day (< 3)
        res = determine_stage(
            age_days=1.0,
            current_stage=STADE_BEBE,
            visits=STAGE_ENFANT_MIN_VISITS,
            games=STAGE_ENFANT_MIN_GAMES,
            skills=STAGE_ENFANT_MIN_SKILLS,
        )
        self.assertEqual(res.stage, STADE_BEBE)
        self.assertGreater(res.needs['days'], 0.0)
        self.assertEqual(res.needs['visits'], 0)
        self.assertIn('of age', res.explanation)

    def test_bebe_to_enfant_transition(self):
        # Both age and experience meet criteria
        res = determine_stage(
            age_days=STAGE_ENFANT_MIN_DAYS,
            current_stage=STADE_BEBE,
            visits=STAGE_ENFANT_MIN_VISITS,
            games=STAGE_ENFANT_MIN_GAMES,
            skills=STAGE_ENFANT_MIN_SKILLS,
        )
        self.assertEqual(res.stage, STADE_ENFANT)
        self.assertEqual(res.next_stage, STADE_ADULTE)

    def test_enfant_to_adulte_transition(self):
        # Age and experience meet adulte criteria
        res = determine_stage(
            age_days=STAGE_ADULTE_MIN_DAYS,
            current_stage=STADE_ENFANT,
            experience=Experience(
                visits=STAGE_ADULTE_MIN_VISITS,
                games=STAGE_ADULTE_MIN_GAMES,
                skills=STAGE_ADULTE_MIN_SKILLS,
            ),
        )
        self.assertEqual(res.stage, STADE_ADULTE)
        self.assertIsNone(res.next_stage)
        self.assertEqual(res.explanation, 'Cozmo has reached the adult stage.')

    def test_no_regression_as_punishment(self):
        # If current stage is enfant, even with 0 age and 0 experience, stays enfant
        res = determine_stage(age_days=0.0, current_stage=STADE_ENFANT, visits=0, games=0, skills=0)
        self.assertEqual(res.stage, STADE_ENFANT)

        # If current stage is adulte, even with 0 age and 0 experience, stays adulte
        res = determine_stage(age_days=0.0, current_stage=STADE_ADULTE, visits=0, games=0, skills=0)
        self.assertEqual(res.stage, STADE_ADULTE)

    def test_explain_next_stage_needs(self):
        explanation = explain_next_stage_needs(STADE_BEBE, age_days=1.0, visits=1, games=0, skills=0)
        self.assertIsInstance(explanation, str)
        self.assertIn('of age', explanation)
        self.assertNotIn('’', explanation)
        self.assertNotIn("'", explanation)


class TestStageBehaviors(unittest.TestCase):
    def test_stage_behaviors(self):
        bebe = get_stage_behavior(STADE_BEBE)
        self.assertEqual(bebe.speech_mode, SPEECH_BABILLAGE)
        self.assertEqual(bebe.max_vocabulary, 0)
        self.assertFalse(bebe.can_speak_names)
        self.assertFalse(bebe.can_speak_sentences)
        self.assertEqual(bebe.unlocked_games, BEHAVIOR_BEBE_GAMES)
        self.assertLess(bebe.speed_factor, 1.0)
        self.assertGreater(bebe.hesitation, 0.0)

        enfant = get_stage_behavior(STADE_ENFANT)
        self.assertEqual(enfant.speech_mode, SPEECH_MOTS_SIMPLES)
        self.assertGreater(enfant.max_vocabulary, 0)
        self.assertTrue(enfant.can_speak_names)
        self.assertFalse(enfant.can_speak_sentences)
        self.assertEqual(enfant.unlocked_games, BEHAVIOR_ENFANT_GAMES)
        skilled = get_stage_behavior(STADE_ENFANT, skills=('pousser_cube',))
        self.assertIn('push', skilled.unlocked_games)
        self.assertEqual(set(skilled.unlocked_games), set(BEHAVIOR_ENFANT_GAMES) | {'push'})

        adulte = get_stage_behavior(STADE_ADULTE, skills=('pousser_cube', 'porter_cube', 'retourner_cube'))
        self.assertEqual(adulte.speech_mode, SPEECH_PHRASES_COURTES)
        self.assertGreater(adulte.max_vocabulary, enfant.max_vocabulary)
        self.assertTrue(adulte.can_speak_names)
        self.assertTrue(adulte.can_speak_sentences)
        self.assertEqual(adulte.unlocked_games, BEHAVIOR_ADULTE_GAMES)
        self.assertEqual(adulte.hesitation, 0.0)
        self.assertEqual(adulte.speed_factor, 1.0)


class TestDayPhasesAcrossMidnightAndBedtime(unittest.TestCase):
    def test_interval_helper(self):
        # Normal interval [7, 10)
        self.assertTrue(is_in_time_interval(7.0, 7.0, 10.0))
        self.assertTrue(is_in_time_interval(8.5, 7.0, 10.0))
        self.assertFalse(is_in_time_interval(10.0, 7.0, 10.0))
        self.assertFalse(is_in_time_interval(6.9, 7.0, 10.0))

        # Spanning midnight [22, 7)
        self.assertTrue(is_in_time_interval(22.0, 22.0, 7.0))
        self.assertTrue(is_in_time_interval(23.5, 22.0, 7.0))
        self.assertTrue(is_in_time_interval(0.5, 22.0, 7.0))
        self.assertTrue(is_in_time_interval(6.9, 22.0, 7.0))
        self.assertFalse(is_in_time_interval(7.0, 22.0, 7.0))
        self.assertFalse(is_in_time_interval(14.0, 22.0, 7.0))

    def test_day_phases_standard_bedtime_22(self):
        # Bedtime = 22:00. Evening calm = 20:00-22:00. Night = 22:00-07:00. Morning = 07:00-10:00. Day = 10:00-20:00.
        bedtime = '22:00'

        # Morning wake
        p_matin = compute_day_phase('07:30', bedtime)
        self.assertEqual(p_matin.phase, PHASE_MATIN)
        self.assertFalse(p_matin.sleepy)
        self.assertFalse(p_matin.quiet_reactions)
        self.assertAlmostEqual(p_matin.energy_factor, 1.2)

        # Day
        p_jour = compute_day_phase('14:00', bedtime)
        self.assertEqual(p_jour.phase, PHASE_JOURNEE)
        self.assertFalse(p_jour.sleepy)
        self.assertFalse(p_jour.quiet_reactions)
        self.assertAlmostEqual(p_jour.energy_factor, 1.0)

        # Evening calm
        p_soir = compute_day_phase('20:30', bedtime)
        self.assertEqual(p_soir.phase, PHASE_SOIREE)
        self.assertTrue(p_soir.sleepy)
        self.assertFalse(p_soir.quiet_reactions)
        self.assertFalse(p_soir.wants_charger_sleep)
        self.assertAlmostEqual(p_soir.energy_factor, 0.7)

        # Night before midnight
        p_nuit1 = compute_day_phase('22:15', bedtime)
        self.assertEqual(p_nuit1.phase, PHASE_NUIT)
        self.assertTrue(p_nuit1.sleepy)
        self.assertTrue(p_nuit1.quiet_reactions)
        self.assertTrue(p_nuit1.wants_charger_sleep)
        self.assertAlmostEqual(p_nuit1.energy_factor, 0.3)

        # Night after midnight
        p_nuit2 = compute_day_phase('02:00', bedtime)
        self.assertEqual(p_nuit2.phase, PHASE_NUIT)
        self.assertTrue(p_nuit2.sleepy)
        self.assertTrue(p_nuit2.quiet_reactions)
        self.assertTrue(p_nuit2.wants_charger_sleep)

    def test_day_phases_bedtime_across_midnight_01(self):
        # Bedtime = 01:00. Evening calm = 23:00-01:00 (spans midnight!). Night = 01:00-07:00.
        bedtime = '01:00'

        # Evening calm before midnight
        self.assertEqual(compute_day_phase('23:30', bedtime).phase, PHASE_SOIREE)
        # Evening calm after midnight (00:30 is between 23:00 and 01:00)
        self.assertEqual(compute_day_phase('00:30', bedtime).phase, PHASE_SOIREE)

        # Night
        self.assertEqual(compute_day_phase('01:30', bedtime).phase, PHASE_NUIT)
        self.assertEqual(compute_day_phase('06:00', bedtime).phase, PHASE_NUIT)

        # Morning
        self.assertEqual(compute_day_phase('08:00', bedtime).phase, PHASE_MATIN)

        # Day
        self.assertEqual(compute_day_phase('15:00', bedtime).phase, PHASE_JOURNEE)
        self.assertEqual(compute_day_phase('22:00', bedtime).phase, PHASE_JOURNEE)

    def test_day_phases_time_types(self):
        # Test datetime, time, float hour and string
        self.assertEqual(compute_day_phase(dttime(8, 0)).phase, PHASE_MATIN)
        self.assertEqual(compute_day_phase(datetime(2026, 11, 27, 8, 0)).phase, PHASE_MATIN)
        self.assertEqual(compute_day_phase(8.0).phase, PHASE_MATIN)
        self.assertEqual(compute_day_phase('08:00').phase, PHASE_MATIN)


class TestBirthdaysAndLeapYears(unittest.TestCase):
    def test_1_week_birthday(self):
        birth = '2026-03-01T10:00:00.000Z'
        # 6 days later: not due
        due_6d = due_milestones(birth, '2026-03-07T09:59:59.000Z')
        self.assertEqual([m.type for m in due_6d], ['naissance'])

        # 7 days later: 1 week milestone due
        due_7d = due_milestones(birth, '2026-03-08T10:00:00.000Z')
        anniversaries = [m for m in due_7d if m.type == 'anniversaire']
        self.assertEqual(len(anniversaries), 1)
        self.assertEqual(anniversaries[0].sujet, '1_semaine')
        self.assertEqual(anniversaries[0].texte, '1 week with Cozmo!')

    def test_month_end_birthdays_non_leap_year(self):
        # Born on Jan 31 in non-leap year 2023
        birth = '2023-01-31T12:00:00.000Z'

        # Feb 2023 has 28 days -> 1 month birthday is Feb 28, 2023
        due_feb = due_milestones(birth, '2023-02-28T12:00:00.000Z')
        subjects = [m.sujet for m in due_feb]
        self.assertIn('1_mois', subjects)
        m1 = [m for m in due_feb if m.sujet == '1_mois'][0]
        self.assertEqual(m1.a, '2023-02-28T12:00:00.000Z')

        # Mar 2023 has 31 days -> 2 month birthday is Mar 31, 2023
        due_mar = due_milestones(birth, '2023-03-31T12:00:00.000Z')
        subjects_mar = [m.sujet for m in due_mar]
        self.assertIn('2_mois', subjects_mar)
        m2 = [m for m in due_mar if m.sujet == '2_mois'][0]
        self.assertEqual(m2.a, '2023-03-31T12:00:00.000Z')

    def test_month_end_birthdays_leap_year(self):
        # Born on Jan 31 in leap year 2024
        birth = '2024-01-31T12:00:00.000Z'

        # Feb 2024 has 29 days -> 1 month birthday is Feb 29, 2024
        due_feb = due_milestones(birth, '2024-02-29T12:00:00.000Z')
        m1 = [m for m in due_feb if m.sujet == '1_mois'][0]
        self.assertEqual(m1.a, '2024-02-29T12:00:00.000Z')

    def test_born_on_leap_day(self):
        # Born on Feb 29, 2024 (leap year)
        birth = '2024-02-29T12:00:00.000Z'

        # 1 year birthday in 2025 (non-leap year) -> Feb 28, 2025
        due_1y = due_milestones(birth, '2025-02-28T12:00:00.000Z')
        y1 = [m for m in due_1y if m.sujet == '1_an'][0]
        self.assertEqual(y1.a, '2025-02-28T12:00:00.000Z')
        self.assertEqual(y1.texte, '1 year with Cozmo!')

        # 4 year birthday in 2028 (leap year) -> Feb 29, 2028
        due_4y = due_milestones(birth, '2028-02-29T12:00:00.000Z')
        y4 = [m for m in due_4y if m.sujet == '4_ans'][0]
        self.assertEqual(y4.a, '2028-02-29T12:00:00.000Z')
        self.assertEqual(y4.texte, '4 years with Cozmo!')


class TestIdempotentMilestones(unittest.TestCase):
    def test_idempotence_and_deduplication(self):
        birth = '2026-01-01T00:00:00.000Z'
        now = '2026-02-05T00:00:00.000Z'

        first_run = due_milestones(
            birth,
            now,
            existing_milestones=(),
            current_stage=STADE_ENFANT,
            first_face=True,
            first_cube=True,
            skills=['rouler'],
        )
        self.assertGreater(len(first_run), 0)

        # Second run with first_run passed as existing
        second_run = due_milestones(
            birth,
            now,
            existing_milestones=first_run,
            current_stage=STADE_ENFANT,
            first_face=True,
            first_cube=True,
            skills=['rouler'],
        )
        self.assertEqual(second_run, [])

    def test_idempotence_with_dict_milestones(self):
        birth = '2026-01-01T00:00:00.000Z'
        now = '2026-01-15T00:00:00.000Z'
        existing = [{'a': '2026-01-08T00:00:00.000Z', 'type': 'anniversaire', 'sujet': '1_semaine',
                     'texte': '1 semaine avec Cozmo !'}]

        due = due_milestones(birth, now, existing_milestones=existing)
        # 1_semaine should NOT be in due
        self.assertNotIn('1_semaine', [m.sujet for m in due])


class TestHolidaysMode(unittest.TestCase):
    def test_holidays_freezes_age(self):
        birth = '2026-01-01T00:00:00.000Z'
        departure = '2026-01-11T00:00:00.000Z'  # after 10 days
        now = '2026-03-01T00:00:00.000Z'        # 60 days later

        # Without holiday mode: age is 59 days
        normal_age_days = compute_age_days(birth, now)
        self.assertAlmostEqual(normal_age_days, 59.0)

        # With holiday mode active since departure: age is frozen at 10 days
        frozen_age_days = compute_age_days(birth, now, vacances_depuis=departure)
        self.assertAlmostEqual(frozen_age_days, 10.0)

    def test_holidays_freezes_absence(self):
        last_act = '2026-01-10T23:59:00.000Z'
        departure = '2026-01-11T00:00:00.000Z'
        now = '2026-03-01T00:00:00.000Z'

        # Without holiday mode: absence > 48 days -> intense reunion, slow wake
        res_normal = handle_absence(last_act, now)
        self.assertEqual(res_normal.level, REUNION_LEVEL_INTENSE)
        self.assertTrue(res_normal.slow_wake)

        # With holiday mode: time during holidays does not count
        res_hol = handle_absence(last_act, now, vacances_depuis=departure)
        self.assertEqual(res_hol.level, REUNION_LEVEL_NONE)
        self.assertFalse(res_hol.slow_wake)
        self.assertFalse(res_hol.reset_moods)
        self.assertFalse(res_hol.reset_needs)
        self.assertAlmostEqual(res_hol.joy_scale, 1.0)

    def test_is_on_holidays(self):
        self.assertTrue(is_on_holidays('2026-06-01T00:00:00.000Z'))
        self.assertFalse(is_on_holidays(None))
        self.assertFalse(is_on_holidays(''))


class TestAbsenceLevelsAndGuiltFree(unittest.TestCase):
    def test_absence_none_under_2_days(self):
        last_act = 1000.0
        now = 1000.0 + 1.5 * DAY  # 36 hours
        res = handle_absence(last_act, now)
        self.assertEqual(res.level, REUNION_LEVEL_NONE)
        self.assertFalse(res.slow_wake)
        self.assertEqual(res.joy_scale, 1.0)
        self.assertTrue(res.reset_moods)  # > 24h: moods reset to 0
        self.assertTrue(res.reset_needs)  # > 24h: needs reset to medium
        self.assertTrue(res.temperament_preserved)
        self.assertFalse(res.guilt)

    def test_absence_reunion_between_2_and_7_days(self):
        last_act = 1000.0
        now = 1000.0 + 4.0 * DAY
        res = handle_absence(last_act, now)
        self.assertEqual(res.level, REUNION_LEVEL_RETROUVAILLES)
        self.assertTrue(res.slow_wake)
        self.assertEqual(res.joy_scale, 1.5)
        self.assertTrue(res.temperament_preserved)
        self.assertFalse(res.guilt)

    def test_absence_chaleureux_between_7_and_30_days(self):
        last_act = 1000.0
        now = 1000.0 + 14.0 * DAY
        res = handle_absence(last_act, now)
        self.assertEqual(res.level, REUNION_LEVEL_CHALEUREUX)
        self.assertTrue(res.slow_wake)
        self.assertEqual(res.joy_scale, 2.0)
        self.assertTrue(res.temperament_preserved)
        self.assertFalse(res.guilt)

    def test_absence_intense_beyond_30_days(self):
        last_act = 1000.0
        now = 1000.0 + 45.0 * DAY
        res = handle_absence(last_act, now)
        self.assertEqual(res.level, REUNION_LEVEL_INTENSE)
        self.assertTrue(res.slow_wake)
        self.assertEqual(res.joy_scale, 2.5)
        self.assertTrue(res.temperament_preserved)
        self.assertFalse(res.guilt)

    def test_never_guilt_or_reproach(self):
        # Character principles: no death, no guilt, no punishment
        for days in (0.1, 1.0, 3.0, 10.0, 50.0, 200.0):
            res = handle_absence(1000.0, 1000.0 + days * DAY)
            self.assertFalse(res.guilt)
            self.assertTrue(res.temperament_preserved)
            self.assertNotIn('missed', res.greeting.lower())
            self.assertNotIn('why', res.greeting.lower())
            self.assertNotIn('reproach', res.greeting.lower())


class TestLifeJournal(unittest.TestCase):
    def test_format_life_journal(self):
        milestones = [
            {'a': '2026-01-01T10:00:00.000Z', 'type': 'naissance', 'texte': 'Naissance de Cozmo.'},
            {'a': '2026-01-08T10:00:00.000Z', 'type': 'anniversaire', 'texte': '1 semaine avec Cozmo !'},
            {'a': '2026-01-15T15:00:00.000Z', 'type': 'premier_visage', 'texte': 'Premier visage découvert !'},
        ]
        events = [
            {'a': '2026-01-20T12:00:00.000Z', 'type': 'retrouvailles', 'donnees': {'jours': 3}},
            {'a': '2026-01-25T14:00:00.000Z', 'type': 'personne_connue', 'sujet': 'personne:Léa'},
        ]

        lines = format_life_journal(milestones, events)
        self.assertEqual(len(lines), 5)
        self.assertTrue(lines[0].startswith('[2026-01-01] Naissance de Cozmo.'))
        self.assertTrue(lines[1].startswith('[2026-01-08] 1 semaine avec Cozmo !'))
        self.assertTrue(lines[2].startswith('[2026-01-15] Premier visage découvert !'))
        self.assertTrue(lines[3].startswith('[2026-01-20] Warm reunion'))
        self.assertTrue(lines[4].startswith('[2026-01-25] New person known: Léa.'))

        # Reverse order test
        lines_rev = format_life_journal(milestones, events, reverse=True)
        self.assertEqual(lines_rev[0], lines[-1])

    def test_all_french_text_uses_typographic_apostrophes(self):
        # Check decoded data literals, including f-string fragments, independent
        # of quote delimiters or neighboring characters. English docstrings are
        # excluded; every other string must be safe for French presentation.
        import ast
        import inspect
        from cozmonaute import life

        tree = ast.parse(inspect.getsource(life))
        docstrings = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and node.body:
                first = node.body[0]
                if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                    docstrings.add(id(first.value))
        bad_apostrophes = [(node.lineno, node.value) for node in ast.walk(tree)
                           if isinstance(node, ast.Constant) and isinstance(node.value, str)
                           and id(node) not in docstrings and "'" in node.value]
        self.assertEqual(bad_apostrophes, [])


class TestAdditionalStageRules(unittest.TestCase):
    def test_each_adult_criterion_is_required(self):
        complete = dict(age_days=STAGE_ADULTE_MIN_DAYS, current_stage=STADE_ENFANT,
                        visits=STAGE_ADULTE_MIN_VISITS, games=STAGE_ADULTE_MIN_GAMES,
                        skills=STAGE_ADULTE_MIN_SKILLS)
        for key in ('age_days', 'visits', 'games', 'skills'):
            with self.subTest(missing=key):
                values = dict(complete)
                values[key] -= 1
                result = determine_stage(**values)
                self.assertEqual(result.stage, STADE_ENFANT)
                self.assertTrue(any(result.needs.values()))
        self.assertEqual(determine_stage(**complete).stage, STADE_ADULTE)

    def test_explanation_reports_remaining_skills_for_adult(self):
        result = determine_stage(STAGE_ADULTE_MIN_DAYS, STADE_ENFANT,
                                 visits=STAGE_ADULTE_MIN_VISITS, games=STAGE_ADULTE_MIN_GAMES)
        self.assertEqual(result.needs['skills'], STAGE_ADULTE_MIN_SKILLS)
        self.assertIn(f'{STAGE_ADULTE_MIN_SKILLS} skills', result.explanation)

    def test_memory_snapshot_and_holidays(self):
        life = dict(naissance_a='2026-01-01T00:00:00.000Z', stade=STADE_BEBE, nom='Étoile')
        exp = Experience(STAGE_ADULTE_MIN_VISITS, STAGE_ADULTE_MIN_GAMES, STAGE_ADULTE_MIN_SKILLS)
        before = deepcopy(life)
        self.assertEqual(compute_stage(life, '2026-03-01T00:00:00Z', exp).stage, STADE_ADULTE)
        self.assertEqual(life, before)
        life['vacances_depuis'] = '2026-01-02T00:00:00Z'
        asleep = compute_stage(life, '2026-03-01T00:00:00Z', exp)
        self.assertEqual(asleep.stage, STADE_BEBE)
        self.assertEqual(asleep.needs['visits'], 0)
        self.assertEqual(asleep.needs['games'], 0)
        life['stade'] = STADE_ENFANT
        self.assertEqual(compute_stage(life, '2026-03-01T00:00:00Z').stage, STADE_ENFANT)
        self.assertEqual(compute_stage(None, '2026-03-01T00:00:00Z', exp).stage, STADE_BEBE)

    def test_games_and_tricks_require_both_stage_and_skills(self):
        self.assertNotIn('push', get_unlocked_games(STADE_ENFANT))
        self.assertNotIn('push', get_unlocked_games(STADE_BEBE, ('pousser_cube',)))
        self.assertIn('push', get_unlocked_games(STADE_ENFANT, ('pousser_cube',)))
        self.assertNotIn('carry', get_unlocked_games(STADE_ADULTE))
        self.assertIn('carry', get_unlocked_games(STADE_ADULTE, ('porter_cube',)))
        self.assertNotIn('stack', get_unlocked_tricks(STADE_ADULTE, ('porter_cube',)))
        self.assertIn('stack', get_unlocked_tricks(STADE_ADULTE, ('porter_cube', 'empiler_cubes')))

    def test_vocabulary_grows_with_history_and_caps_names(self):
        self.assertFalse(derive_vocabulary(STADE_BEBE, known_people=('Léa',))['allowed_words'])
        base = derive_vocabulary(STADE_ENFANT)
        learned = derive_vocabulary(STADE_ENFANT, iter([
            {'type': 'premier_cube'}, {'type': 'personne', 'sujet': 'personne:Léa'}]))
        self.assertIn('boîte', learned['allowed_words'])
        self.assertIn('Léa', learned['known_names'])
        self.assertGreater(learned['vocabulary_count'], base['vocabulary_count'])
        capped = derive_vocabulary(STADE_ENFANT, known_people=[f'Ami {i}' for i in range(100)])
        self.assertLessEqual(capped['vocabulary_count'], capped['max_vocabulary'])
        self.assertFalse(capped['can_speak_sentences'])
        self.assertTrue(derive_vocabulary(STADE_ADULTE)['can_speak_sentences'])


class TestClockBoundaries(unittest.TestCase):
    def test_utc_timestamp_normalization(self):
        expected = datetime(2026, 1, 1, tzinfo=timezone.utc)
        for value in ('2026-01-01T00:00:00', '2026-01-01T00:00:00Z',
                      '2026-01-01T02:00:00+02:00', datetime(2026, 1, 1)):
            with self.subTest(value=value):
                self.assertEqual(to_datetime(value), expected)
                self.assertEqual(format_iso(value), '2026-01-01T00:00:00.000Z')
        self.assertEqual(compute_age(expected, expected.timestamp() - 1), 0)

    def test_local_timezone_is_preserved_for_day_phase(self):
        local = datetime(2026, 6, 1, 8, tzinfo=timezone(timedelta(hours=2)))
        self.assertEqual(compute_day_phase(local).phase, PHASE_MATIN)
        self.assertEqual(compute_day_phase(local.astimezone(timezone.utc)).phase, PHASE_NUIT)

    def test_phase_boundaries(self):
        for clock, expected in (('06:59:59', PHASE_NUIT), ('07:00', PHASE_MATIN),
                                ('10:00', PHASE_JOURNEE), ('20:00', PHASE_SOIREE),
                                ('22:00', PHASE_NUIT), ('00:00', PHASE_NUIT)):
            with self.subTest(clock=clock):
                self.assertEqual(compute_day_phase(clock).phase, expected)
        self.assertEqual(compute_day_phase('00:00', '00:00').phase, PHASE_NUIT)
        self.assertEqual(compute_day_phase('22:00', '00:00').phase, PHASE_SOIREE)
        self.assertEqual(compute_day_phase('00:00', '02:00').phase, PHASE_SOIREE)
        self.assertEqual(compute_day_phase('02:00', '02:00').phase, PHASE_NUIT)
        self.assertEqual(compute_day_phase('17:00', '17:00').phase, PHASE_JOURNEE)

    def test_invalid_bedtimes_fall_back_without_error(self):
        for value in ('24:00', '22:60', '-1:00', 'nan', 'abc', float('inf')):
            with self.subTest(value=value):
                self.assertFalse(is_valid_bedtime(value))
                self.assertEqual(compute_day_phase('12:00', value).phase, PHASE_JOURNEE)
                self.assertEqual(clamp_bedtime_hour(value), 22.0)
        self.assertFalse(is_valid_bedtime('17:00'))


class TestAdditionalMilestoneRules(unittest.TestCase):
    def test_birth_firsts_people_skills_and_renaming_are_idempotent(self):
        args = dict(naissance_a='2026-01-01T00:00:00Z', now='2026-01-01T12:00:00Z',
                    first_face=True, first_cube=True, skills=('rouler', 'rouler'),
                    known_people=('personne:Léa', 'Léa'))
        first = due_milestones(**args)
        self.assertEqual([m.type for m in first],
                         ['naissance', 'premier_visage', 'premier_cube', 'competence', 'personne'])
        records = [m.to_dict() for m in first]
        for m in records:
            m['texte'] = 'Ancien texte.'
        before = deepcopy(records)
        self.assertEqual(due_milestones(**args, existing_milestones=records, name='Étoile'), [])
        self.assertEqual(records, before)
        self.assertEqual(due_milestones(None, args['now']), [])
        self.assertEqual(due_milestones(args['now'], args['naissance_a'], first_face=True), [])

    def test_only_observed_stage_is_recorded_at_its_real_date(self):
        due = due_milestones('2026-01-01T00:00:00Z', '2026-03-01T00:00:00Z',
                             current_stage=STADE_ADULTE, stade_depuis='2026-02-15T12:00:00Z')
        stages = [m for m in due if m.type == 'stade']
        self.assertEqual(len(stages), 1)
        self.assertEqual(stages[0].sujet, STADE_ADULTE)
        self.assertEqual(stages[0].a, '2026-02-15T12:00:00.000Z')
        self.assertEqual(due, sorted(due, key=lambda m: m.a))

    def test_anniversary_not_early_and_annual_not_duplicated(self):
        birth = '2024-01-31T12:00:00Z'
        before = due_milestones(birth, '2024-02-29T11:59:59Z')
        self.assertNotIn('1_mois', [m.sujet for m in before])
        annual = due_milestones(birth, '2025-01-31T12:00:00Z')
        subjects = [m.sujet for m in annual]
        self.assertIn('1_an', subjects)
        self.assertNotIn('12_mois', subjects)
        self.assertEqual(due_milestones(birth, '2025-01-31T12:00:00Z', annual), [])

    def test_holiday_anniversaries_remain_frozen_then_resume(self):
        birth = '2026-01-01T00:00:00Z'
        start = '2026-01-04T00:00:00Z'
        end = '2026-01-14T00:00:00Z'
        asleep = due_milestones(birth, end, vacances_depuis=start,
                                current_stage=STADE_ENFANT, first_face=True)
        self.assertEqual([m.type for m in asleep], ['naissance'])
        returned = due_milestones(birth, '2026-01-18T00:00:00Z',
                                  vacances_depuis=start, vacances_jusqu_a=end)
        week = next(m for m in returned if m.sujet == '1_semaine')
        self.assertEqual(week.a, '2026-01-18T00:00:00.000Z')


class TestAdditionalAbsenceAndHolidayRules(unittest.TestCase):
    def test_strict_two_day_and_neutralization_boundaries(self):
        self.assertEqual(handle_absence(0, ABSENCE_REUNION_DAYS * DAY).level, REUNION_LEVEL_NONE)
        self.assertEqual(handle_absence(0, ABSENCE_REUNION_DAYS * DAY + 1).level,
                         REUNION_LEVEL_RETROUVAILLES)
        self.assertFalse(handle_absence(0, ABSENCE_NEUTRAL_HOURS * HOUR).reset_moods)
        self.assertTrue(handle_absence(0, ABSENCE_NEUTRAL_HOURS * HOUR + 1).reset_needs)
        self.assertEqual(handle_absence(0, ABSENCE_WARM_DAYS * DAY).level, REUNION_LEVEL_CHALEUREUX)
        self.assertEqual(handle_absence(0, ABSENCE_INTENSE_DAYS * DAY).level, REUNION_LEVEL_INTENSE)
        self.assertEqual(handle_absence(None, 100).level, REUNION_LEVEL_NONE)
        self.assertEqual(handle_absence(100, 0).absence_days, 0)

    def test_holiday_preserves_states_even_after_prior_long_absence(self):
        result = handle_absence(0, 100 * DAY, vacances_depuis=3 * DAY)
        self.assertFalse(result.reset_moods)
        self.assertFalse(result.reset_needs)
        self.assertTrue(result.temperament_preserved)
        self.assertFalse(result.guilt)
        # At the return instant, restore the exact saved state too.
        result = handle_absence(0, 100 * DAY, 3 * DAY, 100 * DAY)
        self.assertFalse(result.reset_moods)

    def test_overlap_for_needs_and_absence_after_return(self):
        # A completed holiday is [day 10, day 20]; now is day 25.
        for last, elapsed in ((0, 15), (10, 5), (15, 5), (20, 5), (22, 3), (30, 0)):
            with self.subTest(last=last):
                args = (last * DAY, 25 * DAY, 10 * DAY, 20 * DAY)
                self.assertEqual(effective_absence_duration(*args), elapsed * DAY)
                self.assertEqual(effective_needs_duration(*args), elapsed * DAY)
                self.assertEqual(compute_age(*args), elapsed * DAY)

    def test_zero_future_and_invalid_holiday_intervals(self):
        self.assertTrue(is_on_holidays(0))
        self.assertEqual(compute_age(0, 10 * DAY, vacances_depuis=0), 0)
        self.assertEqual(effective_needs_duration(0, DAY, 2 * DAY), DAY)
        self.assertEqual(effective_needs_duration(0, 3 * DAY, 2 * DAY, DAY), 3 * DAY)
        self.assertEqual(effective_time_with_holidays(3 * DAY, 2 * DAY, DAY), 3 * DAY)
        self.assertEqual(effective_needs_duration(None, DAY), 0)


class TestAdditionalJournalRules(unittest.TestCase):
    def test_optional_fields_and_reunions_on_different_days(self):
        events = [{'a': '2026-01-03T10:00:00Z', 'type': 'retrouvailles'},
                  {'a': '2026-01-02T10:00:00Z', 'type': 'retrouvailles'},
                  {'a': '2026-01-02T11:00:00Z', 'type': 'retrouvailles'},
                  {'a': '2026-01-04T10:00:00Z', 'type': 'cube_perdu'}]
        before = deepcopy(events)
        lines = format_life_journal(events=events)
        self.assertEqual(len(lines), 3)
        self.assertIn('2026-01-02', lines[0])
        self.assertIn('2026-01-03', lines[1])
        self.assertEqual(format_life_journal(events=events, now='2026-01-02T12:00:00Z'), lines[:1])
        self.assertEqual(events, before)

    def test_equivalent_events_and_milestones_are_not_duplicated(self):
        milestones = [Milestone('personne', 'Nouvelle personne connue : Léa.',
                                 'personne:Léa', '2026-01-01T10:00:00Z'),
                      Milestone('competence', 'Nouvelle compétence acquise : rouler.',
                                 'rouler', '2026-01-02T10:00:00Z')]
        events = [{'a': '2026-01-01T11:00:00Z', 'type': 'personne_connue', 'sujet': 'Léa'},
                  {'a': '2026-01-02T11:00:00Z', 'type': 'competence', 'sujet': 'rouler', 'donnees': None},
                  {'a': '2026-01-03T11:00:00Z', 'type': 'stade', 'sujet': STADE_ENFANT}]
        lines = format_life_journal(milestones, events)
        self.assertEqual(len(lines), 3)
        self.assertIn('child stage', lines[-1])

    def test_legacy_milestones_without_subject_keep_distinct_entries(self):
        milestones = [dict(type='anniversaire', texte='1 mois avec Cozmo !', a='2026-02-01T00:00:00Z'),
                      dict(type='anniversaire', texte='2 mois avec Cozmo !', a='2026-03-01T00:00:00Z')]
        self.assertEqual(len(format_life_journal(milestones)), 2)
        due = due_milestones('2026-01-01T00:00:00Z', '2026-03-01T00:00:00Z', milestones)
        self.assertFalse(any(m.sujet in ('1_mois', '2_mois') for m in due))

    def test_journal_orders_instants_across_offsets(self):
        milestones = [Milestone('premier_cube', 'Premier cube.', a='2026-01-02T00:30:00+02:00'),
                      Milestone('premier_visage', 'Premier visage.', a='2026-01-01T23:00:00Z')]
        lines = format_life_journal(milestones)
        self.assertIn('Premier cube', lines[0])
        self.assertIn('[2026-01-01]', lines[0])
        self.assertEqual(format_life_journal(), [])


class TestReviewedBedtimeRules(unittest.TestCase):
    def test_reviewed_bedtimes_and_fallback(self):
        for bedtime in ('07:30', '09:00', '12:00'):
            with self.subTest(bedtime=bedtime):
                self.assertFalse(is_valid_bedtime(bedtime))
                self.assertEqual(clamp_bedtime_hour(bedtime), 22.0)
                for clock in ('00:00', '07:00', '12:00', '20:00', '22:00'):
                    self.assertEqual(compute_day_phase(clock, bedtime),
                                     compute_day_phase(clock, DEFAULT_BEDTIME))
        for bedtime in ('23:00', '01:30'):
            self.assertTrue(is_valid_bedtime(bedtime))
        for clock, bedtime, phase in (
            ('20:59', '23:00', PHASE_JOURNEE), ('21:00', '23:00', PHASE_SOIREE),
            ('22:59', '23:00', PHASE_SOIREE), ('23:00', '23:00', PHASE_NUIT),
            ('23:29', '01:30', PHASE_JOURNEE), ('23:30', '01:30', PHASE_SOIREE),
            ('00:00', '01:30', PHASE_SOIREE), ('01:29', '01:30', PHASE_SOIREE),
            ('01:30', '01:30', PHASE_NUIT), ('07:00', '01:30', PHASE_MATIN),
        ):
            with self.subTest(clock=clock, bedtime=bedtime):
                self.assertEqual(compute_day_phase(clock, bedtime).phase, phase)

    def test_daytime_never_requests_night_sleep_for_any_clock_setting(self):
        # Exercise every minute of the bedtime clock, including invalid settings.
        for minute in range(24 * 60):
            bedtime = minute / 60
            for clock in (10, 12, 18, 18 + 59 / 60):
                phase = compute_day_phase(clock, bedtime)
                self.assertNotEqual(phase.phase, PHASE_NUIT, (clock, bedtime))
                self.assertFalse(phase.wants_charger_sleep, (clock, bedtime))
                self.assertFalse(phase.quiet_reactions, (clock, bedtime))
        self.assertTrue(is_valid_bedtime(MIN_BEDTIME_HOUR))
        self.assertTrue(is_valid_bedtime(MAX_BEDTIME_HOUR))
        self.assertFalse(is_valid_bedtime(MIN_BEDTIME_HOUR - 1 / 60))
        self.assertFalse(is_valid_bedtime(MAX_BEDTIME_HOUR + 1 / 60))


class TestCumulativeHolidayContract(unittest.TestCase):
    def test_past_and_current_holidays_are_both_excluded(self):
        for now in (40 * DAY, 70 * DAY):
            kwargs = dict(vacances_depuis=30 * DAY, vacances_cumul_s=10 * DAY)
            self.assertEqual(compute_age(0, now, **kwargs), 20 * DAY)
            self.assertEqual(compute_age_days(0, now, **kwargs), 20)
            self.assertEqual(effective_time_with_holidays(now, **kwargs), 20 * DAY)
            self.assertEqual(effective_absence_duration(0, now, **kwargs), 20 * DAY)
            self.assertEqual(effective_needs_duration(0, now, **kwargs), 20 * DAY)
            self.assertEqual(handle_absence(0, now, **kwargs).absence_days, 20)
        self.assertEqual(compute_age(0, 40 * DAY, vacances_cumul_s=10 * DAY), 30 * DAY)
        self.assertEqual(handle_absence(0, 40 * DAY, vacances_cumul_s=39 * DAY).level,
                         REUNION_LEVEL_NONE)
        self.assertEqual(compute_age(0, DAY, vacances_cumul_s=2 * DAY), 0)

    def test_end_holidays_returns_persistable_fields_and_resumes_time(self):
        life = dict(naissance_a=0, stade=STADE_BEBE, vacances_depuis=30 * DAY,
                    vacances_cumul_s=10 * DAY)
        before = deepcopy(life)
        fields = end_holidays(life, 40 * DAY)
        self.assertEqual(fields, {'vacances_depuis': None, 'vacances_cumul_s': 20 * DAY})
        self.assertEqual(life, before)
        frozen = compute_stage(life, 40 * DAY)
        life.update(fields)
        self.assertEqual(end_holidays(life, 50 * DAY), fields)
        self.assertEqual(compute_stage(life, 40 * DAY).age_days, frozen.age_days)
        self.assertEqual(compute_stage(life, 41 * DAY).age_days, frozen.age_days + 1)
        self.assertEqual(compute_age(0, 40 * DAY, **fields), 20 * DAY)
        self.assertEqual(effective_absence_duration(0, 40 * DAY, **fields), 20 * DAY)
        self.assertEqual(effective_absence_duration(0, 41 * DAY, **fields), 21 * DAY)
        self.assertEqual(effective_needs_duration(0, 41 * DAY, **fields), 21 * DAY)

    def test_end_holidays_handles_zero_unset_and_future_start(self):
        self.assertEqual(end_holidays({'vacances_depuis': 0}, 3 * DAY),
                         {'vacances_depuis': None, 'vacances_cumul_s': 3 * DAY})
        for start in (None, '', 10 * DAY):
            life = {'vacances_depuis': start, 'vacances_cumul_s': DAY}
            self.assertEqual(end_holidays(life, 5 * DAY),
                             {'vacances_depuis': None, 'vacances_cumul_s': DAY})

    def test_later_reference_uses_counter_increase(self):
        # Ten holiday days precede the last activity on day 25. Five more days
        # occur before day 40, so only the counter increase (15 - 10) is excluded.
        self.assertEqual(effective_absence_duration(25 * DAY, 40 * DAY,
                                                  vacances_cumul_s=(15 - 10) * DAY), 10 * DAY)
        self.assertEqual(effective_needs_duration(25 * DAY, 40 * DAY,
                                                vacances_cumul_s=(15 - 10) * DAY), 10 * DAY)

    def test_completed_holidays_delay_anniversaries_and_stage_progression(self):
        birth = '2026-01-01T00:00:00Z'
        before = due_milestones(birth, '2026-01-17T23:59:59Z', vacances_cumul_s=10 * DAY)
        self.assertNotIn('1_semaine', [m.sujet for m in before])
        due = due_milestones(birth, '2026-01-18T00:00:00Z', vacances_cumul_s=10 * DAY)
        week = next(m for m in due if m.sujet == '1_semaine')
        self.assertEqual(week.a, '2026-01-18T00:00:00.000Z')
        self.assertEqual(due_milestones(birth, '2026-01-18T00:00:00Z', due,
                                        vacances_cumul_s=10 * DAY), [])
        life = dict(naissance_a=0, stade=STADE_ENFANT, vacances_cumul_s=10 * DAY)
        exp = Experience(STAGE_ADULTE_MIN_VISITS, STAGE_ADULTE_MIN_GAMES, STAGE_ADULTE_MIN_SKILLS)
        self.assertEqual(compute_stage(life, 35 * DAY, exp).stage, STADE_ENFANT)
        self.assertEqual(compute_stage(life, 40 * DAY, exp).stage, STADE_ADULTE)
        self.assertEqual(compute_stage(life, 35 * DAY, exp, vacances_cumul_s=0).stage,
                         STADE_ADULTE)


class TestReviewedJournalIdentity(unittest.TestCase):
    def test_unknown_notable_events_use_generic_text(self):
        events = [dict(type='jeu_remarquable', sujet='cube', a='2026-01-02T10:00:00Z')]
        self.assertEqual(format_life_journal(events=events),
                         ['[2026-01-02] Notable event: jeu_remarquable.'])

    def test_renamed_legacy_anniversaries_are_not_repeated(self):
        existing = [dict(type='anniversaire', a='2026-02-01T00:00:00Z',
                         texte='1 mois avec Cozmo !')]
        due = due_milestones('2026-01-01T00:00:00Z', '2026-02-01T00:00:00Z',
                             existing, name='Étoile')
        self.assertNotIn('1_mois', [m.sujet for m in due])
        renamed = dict(existing[0], texte='1 mois avec Étoile !')
        self.assertEqual(len(format_life_journal(existing + [renamed])), 1)

    def test_journal_identity_includes_subject_and_date_not_wording(self):
        entries = [dict(type='anniversaire', sujet='1_mois', a='2026-02-01T00:00:00Z',
                        texte='1 mois avec Cozmo !')]
        entries.append(dict(entries[0], texte='1 mois avec Étoile !'))
        entries.append(dict(entries[0], a='2026-02-02T00:00:00Z'))
        entries.append(dict(entries[0], sujet='autre'))
        self.assertEqual(len(format_life_journal(entries)), 3)


class LifeLanguageTests(unittest.TestCase):
    def test_age_and_stage_requirements_switch_to_french(self):
        from cozmonaute import i18n
        self.addCleanup(i18n.set_language, 'en')
        i18n.set_language('en')
        self.assertEqual(format_age(2 * DAY), '2 days')
        i18n.set_language('fr')
        self.assertEqual(format_age(1800), 'moins d’une heure')
        self.assertEqual(format_age(3600), '1 heure')
        self.assertEqual(format_age(2 * DAY), '2 jours')
        self.assertEqual(determine_stage(0).explanation,
                         'Pour devenir un enfant, il lui manque 3 jours d’âge, 3 visites et 2 parties de jeu.')


if __name__ == '__main__':
    unittest.main()
