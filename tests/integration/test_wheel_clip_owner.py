"""A wheel clip queued by a short-lived thread keeps playing with the real controller."""
import unittest
from threading import Thread, current_thread

from cozmonaute.pycozmo_ext.anim_controller import AnimationController
from pycozmo.protocol_encoder import EndAnimation

from cozmonaute.protection import _keep_wheel_clip


class FakeConnection:
    def __init__(self):
        self.sent = []

    def send(self, pkt):
        self.sent.append(pkt)

    def post_event(self, *args):
        pass


class FakeClient:
    def __init__(self):
        self.conn = FakeConnection()
        self.pose = type('Pose', (), {'origin_id': 1})()
        self.anim_controller = AnimationController(self)
        self.unsafe = None

    def _wheel_motion_error(self, origin_id=None):
        return self.unsafe

    def stop_all_motors(self):
        pass


class WheelClipOwnerTests(unittest.TestCase):
    def queue_from_a_thread_that_exits(self):
        client = FakeClient()
        controller = client.anim_controller
        controller.thread = current_thread()  # Stands for the running animation thread.
        controller.enable_animations(True)

        def queue():
            with controller.animation_submission(True, 30):
                controller.play_anim_frame(None, None, ())
            _keep_wheel_clip(client)

        worker = Thread(target=queue)
        worker.start()
        worker.join()
        return client

    def ended(self, client):
        return any(isinstance(pkt, EndAnimation) for pkt in client.conn.sent)

    def test_clip_survives_its_caller(self):
        client = self.queue_from_a_thread_that_exits()
        client.anim_controller._run_frame()
        self.assertFalse(self.ended(client))

    def test_unsafe_state_still_cancels_it(self):
        client = self.queue_from_a_thread_that_exits()
        client.unsafe = 'The robot detects a cliff.'
        client.anim_controller._run_frame()
        self.assertTrue(self.ended(client))


if __name__ == '__main__':
    unittest.main()
