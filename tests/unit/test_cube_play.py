"""Cube play: approach, look closer, then one of four games, and back off."""
import math
import random
import unittest
from dataclasses import replace

from cozmonaute.cube_play import CubePlay, CubeSnapshot


class Sim:
    """Navigation reaches its goal at once; wheels move the robot; the cube moves when pushed."""

    def __init__(self, game, cube=(300.0, 0.0), push_blocked=False):
        self.x = self.y = self.h = 0.0
        self.cube = list(cube)
        self.wheels = (0.0, 0.0)
        self.nav = 'idle'
        self.looked_at = 0.0
        self.tapped = False
        self.push_blocked = push_blocked
        self.play = None
        self.game = game
        self.log = []

    def snapshot(self, now, **kw):
        return CubeSnapshot(now, self.x, self.y, self.h, nav=self.nav, cube=tuple(self.cube),
                            looked_at=self.looked_at, tapped=self.tapped, **kw)

    def run(self, seconds=60.0, tap_at=None, dt=.1):
        now = 0.0
        rng = random.Random(0)
        self.play = CubePlay(self.snapshot(now), tuple(self.cube), rng=rng)
        self.play.game = self.game
        while now < seconds and self.play.phase != 'done':
            self.tapped = tap_at is not None and abs(now - tap_at) < dt / 2
            commands = self.play.step(self.snapshot(now))
            self.log += commands
            for c in commands:
                if c[0] == 'navigate':
                    self.x, self.y, self.h = c[1], c[2], c[3]
                    self.nav = 'completed'
                elif c[0] == 'look':
                    self.looked_at = now + .5
                elif c[0] == 'wheels':
                    self.wheels = c[1:]
                    self.nav = 'idle'
                elif c[0] == 'stop':
                    self.wheels = (0.0, 0.0)
            v = (self.wheels[0] + self.wheels[1]) / 2 * dt
            nose = self.x + v * math.cos(self.h) + 10
            if v > 0 and nose >= self.cube[0] - 22:
                if self.push_blocked:
                    v = 0.0
                else:
                    self.cube[0] += v
            self.x += v * math.cos(self.h)
            self.y += v * math.sin(self.h)
            now += dt
        return self.log


class CubePlayTests(unittest.TestCase):
    def stack_start(self):
        return CubeSnapshot(10, 0, 0, 0, stack_cubes=(
            ('top', (180, 0), 10), ('base', (280, 0), 10)))

    def test_stack_needs_two_fresh_distinct_separated_cubes(self):
        start = self.stack_start()
        for cubes in (start.stack_cubes[:1], (start.stack_cubes[0], ('base', (280, 0), 6)),
                      (start.stack_cubes[0], ('top', (280, 0), 10)),
                      (start.stack_cubes[0], ('base', (190, 0), 10)),
                      (start.stack_cubes[0], ('base', (280, 0), 11))):
            self.assertIsNone(CubePlay.stack_pair(replace(start, stack_cubes=cubes)))
        self.assertEqual(CubePlay.stack_pair(start), (('top', (180, 0)), ('base', (280, 0))))

    def test_stack_tracks_both_identities_and_requires_visual_confirmation(self):
        start = self.stack_start()
        for placement in ('success', 'failed', 'unconfirmed', 'timeout'):
            with self.subTest(placement=placement):
                game = CubePlay(start, None, game='stack')

                def step(now, **kwargs):
                    return game.step(replace(start, now=now, **kwargs))

                self.assertEqual(step(10)[0][0], 'navigate')
                self.assertEqual(step(11, nav='completed'), [('look',)])
                self.assertEqual(step(11.5, stack_cubes=(('base', (280, 0), 11.5),)), [])
                self.assertEqual(step(12, stack_cubes=(('top', (180, 0), 12),)), [('pickup', 'top')])
                self.assertEqual(step(13, pickup='success'), [('look',)])
                self.assertEqual(step(14, stack_cubes=(('base', (290, 0), 14),))[0][:2], ('navigate', 170))
                self.assertEqual(step(15, nav='completed'), [('look',)])
                self.assertEqual(step(16, stack_cubes=(('base', (290, 0), 16),)), [('place_high', 'base')])
                if placement in ('success', 'unconfirmed'):
                    self.assertEqual(step(17, placement='success'), [('look',)])
                    self.assertEqual(step(18, stack_verified=True, looked_at=16), [])
                if placement == 'success':
                    self.assertEqual(step(19, stack_verified=True, looked_at=19)[0], ('react', 'cube_win'))
                else:
                    self.assertEqual(step(57, placement=placement), [('stop',), ('put_down',)])
                    self.assertEqual(step(58, putting_down=True), [])
                    self.assertEqual(step(59)[0], ('react', 'cube_sad'))
                self.assertEqual(step(60), [])

    def test_stack_pickup_failure_puts_down_and_cliff_stops(self):
        start = self.stack_start()
        game = CubePlay(start, None, game='stack')
        game.step(start)
        game.step(replace(start, now=11, nav='completed'))
        game.step(replace(start, now=12, stack_cubes=(('top', (180, 0), 12),)))
        self.assertEqual(game.step(replace(start, now=13, pickup='failed')), [('stop',), ('put_down',)])
        self.assertEqual(game.step(replace(start, now=14, cliff=True))[:2], [('stop',), ('react', 'cliff')])

    def test_forced_game_and_unknown_game(self):
        start = CubeSnapshot(0, 0, 0, 0)
        for game in CubePlay.GAMES:
            with self.subTest(game=game):
                play = CubePlay(start, (300, 0), game=game, last_game=game)
                self.assertEqual(play.game, game)
        with self.assertRaises(ValueError):
            CubePlay(start, (300, 0), game='unknown')

    def reactions(self, log):
        return [c[1] for c in log if c[0] == 'react']

    def test_approach_then_look_then_game(self):
        log = Sim('inspect').run()
        self.assertEqual(log[0][0], 'navigate')
        goal = log[0]
        self.assertAlmostEqual(math.hypot(300 - goal[1], 0 - goal[2]), CubePlay.APPROACH_MM)
        self.assertIn(('look',), log)
        self.assertIn('cube_inspect', self.reactions(log))
        self.assertEqual(log[-1][0], 'done')

    def test_pounce_closes_in_and_slams_the_lift(self):
        sim = Sim('pounce')
        log = sim.run()
        navs = [c for c in log if c[0] == 'navigate']
        self.assertAlmostEqual(math.hypot(300 - navs[-1][1], navs[-1][2]), CubePlay.POUNCE_MM)
        self.assertIn(('lift', 70.0), log)
        self.assertIn('cube_pounce', self.reactions(log))
        self.assertIn(('lift', 32.0), log)

    def test_push_moves_the_cube_about_five_centimetres(self):
        sim = Sim('push')
        log = sim.run()
        self.assertIn('cube_win', self.reactions(log))
        self.assertTrue(40 <= sim.cube[0] - 300 <= 65, sim.cube)

    def test_blocked_push_gives_up(self):
        sim = Sim('push', push_blocked=True)
        log = sim.run()
        self.assertEqual(log[-1], ('done', "The cube isn't moving"))

    def test_tap_game_wins_on_tap_and_is_sad_on_timeout(self):
        win = Sim('tap').run(tap_at=5.0)
        self.assertIn('cube_win', self.reactions(win))
        self.assertIn(('light', 'green'), win)
        lose = Sim('tap').run()
        self.assertIn('cube_sad', self.reactions(lose))
        self.assertEqual(lose[-1][0], 'done')
        self.assertIn(('light', 'off'), lose)

    def test_carry_squares_up_from_two_views_before_the_pickup(self):
        play = CubePlay(CubeSnapshot(0, 0, 0, 0), (300, 0), rng=random.Random(1))
        play.game = 'carry'
        play.step(CubeSnapshot(0, 0, 0, 0))
        play.step(CubeSnapshot(1, 180, 0, 0, nav='completed'))
        # First view (from straight ahead): face turned 20° or its mirror at -20°.
        side = play.step(CubeSnapshot(2, 180, 0, 0, cube=(300, 0), looked_at=1.5,
                                      cube_normals=(math.radians(180 + 20), math.radians(180 - 20))))
        self.assertEqual(side[0][0], 'navigate')
        play.step(CubeSnapshot(3, 196, 60, 0, nav='completed'))
        # Second view from 30° aside: the true 200° again, the mirror elsewhere.
        out = play.step(CubeSnapshot(4, 196, 60, 0, cube=(300, 0), looked_at=3.5,
                                     cube_normals=(math.radians(201), math.radians(219))))
        self.assertEqual(out[0][0], 'note')
        self.assertEqual(out[1][0], 'navigate')
        self.assertAlmostEqual(math.degrees(play.face_normal), -159.5, delta=1)
        self.assertAlmostEqual(math.hypot(out[1][1] - 300, out[1][2]), CubePlay.SQUARE_UP_MM, delta=.1)
        self.assertEqual(play.step(CubeSnapshot(6, 180, 40, 0, nav='completed')), [('pickup',)])

    def test_carry_picks_up_turns_and_puts_down(self):
        play = CubePlay(CubeSnapshot(0, 0, 0, 0), (300, 0), rng=random.Random(1))
        play.game = 'carry'
        play.step(CubeSnapshot(0, 0, 0, 0))
        play.step(CubeSnapshot(1, 180, 0, 0, nav='completed'))
        self.assertEqual(play.step(CubeSnapshot(2, 180, 0, 0, cube=(300, 0), looked_at=1.5)), [('pickup',)])
        self.assertEqual(play.step(CubeSnapshot(3, 180, 0, 0, pickup='active')), [])
        self.assertEqual(play.step(CubeSnapshot(8, 260, 0, 0, pickup='success')), [('react', 'cube_win')])
        turn = play.step(CubeSnapshot(15, 260, 0, 0))
        self.assertEqual(turn, [('wheels', -30.0, 30.0)])
        self.assertEqual(play.step(CubeSnapshot(18, 260, 0, 1.5)), [('wheels', 30.0, 30.0)])   # back along its path
        self.assertEqual(play.step(CubeSnapshot(19, 220, 0, 1.5)), [('wheels', 30.0, 30.0)])
        out = play.step(CubeSnapshot(20, 175, 0, 1.5))
        self.assertEqual(out, [('stop',), ('put_down',)])
        self.assertEqual(play.step(CubeSnapshot(20.5, 175, 0, 1.5, putting_down=True)), [])
        self.assertEqual(play.step(CubeSnapshot(22, 145, 0, 1.5)), [('react', 'cube_win')])

    def test_failed_carry_is_a_sad_ending(self):
        play = CubePlay(CubeSnapshot(0, 0, 0, 0), (300, 0), rng=random.Random(1))
        play.game = 'carry'
        play.step(CubeSnapshot(0, 0, 0, 0))
        play.step(CubeSnapshot(1, 180, 0, 0, nav='completed'))
        play.step(CubeSnapshot(2, 180, 0, 0, cube=(300, 0), looked_at=1.5))
        self.assertEqual(play.step(CubeSnapshot(9, 180, 0, 0, pickup='failed')), [('put_down',), ('react', 'cube_sad')])

    def test_roll_uses_the_roll_docking_and_lowers_the_lift(self):
        play = CubePlay(CubeSnapshot(0, 0, 0, 0), (300, 0), rng=random.Random(1))
        play.game = 'roll'
        play.step(CubeSnapshot(0, 0, 0, 0))
        play.step(CubeSnapshot(1, 180, 0, 0, nav='completed'))
        self.assertEqual(play.step(CubeSnapshot(2, 180, 0, 0, cube=(300, 0), looked_at=1.5)), [('roll',)])
        self.assertEqual(play.step(CubeSnapshot(6, 250, 0, 0, pickup='success')), [('lift', 32.0), ('react', 'cube_win')])

    def test_never_the_same_game_twice(self):
        for last in CubePlay.GAMES:
            for seed in range(10):
                play = CubePlay(CubeSnapshot(0, 0, 0, 0), (100, 0), rng=random.Random(seed), last_game=last)
                self.assertNotEqual(play.game, last)

    def test_lost_cube_and_unreachable_cube_end_the_game(self):
        play = CubePlay(CubeSnapshot(0, 0, 0, 0), (300, 0), rng=random.Random(1))
        play.step(CubeSnapshot(0, 0, 0, 0))
        play.step(CubeSnapshot(1, 180, 0, 0, nav='completed'))
        out = play.step(CubeSnapshot(6, 180, 0, 0, nav='completed', looked_at=0.0))
        self.assertEqual(out[-1], ('done', 'Cube lost from sight'))
        play = CubePlay(CubeSnapshot(0, 0, 0, 0), (300, 0), rng=random.Random(1))
        play.step(CubeSnapshot(0, 0, 0, 0))
        self.assertEqual(play.step(CubeSnapshot(1, 0, 0, 0, nav='failed'))[-1], ('done', 'Cube out of reach'))

    def test_edge_while_pushing_stops(self):
        play = CubePlay(CubeSnapshot(0, 0, 0, 0), (300, 0), rng=random.Random(1))
        play.game = 'push'
        play.step(CubeSnapshot(0, 0, 0, 0))
        play.step(CubeSnapshot(1, 180, 0, 0, nav='completed'))
        play.step(CubeSnapshot(2, 180, 0, 0, nav='completed', cube=(300, 0), looked_at=1.5))
        out = play.step(CubeSnapshot(2.1, 185, 0, 0, cliff=True))
        self.assertEqual(out[:2], [('stop',), ('react', 'cliff')])
        self.assertEqual(play.phase, 'done')


if __name__ == '__main__':
    unittest.main()
