# MediaPipe for gesture analysis and a local ONNX solution

*Feasibility study. Can MediaPipe support an outstretched hand, gestures, eyes following a finger and signs (C1,
C2, C3, D1, K3, M1–M4), with Cozmo's camera and within Cozmonaute? Supplements [`vision.md`](vision.md) and
[`sign-language.md`](sign-language.md).*

## Initial MediaPipe study (24 November 2026)

The sections below preserve the study of MediaPipe, its APIs, customisation features and privacy
notice. Import findings concerned the development environment; they validated neither
inference nor compatibility with the actual PC. Initial load estimates and integration verdicts are
**historical**, superseded for the actual PC by the new "Hardware findings and choice" section and those following it,
dated 28 November 2026. No cost published for the Pixel 6 predicts that of the Celeron.

## What MediaPipe provides

| Component ("Tasks" API) | Output | Published cost |
|------------------------|--------|----------------|
| **Hand Landmarker** | per hand: 21 landmarks (image and metres), left or right hand; palm detector then landmarks | 17 ms per frame on a Pixel 6 CPU (full pipeline) |
| **Gesture Recognizer** | the same landmarks + one of 8 gestures: none, closed fist, open palm, index finger up, thumbs down, thumbs up, V, "I love you" (ASL); customisable classifier | 16.8 ms on the same phone |
| **Pose Landmarker** | 33 body landmarks | not recorded |
| **Holistic Landmarker** | body (33), face (478), hands (2 × 21) in one pass | not published |

- **Tracking**: in video mode, boxes come from the previous frame's landmarks; the (slow) palm detector
  resumes at startup, when tracking is lost or when fewer hands are tracked than the requested maximum.
  The "Full" landmark model (2 M parameters) is the
  compromise selected by its authors; palm detector: 95.7% average precision.
- **Modes**: image, video (each frame timestamped), stream (frames ignored if processing is busy: good for real
  time, such as Cozmo's camera).
- **Customisation** (Model Maker): a landmark embedding model (128 values) + a small classifier, with
  a "background" class. The authors report a reasonable model from ≈ **50 images per gesture**; with 10 or 20,
  results are poor. Training requires TensorFlow.

## Suitability for Cozmo

| Aspect | Finding | Verdict |
|--------|---------|---------|
| 320×240 image | the palm detector works at 192×192; a palm at 60 cm is ≈ 26 px in the reduced image | **M** (step 0) |
| Colour | the models expect a colour image; Cozmo's camera can switch to colour (frame rate to be measured in this mode); in greyscale, copying the channel three times is possible but probably degrades detection | **M** |
| 15 frames/s | sufficient rate for hand gestures according to an experience report on an old laptop (engine capped at 15 frames/s) | **F** |
| PC processing | hands alone: around 10 to 20 ms per frame based on phone figures; body-face-hands together: heavier, not published | **M** ("Processing load" protocol) |
| Ready-made gestures | open palm, fist, thumbs up, index finger up cover "Stop", "high five", "well done", "point" without training | **F** |
| Gestures learned from 3 to 5 demonstrations | too few for Model Maker (≈ 50 images per gesture); instead, **our own** classifier on normalised landmarks (prototypes or nearest neighbours, "background" class, rejection threshold), like published one-shot learning (90 to 94% for 2 to 4 gestures); or 5 demonstrations × 10 images = 50 images for Model Maker, at the cost of TensorFlow | **M** |
| Signs (movement) | sequences of hand, body and lip landmarks (a subset, not all 553 landmarks); sequence comparison (temporal alignment) or a small temporal model | **M** ([`sign-language.md`](sign-language.md)) |
| Eyes following a finger | the index fingertip (landmark 8) provides the target for each frame | **F** for vision, **C** for gaze ([`regard.md`](gaze.md)) |

**Ambiguity to resolve**: the **open palm** serves both "Stop" and the **outstretched hand** (C1). They are distinguished
by movement: a **stationary, raised** palm means Stop; a palm **moving towards** Cozmo is an outstretched hand.
When in doubt, safety takes precedence: Cozmo stops.

## Integration into Cozmonaute

Verified in this environment on 24 November 2026:

- **Packages**: `mediapipe` 1.2.3 exists for Linux x86-64, macOS arm64 and Windows x86-64, Python 3.9 to 3.14;
  Cozmonaute requires Python ≥ 3.12. Apache 2.0 licence.
- **OpenCV conflict**: MediaPipe depends on `opencv-contrib-python`, whereas Cozmonaute (through PyCozmo) uses
  `opencv-contrib-python-headless`; both install the same `cv2` module. Installed without its dependencies
  (`--no-deps`), with `numpy`, `absl-py`, `flatbuffers`, `certifi` and `matplotlib`, MediaPipe 1.2.3 imports and exposes
  `HandLandmarker`, `GestureRecognizer`, `PoseLandmarker`, `HolisticLandmarker`, `FaceLandmarker` with
  headless OpenCV; `sounddevice` is not necessary. An optional dependency must therefore replace the
  OpenCV dependency (for example a dependency override in `uv`). **C**.
- **Models**: they are **not** in the package (`.task` files of a few MB, downloaded separately). The
  download failed here (restricted network in the environment), so **no speed measurement could be made**.
  An installation step must download the models once, verify their hashes and keep them locally,
  never at runtime. **C**.
- **Import**: ≈ 1.7 s for the first import (measured here): do it when vision starts, not on the first gesture.

## Privacy

- According to Google, images stay on the device and are not sent.
- However, the MediaPipe Tasks privacy notice states that the APIs send **performance and usage
  metrics** to Google, without specifying platforms or how to disable them; the native library
  receives a certificate store for secure connections. This conflicts with the "local" principle (ETH-08) until
  verified: measure network traffic during use, and block or abandon it if metrics are sent.
  **C**.

## Alternatives if MediaPipe is unsuitable

- ONNX hand detectors run by OpenCV (`cv2.dnn`, already present): fewer dependencies;
  preprocessing, landmark decoding and tracking to be implemented (solution selected below on 28 November).
- Skin-colour and contour detection (OpenCV alone): fragile (lighting, skin tones, backgrounds); sufficient
  at best for "a hand is there".

## Verdicts

| Requirement | Verdict |
|-------------|---------|
| Hand landmarks and ready-made gestures in each frame, up to ≈ 60 cm | **M** (distance and load to be measured) |
| Gestures and signs learned with the person | **M** |
| Installation without an OpenCV conflict, models downloaded once and verified | **C** |
| No network transmission during use | **C** (to be verified; otherwise, blocking or alternative) |

## Sources

- [MediaPipe Hand Landmarker](https://developers.google.com/edge/mediapipe/solutions/vision/hand_landmarker);
  [Gesture Recognizer](https://developers.google.com/edge/mediapipe/solutions/vision/gesture_recognizer);
  [Holistic Landmarker](https://developers.google.com/edge/mediapipe/solutions/vision/holistic_landmarker);
  [Gesture Recognizer customisation](https://developers.google.com/edge/mediapipe/solutions/customization/gesture_recognizer).
- [MediaPipe Hands: On-device Real-time Hand Tracking](https://ar5iv.labs.arxiv.org/html/2006.10214).
- [On-device Real-time Custom Hand Gesture Recognition](https://arxiv.org/html/2309.10858v1).
- [MediaPipe Tasks Privacy Notice](https://developers.google.com/edge/mediapipe/solutions/privacy).
- [How I optimized a Python AI gesture engine to run on a 12-year-old laptop](https://dev.to/arshalaromal/how-i-optimized-a-python-ai-gesture-engine-to-run-on-a-12-year-old-laptop-4p72).
- `mediapipe` 1.2.3 package on PyPI (metadata and import trial in this environment).

## Hardware findings and choice

The PC is an **Intel Celeron G1840T**, without AES-NI or AVX, with **only one core available**. The MediaPipe package
tried terminates with **SIGILL**, with the message "compiled with aes enabled". Missing AES-NI is the observed
blocker; missing AVX is another hardware constraint, without being the established cause of this message.
The import trial on 24 November was therefore insufficient to validate execution. **MediaPipe cannot be used on
this PC**; the hand detector calls no Tasks, Holistic or Gesture Recognizer API.

The selected path uses **OpenCV Zoo's two hand models converted to ONNX**, with `cv2.dnn` and the
`opencv-contrib-python-headless` dependency already supplied by PyCozmo. It requires neither the MediaPipe package, nor TensorFlow, nor a
second OpenCV package. Preprocessing and postprocessing are written in
[`cozmonaute/hand_landmarks.py`](../../cozmonaute/hand_landmarks.py) (`mains` = hands) from published descriptions; no third-party Python code
is bundled. Outputs are landmarks, not already recognised gestures or signs.

## Frozen catalogue and installation

The files are not distributed in the repository. `MODEL_CATALOGUE` catalogue:

| Purpose and file | Exact size | SHA-256 | Licence |
|------------------|------------|---------|---------|
| Palms: `palm_detection_mediapipe_2023feb.onnx` | 3,905,734 bytes | `78ff51c38496b7fc8b8ebdb6cc8c1abb02fa6c38427c6848254cdaba57fcce7c` | Apache 2.0 |
| Landmarks: `handpose_estimation_mediapipe_2023feb.onnx` | 4,099,621 bytes | `db0898ae717b76b075d9bf563af315b29562e11f8df5027a1ef07b02bef6d81c` | Apache 2.0 |

Binary sources: [palms](https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/palm_detection_mediapipe/palm_detection_mediapipe_2023feb.onnx)
and [landmarks](https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/handpose_estimation_mediapipe/handpose_estimation_mediapipe_2023feb.onnx).
Notices: [palm licence](https://github.com/opencv/opencv_zoo/blob/main/models/palm_detection_mediapipe/LICENSE)
and [landmark licence](https://github.com/opencv/opencv_zoo/blob/main/models/handpose_estimation_mediapipe/LICENSE).
**Verification by the orchestrator on 28 November 2026**: actual download of both files, checking their
size in bytes and calculation with `sha256sum`. The sizes and hashes above match the downloaded
files; they are retained as they stand. An upstream change is rejected until the catalogue
has been explicitly revised.

Explicit, one-time installation from the repository root:

```sh
.venv/bin/python scripts/hand_models.py
```

The directory is `$COZMONAUTE_MODELS/mains`, or, without that variable,
`~/.local/share/cozmonaute/modeles/mains`. `--directory CHEMIN` points directly to the `mains` directory for
installation. The download writes a temporary file in the same directory, verifies its size and SHA-256,
then publishes it by atomic replacement. An existing file is reverified; a wrong hash causes
rejection, without silent overwriting. The app reverifies models on loading and **never downloads**.
If a model is missing, corrupt or fails to load in OpenCV, the detector reports `unavailable`, with a reason
in French. An OpenCV error or malformed output during inference only skips that frame, clears tracking
and keeps the detector available for the next eligible frame. The French reason is cleared after
success. Invalid inputs (non-finite timestamp, empty image, type other than `uint8`, channel count other than
1 or 3) raise `ValueError`; the caller must respect this contract.

## Processing pipeline and conventions

- Input: `uint8` array, **BGR** or greyscale, usually 320×240. A PIL/RGB image must be converted to BGR by
  the caller. Greyscale is copied to three channels; this does not recreate the colour information expected by the
  models and can greatly reduce recall.
- Palms: aspect-preserving reduction with black padding to **192×192**, RGB NHWC tensor in
  `[0, 1]`. Generation of **2,016 anchors**: 24×24 grid, two anchors per cell; 12×12 grid, six per cell.
  Centres follow row order, with a half-cell offset and a fixed anchor size.
- Palm outputs: regression of centre, width, height and seven landmarks; scores decoded by sigmoid; duplicate
  suppression using intersection over union (threshold 0.3), with weighted averaging of coordinates. At most two hands.
- Cropping: wrist → middle-finger base orientation, square enlarged ×2.6 and shifted towards the fingers by half a palm
  height; rotation and black padding outside the frame, then **224×224**, RGB NHWC in `[0, 1]`.
- Landmark outputs: 21 triplets, hand presence, handedness, 21 3D triplets in metres. The inverse transformation
  returns `x/largeur`, `y/hauteur`, `z/largeur` (`largeur` = width, `hauteur` = height), depth relative to the wrist. Out-of-frame coordinates remain
  possible and are not clipped. `box` is `(xmin, ymin, xmax, ymax)`, normalised to the image.
- Metric 3D landmarks are relative to the hand, rotated into the image axes; **they are neither a position
  nor a distance measured in the robot's reference frame**. Handedness follows the model's mirror convention; left/right must
  be reversed to name the anatomical hand of a person viewed by a non-mirrored camera.
- Tracking mode: previous landmarks define an oriented square, enlarged ×2 to cover the next movement.
  The palm detector runs again immediately after loss, a change in dimensions, a prolonged interruption or
  tracking reset. If fewer than two hands remain tracked, it also searches for a second hand every
  **three frames processed since the last search** (`PROVISIONAL_PALM_RECHECK_FRAMES`, provisional). Skipped
  frames do not count; with two hands tracked, this periodic search stops. Intersection-over-union duplicates
  are removed in tracking as in detection. `tracking=False` searches every frame.
- `HandObservation` is immutable and retains the supplied capture time. A skipped frame does not return previous
  landmarks with a new timestamp. Old frames are ignored.

The presence and palm thresholds, both **0.5**, and the maximum tracking delay, **1.5 s**,
are named **provisional** constants. Validation requires the actual camera, especially in greyscale.

## Processing: faces take priority

The detector is synchronous: it must be called in the vision worker, **outside the robot lock**,
after faces. A concurrent call is dropped, without queuing. By default, it allows **0.5 s of rest
after each processing pass**: fewer than two hand-processing passes per second, a provisional interval to be measured.
This bound avoids back-to-back inference when the PC is already slow; integration must also skip
frames and preserve face processing. `cv2.setNumThreads` remains under the caller's control.

The 17 ms cost published for MediaPipe on a phone is **no prediction for this Celeron**. The local
benchmark compares greyscale/colour, full detection/tracking, with one OpenCV thread, excluding photo reading and
resizing. It warms up the networks then displays the median per stage and the sample count; landmark stages
sum the cost of the hands in a frame. Palm stages appear only when they were executed.

```sh
COZMONAUTE_MODELS=/chemin/modeles .venv/bin/python -m cozmonaute.hand_landmarks \
  --bench /chemin/images --repeat 20
```

**Orchestrator measurements, 28 November 2026**, on the actual Intel Celeron G1840T PC, one available core,
one OpenCV thread, command `python -m cozmonaute.hand_landmarks --bench DOSSIER_IMAGES`:

| Reported measurement | Result |
|----------------------|--------|
| Palm inference, median | ≈ 64 ms |
| Landmark inference, median per hand | ≈ 35 ms |
| Total tracking processing, median | ≈ 66 ms |
| Static photos with at least one hand found, colour | 3/3 |
| Static photos with at least one hand found, greyscale | 1/3 |

These are the results reported by the orchestrator, before periodic searching for a second hand
was added; its overhead remains to be measured. The local directory path and repetition count for this series are
not recorded. Tracking a still photo gives an optimistic estimate of cost and stability. These three
photos indicate a loss of recall in greyscale; they measure neither accuracy nor distances on the robot.

**Agent verification, 28 November 2026**, in the development worktree (without Celeron performance
measurements), command run:

```sh
COZMONAUTE_MODELS=<chantier>/modeles \
  .venv/bin/python -m unittest discover -s tests -p 'test_hand_landmarks.py' -v
```

Result: **29 tests, OK, none skipped**, including both real models on `woman_hands.jpg` and `thumbs_up.jpg`
reduced to 320×240 in colour, their tracking and thumb orientation on the upright reference. Synthetic
tests cover, in particular, a second hand's arrival, tracking duplicates and recovery after an error.
Photos are sought first in `$COZMONAUTE_MODELS/../images`, then in the old location
`$COZMONAUTE_MODELS/images`. Without models or photos, the real test is explicitly skipped.

Still to be measured on the PC, with the real stream:

1. Median and 95th percentile of stages, initial detection and tracking, one then two hands; load on one core over five
   minutes, with faces and markers active; face latency and frame rate, skipped frames, recovery after loss.
2. Maximum detection distance and landmark stability at 20, 30, 40 and 60 cm, then 1 m for exploration
   only; hands from several people and three lighting conditions. The 60 cm distance is a target to verify.
3. Greyscale versus colour, including the actual camera frame rate and throughput in colour. Failure in greyscale may require
   colour mode; no success at 320×240 in colour validates greyscale.
4. Gesture recognition from landmarks, rejection of unknown gestures, signs addressed to the robot and framing, according to
   [`evaluation-protocols.md`](../specs/evaluation-protocols.md). Body and lips remain to be studied separately.

A stationary, raised palm may mean "Stop", a palm moving forward an outstretched hand. This distinction belongs
to the downstream classifier; when in doubt, Stop wins. No landmark or sign releases the Stop lock.

## ONNX path privacy

**No MediaPipe telemetry in this path: the package is not used.** OpenCV dnn runs ONNX files
locally; the detector opens no network connection. Only the explicit installation script accesses the model
URLs. Full session traffic still needs checking under ETH-12, without confusing this validation
with the earlier caveat about Tasks API telemetry, which no longer applies to this choice.

Images and crops serve only in-memory processing and are neither retained by the detector, nor
recorded, nor sent. Tracking keeps only previous landmarks. For learning, only the necessary hand
and body landmarks may be kept **locally, with the person's explicit consent, and with
an option to delete them**; never video or photos. The detector alone does not record any training data.

## ONNX path verdicts

| Requirement | Verdict |
|-------------|---------|
| Run the MediaPipe package on this PC | **N**, SIGILL observed |
| Obtain 21 landmarks through ONNX models and OpenCV dnn | **F** on local colour test photos; **M** on the real camera |
| Detect up to 60 cm and recognise learned gestures or signs | **M**, protocol to be carried out |
| Models explicitly downloaded, verified and absent from the repository | **F**, atomic installation and local tests |
| Preserve the face frame rate on one core | **M**, rate limit present, integration and load to be measured |
| Local inference without MediaPipe telemetry | **F** for this path; full session network check to be carried out |

## Technical sources

- [OpenCV Zoo palm description](https://github.com/opencv/opencv_zoo/tree/main/models/palm_detection_mediapipe)
  and [landmark description](https://github.com/opencv/opencv_zoo/tree/main/models/handpose_estimation_mediapipe).
- [Palm graph: tensor, anchors, decoding, suppression](https://github.com/google-ai-edge/mediapipe/blob/master/mediapipe/modules/palm_detection/palm_detection_cpu.pbtxt).
- [Landmark graph and outputs](https://github.com/google-ai-edge/mediapipe/blob/master/mediapipe/modules/hand_landmark/hand_landmark_cpu.pbtxt).
- [Cropping from palms](https://github.com/google-ai-edge/mediapipe/blob/master/mediapipe/modules/hand_landmark/palm_detection_detection_to_roi.pbtxt)
  and [tracking crop](https://github.com/google-ai-edge/mediapipe/blob/master/mediapipe/modules/hand_landmark/hand_landmark_landmarks_to_roi.pbtxt).
- [MediaPipe Hands: tracking principle](https://arxiv.org/abs/2006.10214).
- [Custom gestures from one demonstration](https://arxiv.org/html/2402.08420v2).
- Hardware findings and SIGILL of 28 November 2026; local tests `tests/unit/test_hand_landmarks.py`. They do not replace the
  camera, distance, lighting and processing load protocol on the PC.
