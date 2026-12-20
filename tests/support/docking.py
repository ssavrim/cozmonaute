"""Test helpers shared by several test files (first written for test_docking)."""
import threading
from types import SimpleNamespace
from unittest.mock import patch
from cozmonaute.robot import RobotSession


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
