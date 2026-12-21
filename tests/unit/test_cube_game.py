import unittest
from types import SimpleNamespace

from cozmonaute.cube_game import CubeReactionGame


class CubeGameTests(unittest.TestCase):
    def setUp(self):
        self.game = CubeReactionGame(SimpleNamespace(uniform=lambda low, high: 2.0))
        self.game.start(7, 10.0)

    def test_hit_early_timeout_and_exact_deadline(self):
        self.game.tap(8, 10.5)
        self.assertFalse(self.game.results)
        self.game.tap(7, 10.5)
        self.assertEqual(self.game.results[-1]['outcome'], 'early')
        self.game.tick(11.35)
        self.game.tick(13.35)
        self.game.tap(7, 13.6)
        self.assertEqual(self.game.results[-1]['elapsed_ms'], 250)
        self.game.tick(14.45)
        self.game.tick(16.45)
        self.game.tap(7, self.game.deadline)
        self.assertEqual(self.game.results[-1]['outcome'], 'miss')
        self.assertEqual(self.game.snapshot()['score'], 1)

    def test_delayed_tick_does_not_skip_unsent_cue(self):
        self.game.tick(100)
        self.assertEqual(self.game.state, 'ready')
        self.assertEqual(self.game.cue_at, 100)
        self.assertEqual(self.game.deadline, 103.2)

    def test_tap_cannot_create_cue_that_has_not_been_sent(self):
        self.game.tap(7, 100)
        self.assertEqual(self.game.results[-1]['outcome'], 'early')

    def test_ready_timeout_is_not_extended_by_other_cubes(self):
        self.game.tick(12)
        self.game.tap(8, 13)
        self.game.tick(15.2)
        self.assertEqual(self.game.results[-1]['outcome'], 'miss')

    def test_six_rounds_finish_and_feedback_ignores_taps(self):
        for _ in range(6):
            self.game.tick(self.game.deadline)
            self.game.tap(7, self.game.cue_at + .2)
            self.game.tap(7, self.game.cue_at + .21)
            self.game.tick(self.game.deadline)
        self.assertEqual(self.game.state, 'finished')
        self.assertEqual(self.game.snapshot()['score'], 6)
        self.assertEqual(len(self.game.results), 6)
        self.assertEqual(self.game.color, 'off')
        snapshot = self.game.snapshot()
        snapshot['results'][0]['outcome'] = 'changed'
        self.assertEqual(self.game.results[0]['outcome'], 'hit')

    def test_cancel_is_terminal_and_replay_starts_clean(self):
        self.game.tap(7, 10.5)
        self.game.cancel('Stop')
        self.game.tick(1000)
        self.game.tap(7, 1001)
        self.assertEqual(self.game.state, 'cancelled')
        self.assertEqual(len(self.game.results), 1)
        self.game.start(8, 2000)
        self.assertEqual(self.game.round, 1)
        self.assertEqual(self.game.results, [])
        self.assertEqual(self.game.object_id, 8)

    def test_active_game_cannot_be_replaced(self):
        with self.assertRaises(ValueError):
            self.game.start(8, 11)
        self.assertEqual(self.game.object_id, 7)

    def test_each_level_sets_its_own_response_window_without_changing_rounds(self):
        from cozmonaute.progress import LEVELS
        for level, (_, seconds) in enumerate(LEVELS):
            game = CubeReactionGame(SimpleNamespace(uniform=lambda low, high: 2))
            game.start(7, 10, level=level, automatic=False)
            game.tick(12)
            self.assertAlmostEqual(game.deadline - game.cue_at, seconds)
            self.assertEqual(game.snapshot()['total_rounds'], 6)
            self.assertFalse(game.snapshot()['automatic'])
            game.tap(7, game.deadline)
            self.assertEqual(game.results[-1]['outcome'], 'miss')

    def test_bad_level_is_rejected_before_game_starts(self):
        game = CubeReactionGame()
        for level in (True, -1, 4, '1', None):
            with self.assertRaises(ValueError): game.start(7, 10, level=level)
        self.assertEqual(game.state, 'idle')
