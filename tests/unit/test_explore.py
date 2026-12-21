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


def run(world, seconds=200.0, seed=1, dt=.05, memory=None, **options):
    rng = random.Random(seed)
    clear = None
    if memory is not None:
        clear = lambda x, y, h: memory.clear_ahead(x, y, h, 1, now)
    explore = ExploreRun(world.snapshot(0.0), rng=rng, clear=clear, **options)
    reactions, now, far = [], 0.0, 0.0
    while now < seconds and explore.phase != 'done':
        snapshot = world.snapshot(now)
        if memory is not None and snapshot.cliff:
            memory.note_edge(snapshot.x_mm, snapshot.y_mm, snapshot.heading_rad, 1, now)
        commands = explore.step(snapshot)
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

    def test_fixed_duration_bounds_the_run_and_defaults_stay_random(self):
        self.assertEqual(ExploreRun(Snapshot(5.0, 0, 0, 0), duration=40).ends_at, 45.0)
        random_run = ExploreRun(Snapshot(0.0, 0, 0, 0), rng=random.Random(1))
        self.assertTrue(ExploreRun.DURATION_MIN_S <= random_run.ends_at <= ExploreRun.DURATION_MAX_S)
        self.assertEqual(random_run.look_backs, 0)
        self.assertEqual(random_run.next_look_back, math.inf)
        explore, _, _ = run(World(), seconds=300, duration=30.0)
        self.assertEqual(explore.phase, 'done')

    def test_hiking_looks_back_toward_the_anchor_periodically(self):
        counts = []
        for seed in range(4):
            explore, _, _ = run(World(), seconds=300, seed=seed, duration=60.0, look_back_s=10.0)
            self.assertEqual(explore.phase, 'done')
            counts.append(explore.look_backs)
        self.assertTrue(any(counts), counts)
        # The turn aims at the anchor: from (300, 0) the anchor (0, 0) is straight behind.
        explore = ExploreRun(Snapshot(0.0, 300, 0, 0), anchor=(0, 0), rng=random.Random(2), look_back_s=1.0)
        commands = []
        for t in (1.0, 2.0, 3.0, 4.0):
            commands += explore.step(Snapshot(t, 300, 0, 0))
            if explore.look_backs:
                break
        self.assertEqual(explore.look_backs, 1)
        self.assertAlmostEqual(abs(explore.target_heading), math.pi)
        self.assertEqual(explore.after_turn, 'pause')

    def test_no_look_back_close_to_the_anchor(self):
        explore = ExploreRun(Snapshot(0.0, 10, 0, 0), anchor=(0, 0), rng=random.Random(2), look_back_s=1.0)
        for t in (1.0, 2.0, 3.0, 4.0):
            explore.step(Snapshot(t, 10, 0, 0))
        self.assertEqual(explore.look_backs, 0)

    def test_backs_off_an_edge_without_falling(self):
        met = 0
        for seed in range(8):
            with self.subTest(seed=seed):
                world = World(edge_x=60)
                explore, reactions, _ = run(world, seconds=400, seed=seed)
                self.assertFalse(world.fell)
                met += 'cliff' in reactions
        self.assertGreaterEqual(met, 4)      # half the runs or more reach the edge and turn back

    def test_remembered_edges_are_not_driven_into_again(self):
        from cozmonaute.edges import TableMemory
        hits = {False: 0, True: 0}
        for seed in range(8):
            for remember in (False, True):
                world = World(edge_x=60)
                _, reactions, _ = run(world, seconds=400, seed=seed, memory=TableMemory() if remember else None)
                self.assertFalse(world.fell)
                hits[remember] += reactions.count('cliff')
        self.assertLess(hits[True], hits[False])

    def test_backups_stay_on_known_floor(self):
        explore = ExploreRun(Snapshot(0.0, 0, 0, 0), rng=random.Random(2), back_room=lambda x, y, h: 0.0)
        explore._start_drive(Snapshot(1.0, 0, 0, 0))
        out = explore.step(Snapshot(1.1, 2, 0, 0, bumped=True))      # nothing known behind: turn away
        self.assertEqual(out[:2], [('stop',), ('react', 'obstacle')])
        self.assertEqual(explore.phase, 'turn')
        self.assertEqual(out[2][1], -out[2][2])
        explore._start_drive(Snapshot(2.0, 0, 0, 0))
        explore.step(Snapshot(2.1, 2, 0, 0, cliff=True))             # a drop: back off a little anyway
        self.assertEqual((explore.phase, explore.backup_mm), ('backup', ExploreRun.MIN_BACKUP_MM))
        roomy = ExploreRun(Snapshot(0.0, 0, 0, 0), rng=random.Random(2), back_room=lambda x, y, h: 35.0)
        roomy._start_drive(Snapshot(1.0, 0, 0, 0))
        roomy.step(Snapshot(1.1, 2, 0, 0, cliff=True))
        self.assertEqual(roomy.backup_mm, 35.0)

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
