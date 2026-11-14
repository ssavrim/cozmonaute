"""Explicit local enrollment using OpenCV LBPH; no data leaves this machine."""
import os
from pathlib import Path
import threading
import uuid


class FaceRegistry:
    def __init__(self, cv2):
        self.cv2 = cv2
        self.root = Path(os.environ.get('COZMO_FACE_DIR', Path.home() / '.local/share/cozmo-console/faces'))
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
                    sample = self.cv2.imread(str(folder / 'face.png'), self.cv2.IMREAD_GRAYSCALE)
                    if not name or sample is None: continue
                    faces.append(sample); labels.append(num); names[num] = name
                except OSError:
                    continue
        model = None
        if faces:
            model = self.cv2.face.LBPHFaceRecognizer_create()
            model.train(faces, np.asarray(labels, dtype=np.int32))
        with self.lock:
            self.labels, self.model = names, model

    def enroll(self, name, crop):
        if not isinstance(name, str) or not name.strip() or len(name) > 40:
            raise ValueError('Nom de 1 à 40 caractères requis.')
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        folder = self.root / uuid.uuid4().hex
        folder.mkdir(mode=0o700)
        try:
            (folder / 'name.txt').write_text(name.strip(), encoding='utf-8')
            os.chmod(folder / 'name.txt', 0o600)
            if not self.cv2.imwrite(str(folder / 'face.png'), crop):
                raise OSError('Échec de sauvegarde du visage.')
            os.chmod(folder / 'face.png', 0o600)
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
