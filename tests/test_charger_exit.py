"""Descente du chargeur : protection de bord suspendue puis toujours rétablie."""
from types import SimpleNamespace
import unittest
import threading
from unittest.mock import patch

from cozmonaute.robot import RobotError, RobotSession

ON_CHARGER, PICKED_UP, CLIFF = 0x1000, 0x8, 0x4000


class ExitRobot:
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

    def drive_wheels(self, left, right): self.commands.append(('drive', left, right))
    def stop_all_motors(self): self.commands.append(('stop',))
    def cancel_anim(self): self.commands.append(('cancel',))
    def disconnect(self): self.conn.state = 0
    def stop(self): pass


class ChargerExitTests(unittest.TestCase):
    def setUp(self):
        self.session = RobotSession()
        self.session.closed.set()
        self.session.watchdog.join(timeout=1)
        self.now = 1000.0
        self.clock = patch('cozmonaute.robot.time.monotonic', side_effect=lambda: self.now)
        self.clock.start()
        self.client = ExitRobot()
        self.session.client = self.client
        self.session.phase = 'connected'
        self.session.state_at = self.now
        self.session.cliff_guard_requested_at = self.now - .1
        self.session.cliff_guard_receipt = threading.Event()
        self.session.cliff_guard_receipt.set()
        self.session.charger_present = self.session.charger_candidate = True

    def tearDown(self):
        self.clock.stop()

    def cliff_flags(self):
        return [p.enable for p in self.client.conn.sent if type(p).__name__ == 'EnableStopOnCliff']

    def test_failed_suspension_send_restores_protection_and_releases_activity(self):
        def send(packet):
            self.client.conn.sent.append(packet)
            if type(packet).__name__ == 'EnableStopOnCliff' and not packet.enable:
                raise OSError('fixture')
        self.client.conn.send = send
        with self.assertRaises(OSError):
            self.session.command('drive_off_charger', {})
        self.assertIsNone(self.session.charger_exit)
        self.assertEqual(self.session.charger_exit_result['state'], 'failed')
        self.assertEqual(self.cliff_flags(), [False, True])
        self.assertFalse(any(c[0] == 'drive' for c in self.client.commands))
        self.assertTrue(self.session.companion_wanted)

    def step(self, x, status, dt=0.1):
        self.now += dt
        self.session.state_at = self.now
        self.client.pose.position.x = x
        self.client.robot_status = status
        self.session._charger_exit_tick(self.now)

    def test_completes_after_extra_distance_and_restores_cliff_stop(self):
        self.session.command('drive_off_charger', {})
        self.assertEqual(self.cliff_flags(), [False])
        self.assertEqual(self.client.commands[-1], ('drive', 30.0, 30.0))
        self.step(4, 0)               # contacts lost at 4 mm
        self.step(22, CLIFF)          # platform edge seen as a cliff: keep going
        self.assertTrue(self.session.status()['charger_exit']['active'])
        self.step(63, CLIFF)
        self.assertEqual(self.session.charger_exit_result['state'], 'running')
        self.step(64.5, 0)
        result = self.session.status()['charger_exit']
        self.assertEqual((result['state'], result['active']), ('completed', False))
        self.assertEqual(self.cliff_flags(), [False, True])
        self.assertEqual(self.client.commands[-1], ('stop',))
        self.assertIs(self.session.charger_present, False)
        self.assertEqual(self.session.lifecycle, 'awake')

    def test_distance_cap_applies_even_if_contacts_lost_late(self):
        self.session.command('drive_off_charger', {})
        self.step(35, 0)
        self.step(90, 0)
        self.assertEqual(self.session.charger_exit_result['state'], 'completed')
        self.assertEqual(self.cliff_flags(), [False, True])

    def test_stuck_on_charger_fails(self):
        self.session.command('drive_off_charger', {})
        self.step(41, ON_CHARGER)
        self.assertEqual(self.session.charger_exit_result['reason'], 'Toujours sur le chargeur')
        self.assertEqual(self.cliff_flags(), [False, True])

    def test_pickup_stale_telemetry_and_timeout_abort(self):
        for trigger, reason in ((lambda: self.step(10, PICKED_UP), 'Robot soulevé, en chute ou couché : pose Cozmo à plat.'),
                                (lambda: self.session._charger_exit_tick(self.now + 1), 'Télémétrie indisponible ou trop ancienne.'),
                                (lambda: [self.step(1, ON_CHARGER, dt=0.5) for _ in range(13)], 'Délai dépassé')):
            self.client.robot_status = ON_CHARGER
            self.client.pose.position.x = 0
            self.session.state_at = self.now
            self.session.cliff_guard_requested_at = self.now - .1
            self.session.cliff_guard_receipt = threading.Event()
            self.session.cliff_guard_receipt.set()
            self.session.command('drive_off_charger', {})
            trigger()
            self.assertEqual(self.session.charger_exit_result['reason'], reason)
            self.assertIsNone(self.session.charger_exit)
            self.assertIs(self.cliff_flags()[-1], True)
            self.assertEqual(self.client.commands[-1], ('stop',))

    def test_stop_command_ends_exit_and_other_commands_are_refused(self):
        self.session.command('drive_off_charger', {})
        with self.assertRaisesRegex(RobotError, 'chargeur'):
            self.session.command('drive', {'left': 10, 'right': 10})
        self.session.command('stop', {})
        self.assertEqual(self.session.charger_exit_result['state'], 'stopped')
        self.assertEqual(self.cliff_flags(), [False, True])

    def test_disconnect_restores_cliff_stop(self):
        self.session.command('drive_off_charger', {})
        self.session._disconnect_now()
        self.assertEqual(self.cliff_flags(), [False, True])

    def test_preconditions(self):
        self.client.robot_status = 0
        with self.assertRaisesRegex(RobotError, 'pas sur son chargeur'):
            self.session.command('drive_off_charger', {})
        self.client.robot_status = ON_CHARGER | PICKED_UP
        with self.assertRaises(RobotError):
            self.session.command('drive_off_charger', {})
        self.assertEqual(self.cliff_flags(), [])
        self.assertNotIn(('drive', 30.0, 30.0), self.client.commands)

    def test_sleeping_robot_is_woken_like_other_manual_commands(self):
        self.client.enable_procedural_face = lambda enabled: self.client.commands.append(('face', enabled))
        self.session.lifecycle = 'asleep'
        self.session.command('drive_off_charger', {})
        self.assertEqual(self.session.lifecycle, 'awake')
        self.assertIn(('face', True), self.client.commands)
        self.assertEqual(self.cliff_flags(), [False])


if __name__ == '__main__':
    unittest.main()
