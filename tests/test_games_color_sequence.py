import json
import random
import unittest

from cozmonaute.games import CacheCacheGame, ReveilleMoiGame, SuiteCouleursGame
from cozmonaute.games.color_sequence import (
    COLORS, LEVELS, SHOW_SECONDS, GAP_SECONDS, CHOICE_SECONDS,
)


class SuiteCouleursTests(unittest.TestCase):
    def game(self, stage='bebe', seed=10):
        game = SuiteCouleursGame(random.Random(seed))
        game.start(7, 10, stage)
        return game

    def input_phase(self, game):
        while game.state in ('showing', 'gap'):
            game.drain_actions()
            game.tick(game.deadline)
        self.assertEqual(game.state, 'input')
        return game.deadline - CHOICE_SECONDS

    def reproduce(self, game):
        now = self.input_phase(game)
        for index, color in enumerate(game.sequence):
            if index:
                now = game.deadline
                game.drain_actions()
                game.tick(now)
            game.drain_actions()
            game.input_color(7, color, now + .1)
        self.assertEqual(game.state, 'feedback')
        self.assertEqual(game.results[-1]['outcome'], 'success')

    def test_playback_lights_gaps_and_durations(self):
        game = self.game()
        self.assertEqual(game.drain_actions(), [
            {'type': 'light', 'color': game.sequence[0], 'duration_s': SHOW_SECONDS}])
        game.tap(7, 10.5)
        self.assertEqual(game.state, 'showing')
        game.tick(10 + SHOW_SECONDS)
        self.assertEqual(game.state, 'gap')
        self.assertEqual(game.drain_actions(), [
            {'type': 'light', 'color': 'off', 'duration_s': GAP_SECONDS}])
        game.tick(game.deadline)
        snap = game.snapshot()
        self.assertEqual(snap['expected_input'], game.sequence[0])
        self.assertEqual(game.color, COLORS[0])
        self.assertEqual(game.drain_actions()[0]['duration_s'], CHOICE_SECONDS)

    def test_seeded_complete_game_for_every_stage(self):
        for stage, settings in LEVELS.items():
            with self.subTest(stage=stage):
                game = self.game(stage)
                prefix = []
                for round_number in range(1, settings['max_length'] + 1):
                    self.assertEqual(game.round, round_number)
                    self.assertEqual(game.sequence[:-1], prefix)
                    self.assertTrue(set(game.sequence).issubset(settings['colors']))
                    prefix = list(game.sequence)
                    self.reproduce(game)
                    self.assertEqual(game.score, round_number)
                    game.tick(game.deadline)
                self.assertEqual(game.state, 'finished')
                self.assertEqual(game.color, 'off')
                self.assertEqual(len(game.results), settings['max_length'])
                self.assertEqual(game.snapshot()['total_rounds'], settings['max_length'])

    def test_tap_when_displayed_color_matches(self):
        game = self.game()
        now = self.input_phase(game)
        for _ in COLORS:
            if game.color == game.sequence[0]:
                break
            now = game.deadline
            game.tick(now)
        game.tap(8, now + .1)
        self.assertEqual(game.state, 'input')
        game.tap(7, now + .1)
        self.assertEqual(game.results[-1]['outcome'], 'success')

    def test_wrong_answer_ends_kindly_and_preserves_previous_score(self):
        game = self.game()
        self.reproduce(game)
        game.tick(game.deadline)
        now = self.input_phase(game)
        wrong = next(color for color in COLORS if color != game.sequence[0])
        game.input_color(8, wrong, now)
        self.assertEqual(game.state, 'input')
        game.input_color(7, wrong, now)
        self.assertEqual(game.score, 1)
        self.assertEqual(game.results[-1]['outcome'], 'wrong')
        self.assertIn('Good try', game.phrase)
        self.assertEqual(game.color, 'off')
        self.assertEqual([a['type'] for a in game.drain_actions()], ['light', 'encourage'])
        game.input_color(7, game.sequence[0], now + .01)
        game.tick(game.deadline)
        self.assertEqual(game.state, 'finished')
        self.assertEqual(game.score, 1)

    def test_timeouts_and_exact_deadline_have_priority(self):
        for stage in LEVELS:
            for event in ('tick', 'tap', 'input_color'):
                with self.subTest(stage=stage, event=event):
                    game = self.game(stage)
                    now = self.input_phase(game)
                    self.assertAlmostEqual(game.input_deadline - now, LEVELS[stage]['input_seconds'])
                    deadline = game.input_deadline
                    if event == 'tick':
                        game.tick(deadline)
                    elif event == 'tap':
                        game.tap(7, deadline)
                    else:
                        game.input_color(7, game.sequence[0], deadline)
                    self.assertEqual(game.results[-1]['outcome'], 'timeout')
                    self.assertEqual(game.score, 0)
                    game.tick(game.deadline)
                    self.assertEqual(game.state, 'finished')

    def test_delayed_ticks_do_not_skip_visible_cues(self):
        game = self.game()
        game.tick(1000)
        self.assertEqual(game.state, 'gap')
        self.assertAlmostEqual(game.deadline, 1000 + GAP_SECONDS)
        game.tick(2000)
        self.assertEqual(game.state, 'input')
        self.assertEqual(game.input_deadline, 2000 + LEVELS['bebe']['input_seconds'])
        game.tick(2005)
        self.assertEqual(game.choice_index, 1)
        self.assertEqual(game.deadline, 2005 + CHOICE_SECONDS)

    def test_lenient_late_tap_uses_displayed_cue_not_unsent_next_color(self):
        for expected, outcome in (('red', 'success'), ('green', 'wrong')):
            with self.subTest(expected=expected):
                game = self.game()
                game.sequence = [expected]
                self.input_phase(game)
                self.assertEqual(game.color, 'red')
                game.drain_actions()
                game.tap(7, game.deadline + .3)
                self.assertEqual(game.results[-1]['outcome'], outcome)

    def test_repeated_color_requires_a_new_displayed_cue(self):
        for event in ('tap', 'input_color'):
            with self.subTest(event=event):
                game = self.game()
                game.sequence = ['red', 'red']
                now = self.input_phase(game)
                game.drain_actions()

                def answer(at):
                    if event == 'tap':
                        game.tap(7, at)
                    else:
                        game.input_color(7, 'red', at)

                answer(now + .1)
                self.assertEqual(game.input_index, 1)
                deadline = game.input_deadline
                game.drain_actions()
                answer(now + .2)
                answer(game.deadline + .1)
                self.assertEqual(game.state, 'input')
                self.assertEqual(game.input_index, 1)
                self.assertEqual(game.input_deadline, deadline)
                self.assertEqual(game.drain_actions(), [])
                game.tick(game.deadline + .1)
                self.assertEqual(game.color, 'green')
                game.drain_actions()
                game.tick(game.deadline)
                self.assertEqual(game.color, 'red')
                game.drain_actions()
                answer(game.deadline - .1)
                self.assertEqual(game.results[-1]['outcome'], 'success')
                self.assertEqual(game.results[-1]['matched'], 2)

    def test_duplicate_input_at_timeout_still_ends_round(self):
        game = self.game()
        game.sequence = ['red', 'red']
        now = self.input_phase(game)
        game.tap(7, now + .1)
        game.tap(7, game.input_deadline)
        self.assertEqual(game.results[-1]['outcome'], 'timeout')
        self.assertEqual(game.results[-1]['matched'], 1)

    def test_each_answer_gets_a_full_window(self):
        game = self.game()
        self.reproduce(game)
        game.tick(game.deadline)
        self.input_phase(game)
        now = game.input_deadline - .1
        game.input_color(7, game.sequence[0], now)
        self.assertEqual(game.state, 'input')
        self.assertEqual(game.input_deadline, now + LEVELS['bebe']['input_seconds'])
        game.tick(now + .1)
        game.input_color(7, game.sequence[1], game.input_deadline - .1)
        self.assertEqual(game.results[-1]['outcome'], 'success')

    def test_cancel_from_each_phase_turns_lights_off_and_discards_cues(self):
        for state in ('showing', 'gap', 'input', 'feedback'):
            game = self.game()
            if state == 'gap':
                game.tick(game.deadline)
            elif state in ('input', 'feedback'):
                now = self.input_phase(game)
                if state == 'feedback':
                    game.input_color(7, game.sequence[0], now)
            self.assertEqual(game.state, state)
            game.cancel()
            self.assertEqual(game.drain_actions(), [
                {'type': 'stop'}, {'type': 'light', 'color': 'off', 'duration_s': 0.0}])
            game.tick(10000)
            game.tap(7, 10000)
            game.input_color(7, 'red', 10000)
            self.assertEqual(game.state, 'cancelled')
            game.start(8, 10001)
            self.assertEqual(game.round, 1)
            self.assertEqual(game.results, [])
            self.assertEqual(game.input_index, 0)

    def test_seed_and_event_stream_are_deterministic(self):
        left, right = self.game('adulte', 82), self.game('adulte', 82)
        for _ in range(LEVELS['adulte']['max_length']):
            self.assertEqual(left.snapshot(), right.snapshot())
            self.reproduce(left)
            self.reproduce(right)
            self.assertEqual(left.drain_actions(), right.drain_actions())
            left.tick(left.deadline)
            right.tick(right.deadline)
        self.assertEqual(left.snapshot(), right.snapshot())

    def test_snapshot_nested_data_is_detached(self):
        game = self.game()
        self.reproduce(game)
        snapshot = game.snapshot()
        json.dumps(snapshot, allow_nan=False)
        snapshot['sequence'][0] = 'bad'
        snapshot['results'][0]['sequence'][0] = 'bad'
        snapshot['actions'][0]['color'] = 'bad'
        self.assertNotIn('bad', game.sequence)
        self.assertNotIn('bad', game.results[0]['sequence'])
        self.assertNotEqual(game.snapshot()['actions'][0]['color'], 'bad')

    def test_idle_snapshots_and_invalid_start_for_all_games(self):
        for cls in (CacheCacheGame, ReveilleMoiGame, SuiteCouleursGame):
            game = cls()
            self.assertEqual(game.snapshot()['state'], 'idle')
            self.assertEqual(game.snapshot()['reason'], game.snapshot()['phrase'])
            self.assertEqual(game.snapshot()['color'], 'off')
            self.assertEqual(game.snapshot()['level'], 0)
            self.assertEqual(game.snapshot()['level_label'], 'Baby')
            self.assertFalse(game.active)
            json.dumps(game.snapshot(), allow_nan=False)
            game.tick(100)
            for stage in ('unknown', None, True):
                with self.assertRaises(ValueError):
                    game.start(7, 10, stage)
            self.assertEqual(game.state, 'idle')
            game.start(7, 10)
            before = game.snapshot()
            with self.assertRaises(ValueError):
                game.start(8, 11)
            self.assertEqual(game.snapshot(), before)
            self.assertTrue(game.drain_actions())
            self.assertEqual(game.drain_actions(), [])


class GameLanguageTests(unittest.TestCase):
    def test_game_messages_and_cancellation_use_current_language(self):
        from cozmonaute import i18n
        from cozmonaute.games.color_sequence import SuiteCouleursGame
        self.addCleanup(i18n.set_language, 'en')
        i18n.set_language('en')
        game = SuiteCouleursGame()
        self.assertEqual(game.phrase, 'Ready to play together?')
        i18n.set_language('fr')
        game.start(1, 0.)
        self.assertEqual(game.phrase, 'Regarde bien les couleurs…')
        game.cancel()
        self.assertEqual(game.phrase, 'Partie arrêtée. À bientôt !')


if __name__ == '__main__':
    unittest.main()
