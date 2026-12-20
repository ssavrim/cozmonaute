"""Needs events, persistence, praise, maintenance and optional refusals."""
import time
import unittest
from unittest.mock import patch

from cozmonaute import i18n
from support.life_session import SessionFixture


class NeedsWiringTests(SessionFixture, unittest.TestCase):
    def test_activity_budget_tolerates_submicrosecond_clock_roundoff_without_double_credit(self):
        self.born()
        now = time.monotonic()
        self.s.client.robot_status = 0
        self.s.needs_activity_intervals.clear()
        self.s.needs_activity_intervals.append((now - self.s.NEEDS_ACTIVITY_PERIOD, now - 1e-8))
        self.s.needs_was_active = False
        self.s._needs_tick(now)
        self.s._needs_tick(now + .1)
        self.assertEqual(sum(event == 'activite_longue' for _, event in self.s.besoins.recent), 1)

    def test_care_methods_require_open_memory_without_changing_needs(self):
        self.s._disconnect_now()
        before = self.s.besoins.values()
        for method in (self.s.praise, self.s.declare_maintenance):
            with self.subTest(method=method.__name__), self.assertRaisesRegex(ValueError, 'Connect Cozmo'):
                method()
        self.assertEqual(self.s.besoins.values(), before)

    def test_cube_play_with_a_person_counts_as_shared_even_if_they_leave(self):
        self.born(days=4)
        s, now = self.s, time.monotonic()
        for _ in range(3):
            s.memoire.record('visage_vu')
        s.brain.start(now)
        s.cube_seen = {'at': now, 'distance': 100, 'xy': (100, 0)}
        for _ in range(2):
            s.faces, s.face_time = [(0, 0, 100, 100)], now
            s._start_cube_play(s.client, now, game='tap', autonomous=True)
            s.faces, s.face_time = [], 0
            with patch.object(s.cube_play, 'step', return_value=[('done', i18n._('Cube play finished'))]):
                s._cube_play_tick(now)
        s.memoire.flush()
        self.assertEqual(s.memoire.count('jeu_fini'), 2)
        self.assertEqual(s.memoire.count('jeu_solo'), 0)
        self.assertEqual(s.status()['vie']['stade'], 'enfant')

    def test_moods_needs_temperament_and_whim_budget_round_trip_together(self):
        self.born()
        self.s.memory_opening = True
        self.s._save_moods(force=True)
        self.s.memoire.flush()
        self.assertEqual(self.s.memoire.load_states(), {})
        self.s.memory_opening = False
        self.s._mood_event('jeu_gagne')
        self.s._mood_event('touche')
        self.s.besoins.needs['repos'] = .1
        whim = self.s.besoins.whim('play_cube')
        self.assertTrue(whim.refused)
        needs = self.s.besoins.values()
        traits = self.s.besoins.traits()
        self.reconnect()
        self.assertAlmostEqual(self.s.humeurs.values()['envie_de_jouer'], .3, places=2)
        for name, value in needs.items():
            self.assertAlmostEqual(self.s.besoins.values()[name], value, places=3)
        self.assertEqual(self.s.besoins.traits(), traits)
        self.assertIsNone(self.s.besoins.whim('play_cube'), 'the persisted whim budget still applies')
        states = self.s.memoire.load_states()
        self.assertIn('confiance', states)
        self.assertIn('besoin_entretien', states)

    def test_rest_play_activity_care_and_praise_follow_real_session_events(self):
        self.born()
        needs = self.s.besoins
        needs.needs.update(repos=.4, jeu=.1, entretien=.2)
        self.s.client.robot_status = 0x1000 | 0x2000
        now = time.monotonic()
        self.s._needs_tick(now)
        self.s._needs_tick(now + self.s.NEEDS_REST_PERIOD)
        self.assertGreater(needs.values()['repos'], .7)
        self.assertIn('charger', self.s.status()['besoins']['repos']['cause'])
        self.s._mood_event('jeu_gagne')
        self.assertGreater(needs.values()['jeu'], .3)
        self.s.declare_maintenance('nettoyage')
        self.assertGreater(needs.values()['entretien'], .5)
        self.s.praise()
        self.assertGreater(needs.activity_preference('play_cube'), 0)
        self.assertGreater(self.s.humeurs.values()['confiance'] + needs.confidence(), .2)
        self.s.client.robot_status = 0
        self.s._needs_tick(now + 301)
        before = needs.values()['repos']
        # Twenty short explorations, separated by idle gaps, still tire Cozmo.
        for offset in range(20):
            start = now + 302 + offset * 120
            self.s.searching = True
            self.s._needs_tick(start)
            self.s.searching = False
            self.s._needs_tick(start + 60)
        self.assertLess(needs.values()['repos'], before - .2)
        self.assertEqual(sum(event == 'activite_longue' for _, event in needs.recent), 1)

    def test_old_activity_expires_from_the_sliding_window_and_holidays_do_not_accumulate(self):
        self.born()
        s, now = self.s, time.monotonic()
        for offset in (0, s.NEEDS_ACTIVITY_WINDOW + 1):
            s.searching = True
            s._needs_tick(now + offset)
            s.searching = False
            s._needs_tick(now + offset + s.NEEDS_ACTIVITY_PERIOD / 2)
        self.assertFalse(any(event == 'activite_longue' for _, event in s.besoins.recent))
        s.start_holidays()
        s.searching = True
        s._needs_tick(now + 2 * s.NEEDS_ACTIVITY_WINDOW)
        s._needs_tick(now + 3 * s.NEEDS_ACTIVITY_WINDOW)
        self.assertEqual(list(s.needs_activity_intervals), [])

    def test_stop_clears_a_pending_home_and_wins_over_the_companion(self):
        self.born(stage='enfant')
        s = self.s
        now = time.monotonic()
        s.brain.start(now)
        s.pending_home = (s.client, now + 1, False, s.brain_generation)
        s.command('stop', {})
        self.assertIsNone(s.pending_home)
        self.assertFalse(s.brain.enabled)
        self.assertIn(('stop',), s.client.commands)

    def test_stage_excludes_locked_games_and_adults_keep_the_entire_catalogue(self):
        self.born()
        now = time.monotonic()
        self.s.brain.start(now)
        self.s.cube_seen = {'at': now, 'distance': 100, 'xy': (100, 0)}
        with patch.object(self.s.variant_chooser, 'choose', return_value='tap') as choose:
            self.s._start_cube_play(self.s.client, now, autonomous=True)
            weights = choose.call_args.args[1]
            self.assertEqual(set(weights), {'inspect', 'tap'})
            self.s._stop_cube_play(i18n._('Finished'))
        import random
        for seed in range(100):
            self.s.variant_chooser.rng = random.Random(seed)
            self.s._start_cube_play(self.s.client, now, autonomous=True)
            self.assertIn(self.s.cube_play.game, ('inspect', 'tap'))
            self.s._stop_cube_play(i18n._('Finished'))
        # Explicit commands remain available even for a baby.
        for game in ('carry', 'roll', 'push'):
            self.s.command('cube_play', {'game': game})
            self.assertEqual(self.s.cube_play.game, game)
            self.s._stop_cube_play(i18n._('Finished'))
        self.born(days=40, stage='adulte')
        for game in ('push', 'carry', 'roll'):
            with patch.object(self.s.variant_chooser, 'choose', return_value=game) as choose:
                self.s._start_cube_play(self.s.client, now, autonomous=True)
                self.assertEqual(self.s.cube_play.game, game)
                self.assertTrue(all(weight == 1 for weight in choose.call_args.args[1].values()))
                self.assertNotIn('feu_vert', choose.call_args.args[1])
                self.s._stop_cube_play(i18n._('Finished'))
        for game in ('carry', 'roll', 'push'):
            self.s.command('cube_play', {'game': game})
            self.assertEqual(self.s.cube_play.game, game)
            self.s._stop_cube_play(i18n._('Finished'))

    def test_explicit_rest_return_has_no_low_battery_side_effects_or_journal_claim(self):
        self.born()
        s, now = self.s, time.monotonic()
        s.brain.start(now)
        s._track_charge_time(True, now - 600, charging=True)
        s._track_charge_time(False, now - 100)
        s._track_charge_time(False, now - 98)
        with patch.object(s, '_begin_home') as begin:
            s._go_home(s.client, now, keep_companion=True, purpose='rest')
            self.assertFalse(s.weak_return_pending)
            self.assertIsNone(s.departure['low_return'])
            self.assertIsNotNone(s.pending_home)
            s.state_at = now + .6
            s._intention_tick(now + .6)
            begin.assert_called_once()
        data = s._return_data(now + 1)
        self.assertNotIn('batterie_faible', data)
        self.assertEqual(data['motif'], 'repos')
        messages = [entry['message'] for entry in s.event_journal.records()]
        self.assertTrue(any('going back to rest' in message for message in messages), messages)
        self.assertFalse(any('Low battery' in message for message in messages))

    def test_completed_games_count_once_and_aborted_starts_do_not_count(self):
        self.born()
        s, now = self.s, time.monotonic()
        s.brain.start(now)
        s.cube_seen = {'at': now, 'distance': 100, 'xy': (100, 0)}
        s.besoins.needs['jeu'] = .1
        failures = (i18n._('Cube out of reach'), i18n._('Cube lost from view'), i18n._('Edge detected near the cube'),
                    i18n._('Cube play interrupted'), i18n._('Cube pickup took too long'))
        with patch.object(s, '_play_companion_clip'):
            for reason in failures:
                with self.subTest(reason=reason):
                    s._start_cube_play(s.client, now, game='inspect')
                    with patch.object(s.cube_play, 'step', return_value=[('done', reason)]):
                        s._cube_play_tick(now)
                    self.assertEqual(s.memoire.count('jeu_fini'), 0)
                    self.assertAlmostEqual(s.besoins.values()['jeu'], .1)
            s.besoins.needs['jeu'] = .1
            s._start_cube_play(s.client, now, game='inspect')
            with patch.object(s.cube_play, 'step', return_value=[('react', 'cube_win')]), \
                    patch('cozmonaute.robot.threading.Thread'):
                s._cube_play_tick(now)
            self.assertEqual(s.besoins.values()['jeu'], .1)
            with patch.object(s.cube_play, 'step', return_value=[('done', i18n._('Cube play finished'))]):
                s._cube_play_tick(now)
            s.memoire.flush()
            self.assertEqual(s.memoire.count('jeu_solo'), 1)
            self.assertAlmostEqual(s.besoins.values()['jeu'], .35)
            s._cube_play_tick(now)
            self.assertEqual(s.memoire.count('jeu_solo'), 1)

    def test_solo_lost_games_satisfy_play_without_growth(self):
        self.born(days=4)
        s, now = self.s, time.monotonic()
        for _ in range(3):
            s.memoire.record('visage_vu')
        s.brain.start(now)
        s.face_time = now  # A recent detection frame without any face is still solo.
        s.cube_seen = {'at': now, 'distance': 100, 'xy': (100, 0)}
        for game in ('tap', 'carry'):
            with self.subTest(game=game):
                s.besoins.needs['jeu'] = .1
                s._start_cube_play(s.client, now, game=game)
                with patch.object(s.cube_play, 'step', return_value=[('react', 'cube_sad'), ('done', i18n._('Cube play finished'))]), \
                        patch('cozmonaute.robot.threading.Thread'):
                    s._cube_play_tick(now)
                s.memoire.flush()
                self.assertAlmostEqual(s.besoins.values()['jeu'], .3)
        self.assertEqual(s.memoire.count('jeu_solo'), 2)
        s._life_tick(force=True)
        self.assertEqual(s.memoire.count('jeu_fini'), 0)
        self.assertEqual(s.status()['vie']['stade'], 'bebe')

    def test_low_maintenance_is_recorded_and_never_blocks_the_companion(self):
        self.born(stage='adulte')
        s, now = self.s, time.monotonic()
        s.brain.start(now)
        s.besoins.needs['entretien'] = 0
        s.state_at = now
        s._brain_tick(now)
        self.assertTrue(s.brain.enabled)
        s.declare_maintenance('nettoyage')
        self.assertGreater(s.besoins.values()['entretien'], 0)

    def test_real_tap_timeout_and_failed_pickup_finish_as_played_losses(self):
        self.born(stage='adulte')
        s, now = self.s, time.monotonic()
        s.brain.start(now)
        s.cube_seen = {'at': now, 'distance': 100, 'xy': (100, 0)}
        for game, phase in (('tap', 'tap_wait'), ('carry', 'pickup')):
            with self.subTest(game=game), patch.object(s, '_companion_react') as react, \
                    patch.object(s, '_start_put_down'):
                s.besoins.needs['jeu'] = .1
                s._start_cube_play(s.client, now, game=game)
                play = s.cube_play
                play.phase, play.phase_started = phase, now
                if game == 'carry':
                    s.cube_play_pickup_at = now
                    s.fw_dock_result = {'at': now + 1, 'success': False}
                finished_wait = now + play.TAP_WAIT_S + 1
                s.state_at = finished_wait
                s._cube_play_tick(finished_wait)
                self.assertEqual(play.phase, 'celebrate')
                self.assertEqual(react.call_args.args[0], 'cube_sad')
                self.assertEqual(s.besoins.values()['jeu'], .1)
                # Finish the reaction and the normal backup through the actual game state machine.
                for elapsed in (2, 6):
                    s.state_at = finished_wait + elapsed
                    s._cube_play_tick(s.state_at)
                self.assertIsNone(s.cube_play)
                self.assertAlmostEqual(s.besoins.values()['jeu'], .3)
        s.memoire.flush()
        self.assertEqual(s.memoire.count('jeu_solo'), 2)

    def test_resisting_cube_and_pickup_timeout_after_an_attempt_count_as_losses(self):
        self.born(stage='adulte')
        s, now = self.s, time.monotonic()
        s.brain.start(now)
        s.cube_seen = {'at': now, 'distance': 100, 'xy': (100, 0)}
        for game, reason in (('push', i18n._("The cube isn't moving")), ('carry', i18n._('Cube pickup took too long'))):
            with self.subTest(game=game):
                s.besoins.needs['jeu'] = .1
                s._start_cube_play(s.client, now, game=game)
                s.cube_play_pickup_attempted = game == 'carry'
                with patch.object(s.cube_play, 'step', return_value=[('done', reason)]):
                    s._cube_play_tick(now)
                self.assertAlmostEqual(s.besoins.values()['jeu'], .3)
        s.memoire.flush()
        self.assertEqual(s.memoire.count('jeu_solo'), 2)

    def test_cube_completion_reasons_keep_their_effect_in_both_languages(self):
        self.addCleanup(i18n.set_language, 'en')
        self.born(stage='adulte')
        s, now = self.s, time.monotonic()
        s.brain.start(now)
        s.cube_seen = {'at': now, 'distance': 100, 'xy': (100, 0)}
        cases = [('tap', 'Cube play finished'), ('push', "The cube isn't moving"),
                 ('carry', 'Cube pickup took too long')]
        for code in ('en', 'fr'):
            i18n.set_language(code)
            for game, reason in cases:
                with self.subTest(language=code, reason=reason):
                    s.besoins.needs['jeu'] = .1
                    before = s.memoire.count('jeu_solo')
                    s._start_cube_play(s.client, now, game=game)
                    s.cube_play_pickup_attempted = game == 'carry'
                    with patch.object(s.cube_play, 'step', return_value=[('done', i18n._(reason))]):
                        s._cube_play_tick(now)
                    s.memoire.flush()
                    self.assertIsNone(s.cube_play)
                    self.assertAlmostEqual(s.besoins.values()['jeu'], .3)
                    self.assertEqual(s.memoire.count('jeu_solo'), before + 1)
                    self.assertEqual(s.event_journal.records()[-1]['message'], i18n._(reason))

    def test_pickup_that_cannot_start_is_aborted_without_play_credit(self):
        self.born(stage='adulte')
        s, now = self.s, time.monotonic()
        s.brain.start(now)
        s.cube_seen = {'at': now, 'distance': 100, 'xy': (100, 0)}
        s.besoins.needs['jeu'] = .1
        s._start_cube_play(s.client, now, game='carry')
        with patch.object(s.cube_play, 'step', return_value=[('pickup',)]), \
                patch.object(s, '_start_fw_dock', side_effect=ValueError('Catalogue indisponible')):
            s._cube_play_tick(now)
        self.assertIsNone(s.cube_play)
        self.assertEqual(s.besoins.values()['jeu'], .1)
        s.memoire.flush()
        self.assertEqual(s.memoire.count('jeu_fini'), 0)
