"""In-memory face detection with a bounded one-frame queue.

Every face in view is compared with the recorded ones; the comparison of a face it does not know is dropped at once,
never written (docs/requirements/ethics-privacy.md, ETH-05). Only the largest face of the latest frame stays in RAM,
for an enrollment the person asks for.
"""
import queue
import threading
import time
from .i18n import _


class FaceVision:
    def __init__(self, on_detection):
        import cv2
        self.cv2 = cv2
        self.detector = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
        if self.detector.empty():
            raise RuntimeError(_('The face detection model was not found.'))
        if not hasattr(cv2, 'face'):
            raise RuntimeError(_('The OpenCV recognition module is unavailable.'))
        from .face_registry import FaceRegistry
        self.registry = FaceRegistry(cv2)
        self.inference_lock = threading.Lock()
        self.latest_lock = threading.Lock()
        self.latest_crop = None
        self.latest_at = 0
        self.on_detection = on_detection
        self.queue = queue.Queue(maxsize=1)
        self.closed = threading.Event()
        self.previous_gray = None
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def submit(self, image, captured_at=None):
        if captured_at is None:
            captured_at = time.monotonic()
        try:
            self.queue.put_nowait((image.copy(), captured_at))
        except queue.Full:
            pass

    def run(self):
        import numpy as np
        while not self.closed.is_set():
            try:
                im, captured_at = self.queue.get(timeout=.3)
            except queue.Empty:
                continue
            try:
                with self.inference_lock:
                    gray = np.asarray(im.convert('L'))
                    small = self.cv2.resize(gray, (80, 60))
                    small = self.cv2.GaussianBlur(small, (5, 5), 0)
                    motion = 0.0
                    if self.previous_gray is not None:
                        diff = self.cv2.absdiff(small, self.previous_gray)
                        motion = float((diff > 25).mean())
                    self.previous_gray = small
                    faces = self.detector.detectMultiScale(gray, scaleFactor=1.12, minNeighbors=5, minSize=(24, 24))
                    result = [[int(n) for n in face] for face in faces]
                    now = captured_at
                    crop = None
                    identity = None
                    names = []
                    if result:
                        largest = max(range(len(result)), key=lambda i: result[i][2] * result[i][3])
                        for i, (x, y, w, h) in enumerate(result):
                            face = self.cv2.resize(gray[y:y+h, x:x+w], (128, 128))
                            names.append(self.registry.identify(face))
                            if i == largest:
                                crop = face
                        identity = names[largest]
                with self.latest_lock:
                    self.latest_crop, self.latest_at = crop, now
                self.on_detection(result, im.width, im.height, now, identity, motion, names)
            except Exception:
                # Do not refresh observation timestamps after a failed frame.
                # The supervisor will stop once the last valid frame is stale.
                with self.latest_lock:
                    self.latest_crop = None

    def latest_face(self, max_age=2.0):
        """(copy of the largest face of the latest frame, its time), or None when no face is recent."""
        with self.latest_lock:
            if self.latest_crop is None or time.monotonic() - self.latest_at > max_age:
                return None
            return self.latest_crop.copy(), self.latest_at

    def enroll(self, name, crops=None):
        """Record a face under a name: the given samples, or the latest face."""
        if not crops:
            latest = self.latest_face()
            if latest is None:
                raise ValueError(_('No recent face in the camera.'))
            crops = [latest[0]]
        self.registry.enroll(name, crops)

    def close(self):
        self.closed.set()
        self.thread.join(timeout=2)
