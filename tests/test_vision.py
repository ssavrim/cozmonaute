import os
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from PIL import Image
from cozmonaute.vision import FaceVision


class BrokenDetector:
    def detectMultiScale(self, *args, **kwargs):
        raise RuntimeError('failed')


class VisionTests(unittest.TestCase):
    def test_failed_frame_does_not_refresh_observation(self):
        events = []
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'COZMO_FACE_DIR': tmp}):
            vision = FaceVision(lambda *args: events.append(args))
            try:
                vision.detector = BrokenDetector()
                vision.submit(Image.new('RGB', (100, 100)))
                deadline = time.monotonic() + 3
                while not vision.queue.empty() and time.monotonic() < deadline:
                    time.sleep(.02)
                time.sleep(.1)
                self.assertEqual(events, [])
            finally:
                vision.close()

if __name__ == '__main__': unittest.main()
