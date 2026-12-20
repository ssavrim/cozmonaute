import json
import unittest

from cozmonaute.games.hide_and_seek import (
    CacheCacheGame, COUNT_SECONDS, FEEDBACK_SECONDS, HIDING_TIMEOUT_SECONDS,
    HINT_AFTER_SECONDS, SEARCH_SECONDS_BY_STAGE,
)


class CacheCacheTests(unittest.TestCase):
    def searching(self, stage='bebe'):
        game = CacheCacheGame()
        game.start(7, 10, stage, last_distance_mm=250)
        game.drain_actions()
        game.ready(10 + COUNT_SECONDS)
        return game

    def test_count_waits_for_interface_confirmation(self):
        game = CacheCacheGame()
        game.start(7, 10)
        self.assertEqual(game.drain_actions(), [
            {'type': 'close_eyes', 'hide_in_view': True}, {'type': 'count', 'number': 3}])
        for now, number in ((11, 2), (12, 1)):
            game.tick(now)
            self.assertEqual(game.drain_actions(), [{'type': 'count', 'number': number}])
        game.tick(13)
        self.assertEqual(game.state, 'waiting_ready')
        game.cube_seen(7, 100, 13)
        self.assertEqual(game.score, 0)
        game.ready(14)
        self.assertEqual(game.state, 'searching')
        self.assertEqual(game.search_started, 14)

    def test_early_ready_cannot_skip_closed_eyes(self):
        game = CacheCacheGame()
        game.start(7, 10)
        game.ready(10.1)
        game.tick(12.9)
        self.assertEqual(game.state, 'counting')
        game.tick(13)
        self.assertEqual(game.state, 'searching')

    def test_search_last_seen_then_around_without_driving(self):
        for stage in SEARCH_SECONDS_BY_STAGE:
            with self.subTest(stage=stage):
                game = self.searching(stage)
                actions = game.drain_actions()
                self.assertEqual(actions[0]['type'], 'open_eyes')
                search = actions[1]
                self.assertEqual(search['target'], 'last_seen')
                self.assertEqual(search['distance_mm'], 250)
                self.assertEqual(search['mode'], 'look' if stage == 'bebe' else 'turn_in_place')
                game.search_step_done(14)
                self.assertEqual(game.drain_actions()[0]['target'], 'around')
                self.assertEqual(game.snapshot()['hide_in_view'], stage == 'bebe')
                self.assertEqual(game.deadline - 13, SEARCH_SECONDS_BY_STAGE[stage])
                self.assertLessEqual(game.deadline - 13, 120)

    def test_stage_hiding_instruction_and_search_requests(self):
        for stage in SEARCH_SECONDS_BY_STAGE:
            with self.subTest(stage=stage):
                game = CacheCacheGame()
                game.start(7, 0, stage)
                self.assertEqual(game.drain_actions()[0], {
                    'type': 'close_eyes', 'hide_in_view': stage == 'bebe'})
                game.ready(3)
                self.assertEqual(game.state, 'searching')
                game.search_step_done(4)
                searches = [a for a in game.drain_actions() if a['type'] == 'search']
                self.assertEqual([a['mode'] for a in searches],
                                 ['look', 'look'] if stage == 'bebe' else
                                 ['turn_in_place', 'turn_in_place'])

    def test_only_fresh_sighting_of_selected_resting_cube_wins(self):
        game = self.searching()
        game.cube_seen(8, 50, 14)
        for distance in (-1, float('nan'), float('inf')):
            game.cube_seen(7, distance, 14)
        game.cube_moved(7, 14)
        game.cube_seen(7, 50, 15)
        game.cube_at_rest(8, 15)
        self.assertEqual(game.state, 'searching')
        game.cube_at_rest(7, 16)
        self.assertEqual(game.state, 'searching')
        game.cube_seen(7, 200, 17)
        self.assertEqual(game.state, 'celebrating')
        self.assertEqual(game.snapshot()['found_seconds'], 4)
        self.assertEqual(game.score, 1)
        self.assertEqual([a['type'] for a in game.drain_actions()], ['stop_search', 'celebrate'])
        game.cube_seen(7, 200, 18)
        game.tick(17 + FEEDBACK_SECONDS)
        self.assertEqual(game.state, 'finished')
        self.assertEqual(len(game.results), 1)

    def test_hint_is_emitted_once_and_deadline_wins_over_sighting(self):
        game = self.searching()
        game.drain_actions()
        game.tick(13 + HINT_AFTER_SECONDS)
        game.tick(13 + HINT_AFTER_SECONDS + 1)
        self.assertEqual(game.drain_actions(), [{'type': 'hint_request'}])
        deadline = game.deadline
        game.cube_seen(7, 200, deadline)
        self.assertEqual(game.state, 'giving_up')
        self.assertEqual(game.score, 0)
        self.assertEqual(game.results[0]['outcome'], 'timeout')
        game.tick(deadline + FEEDBACK_SECONDS)
        self.assertFalse(game.active)

    def test_search_timeout_from_tick_step_radio_and_explicit_signal(self):
        for event in ('tick', 'search_step_done', 'cube_moved', 'cube_at_rest', 'timeout'):
            with self.subTest(event=event):
                game = self.searching()
                now = game.deadline if event != 'timeout' else 14
                if event.startswith('cube_'):
                    getattr(game, event)(7, now)
                else:
                    getattr(game, event)(now)
                self.assertEqual(game.results[0]['outcome'], 'timeout')
                self.assertEqual(game.state, 'giving_up')

    def test_hiding_timeout_and_late_ready(self):
        for event in ('tick', 'ready'):
            game = CacheCacheGame()
            game.start(7, 0)
            getattr(game, event)(HIDING_TIMEOUT_SECONDS)
            self.assertEqual(game.results[0]['outcome'], 'hiding_timeout')
            self.assertIsNone(game.snapshot()['found_seconds'])
            self.assertEqual([a['type'] for a in game.drain_actions()],
                             ['stop_search', 'open_eyes', 'give_up_kindly'])

    def test_cancel_at_each_active_phase_discards_pending_actions(self):
        for state in ('counting', 'waiting_ready', 'searching', 'celebrating', 'giving_up'):
            game = CacheCacheGame()
            game.start(7, 0)
            if state == 'waiting_ready':
                game.tick(3)
            elif state in ('searching', 'celebrating', 'giving_up'):
                game.ready(3)
                if state == 'celebrating':
                    game.cube_seen(7, 0, 4)
                elif state == 'giving_up':
                    game.timeout(4)
            self.assertEqual(game.state, state)
            game.cancel()
            self.assertEqual(game.drain_actions(), [{'type': 'stop'}, {'type': 'open_eyes'}])
            game.cancel()
            self.assertEqual(game.drain_actions(), [])
            game.tick(1000)
            game.ready(1001)
            game.cube_seen(7, 10, 1001)
            self.assertEqual(game.state, 'cancelled')
            game.start(8, 1002)
            self.assertEqual(game.score, 0)
            self.assertEqual(game.results, [])

    def test_snapshot_is_detached_and_invalid_start_preserves_state(self):
        game = self.searching()
        snapshot = game.snapshot()
        json.dumps(snapshot, allow_nan=False)
        snapshot['actions'][0]['type'] = 'bad'
        self.assertEqual(game.snapshot()['actions'][0]['type'], 'open_eyes')
        with self.assertRaises(ValueError):
            game.start(8, 20)
        game.cancel()
        for stage in ('unknown', None, True):
            with self.assertRaises(ValueError):
                game.start(8, 20, stage)
        with self.assertRaises(ValueError):
            game.start(8, 20, last_distance_mm=-1)
        self.assertEqual(game.state, 'cancelled')


if __name__ == '__main__':
    unittest.main()
