"""Explicit local enrollment using OpenCV LBPH; no data leaves this machine."""
import os
from pathlib import Path
import threading
import uuid
from .i18n import _
from .paths import app_data_path


class FaceRegistry:
    def __init__(self, cv2):
        self.cv2 = cv2
        override = os.environ.get('COZMO_FACE_DIR')
        self.root = Path(override) if override else app_data_path('faces', historical_first=True)
        self.lock = threading.Lock()
        self.labels = {}
        self.model = None
        self._train()

    def _train(self):
        import numpy as np
        faces, labels, names = [], [], {}
        if self.root.is_dir():
            for num, folder in enumerate(sorted(self.root.iterdir())):
                if not folder.is_dir(): continue
                try:
                    name = (folder / 'name.txt').read_text(encoding='utf-8').strip()
                    # face.png, then the other samples of the same enrollment (face-1.png, …).
                    samples = [self.cv2.imread(str(path), self.cv2.IMREAD_GRAYSCALE)
                               for path in sorted(folder.glob('face*.png'))]
                    samples = [sample for sample in samples if sample is not None]
                    if not name or not samples: continue
                    for sample in samples:
                        faces.append(sample); labels.append(num)
                    names[num] = name
                except OSError:
                    continue
        model = None
        if faces:
            model = self.cv2.face.LBPHFaceRecognizer_create()
            model.train(faces, np.asarray(labels, dtype=np.int32))
        with self.lock:
            self.labels, self.model = names, model

    MAX_SAMPLES = 8

    @staticmethod
    def check_name(name):
        if not isinstance(name, str) or not name.strip() or len(name) > 40:
            raise ValueError(_('A name of 1 to 40 characters is required.'))

    def enroll(self, name, crops):
        """One person: a name and one or a few face samples (a single crop is accepted too)."""
        self.check_name(name)
        crops = [crops] if not isinstance(crops, (list, tuple)) else list(crops)[:self.MAX_SAMPLES]
        if not crops:
            raise ValueError(_('No recent face in the camera.'))
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        folder = self.root / uuid.uuid4().hex
        folder.mkdir(mode=0o700)
        try:
            (folder / 'name.txt').write_text(name.strip(), encoding='utf-8')
            os.chmod(folder / 'name.txt', 0o600)
            for i, crop in enumerate(crops):
                path = folder / ('face.png' if i == 0 else 'face-{}.png'.format(i))
                if not self.cv2.imwrite(str(path), crop):
                    raise OSError(_('Could not save the face.'))
                os.chmod(path, 0o600)
            self._train()
        except Exception:
            import shutil
            shutil.rmtree(folder, ignore_errors=True)
            raise

    def identify(self, crop):
        with self.lock:
            if self.model is None:
                return None
            label, distance = self.model.predict(crop)
            return self.labels.get(label) if distance < 60 else None

    def clear(self):
        import shutil
        if self.root.exists():
            shutil.rmtree(self.root)
        self._train()
