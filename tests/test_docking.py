"""Return to charger by odometry: charger memory, approach, reverse."""
import math
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cozmonaute.navigation import angle, charger_frame, dock_reverse_command, PoseSample, predock_goal
from cozmonaute.robot import RobotError, RobotSession

ON_CHARGER, PICKED_UP = 0x1000, 0x8


class DockRobot:
    def __init__(self):
        self.conn = SimpleNamespace(CONNECTED=3, state=3, sent=[])
        self.conn.send = self.conn.sent.append
        self.robot_status = ON_CHARGER
        self.cliff_raw = 920
        self.battery_voltage = 4.0
        self.commands = []
        self.pose = SimpleNamespace(position=SimpleNamespace(x=0.0, y=0.0), origin_id=1,
                                    rotation=SimpleNamespace(angle_z=SimpleNamespace(radians=0.0)))
        self.pose_frame_id = 1
        self.left_wheel_speed = SimpleNamespace(mmps=0.0)
        self.right_wheel_speed = SimpleNamespace(mmps=0.0)
        self.head_angle = SimpleNamespace(radians=0.0)
        self.lift_position = SimpleNamespace(height=SimpleNamespace(mm=32.0))

    def place(self, x, y, heading, status=0):
        self.pose.position.x, self.pose.position.y = x, y
        self.pose.rotation.angle_z.radians = heading
        self.robot_status = status

    def drive_wheels(self, left, right): self.commands.append(('drive', left, right))
    def stop_all_motors(self): self.commands.append(('stop',))
    def cancel_anim(self): self.commands.append(('cancel',))
    def request_cliff_protection(self):
        from pycozmo.protocol_encoder import EnableStopOnCliff
        self.conn.send(EnableStopOnCliff(enable=True))
        receipt = threading.Event()
        receipt.set()
        return receipt
    def disconnect(self): self.conn.state = 0
    def stop(self): pass


def simulate_reverse(x, y, heading, home, steps=400, dt=.05, track=108.0, deadband=10.0):
    for _ in range(steps):
        left, right = dock_reverse_command(PoseSample(x, y, heading, 1, 1, 0.0), home)
        left, right = (0.0 if abs(v) < deadband else v for v in (left, right))
        v = (left + right) / 2
        x += v * math.cos(heading) * dt
        y += v * math.sin(heading) * dt
        heading = angle(heading + (right - left) / track * dt)
        if charger_frame((x, y), home)[0] <= 0:
            break
    return charger_frame((x, y), home), heading


class ReverseControlTests(unittest.TestCase):
    def test_frame_and_predock_geometry(self):
        home = (10.0, 20.0, math.pi / 2)
        self.assertEqual(tuple(round(v, 6) for v in predock_goal(home)), (10.0, 120.0, round(math.pi / 2, 6)))
        along, lateral = charger_frame((0.0, 120.0), home)
        self.assertAlmostEqual(along, 100.0)
        self.assertAlmostEqual(lateral, 10.0)

    def test_reverse_converges_onto_axis_from_offset_and_angle(self):
        for home in ((0.0, 0.0, 0.0), (50.0, -30.0, 2.5)):
            # Envelope handed over by the approach (5 mm / 0.06 rad tolerances, plus margin).
            for lateral, dh in ((8.0, 0.0), (-8.0, .1), (5.0, -.1), (0.0, .1)):
                h = home[2]
                start_x = home[0] + 100 * math.cos(h) - lateral * math.sin(h)
                start_y = home[1] + 100 * math.sin(h) + lateral * math.cos(h)
                with self.subTest(home=home, lateral=lateral, dh=dh):
                    (along, lat), heading = simulate_reverse(start_x, start_y, h + dh, home)
                    self.assertLessEqual(along, 0.5)
                    self.assertLess(abs(lat), 5.0)
                    self.assertLess(abs(angle(heading - h)), .12)

    def test_commands_always_back_up_above_deadband(self):
        for lateral in (-60, -5, 0, 5, 60):
            left, right = dock_reverse_command(PoseSample(100, lateral, 0.0, 1, 1, 0.0), (0, 0, 0))
            self.assertLess(left, -10)
            self.assertLess(right, -10)


class DockingFixture:
    def setUp(self):
        self.session = RobotSession()
        self.session.closed.set()
        self.session.watchdog.join(timeout=1)
        self.now = 1000.0
        self.clock = patch('cozmonaute.robot.time.monotonic', side_effect=lambda: self.now)
        self.clock.start()
        self.client = DockRobot()
        self.session.client = self.client
        self.session.phase = 'connected'
        self.session.state_at = self.now
        self.session.cliff_guard_requested_at = self.now - .1
        self.session.cliff_guard_receipt = threading.Event()
        self.session.cliff_guard_receipt.set()
        self.session.charger_present = self.session.charger_candidate = True

    def tearDown(self):
        self.clock.stop()

    def tick(self, dt=.1):
        self.now += dt
        self.session.state_at = self.now
        self.session._docking_tick(self.now)

    def remember_charger(self):
        self.client.place(0, 0, 0, ON_CHARGER)
        self.session._home_tick()


class DockingSessionTests(DockingFixture, unittest.TestCase):

    def test_home_needs_charger_and_same_origin(self):
        with self.assertRaisesRegex(RobotError, 'already on his charger'):
            self.session.command('return_to_charger', {})
        # Unknown charger: the return falls back to the visual search (no catalog here).
        self.client.place(100, 0, 0)
        with self.assertRaisesRegex(RobotError, 'Marker catalog'):
            self.session.command('return_to_charger', {})
        self.remember_charger()
        self.client.place(100, 0, 0)
        self.client.pose.origin_id = 2          # picked up: odometry restarted
        with self.assertRaisesRegex(RobotError, 'Marker catalog'):
            self.session.command('return_to_charger', {})
        self.assertFalse(self.session.status()['docking']['home_known'])

    def test_charger_survives_a_reconnection(self):
        self.remember_charger()
        self.client.place(100, 50, .3)
        self.session.state_at = self.now
        self.session._disconnect_now()
        self.assertIsNone(self.session.charger_home)
        # Reconnected: odometry restarts at the origin, in a new frame, robot unmoved.
        self.client.place(0, 0, 0)
        self.client.pose.origin_id = 7
        self.session.client = self.client
        self.session.phase = 'connected'
        self.session.state_at = self.now
        self.session._restore_carried_home(self.session._navigation_pose(), False)
        home = self.session.charger_home
        c, s = math.cos(-.3), math.sin(-.3)
        self.assertAlmostEqual(home[0], -100 * c + 50 * s, delta=.01)
        self.assertAlmostEqual(home[1], -100 * s - 50 * c, delta=.01)
        self.assertAlmostEqual(home[2], -.3, delta=1e-6)
        self.assertEqual(home[3], 7)
        self.assertEqual(self.session.charger_home_source, 'odometry')

    def test_carried_charger_survives_a_console_restart(self):
        import tempfile
        from cozmonaute.robot import RobotSession as Session
        with tempfile.TemporaryDirectory() as folder:
            Session.CARRIED_HOME_FILE = folder + '/carried.json'
            try:
                self.remember_charger()
                self.client.place(100, 0, 0)
                self.session.state_at = self.now
                self.session._disconnect_now()
                fresh = Session()
                fresh.closed.set()
                self.assertIsNotNone(fresh.carried_home)
                self.assertAlmostEqual(fresh.carried_home['rel'][0], -100, delta=.01)
                again = Session()
                again.closed.set()
                self.assertIsNone(again._load_carried_home())              # consumed once
            finally:
                Session.CARRIED_HOME_FILE = None

    def test_pickup_success_needs_a_confirmation(self):
        s = self.session
        s.cube_play_pickup_at = 10.0
        s.cube_signal_at = 0.0
        ok = {'at': 20.0, 'success': True}
        self.assertIsNone(s._pickup_verdict(ok, 21.0))                         # waiting for the lift load
        s.lift_load = {'at': 20.5, 'has_load': True}
        self.assertEqual(s._pickup_verdict(ok, 21.0), 'success')
        s.lift_load = {'at': 20.5, 'has_load': False}
        self.assertEqual(s._pickup_verdict(ok, 21.0), 'failed')
        s.lift_load = None
        self.assertEqual(s._pickup_verdict(ok, 25.0), 'failed')                # no answer, cube never moved
        s.cube_signal_at = 15.0
        self.assertEqual(s._pickup_verdict(ok, 25.0), 'failed')                # a tap cannot confirm pickup
        s.cube_seen = {'name': 'MARKER_LIGHTCUBEJ_FRONT'}
        s.cube_connections[7] = {'type': 'Block_LIGHTCUBE2'}
        s.cube_moved_at[7] = 15.0
        self.assertEqual(s._pickup_verdict(ok, 25.0), 'success')               # the cube felt the lift
        self.assertEqual(s._pickup_verdict({'at': 20.0, 'success': False}, 21.0), 'failed')

    def test_refuses_behind_charger_or_unsafe(self):
        self.remember_charger()
        self.client.place(-30, 0, 0)
        with self.assertRaisesRegex(RobotError, 'in front of'):
            self.session.command('return_to_charger', {})
        self.client.place(100, 0, 0, PICKED_UP)
        with self.assertRaises(RobotError):
            self.session.command('return_to_charger', {})
        self.assertIsNone(self.session.docking)

    def test_on_axis_backs_up_until_charger_contact(self):
        self.remember_charger()
        self.client.place(100, 2, 0)
        self.session.command('return_to_charger', {})
        self.assertEqual(self.session.docking['phase'], 'reverse')
        self.tick()
        left, right = self.client.commands[-1][1:]
        self.assertLess(left, 0)
        self.assertLess(right, 0)
        self.assertTrue(self.session.status()['docking']['active'])
        with self.assertRaisesRegex(RobotError, 'heading to'):
            self.session.command('drive', {'left': 10, 'right': 10})
        self.client.place(5, 0, 0, ON_CHARGER)
        self.tick()
        result = self.session.status()['docking']
        self.assertEqual((result['state'], result['active']), ('completed', False))
        self.assertEqual(self.client.commands[-1], ('stop',))

    def test_platform_edge_cliff_is_ignored_only_near_the_charger(self):
        self.remember_charger()
        self.client.place(100, 0, 0)
        self.session.command('return_to_charger', {})
        self.client.place(10, 0, 0, 0x4000)       # front sensor over the platform edge
        self.tick()
        self.assertIsNotNone(self.session.docking)
        self.assertLess(self.client.commands[-1][1], 0)
        self.client.place(60, 0, 0, 0x4000)       # a real drop ahead, far from the charger
        self.tick()
        self.assertIsNone(self.session.docking)
        self.assertIn('edge', self.session.docking_result['reason'])

    def test_overshoot_timeout_pickup_and_stop_abort(self):
        for trigger, reason in ((lambda: self.client.place(-45, 0, 0), 'not detected'),
                                (lambda: self.client.place(60, 0, 0, PICKED_UP), 'picked up'),
                                (lambda: [self.tick(1.0) for _ in range(10)], 'Timed out'),
                                (lambda: self.session.command('stop', {}), 'Stop')):
            # A previous near-platform abort restored protection; receive its state.
            self.now += .03
            self.session.state_at = self.now
            self.remember_charger()
            self.client.place(100, 0, 0)
            self.session.command('return_to_charger', {})
            trigger()
            self.tick()
            self.assertIsNone(self.session.docking)
            self.assertIn(reason, self.session.docking_result['reason'])
            self.assertEqual(self.client.commands[-1], ('stop',))

    def test_off_axis_starts_with_navigation_to_predock_then_reverses(self):
        self.remember_charger()
        self.client.place(150, 60, 1.0)
        self.session.pose_reference = 'a' * 32
        with patch('cozmonaute.robot.threading.Thread'):
            self.session.command('return_to_charger', {})
        self.assertEqual(self.session.docking['phase'], 'approach')
        goal = self.session.navigation.request.goal
        self.assertEqual(tuple(round(v, 3) for v in goal), (100.0, 0.0, 0.0))
        self.session.navigation.state = 'completed'
        self.tick()
        self.assertEqual(self.session.docking['phase'], 'reverse')

    def test_failed_approach_ends_docking(self):
        self.remember_charger()
        self.client.place(150, 60, 1.0)
        self.session.pose_reference = 'a' * 32
        with patch('cozmonaute.robot.threading.Thread'):
            self.session.command('return_to_charger', {})
        self.session.navigation.finish('failed', 'no_observed_progress')
        self.tick()
        self.assertEqual(self.session.docking_result['state'], 'failed')
        self.assertIn('Approach', self.session.docking_result['reason'])


if __name__ == '__main__':
    unittest.main()


class CompanionRechargeTests(DockingFixture, unittest.TestCase):
    def companion_tick(self, voltage):
        """The voltage stays there long enough to count (filtered, then BATTERY_LOW_FOR)."""
        self.client.battery_voltage = voltage
        self.session._companion_react = lambda situation, client, now: self.reactions.append(situation)
        self.session.lifecycle = 'awake'
        with patch('cozmonaute.robot.threading.Thread'):
            for _ in range(24):
                self.now += .5
                self.session.state_at = self.now
                self.session._track_battery(False, voltage, self.now)
                self.session._brain_tick(self.now)

    def setUp(self):
        super().setUp()
        self.reactions = []
        self.remember_charger()
        self.client.place(150, 60, 1.0)
        self.client.accel = SimpleNamespace(x=0.0, y=0.0, z=10300.0)
        self.session.pose_reference = 'a' * 32
        self.session.brain.start(self.now)
        self.tick()

    def explicit_return(self):
        self.session._go_home(self.client, self.now, keep_companion=True)
        self.session.state_at = self.now + .6
        self.session._intention_tick(self.now + .6)

    def test_critical_battery_tires_the_eyes_and_explicit_return_keeps_the_companion(self):
        self.companion_tick(3.5)
        self.assertIsNone(self.session.docking, 'no autonomous return in the single engine')
        self.assertEqual(self.session._tiredness(), 2)
        self.explicit_return()
        self.assertIsNotNone(self.session.docking)
        self.assertEqual(self.session.docking['phase'], 'approach')
        self.assertTrue(self.session.brain.enabled)

    def test_obsolete_wheel_setting_does_not_prevent_explicit_return(self):
        self.session.command('companion_settings', {'wheels': False})
        self.companion_tick(3.5)
        self.explicit_return()
        self.assertIsNotNone(self.session.docking)
        self.assertTrue(self.session.companion_wheels)

    def test_thresholds_are_adjustable_and_validated(self):
        self.session.command('companion_settings', {'battery_low': 4.0, 'battery_critical': 3.9})
        self.companion_tick(3.85)
        self.assertEqual(self.session._tiredness(), 2)
        self.explicit_return()
        self.assertIsNotNone(self.session.docking)
        for bad in ({'battery_critical': 4.2}, {'battery_low': 5.0}, {'unknown': 1}):
            with self.assertRaises(ValueError):
                self.session.command('companion_settings', bad)


class ChargerSearchTests(DockingFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from cozmonaute.perception import Sighting
        self.Sighting = Sighting
        self.session._marker_catalog = object()          # catalog present
        self.client.set_head_angle = lambda angle: None
        self.client.set_lift_height = lambda mm: self.client.commands.append(('lift', mm))
        self.client.enable_camera = lambda enabled: None
        self.client.place(200, 0, 0)
        self.session.pose_reference = 'a' * 32
        self.seen = []                                    # what each look returns
        self.arrive = True                                # navigation reaches its goal
        self.charger_reachable = True
        self.goals = []
        self.marker = (-33.0, -5.0)
        self.dock = (-1.0, 2.0)

        def look(run, client, generation):
            if self.seen:
                found = self.seen.pop(0)
            else:   # while mounting, the marker in front of the robot keeps being seen
                found = self.charger(1) if run.get('mode') == 'mount' else []
            run['sightings'].extend(found)
            run['last_found'] = len(found)
            run['worker'] = None
        self.session._look_for_charger = look
        self.threads = patch('cozmonaute.robot.threading.Thread',
                             side_effect=lambda target, args, daemon: SimpleNamespace(start=lambda: target(*args), is_alive=lambda: False))
        self.threads.start()

    def tearDown(self):
        self.threads.stop()
        super().tearDown()

    def charger(self, n):
        return [self.Sighting('charger', 'MARKER_CHARGER', -33.0, -5.0, (0.0,), 230.0, 0.0, 0.0) for _ in range(n)]

    def events(self):
        return [e['message'] for e in self.session.event_journal.records()]

    def run_ticks(self, count, turn=0.0):
        for _ in range(count):
            self.now += .1
            self.session.state_at = self.now
            h = self.client.pose.rotation.angle_z.radians
            run = self.session.charger_search
            phase = run and run['phase']
            if phase == 'turn':
                self.client.pose.rotation.angle_z.radians = angle(h + turn)   # the robot reports wrapped angles
            elif phase == 'center':
                self.client.pose.rotation.angle_z.radians = run['target_heading']
            elif phase in ('approach', 'retry_drive', 'relocate'):
                self.client.pose.position.x += 4 * math.cos(h)
                self.client.pose.position.y += 4 * math.sin(h)
            elif phase == 'backup':
                self.client.pose.position.x -= 3 * math.cos(h)
                self.client.pose.position.y -= 3 * math.sin(h)
                if self.charger_reachable and self.client.pose.position.x <= self.dock[0] + 1:
                    self.client.robot_status = ON_CHARGER
            elif phase in ('mount_nav', 'turn_away') and self.session.navigation.state != 'completed':
                request = self.session.navigation.request
                if self.arrive and request is not None:
                    self.goals.append((phase, request.goal))
                    goal = request.goal
                    self.client.place(goal[0], goal[1], goal[2])
                    self.session.navigation.state = 'completed'
                elif not self.arrive:
                    self.session.navigation.state = 'failed'
            self.session._charger_search_tick(self.now)
            self.session._docking_tick(self.now)

    def marker_distances(self):
        """Distance from the true marker to each approach goal."""
        return [round(math.hypot(g[0] - self.marker[0], g[1] - self.marker[1])) for phase, g in self.goals
                if phase == 'mount_nav']

    def test_finds_charger_then_aligns_closer_and_backs_on(self):
        self.client.place(380, 40, 0)
        self.seen = [[], [], self.charger(1), [], self.charger(1), self.charger(1)]
        self.session.command('find_charger', {})
        self.run_ticks(600, turn=.2)
        self.assertEqual(self.session.charger_search_result['state'], 'completed', self.events())
        self.assertTrue(self.client.robot_status & ON_CHARGER)
        # The search drives to ~260 mm, then one 110 mm step along the line of sight;
        # within 165 mm the orientation is trusted and the robot lines up at 120 mm.
        self.assertEqual(self.marker_distances(), [153, 120])
        self.assertIn(('lift', 32.0), self.client.commands)      # lift kept down (treads slipped at 45 mm)
        backups = [cmd for cmd in self.client.commands if cmd[0] == 'drive' and cmd[1] < 0 and cmd[2] < 0]
        self.assertTrue(backups and all(-37 <= cmd[1] <= -23 and -37 <= cmd[2] <= -23 for cmd in backups))
        self.assertEqual(self.session.charger_home_source, 'vision')

    def test_far_wrong_orientation_is_corrected_from_closer(self):
        self.client.place(300, 120, 0)
        wrong = [self.Sighting('charger', 'MARKER_CHARGER', -33.0, -5.0, (.5,), 300.0, 0.0, 0.0)]
        self.seen = [wrong, wrong, wrong]                  # 29° off from far, then the true marker
        self.session.command('find_charger', {})
        self.run_ticks(600, turn=.2)
        self.assertEqual(self.session.charger_search_result['state'], 'completed', self.events())
        self.assertAlmostEqual(self.session.charger_home[2], 0.0, delta=.01)
        approach = [g for phase, g in self.goals if phase == 'mount_nav']
        # Far orientations are ignored (line of sight); up close the robot lines up on the axis.
        self.assertTrue(all(abs(angle(g[2] - (.5 + math.pi))) > .1 for g in approach))
        self.assertAlmostEqual(approach[-1][2], angle(math.pi), delta=.01)
        self.assertAlmostEqual(approach[-1][1], -5.0, delta=1)

    def test_blocked_approach_retries_then_gives_up(self):
        self.seen = [self.charger(1)] * 3
        self.arrive = False
        self.session.command('find_charger', {})
        self.run_ticks(300, turn=.2)
        self.assertEqual(self.session.charger_search_result['state'], 'failed')
        self.assertIn('blocked', self.session.charger_search_result['reason'])
        self.assertEqual(sum('trying again' in e for e in self.events()), 2)

    def test_backup_missing_the_charger_drives_forward_and_tries_again(self):
        self.charger_reachable = False
        self.seen = [self.charger(1)] * 3
        self.session.command('find_charger', {})
        self.run_ticks(800, turn=.2)
        self.assertEqual(self.session.charger_search_result['state'], 'failed')
        self.assertIn('not reached', self.session.charger_search_result['reason'])
        forward = [cmd for cmd in self.client.commands if cmd[0] == 'drive' and cmd[1] == cmd[2] == 40.0]
        self.assertTrue(forward)
        # After driving forward the robot turns back to face the marker before looking.
        turns = [g for phase, g in self.goals if phase == 'turn_away']
        self.assertTrue(any(abs(angle(g[2] - math.pi)) < .05 for g in turns[1:]))

    def test_first_contact_is_pushed_home_and_must_hold(self):
        self.seen = [self.charger(1)] * 3
        self.session.command('find_charger', {})
        phases = []
        for _ in range(600):
            run = self.session.charger_search
            if run and run['phase'] == 'seated' and 'flicker' not in phases:
                phases.append('flicker')
                self.client.robot_status = 0           # contact lost at the platform edge
            if run:
                phases.append(run['phase'])
            self.run_ticks(1, turn=.2)
            if self.session.charger_search is None:
                break
        self.assertIn('seat', phases)
        self.assertIn('backup', phases)
        self.assertIn('seated', phases)
        self.assertIn('Charger contact lost: trying again', self.events())
        self.assertEqual(self.session.charger_search_result['state'], 'completed', self.events())
        self.assertFalse(any(type(p).__name__ == 'EnableStopOnCliff' and not p.enable
                             for p in self.client.conn.sent))

    def test_pitched_back_aborts_the_backup(self):
        self.seen = [self.charger(1)] * 3
        self.session.command('find_charger', {})
        for _ in range(400):
            run = self.session.charger_search
            if run and run['phase'] == 'backup':
                self.client.pose_pitch = SimpleNamespace(radians=-.4)
            self.run_ticks(1, turn=.2)
            if any('penche' in e for e in self.events()):
                break
        self.assertTrue(any('tilts' in e for e in self.events()))

    def test_search_lowers_the_lift_out_of_the_camera_view(self):
        self.session.command('find_charger', {})
        self.assertIn(('lift', 32), self.client.commands)

    def test_moves_twice_to_look_again_then_gives_up(self):
        self.session.command('find_charger', {})
        self.run_ticks(1200, turn=.2)
        self.assertEqual(self.session.charger_search_result['state'], 'failed')
        self.assertIn('not found', self.session.charger_search_result['reason'])
        self.assertEqual(sum('another turn' in e for e in self.events()), 2)
        self.assertEqual(self.client.commands[-1], ('stop',))

    def test_forced_visual_mount_keeps_the_odometry_home(self):
        self.remember_charger()
        self.client.place(150, 0, 0)
        self.session.command('find_charger', {'visual': True})
        self.seen = [self.charger(1)] * 3
        self.charger_reachable = False
        self.run_ticks(60, turn=.2)
        self.assertEqual(self.session.charger_home_source, 'odometry')
        self.assertEqual(self.session.charger_home[:3], (0, 0, 0))

    def test_known_odometry_home_docks_without_searching(self):
        self.remember_charger()
        self.client.place(150, 0, 0)
        self.session.command('find_charger', {})
        self.assertIsNone(self.session.charger_search)
        self.assertIsNotNone(self.session.docking)
        self.session._finish_docking('stopped', 'test')
        self.session.command('find_charger', {'visual': True})
        self.assertIsNotNone(self.session.charger_search)

    def test_pickup_aborts_and_requirements_are_checked(self):
        self.session.command('find_charger', {})
        self.client.robot_status = PICKED_UP
        self.run_ticks(1)
        self.assertEqual(self.session.charger_search_result['state'], 'failed')
        self.client.robot_status = ON_CHARGER
        with self.assertRaisesRegex(RobotError, 'already on his charger'):
            self.session.command('find_charger', {})
        self.client.robot_status = 0
        self.session._marker_catalog = None
        self.session.media.originals = lambda: None
        with self.assertRaisesRegex(RobotError, 'Marker catalog'):
            self.session.command('find_charger', {})
