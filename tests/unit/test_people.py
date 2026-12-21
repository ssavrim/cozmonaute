"""People: someone known, a stranger tamed within the visit, making acquaintance, several people
(docs/use-cases/b-people.md, B1, B2, B3, B6)."""
import unittest


class RegistryTests(unittest.TestCase):
    def test_several_samples_are_one_person(self):
        import os
        import tempfile
        from unittest.mock import patch
        import numpy as np
        try:
            import cv2
            cv2.face
        except (ImportError, AttributeError):
            self.skipTest('OpenCV face module unavailable')
        from cozmonaute.face_registry import FaceRegistry
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'COZMO_FACE_DIR': tmp}):
            registry = FaceRegistry(cv2)
            rng = np.random.default_rng(1)
            crops = [rng.integers(0, 255, (128, 128), dtype=np.uint8) for _ in range(3)]
            registry.enroll('Léa', crops)
            folder = os.path.join(tmp, os.listdir(tmp)[0])
            self.assertEqual(sorted(os.listdir(folder)), ['face-1.png', 'face-2.png', 'face.png', 'name.txt'])
            self.assertEqual(FaceRegistry(cv2).labels, {0: 'Léa'})
            self.assertEqual(registry.identify(crops[1]), 'Léa')


if __name__ == '__main__':
    unittest.main()
