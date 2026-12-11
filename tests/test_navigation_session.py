import http.client
from http.server import ThreadingHTTPServer
import json
import math
from types import SimpleNamespace
import threading
import unittest
from unittest.mock import patch

from cozmonaute.__main__ import make_handler
from cozmonaute.navigation import plan_navigation
from cozmonaute.robot import RobotError, RobotSession


class NavigationRobot:
    def __init__(self):
        self.conn = SimpleNamespace(CONNECTED=3, state=3)
        self.robot_status = 0
        self.battery_voltage = 4.0
        self.commands = []
        self.pose = SimpleNamespace(position=SimpleNamespace(x=0.0, y=0.0), origin_id=1,
                                    rotation=SimpleNamespace(angle_z=SimpleNamespace(radians=0.0)))
        self.pose_frame_id = 5
        self.left_wheel_speed = SimpleNamespace(mmps=0.0)
        self.right_wheel_speed = SimpleNamespace(mmps=0.0)
        self.head_angle = SimpleNamespace(radians=0.0)
        self.lift_position = SimpleNamespace(height=SimpleNamespace(mm=40.0))

    def drive_wheels(self, left, right):
        self.commands.append(('drive', left, right))

    def stop_all_motors(self):
        self.commands.append(('stop',))

    def cancel_anim(self):
        self.commands.append(('cancel',))

    def disconnect(self):
        self.commands.append(('disconnect',))
        self.conn.state = 0

    def stop(self):
        self.commands.append(('close',))


def navigation_data(reference):
    return {'origin_id': 1, 'session_reference': reference,
            'goal': {'x_mm': 150, 'y_mm': 0, 'heading_rad': 0},
            'map': {'bounds_mm': [-100, -200, 300, 200], 'obstacles_mm': [], 'clearance_mm': 40}}


class NavigationSessionTests(unittest.TestCase):
    def setUp(self):
        self.session = RobotSession()
        self.session.closed.set()
        self.session.watchdog.join(timeout=1)
        self.now = 1000.0
        self.clock = patch('cozmonaute.robot.time.monotonic', side_effect=lambda: self.now)
        self.clock.start()
        self.client = NavigationRobot()
        self.session.client = self.client
        self.session.phase = 'connected'
        self.session.state_at = self.now

    def tearDown(self):
        try:
            self.session.close()
        finally:
            self.clock.stop()

    def start(self):
        self.session.command('navigate', navigation_data(self.session.pose_reference))
        self.session.navigation_worker.join(timeout=3)
        self.assertFalse(self.session.navigation_worker.is_alive())
        self.assertEqual(self.session.navigation.state, 'turning', self.session.navigation.snapshot())

    def test_normal_command_plans_then_drives_and_manual_drive_preempts(self):
        self.start()
        self.assertFalse(any(c[0] == 'drive' for c in self.client.commands))
        self.session._navigation_tick(self.now)
        self.assertEqual(self.client.commands[-1], ('drive', 40, 40))
        self.assertAlmostEqual(self.session.drive_deadline, self.now + .35)
        status = self.session.status()
        self.assertEqual(status['navigation']['goal']['x_mm'], 150)
        self.assertEqual(status['telemetry']['origin_id'], 1)
        self.assertEqual(status['telemetry']['pose_frame_id'], 5)
        self.assertEqual(status['telemetry']['pose_reference'], self.session.pose_reference)
        diagnostic = self.session.diagnostics()
        self.assertEqual(diagnostic['features']['navigation'], 'driving')
        self.assertNotIn(self.session.pose_reference, json.dumps(diagnostic))
        self.assertNotIn('path_mm', json.dumps(diagnostic))
        self.session.command('drive', {'left': 10, 'right': 20})
        self.assertEqual(self.session.navigation.state, 'cancelled')
        self.assertEqual(self.session.navigation.reason, 'manual_drive')
        self.assertEqual(self.client.commands[-1], ('drive', 10, 20))
        count = len(self.client.commands)
        self.now += .1
        self.session._navigation_tick(self.now)
        self.assertEqual(len(self.client.commands), count)

    def test_invalid_requests_and_invalid_manual_drive_have_no_motor_effect(self):
        bad = navigation_data(self.session.pose_reference)
        bad['goal']['x_mm'] = float('nan')
        with self.assertRaises(ValueError):
            self.session.command('navigate', bad)
        self.assertEqual(self.client.commands, [])
        self.start()
        count = len(self.client.commands)
        for value in (True, 10**1000):
            with self.subTest(value=type(value).__name__), self.assertRaises(ValueError):
                self.session.command('drive', {'left': value, 'right': 0})
        self.assertTrue(self.session.navigation.active)
        self.assertEqual(len(self.client.commands), count)
        with self.assertRaises(RobotError):
            self.session.command('head', {'degrees': 0})
        self.assertEqual(len(self.client.commands), count)

    def test_stop_during_blocked_planning_remains_responsive_and_discards_late_result(self):
        entered, release = threading.Event(), threading.Event()

        def blocked(request, pose):
            entered.set()
            if not release.wait(3):
                raise RuntimeError('test planner was not released')
            return plan_navigation(request, pose)

        with patch('cozmonaute.session.navigating.plan_navigation', side_effect=blocked):
            self.session.command('navigate', navigation_data(self.session.pose_reference))
            self.assertTrue(entered.wait(1))
            try:
                self.session.command('stop', {})
                self.assertEqual(self.session.navigation.state, 'cancelled')
                count = len(self.client.commands)
            finally:
                release.set()
                self.session.navigation_worker.join(timeout=3)
        self.session._navigation_tick(self.now)
        self.assertEqual(len(self.client.commands), count)
        self.assertEqual(self.session.navigation.reason, 'requested_stop')

    def test_origin_change_and_unsafe_packets_cancel_before_another_drive(self):
        for field, value, expected in [('origin', 2, 'origin_changed'), ('flags', 8, 'picked_up_cliff_or_charger')]:
            with self.subTest(field=field):
                self.client.pose.origin_id = 1
                self.client.robot_status = 0
                self.start()
                if field == 'origin':
                    self.client.pose.origin_id = value
                else:
                    self.client.robot_status = value
                count = sum(c[0] == 'drive' for c in self.client.commands)
                self.session._on_state(self.client)
                self.assertEqual(self.session.navigation.state, 'failed')
                self.assertEqual(self.session.navigation.reason, expected)
                self.assertEqual(sum(c[0] == 'drive' for c in self.client.commands), count)
                self.assertEqual(self.client.commands[-1], ('stop',))

    def test_stale_pose_replaced_connection_and_wheel_error_are_terminal(self):
        for problem in ('stale', 'connection', 'wheel_error'):
            with self.subTest(problem=problem):
                self.session.client = self.client
                self.session.state_at = self.now
                self.start()
                if problem == 'stale':
                    self.now += .6
                elif problem == 'connection':
                    self.session.client = NavigationRobot()
                patcher = patch.object(self.client, 'drive_wheels', side_effect=OSError('fixture')) if problem == 'wheel_error' else None
                if patcher:
                    patcher.start()
                try:
                    self.session._navigation_tick(self.now)
                finally:
                    if patcher:
                        patcher.stop()
                self.assertEqual(self.session.navigation.state, 'failed')
                expected = {'stale': 'link_or_pose_stale', 'connection': 'connection_changed',
                            'wheel_error': 'wheel_command_failed'}[problem]
                self.assertEqual(self.session.navigation.reason, expected)
                if problem == 'connection':
                    self.assertEqual(self.session.client.commands, [])
                    self.assertEqual(self.client.commands[-1], ('stop',))
        self.session.client = self.client

    def test_watchdog_lease_expiry_stops_without_restarting_navigation(self):
        self.start()
        self.session._navigation_tick(self.now)
        self.now += .4
        self.session.state_at = self.now
        closed = self.session.closed

        class OneIteration:
            calls = 0

            def wait(self, _timeout):
                self.calls += 1
                return self.calls > 1

        self.session.closed = OneIteration()
        try:
            count = sum(c[0] == 'drive' for c in self.client.commands)
            self.session._watchdog()
            self.assertEqual(self.session.navigation.reason, 'command_lease_expired')
            self.assertEqual(sum(c[0] == 'drive' for c in self.client.commands), count)
        finally:
            self.session.closed = closed

    def test_initial_preconditions_reject_unknown_pose_wrong_origin_charger_and_low_battery(self):
        for change in ('pose', 'origin', 'charger', 'battery', 'stale'):
            with self.subTest(change=change):
                robot = NavigationRobot()
                self.session.client, self.session.state_at = robot, self.now
                if change == 'pose':
                    robot.pose.rotation.angle_z.radians = math.nan
                elif change == 'origin':
                    robot.pose.origin_id = 2
                elif change == 'charger':
                    robot.robot_status = 0x1000
                elif change == 'battery':
                    robot.battery_voltage = 3.2
                elif change == 'stale':
                    self.session.state_at -= .6
                with self.assertRaises(RobotError):
                    self.session.command('navigate', navigation_data(self.session.pose_reference))
                self.assertEqual(robot.commands, [])
        self.session.client = self.client

    def test_http_entry_point_accepts_bounded_map_and_exposes_navigation_status(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(self.session))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=3)
        try:
            payload = json.dumps(navigation_data(self.session.pose_reference)).encode() + b' ' * 4500
            connection.request('POST', '/api/command/navigate', payload, {'Content-Type': 'application/json'})
            response = connection.getresponse()
            self.assertEqual(response.status, 200, response.read())
            self.session.navigation_worker.join(timeout=3)
            connection.request('GET', '/api/status')
            response = connection.getresponse()
            status = json.loads(response.read())
            self.assertEqual(status['navigation']['state'], 'turning')
            connection.request('POST', '/api/command/navigation_stop', b'{}', {'Content-Type': 'application/json'})
            response = connection.getresponse()
            self.assertEqual(response.status, 200, response.read())
            self.assertEqual(self.session.navigation.state, 'cancelled')
        finally:
            connection.close()
            server.shutdown()
            server.server_close()
            thread.join()

    def test_previous_connection_request_is_rejected_when_origin_number_is_reused(self):
        previous = navigation_data(self.session.pose_reference)
        self.session._disconnect_now()
        self.assertNotEqual(previous['session_reference'], self.session.pose_reference)
        self.client = NavigationRobot()
        self.session.client = self.client
        self.session.phase = 'connected'
        self.session.state_at = self.now
        with self.assertRaisesRegex(RobotError, 'reference'):
            self.session.command('navigate', previous)
        self.assertEqual(self.client.commands, [])
        self.start()

    def test_pickup_and_origin_changes_invalidate_the_reference_exposed_by_status(self):
        self.session._on_state(self.client)
        previous = self.session.pose_reference
        self.client.robot_status = 8
        self.session._on_state(self.client)
        self.assertNotEqual(previous, self.session.pose_reference)
        picked_up = self.session.pose_reference
        self.client.robot_status = 0
        self.client.pose.origin_id = 2
        self.session._on_state(self.client)
        self.assertNotEqual(picked_up, self.session.pose_reference)

    def test_final_stop_send_failure_prevents_completed_result(self):
        data = navigation_data(self.session.pose_reference)
        data['goal']['x_mm'] = 0
        self.session.command('navigate', data)
        self.session.navigation_worker.join(timeout=3)
        with patch.object(self.client, 'stop_all_motors', side_effect=OSError('fixture')):
            for _ in range(3):
                self.now += .2
                self.session.state_at = self.now
                self.session._navigation_tick(self.now)
        self.assertEqual(self.session.navigation.state, 'failed')
        self.assertIn('stop_not_confirmed', self.session.navigation.reason)
        self.assertEqual(self.session.drive_deadline, 0)


if __name__ == '__main__':
    unittest.main()
