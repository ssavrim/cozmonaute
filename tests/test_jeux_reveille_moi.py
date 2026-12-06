import json
import unittest

from cozmonaute.jeux.reveille_moi import (
    ReveilleMoiGame, ROUNDS, MOVED_COUNT_PROVISIONAL,
    MOVED_WINDOW_SECONDS_PROVISIONAL, SLEEP_SECONDS_BY_STAGE,
)


class ReveilleMoiTests(unittest.TestCase):
    def game(self, stage='bebe'):
        game = ReveilleMoiGame()
        game.start(7, 10, stage)
        return game

    def test_sleep_outputs_and_single_tap_or_movement_does_not_wake(self):
        game = self.game()
        self.assertEqual(game.drain_actions(), [{'type': 'sleep'}, {'type': 'snore'}])
        for now in (11, 11.1, 11.2):
            game.tap(7, now)
        game.gesture(8, 'secoue', 11)
        game.gesture(7, 'tap', 11)
        game.object_moved(7, 11)
        game.tick(12)
        self.assertEqual(game.state, 'sleeping')
        self.assertEqual(game.score, 0)

    def test_robot_body_shake_wakes_quickly_and_cannot_wake_after_stop_or_timeout(self):
        game = self.game()
        self.assertIn('Secoue Cozmo ou le cube', game.phrase)
        game.robot_shaken(11)
        self.assertEqual(game.state, 'waking')
        self.assertLessEqual(game.deadline - 11, .25)
        game.cancel()
        game.robot_shaken(12)
        self.assertEqual(game.state, 'cancelled')
        game = self.game()
        game.robot_shaken(game.deadline)
        self.assertEqual(game.results[-1]['outcome'], 'timeout')

    def test_valid_shake_and_all_rounds(self):
        game = self.game()
        for round_number in range(1, ROUNDS + 1):
            now = game.sleep_started + 1
            game.gesture(7, 'secoue', now)
            self.assertEqual(game.state, 'waking')
            game.gesture(7, 'secoue', now + .01)
            game.tick(game.deadline)
            self.assertEqual(game.state, 'feedback')
            self.assertEqual(game.score, round_number)
            self.assertEqual(game.results[-1]['wake_seconds'], 1)
            game.tick(game.deadline)
        self.assertEqual(game.state, 'finished')
        self.assertEqual(len(game.results), ROUNDS)
        self.assertFalse(game.active)

    def test_stronger_shake_shortens_delay_and_invalid_strength_is_ignored(self):
        weak, strong = self.game(), self.game()
        for strength in (0, -1, float('nan'), float('inf')):
            weak.gesture(7, 'secoue', 11, strength)
            self.assertEqual(weak.state, 'sleeping')
        weak.gesture(7, 'secoue', 11, 1)
        strong.gesture(7, 'secoue', 11, 3)
        self.assertLess(strong.deadline, weak.deadline)
        self.assertEqual(strong.score, 0)
        strong.tick(strong.deadline)
        self.assertEqual(strong.score, 1)

    def test_fallback_burst_and_expired_samples_and_foreign_cube(self):
        game = self.game()
        game.object_moved(7, 10)
        game.object_moved(8, 10.1)
        start = 10 + MOVED_WINDOW_SECONDS_PROVISIONAL + .01
        for i in range(MOVED_COUNT_PROVISIONAL - 1):
            game.object_moved(7, start + i * .1)
        self.assertEqual(game.state, 'sleeping')
        game.object_moved(7, start + (MOVED_COUNT_PROVISIONAL - 1) * .1)
        self.assertEqual(game.state, 'waking')

    def test_rest_breaks_burst_and_boundary_is_inclusive(self):
        game = self.game()
        game.object_moved(7, 11)
        game.object_moved(7, 11.1)
        game.object_at_rest(7, 11.2)
        game.object_moved(7, 11.3)
        self.assertEqual(game.state, 'sleeping')
        game.object_at_rest(7, 12)
        for i in range(MOVED_COUNT_PROVISIONAL):
            game.object_moved(7, 12 + MOVED_WINDOW_SECONDS_PROVISIONAL * i / (MOVED_COUNT_PROVISIONAL - 1))
        self.assertEqual(game.state, 'waking')

    def test_fallback_samples_do_not_leak_across_rounds(self):
        game = self.game()
        # Keep samples inside the fallback window across the round boundary,
        # so expiry cannot conceal a missing clear in _sleep.
        for i in range(MOVED_COUNT_PROVISIONAL - 1):
            game.object_moved(7, game.deadline - .2 + i * .05)
            self.assertEqual(game.state, 'sleeping')
        game.tick(game.deadline)
        self.assertEqual(game.state, 'feedback')
        self.assertEqual(game.results[-1]['outcome'], 'timeout')
        self.assertEqual(game.score, 0)
        # A short feedback interval isolates round cleanup from sample ageing.
        game.deadline = game.sleep_started + SLEEP_SECONDS_BY_STAGE['bebe'] + .1
        game.tick(game.deadline)
        self.assertEqual(game.round, 2)
        self.assertEqual(game.state, 'sleeping')
        game.object_moved(7, game.sleep_started + .05)
        self.assertEqual(game.state, 'sleeping')

    def test_timeout_restores_normal_expression_before_feedback(self):
        game = self.game()
        game.tick(game.deadline)
        self.assertEqual(game.drain_actions(), [
            {'type': 'reset_expression'}, {'type': 'encourage'}])

    def test_rapid_wakes_grumble_playfully_but_keep_scoring(self):
        game = self.game()
        game.gesture(7, 'secoue', 11)
        self.assertNotIn('playful_grumble', [a['type'] for a in game.drain_actions()])
        game.tick(game.deadline)
        game.tick(game.deadline)
        game.gesture(7, 'secoue', game.sleep_started + .1)
        self.assertIn('playful_grumble', [a['type'] for a in game.drain_actions()])
        game.tick(game.deadline)
        self.assertEqual(game.score, 2)

    def test_timeout_levels_and_late_inputs(self):
        for stage, duration in SLEEP_SECONDS_BY_STAGE.items():
            for event in ('tick', 'gesture', 'object_moved'):
                with self.subTest(stage=stage, event=event):
                    game = self.game(stage)
                    self.assertEqual(game.deadline, 10 + duration)
                    if event == 'gesture':
                        game.gesture(7, 'secoue', game.deadline)
                    elif event == 'object_moved':
                        game.object_moved(7, game.deadline)
                    else:
                        game.tick(game.deadline)
                    self.assertEqual(game.results[-1]['outcome'], 'timeout')
                    self.assertEqual(game.score, 0)
                    game.tick(game.deadline)
                    self.assertEqual(game.round, 2)

    def test_all_timeouts_finish(self):
        game = self.game()
        for _ in range(ROUNDS):
            game.tick(game.deadline)
            game.tick(game.deadline)
        self.assertEqual(game.state, 'finished')
        self.assertEqual(game.score, 0)

    def test_stop_at_each_phase_and_restart(self):
        for state in ('sleeping', 'waking', 'feedback'):
            game = self.game()
            if state != 'sleeping':
                game.gesture(7, 'secoue', 11)
            if state == 'feedback':
                game.tick(game.deadline)
            self.assertEqual(game.state, state)
            game.cancel('Arrêt demandé.')
            self.assertEqual(game.drain_actions(), [
                {'type': 'stop'}, {'type': 'reset_expression'}])
            game.cancel()
            self.assertEqual(game.drain_actions(), [])
            game.tick(1000)
            game.gesture(7, 'secoue', 1000)
            game.object_moved(7, 1000)
            self.assertEqual(game.state, 'cancelled')
            game.start(8, 1001)
            self.assertEqual(game.results, [])
            self.assertIsNone(game.last_wake)

    def test_snapshots_and_invalid_start(self):
        game = self.game()
        snap = game.snapshot()
        json.dumps(snap, allow_nan=False)
        snap['actions'][0]['type'] = 'bad'
        self.assertEqual(game.snapshot()['actions'][0]['type'], 'sleep')
        self.assertEqual(snap['expected_input'], 'secoue')
        with self.assertRaises(ValueError):
            game.start(8, 11)
        game.cancel()
        with self.assertRaises(ValueError):
            game.start(8, 12, 'unknown')
        self.assertEqual(game.state, 'cancelled')


if __name__ == '__main__':
    unittest.main()
