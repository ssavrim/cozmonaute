"""Local hand landmarks, using OpenCV dnn and separately installed ONNX files.

The tensor/anchor/ROI contracts follow the published MediaPipe graph descriptions
and OpenCV Zoo model descriptions linked in docs/feasibility/mediapipe.md. This is
an independent implementation; no third-party Python implementation is embedded.

Call detect from a vision worker, outside the robot lock, after face processing.
Calls are nonblocking when already busy; skipped frames return no observations.
The caller owns cv2.setNumThreads (the detector never changes global settings).
No image is retained, saved or sent. Only previous landmarks remain in memory.
"""

from cozmonaute.i18n import _
from cozmonaute.paths import app_data_path
from dataclasses import dataclass
import hashlib
import math
import os
from pathlib import Path
import threading
import time
from typing import Literal

import numpy as np


PALM_INPUT_SIZE = 192
LANDMARK_INPUT_SIZE = 224
# Provisional: measure recall and CPU duty cycle on the robot's PC.
PROVISIONAL_PALM_SCORE = 0.5
PROVISIONAL_HAND_SCORE = 0.5
PROVISIONAL_MIN_INTERVAL = 0.5  # Idle seconds after each processed frame.
PROVISIONAL_TRACK_MAX_GAP = 1.5
# Processed frames between searches for a second hand while one is tracked
# (~64 ms per palm pass on the reference PC; at 3 fps this is one pass every ~3 s).
PROVISIONAL_PALM_RECHECK_FRAMES = 10
NMS_IOU = 0.3


@dataclass(frozen=True)
class ModelSpec:
    filename: str
    url: str
    sha256: str
    size: int
    licence: str
    licence_url: str


_ZOO = 'https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/'
_LICENCE = 'https://github.com/opencv/opencv_zoo/blob/main/models/'
MODEL_CATALOGUE = (
    ModelSpec(
        'palm_detection_mediapipe_2023feb.onnx',
        _ZOO + 'palm_detection_mediapipe/palm_detection_mediapipe_2023feb.onnx',
        '78ff51c38496b7fc8b8ebdb6cc8c1abb02fa6c38427c6848254cdaba57fcce7c',
        3905734, 'Apache-2.0', _LICENCE + 'palm_detection_mediapipe/LICENSE',
    ),
    ModelSpec(
        'handpose_estimation_mediapipe_2023feb.onnx',
        _ZOO + 'handpose_estimation_mediapipe/handpose_estimation_mediapipe_2023feb.onnx',
        'db0898ae717b76b075d9bf563af315b29562e11f8df5027a1ef07b02bef6d81c',
        4099621, 'Apache-2.0', _LICENCE + 'handpose_estimation_mediapipe/LICENSE',
    ),
)


def model_directory() -> Path:
    """Return the model location without accessing the network.

    Without ``COZMONAUTE_MODELS`` (the former ``COZMONAUTE_MODELES`` is still
    honoured), a model folder from a previous version (``cozmo-console``) is
    moved to the new location on the first call.
    """
    root = os.environ.get('COZMONAUTE_MODELS') or os.environ.get('COZMONAUTE_MODELES')
    return (Path(root).expanduser() / 'mains' if root else
            app_data_path('modeles', 'mains', historical_first=True))


def verify_model(path: Path, spec: ModelSpec) -> None:
    """Raise on a missing, truncated or unpinned file; never download anything."""
    path = Path(path)
    digest = hashlib.sha256()
    size = 0
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(128 * 1024), b''):
            size += len(chunk)
            digest.update(chunk)
    if digest.hexdigest() != spec.sha256 or size != spec.size:
        raise ValueError(_('Incorrect SHA-256 digest or size: {file}. File rejected.', file=path.name))


Point = tuple[float, float, float]


@dataclass(frozen=True)
class HandObservation:
    """21 points; x/width, y/height, z/width (wrist-relative, not metric depth).

    Coordinates may exceed [0, 1] when a hand crosses the image edge. Clipping
    would destroy finger geometry. box is normalized (xmin, ymin, xmax, ymax).
    world_points, when supplied by the model, are hand-relative metres rotated
    into image axes, not a calibrated robot/world position. Handedness follows
    the model's mirrored/selfie convention; an unmirrored camera needs swapping
    to name the person's anatomical hand.
    """

    points: tuple[Point, ...]
    handedness: Literal['left', 'right']
    score: float
    box: tuple[float, float, float, float]
    captured_at: float
    world_points: tuple[Point, ...] | None = None


def generate_anchors() -> np.ndarray:
    """2016 fixed-size SSD centres: 24²×2 then 12²×6, row-major, x first."""
    layers = []
    for grid, repeats in ((24, 2), (12, 6)):
        y, x = np.mgrid[:grid, :grid]
        centres = np.stack((x + 0.5, y + 0.5), axis=-1).reshape(-1, 2) / grid
        layers.append(np.repeat(centres, repeats, axis=0))
    return np.concatenate(layers).astype(np.float32)


def decode_palms(regression, logits, anchors=None,
                 score_threshold=PROVISIONAL_PALM_SCORE) -> np.ndarray:
    """Decode to rows [xmin,ymin,xmax,ymax,7*(x,y),score] in input pixels."""
    anchors = generate_anchors() if anchors is None else np.asarray(anchors)
    regression = np.asarray(regression).reshape(-1, 18)
    logits = np.asarray(logits).reshape(-1)
    if len(regression) != len(anchors) or len(logits) != len(anchors):
        raise ValueError(_('Incorrect palm detector output dimensions.'))
    scores = 1.0 / (1.0 + np.exp(-np.clip(logits.astype(np.float64), -100, 100)))
    valid = (scores >= score_threshold) & np.isfinite(regression).all(axis=1)
    valid &= (regression[:, 2:4] > 0).all(axis=1)
    values = regression[valid]
    centres = anchors[valid] * PALM_INPUT_SIZE
    middle = values[:, :2] + centres
    half = values[:, 2:4] / 2
    keypoints = values[:, 4:].reshape(-1, 7, 2) + centres[:, None, :]
    return np.concatenate((middle - half, middle + half,
                           keypoints.reshape(-1, 14), scores[valid, None]), axis=1)


def _iou(box, boxes):
    intersection = np.maximum(0, np.minimum(box[2:4], boxes[:, 2:4]) -
                              np.maximum(box[:2], boxes[:, :2])).prod(axis=1)
    area = np.maximum(0, box[2:4] - box[:2]).prod()
    areas = np.maximum(0, boxes[:, 2:4] - boxes[:, :2]).prod(axis=1)
    return intersection / np.maximum(area + areas - intersection, 1e-12)


def _append_unique_hand(hands, found):
    if found is not None and not any(
            _iou(np.asarray(found.box), np.asarray([hand.box]))[0] > NMS_IOU
            for hand in hands):
        hands.append(found)


def suppress_palms(detections, threshold=NMS_IOU, *, weighted=True,
                   max_hands=2) -> np.ndarray:
    """Suppress by xyxy IoU; optionally score-average box and keypoint geometry."""
    remaining = np.asarray(detections).reshape(-1, 19)
    remaining = remaining[np.argsort(-remaining[:, -1], kind='stable')]
    selected = []
    while len(remaining) and len(selected) < max_hands:
        best = remaining[0].copy()
        overlap = _iou(best, remaining) > threshold
        overlap[0] = True
        if weighted:
            group = remaining[overlap]
            best[:-1] = np.average(group[:, :-1], axis=0, weights=group[:, -1])
        selected.append(best)
        remaining = remaining[~overlap]
    return np.asarray(selected).reshape(-1, 19)


def hand_rotation(wrist, middle) -> float:
    """ROI rotation in image axes (clockwise radians); upright fingers => zero."""
    dx, dy = np.asarray(middle) - np.asarray(wrist)
    return (math.atan2(dy, dx) + math.pi / 2 + math.pi) % (2 * math.pi) - math.pi


@dataclass(frozen=True)
class HandCrop:
    center: tuple[float, float]
    side: float
    rotation: float

    def matrix(self, size=LANDMARK_INPUT_SIZE) -> np.ndarray:
        """Affine mapping from image pixels to an upright square tensor."""
        c, s = math.cos(self.rotation), math.sin(self.rotation)
        linear = np.array(((c, s), (-s, c))) * (size / self.side)
        return np.column_stack((linear, size / 2 - linear @ self.center))


def crop_from_palm(palm) -> HandCrop:
    # Published palm ROI: square_long, scale 2.6, shift_y -0.5.
    palm = np.asarray(palm)
    rotation = hand_rotation(palm[4:6], palm[8:10])
    width, height = palm[2:4] - palm[:2]
    center = (palm[:2] + palm[2:4]) / 2
    center += 0.5 * height * np.array((math.sin(rotation), -math.cos(rotation)))
    return HandCrop(tuple(center), max(float(width), float(height), 1.) * 2.6, rotation)


def crop_from_points(points, image_shape) -> HandCrop:
    """Enclose previous landmarks in their upright axes, with motion margin."""
    height, width = image_shape[:2]
    xy = np.asarray(points)[:, :2] * (width, height)
    rotation = hand_rotation(xy[0], (xy[5] + xy[9] + xy[13]) / 3)
    c, s = math.cos(rotation), math.sin(rotation)
    axes = np.array(((c, s), (-s, c)))
    upright = xy @ axes.T
    lower, upper = upright.min(axis=0), upright.max(axis=0)
    center = (lower + upper) / 2
    center[1] -= (upper[1] - lower[1]) * 0.1
    return HandCrop(tuple(center @ axes), max(float(max(upper - lower)), 1.) * 2., rotation)


def back_project(landmarks, crop: HandCrop, image_shape, world=None):
    """Undo the crop affine; normalize x/z by image width, y by image height."""
    height, width = image_shape[:2]
    values = np.asarray(landmarks, dtype=np.float64).reshape(21, 3)
    c, s = math.cos(crop.rotation), math.sin(crop.rotation)
    rotation = np.array(((c, -s), (s, c)))
    xy = ((values[:, :2] / LANDMARK_INPUT_SIZE - 0.5) * crop.side) @ rotation.T
    xy += crop.center
    xyz = np.column_stack((xy / (width, height),
                           values[:, 2] * crop.side / LANDMARK_INPUT_SIZE / width))
    world_points = None
    if world is not None:
        metric = np.asarray(world, dtype=np.float64).reshape(21, 3).copy()
        metric[:, :2] = metric[:, :2] @ rotation.T
        world_points = tuple(tuple(map(float, point)) for point in metric)
    return tuple(tuple(map(float, point)) for point in xyz), world_points


class HandDetector:
    """Synchronous, rate-limited detector. No runtime downloads or robot access.

    min_interval is idle wall time after an inference, not camera time. Set it
    to zero for offline tests/benchmarks. tracking=False detects palms each time.
    Below two tracked hands, periodically search for another palm; loss triggers
    immediate reacquisition. The recheck cadence counts processed frames only.
    """

    def __init__(self, directory=None, *, tracking=True,
                 min_interval=PROVISIONAL_MIN_INTERVAL,
                 palm_threshold=PROVISIONAL_PALM_SCORE,
                 hand_threshold=PROVISIONAL_HAND_SCORE):
        if not math.isfinite(min_interval) or min_interval < 0:
            raise ValueError(_('The rate must be zero or positive.'))
        self.directory = Path(directory) if directory is not None else model_directory()
        self.tracking = tracking
        self.min_interval = min_interval
        self.palm_threshold = palm_threshold
        self.hand_threshold = hand_threshold
        self.available = False
        self.reason = None
        self.last_timings = {}
        self.skipped = False
        self._previous = ()
        self._frames_since_palm = 0
        self._shape = None
        self._captured_at = None
        self._next_at = -math.inf
        self._busy = threading.Lock()
        self._anchors = generate_anchors()
        try:
            for spec in MODEL_CATALOGUE:
                verify_model(self.directory / spec.filename, spec)
            import cv2
            self.cv2 = cv2
            self._palm, self._landmark = (
                cv2.dnn.readNetFromONNX(str(self.directory / spec.filename))
                for spec in MODEL_CATALOGUE)
            for net in (self._palm, self._landmark):
                net.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
                net.setPreferableTarget(cv2.dnn.DNN_TARGET_CPU)
            self.available = True
        except FileNotFoundError as error:
            self.reason = _('Hand detection unavailable: missing model ({file}). Install the models with scripts/hand_models.py.', file=Path(error.filename).name)
        except (OSError, ValueError, ImportError) as error:
            self.reason = _('Hand detection unavailable: {error} Install the models with scripts/hand_models.py.', error=error)
        except Exception as error:
            # OpenCV import/model errors must not bring down the face worker.
            self.reason = _('Hand detection unavailable: OpenCV: {error}', error=error)

    @property
    def status(self):
        return 'available' if self.available else 'unavailable'

    def reset_tracking(self):
        self._previous = ()
        self._shape = None
        self._frames_since_palm = 0

    def _palms(self, image):
        cv = self.cv2
        started = time.perf_counter()
        height, width = image.shape[:2]
        scale = PALM_INPUT_SIZE / max(width, height)
        resized_width, resized_height = round(width * scale), round(height * scale)
        left = (PALM_INPUT_SIZE - resized_width) // 2
        top = (PALM_INPUT_SIZE - resized_height) // 2
        tensor = np.zeros((PALM_INPUT_SIZE, PALM_INPUT_SIZE, 3), dtype=np.float32)
        resized = cv.resize(image, (resized_width, resized_height))
        tensor[top:top + resized_height, left:left + resized_width] = resized[:, :, ::-1] / 255.
        self.last_timings['palm_preprocess'] = time.perf_counter() - started
        started = time.perf_counter()
        self._palm.setInput(tensor[None])  # The ONNX files take NHWC RGB in [0,1].
        outputs = self._palm.forward(['Identity', 'Identity_1'])
        self.last_timings['palm_inference'] = time.perf_counter() - started
        started = time.perf_counter()
        palms = suppress_palms(decode_palms(*outputs, self._anchors, self.palm_threshold))
        # Remove letterboxing with the actual rounded resize scales.
        palms[:, :4] = (palms[:, :4] - (left, top, left, top)) / (
            resized_width / width, resized_height / height,
            resized_width / width, resized_height / height)
        keypoints = palms[:, 4:18].reshape(-1, 7, 2)
        keypoints -= (left, top)
        keypoints /= (resized_width / width, resized_height / height)
        self.last_timings['palm_postprocess'] = time.perf_counter() - started
        return [crop_from_palm(palm) for palm in palms]

    def _hand(self, image, crop, captured_at):
        cv = self.cv2
        started = time.perf_counter()
        patch = cv.warpAffine(image, crop.matrix(), (LANDMARK_INPUT_SIZE, LANDMARK_INPUT_SIZE),
                              flags=cv.INTER_LINEAR, borderMode=cv.BORDER_CONSTANT, borderValue=0)
        tensor = np.ascontiguousarray(patch[:, :, ::-1], dtype=np.float32)[None] / 255.
        self._add_timing('landmark_preprocess', started)
        started = time.perf_counter()
        self._landmark.setInput(tensor)
        values = self._landmark.forward(['Identity', 'Identity_1', 'Identity_2', 'Identity_3'])
        self._add_timing('landmark_inference', started)
        started = time.perf_counter()
        landmarks, confidence, handedness, world = values
        score = float(confidence.reshape(-1)[0])
        side = float(handedness.reshape(-1)[0])
        result = None
        if (math.isfinite(score) and score >= self.hand_threshold and math.isfinite(side)
                and np.isfinite(landmarks).all() and np.isfinite(world).all()):
            points, world_points = back_project(landmarks, crop, image.shape, world)
            xy = np.asarray(points)[:, :2]
            box = (*xy.min(axis=0), *xy.max(axis=0))
            result = HandObservation(points, 'right' if side >= .5 else 'left', score,
                                     tuple(map(float, box)), captured_at, world_points)
        self._add_timing('landmark_postprocess', started)
        return result

    def _add_timing(self, name, started):
        self.last_timings[name] = self.last_timings.get(name, 0.) + time.perf_counter() - started

    def detect(self, image_bgr_or_gray, captured_at) -> tuple[HandObservation, ...]:
        """Process uint8 BGR or grayscale. Replicated gray loses colour evidence.

        Return at most two fresh observations. Busy/rate-limited/older frames
        return (), never previous observations with a fresh timestamp.
        Invalid timestamps, empty/non-uint8 images and unsupported channel counts
        raise ValueError on frames that are actually processed (a busy or
        rate-limited call returns () before validation). Inference/output errors discard only this frame, clear
        tracking and set a French reason; a successful retry clears the reason.
        """
        if not self.available or not self._busy.acquire(blocking=False):
            return ()
        processed = False
        try:
            self.skipped = True
            self.last_timings = {}
            if not math.isfinite(captured_at):
                raise ValueError(_('Invalid camera timestamp.'))
            if time.monotonic() < self._next_at:
                return ()
            if self._captured_at is not None and captured_at <= self._captured_at:
                return ()
            image = np.asarray(image_bgr_or_gray)
            if image.dtype != np.uint8 or image.ndim not in (2, 3) or not all(image.shape[:2]):
                raise ValueError(_('Expected image: grayscale or BGR, uint8, nonempty.'))
            if image.ndim == 2:
                image = self.cv2.cvtColor(image, self.cv2.COLOR_GRAY2BGR)
            elif image.shape[2] == 1:
                image = np.repeat(image, 3, axis=2)
            elif image.shape[2] != 3:
                raise ValueError(_('Expected image: grayscale or three-channel BGR.'))
            if (self._shape != image.shape or (self._captured_at is not None and
                    captured_at - self._captured_at > PROVISIONAL_TRACK_MAX_GAP)):
                self.reset_tracking()
            self._shape = image.shape
            self._captured_at = captured_at
            self.skipped = False
            processed = True
            self._frames_since_palm += 1
            started = time.perf_counter()
            hands = []
            if self.tracking and self._previous:
                for hand in self._previous:
                    found = self._hand(image, crop_from_points(hand.points, image.shape), captured_at)
                    _append_unique_hand(hands, found)
            # A failed track triggers immediate full-frame reacquisition.
            recheck = (len(hands) < 2 and
                       self._frames_since_palm >= PROVISIONAL_PALM_RECHECK_FRAMES)
            if (not self.tracking or len(hands) < len(self._previous) or
                    not self._previous or recheck):
                self._frames_since_palm = 0
                for crop in self._palms(image):
                    if len(hands) == 2:
                        break
                    found = self._hand(image, crop, captured_at)
                    _append_unique_hand(hands, found)
            self._previous = tuple(hands[:2]) if self.tracking else ()
            self.reason = None
            self.last_timings['total'] = time.perf_counter() - started
            return tuple(hands[:2])
        except (self.cv2.error, ValueError, IndexError) as error:
            if not processed and not isinstance(error, self.cv2.error):
                raise
            self.reset_tracking()
            self.skipped = True
            self.reason = _('Hand image skipped: incorrect OpenCV or model output: {error}', error=error)
            return ()
        finally:
            if processed:
                self._next_at = time.monotonic() + self.min_interval
            self._busy.release()


def main(argv=None):
    import argparse
    import statistics
    parser = argparse.ArgumentParser(description=_('Local hand detection measurement.'))
    parser.add_argument('--bench', required=True, type=Path, metavar='DOSSIER_IMAGES')
    parser.add_argument('--repeat', type=int, default=5, help=_('Repetitions per image (default: 5).'))
    args = parser.parse_args(argv)
    if args.repeat < 1 or not args.bench.is_dir():
        parser.error(_('An image directory and at least one repetition are required.'))
    import cv2
    cv2.setNumThreads(1)  # CLI policy; library callers choose their own policy.
    paths = sorted(p for p in args.bench.iterdir() if p.suffix.lower() in {'.jpg', '.jpeg', '.png', '.bmp'})
    if not paths:
        parser.error(_('No images found.'))
    detector = HandDetector(min_interval=0)
    if not detector.available:
        parser.exit(1, detector.reason + '\n')
    for gray in (False, True):
        for tracking in (False, True):
            detector.tracking = tracking
            stages = {}
            count = found = 0
            for path in paths:
                image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE if gray else cv2.IMREAD_COLOR)
                if image is None:
                    continue
                image = cv2.resize(image, (320, 240))
                detector.reset_tracking()
                # Warm up both networks before measuring this image.
                detector.detect(image, time.monotonic())
                for _unused in range(args.repeat):
                    hands = detector.detect(image, time.monotonic())
                    if not detector.available:
                        parser.exit(1, detector.reason + '\n')
                    count += 1
                    found += bool(hands)
                    for stage, seconds in detector.last_timings.items():
                        stages.setdefault(stage, []).append(seconds * 1000)
            print(_('{color}, {mode}, 320×240, one OpenCV thread: {found}/{count} images with a hand', color=_('Grayscale') if gray else _('Color'), mode=_('tracking') if tracking else _('palms in every frame'), found=found, count=count))
            for stage, samples in stages.items():
                print(_('  {stage}: median {median:.2f} ms (n={count})', stage=stage, median=statistics.median(samples), count=len(samples)))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
