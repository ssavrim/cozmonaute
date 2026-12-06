"""Pure three-cube Memory: clocks, identities, cleanup and deterministic play."""
import json
import random
import unittest

from cozmonaute.jeux import MemoireCubesGame
from cozmonaute.jeux.memoire_cubes import LEVELS


class MemoireCubesTests(unittest.TestCase):
    IDS = (101, 202, 303)
    COLORS = {101: 'blue', 202: 'red', 303: 'green'}

    def game(self, stage='bebe', seed=42):
        game = MemoireCubesGame(random.Random(seed))
        game.start(self.IDS, 10, stage, self.COLORS)
        return game

    def input_phase(self, game):
        while game.state in ('showing', 'gap'):
            game.drain_actions()
            game.tick(game.deadline)
        self.assertEqual(game.state, 'input')
        return game.deadline - LEVELS[game.stage]['input_seconds']

    def reproduce(self, game):
        now = self.input_phase(game)
        for cube in list(game.sequence):
            now += .1
            game.tap(cube, now)
            game.drain_actions()
        self.assertEqual(game.results[-1]['outcome'], 'success')

    def test_complete_game_all_stages_grows_and_restores_colors(self):
        for stage, settings in LEVELS.items():
            game = self.game(stage)
            prefix = []
            for round_number in range(1, settings['max_length'] + 1):
                self.assertEqual(game.sequence[:-1], prefix)
                self.assertEqual(game.round, round_number)
                prefix = list(game.sequence)
                self.assertTrue(set(prefix).issubset(self.IDS))
                self.reproduce(game)
                self.assertEqual(game.score, round_number)
                game.tick(game.deadline)
            self.assertEqual(game.state, 'finished')
            self.assertEqual(game.colors, self.COLORS)
            self.assertEqual(len(game.results), settings['max_length'])

    def test_playback_only_one_cube_lit_with_off_gaps_and_no_skipping(self):
        game = self.game()
        self.assertEqual(sum(color != 'off' for color in game.colors.values()), 1)
        game.tap(game.sequence[0], 10.1)
        self.assertEqual(game.input_index, 0)
        game.drain_actions()
        game.tick(1000)
        self.assertEqual(game.state, 'gap')
        self.assertEqual(set(game.colors.values()), {'off'})
        self.assertEqual(game.deadline, 1000 + LEVELS['bebe']['gap_seconds'])
        game.tick(2000)
        self.assertEqual(game.state, 'input')
        self.assertEqual(game.deadline, 2000 + LEVELS['bebe']['input_seconds'])
        self.assertEqual(set(game.colors.values()), {'off'})

    def test_wrong_cube_ends_game_kindly_and_keeps_score(self):
        game = self.game()
        self.reproduce(game)
        game.tick(game.deadline)
        now = self.input_phase(game)
        game.tap(next(c for c in self.IDS if c != game.sequence[0]), now + .1)
        self.assertEqual(game.score, 1)
        self.assertEqual(game.results[-1]['outcome'], 'wrong')
        self.assertEqual(game.snapshot()['current_step'], game.input_index)
        self.assertIn('Bien essayé', game.phrase)
        self.assertTrue(all(c == 'off' for c in game.colors.values()))
        game.tick(game.deadline)
        self.assertEqual(game.state, 'finished')
        self.assertEqual(game.colors, self.COLORS)

    def test_timeout_tick_or_tap_at_exact_deadline_wins(self):
        for method in ('tick', 'tap'):
            game = self.game()
            self.input_phase(game)
            if method == 'tick':
                game.tick(game.deadline)
            else:
                game.tap(game.sequence[0], game.deadline)
            self.assertEqual(game.results[-1]['outcome'], 'timeout')
            self.assertEqual(game.score, 0)

    def test_each_answer_has_full_window_and_consecutive_same_cube_is_allowed(self):
        game = self.game()
        game.sequence = [101, 101, 303]
        self.input_phase(game)
        game.tap(999, game.deadline - .1)
        self.assertEqual(game.input_index, 0)
        for cube in (101, 101):
            now = game.deadline - .1
            game.tap(cube, now)
            self.assertEqual(game.deadline, now + LEVELS['bebe']['input_seconds'])
        self.assertEqual(game.input_index, 2)
        game.tap(303, now + .1)
        self.assertEqual(game.score, 1)

    def test_cancel_all_phases_discards_pending_cues_and_restores(self):
        for phase in ('showing', 'gap', 'input', 'feedback'):
            game = self.game()
            if phase == 'gap':
                game.tick(game.deadline)
            if phase in ('input', 'feedback'):
                now = self.input_phase(game)
                if phase == 'feedback':
                    game.tap(game.sequence[0], now + .1)
            self.assertEqual(game.state, phase)
            game.cancel()
            self.assertEqual(game.drain_actions(), [{'type': 'stop'}] + [
                {'type': 'light', 'cube_id': cube, 'color': color} for cube, color in self.COLORS.items()])
            game.tick(10000)
            game.tap(101, 10000)
            self.assertEqual(game.state, 'cancelled')
            self.assertEqual(game.colors, self.COLORS)
            game.start(self.IDS, 10001)
            self.assertEqual(game.round, 1)
            self.assertEqual(game.results, [])

    def test_seed_determinism_and_detached_json_snapshot(self):
        left, right = self.game('adulte'), self.game('adulte')
        for _ in range(LEVELS['adulte']['max_length']):
            self.assertEqual(left.snapshot(), right.snapshot())
            self.reproduce(left)
            self.reproduce(right)
            left.tick(left.deadline)
            right.tick(right.deadline)
        snapshot = left.snapshot()
        json.dumps(snapshot, allow_nan=False)
        snapshot['cubes'][0]['color'] = 'bad'
        snapshot['results'][0]['sequence'][0] = -1
        snapshot['sequence'][0] = -1
        snapshot['actions'][0]['color'] = 'bad'
        self.assertNotEqual(snapshot, left.snapshot())
        self.assertEqual(left.snapshot(), right.snapshot())

    def test_invalid_start_is_atomic_and_idle_is_json(self):
        game = MemoireCubesGame()
        json.dumps(game.snapshot(), allow_nan=False)
        game.tick(10)
        game.tap(101, 10)
        for ids in (None, (), (101, 202), (101, 101, 303), (True, 202, 303), (0, 202, 303)):
            with self.assertRaises(ValueError):
                game.start(ids, 10)
            self.assertEqual(game.state, 'idle')
        for stage in (None, True, 'bad'):
            with self.assertRaises(ValueError):
                game.start(self.IDS, 10, stage)
        with self.assertRaises(ValueError):
            game.start(self.IDS, 10, colors={101: 'bad'})
        game.start(self.IDS, 10)
        snapshot = game.snapshot()
        with self.assertRaises(ValueError):
            game.start(self.IDS, 11)
        self.assertEqual(game.snapshot(), snapshot)
        self.assertTrue(game.drain_actions())
        self.assertEqual(game.drain_actions(), [])


if __name__ == '__main__':
    unittest.main()
