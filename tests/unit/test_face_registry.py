import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


class FaceRegistryTest(unittest.TestCase):
    def test_enroll_identify_delete(self):
        import cv2
        import numpy as np
        from cozmonaute.face_registry import FaceRegistry
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'COZMO_FACE_DIR': directory + '/faces'}):
            registry = FaceRegistry(cv2)
            image = np.tile(np.arange(128, dtype=np.uint8), (128, 1))
            self.assertIsNone(registry.identify(image))
            registry.enroll('Test', image)
            self.assertEqual(registry.identify(image), 'Test')
            registry.clear()
            self.assertIsNone(registry.identify(image))
            self.assertFalse(Path(directory, 'faces').exists())

if __name__ == '__main__': unittest.main()
