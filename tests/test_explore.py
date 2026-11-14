"""Free exploration: wander inside a range, back off from edges and obstacles."""
import math
import random
import unittest

from cozmonaute.explore import ExploreRun, Snapshot


class World:
    """Differential drive on a table: edge beyond ``edge_x``, a wall beyond ``wall_y``."""

    def __init__(self, edge_x=None, wall_y=None):
        self.x = self.y = self.h = 0.0
        self.edge_x, self.wall_y = edge_x, wall_y
        self.wheels = (0.0, 0.0)
        self.fell = False

    def apply(self, commands):
        for command in commands:
            if command[0] == 'wheels':
                self.wheels = command[1:]
            elif command[0] == 'stop':
                self.wheels = (0.0, 0.0)

    def move(self, dt):
        left, right = self.wheels
        v, w = (left + right) / 2, (right - left) / 50.0
        nx, ny = self.x + v * math.cos(self.h) * dt, self.y + v * math.sin(self.h) * dt
        if self.wall_y is not None and ny > self.wall_y:
            ny = self.y                       # blocked: the treads slip, the pose stays
            nx = self.x
        self.x, self.y = nx, ny
        self.h = math.atan2(math.sin(self.h + w * dt), math.cos(self.h + w * dt))
        if self.edge_x is not None and self.x > self.edge_x + 25:
            self.fell = True

    def snapshot(self, now):
        # The cliff sensors sit at the front: they see the edge 20 mm ahead.
        ahead = self.x + 20 * math.cos(self.h)
        cliff = self.edge_x is not None and ahead > self.edge_x
        return Snapshot(now, self.x, self.y, self.h, cliff=cliff)


def run(world, seconds=200.0, seed=1, dt=.05):
    rng = random.Random(seed)
    explore = ExploreRun(world.snapshot(0.0), rng=rng)
    reactions, now, far = [], 0.0, 0.0
    while now < seconds and explore.phase != 'done':
        commands = explore.step(world.snapshot(now))
        world.apply(commands)
        if world.snapshot(now).cliff:
            world.wheels = tuple(min(v, 0.0) for v in world.wheels) if world.wheels[0] > 0 else world.wheels
        reactions += [c[1] for c in commands if c[0] == 'react']
        world.move(dt)
        far = max(far, math.hypot(world.x, world.y))
        now += dt
    return explore, reactions, far


class ExploreTests(unittest.TestCase):
    def test_wanders_within_range_and_ends(self):
        explore, reactions, far = run(World(), seconds=300)
        self.assertEqual(explore.phase, 'done')
        self.assertGreater(explore.steps, 5)
        self.assertLessEqual(far, ExploreRun.MAX_RANGE_MM + 60)
        self.assertEqual(set(reactions) - {'explore_look'}, set())
        self.assertIn('explore_look', reactions)

    def test_backs_off_an_edge_without_falling(self):
        met = 0
        for seed in range(8):
            with self.subTest(seed=seed):
                world = World(edge_x=60)
                explore, reactions, _ = run(world, seconds=400, seed=seed)
                self.assertFalse(world.fell)
                met += 'cliff' in reactions
        self.assertGreaterEqual(met, 4)      # half the runs or more reach the edge and turn back

    def test_stall_against_a_wall_is_an_obstacle(self):
        world = World(wall_y=60)
        explore, reactions, _ = run(world, seconds=150, seed=3)
        self.assertIn('obstacle', reactions)
        self.assertLessEqual(world.y, 60.1)

    def test_collision_report_triggers_the_reflex(self):
        explore = ExploreRun(Snapshot(0.0, 0, 0, 0), rng=random.Random(2))
        explore._start_drive(Snapshot(1.0, 0, 0, 0))
        commands = explore.step(Snapshot(1.1, 2, 0, 0, bumped=True))
        self.assertEqual(commands[:2], [('stop',), ('react', 'obstacle')])
        self.assertEqual(commands[2][0], 'wheels')
        self.assertLess(commands[2][1], 0)

    def test_gives_up_when_boxed_in(self):
        explore = ExploreRun(Snapshot(0.0, 0, 0, 0), rng=random.Random(2))
        commands = []
        for k in range(ExploreRun.MAX_ESCAPES + 1):
            explore._start_drive(Snapshot(k, 0, 0, 0))
            commands = explore.step(Snapshot(k + .1, 0, 0, 0, cliff=True))
        self.assertEqual(explore.phase, 'done')
        self.assertEqual(commands[-1][0], 'done')


if __name__ == '__main__':
    unittest.main()
