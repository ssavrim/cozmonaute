"""Test helpers shared by several test files (first written for test_game_session)."""
from types import SimpleNamespace


class GameClient:
    def __init__(self):
        self.sent = []
        self.calls = []
        self.conn = SimpleNamespace(CONNECTED=3, state=3, send=self.sent.append)
        self.robot_status = 0
        self.cliff_raw = 920
        self.battery_voltage = 4.0
    def set_cube_lights(self, object_id, states, **kwargs):
        from pycozmo.protocol_encoder import CubeId, CubeLights
        self.conn.send(CubeId(object_id=object_id))
        self.conn.send(CubeLights(states=states))
    def cancel_anim(self): self.calls.append('cancel')
    def stop_all_motors(self): self.calls.append('stop')
    def disconnect(self): self.calls.append('disconnect')
    def stop(self): self.calls.append('close')
