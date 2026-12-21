"""Test helpers shared by several test files (first written for test_program_session)."""
from types import SimpleNamespace
from support.game_session import GameClient


class ProgramClient(GameClient):
    def __init__(self):
        super().__init__()
        self.head_angle = SimpleNamespace(radians=0)
        self.lift_position = SimpleNamespace(height=SimpleNamespace(mm=32))
        self.anim_controller = SimpleNamespace(play_audio=lambda audio: self.calls.append(('audio', len(audio))))
    def enable_camera(self, enabled): self.calls.append(('camera', enabled))
    def drive_wheels(self, left, right): self.calls.append(('drive', left, right))
    def set_head_angle(self, angle): self.calls.append(('head', angle))
    def set_lift_height(self, mm): self.calls.append(('lift', mm))
    def enable_animations(self, value): self.calls.append(('animations', value))
    def enable_procedural_face(self, value): self.calls.append(('face_enabled', value))
    def set_all_backpack_lights(self, light): self.calls.append(('backpack', light))
    def play_anim_ppclip(self, clip): self.calls.append(('clip', len(clip.keyframes)))
