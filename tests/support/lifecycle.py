"""Test helpers shared by several test files (first written for test_lifecycle)."""
import threading
from collections import deque
from types import SimpleNamespace


class Connection:
    CONNECTED = 3
    state = 3

class Robot:
    def __init__(self):
        self.conn = Connection()
        self.robot_status = 0
        self.calls = []
        self.anim_controller = SimpleNamespace(queue=SimpleNamespace(lock=threading.Lock(), audio_queue=deque([None] * 4)))
    def stop_all_motors(self): self.calls.append('stop')
    def cancel_anim(self): self.calls.append('cancel')
    def enable_camera(self, value): self.camera_enabled = value
    def enable_animations(self, value): self.calls.append(('animations', value))
    def enable_procedural_face(self, value): self.calls.append(('face', value))
    def play_anim_ppclip(self, clip): self.calls.append('animation')
    def disconnect(self): self.calls.append('disconnect')
    def stop(self): self.calls.append('close')
