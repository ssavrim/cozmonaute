"""Test helpers shared by several test files (first written for test_robot)."""
from types import SimpleNamespace


class Connection:
    CONNECTED = 3
    state = 3
    def __init__(self): self.sent = []
    def send(self, packet): self.sent.append(packet)

class FakeRobot:
    def __init__(self):
        self.conn = Connection()
        self.commands = []
        self.robot_status = 0
        self.cliff_raw = 920
        self.battery_voltage = 4.0
    def drive_wheels(self, left, right, **kwargs): self.commands.append(('drive', left, right))
    def set_cube_lights(self, object_id, states, **kwargs):
        from pycozmo.protocol_encoder import CubeId, CubeLights
        self.conn.send(CubeId(object_id=object_id))
        self.conn.send(CubeLights(states=states))
    def stop_all_motors(self): self.commands.append(('stop',))
    def cancel_anim(self): self.commands.append(('cancel',))
    def set_head_angle(self, angle, **kwargs): self.commands.append(('head', angle))
    def set_volume(self, value): self.commands.append(('volume', value))
    def disconnect(self): self.commands.append(('disconnect',))
    def stop(self): self.commands.append(('close',))

def place(client, x=0.0, y=0.0, heading=0.0, origin=1, left=0.0, right=0.0):
    """Give the fake robot a pose and wheel speeds."""
    client.pose = SimpleNamespace(position=SimpleNamespace(x=x, y=y),
                                  rotation=SimpleNamespace(angle_z=SimpleNamespace(radians=heading)), origin_id=origin)
    client.pose_frame_id = 0
    client.left_wheel_speed, client.right_wheel_speed = SimpleNamespace(mmps=left), SimpleNamespace(mmps=right)

def drive_path(session, client, points):
    """Record a path the robot drove (floor it stood on)."""
    for x, y, heading in points:
        place(client, x, y, heading)
        session.table.note_pose(x, y, heading, 1)
