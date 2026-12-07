# Vision

*Feasibility study. What can be recognised with a 320×240 camera at 15 frames/s, on the processor of an ordinary PC?
Cases: B1, B2, B3, B6, C1, C2, C3, D1, D2, D3, E1, H2, L6.*

## Sizes in the image

With a focal length of about 288 px (Cozmonaute calibration), an object of width `L` at distance `d` measures
`288 × L / d` pixels.

| Object | 30 cm | 60 cm | 1 m | 1.5 m |
|--------|-------|-------|-----|-------|
| Face (≈ 15 cm) | 144 px | 72 px | 43 px | 29 px |
| Palm (≈ 9 cm) | 86 px | 43 px | 26 px | 17 px |
| Finger (≈ 1.8 cm) | 17 px | 9 px | 5 px | 3 px |
| Cube marker (25 mm) | 24 px | 12 px | 7 px | 5 px |

## Faces (B1, B2, B3, B6)

- **Detection**: Cozmonaute uses a Haar detector (frontal, basic according to the audit). **YuNet** (OpenCV, MIT
  licence) detects faces from 10×10 to 300×300 px, several at a time, with an average precision of 0.88 / 0.87 /
  0.75 on WIDER Face (easy / medium / hard); it is a lightweight model intended for real time, with no speed figure
  published for our case. Several faces (B6): **F**.
- **Recognition**: LBPH (existing) is sensitive to light and pose; the audit does not consider it a reliable
  identity. A learned descriptor (**SFace**, OpenCV) compares templates against a threshold; rejecting an unknown
  person ("open set") is tuned by this threshold and must be measured on the people of the household. Recognising a
  known face up to ≈ 1 m (≥ 40 px): **M**.
- **Privacy**: the template of an unknown person must not be kept ([`privacy.md`](privacy.md)).

## Hands and gestures (C1, C2, C3)

See also the dedicated study [`mediapipe.md`](mediapipe.md) (hardware finding, verified catalogue, ONNX processing,
tracking and privacy) and [`sign-language.md`](sign-language.md).

- **Finding of 28 November 2026**: Intel Celeron G1840T, without AES-NI or AVX, a single core available. The
  MediaPipe package stops with SIGILL ("compiled with aes enabled"): it is not usable. The observed failure concerns
  AES; it does not demonstrate a dependency on AVX.
- **ONNX/OpenCV dnn choice**: palm detection at 192×192, then 21 points per hand on an oriented crop at 224×224. The
  two OpenCV Zoo files are `palm_detection_mediapipe_2023feb.onnx` (3,905,734 bytes) and
  `handpose_estimation_mediapipe_2023feb.onnx` (4,099,621 bytes), both under Apache 2.0. The
  [detailed catalogue](mediapipe.md) gives the URL, SHA-256 digests and licence notices. Installation with
  `scripts/modeles_mains.py` (`modeles_mains` = hand models) into `$COZMONAUTE_MODELES/mains`, otherwise
  `~/.local/share/cozmo-console/modeles/mains`; never a download at run time. Missing or corrupted models:
  `unavailable` state with a reason message.
- **Tracking**: the previous points are used for the next crop; the palm search resumes after tracking is lost and,
  if fewer than two hands are tracked, every three frames processed since the last search
  (`PROVISIONAL_PALM_RECHECK_FRAMES`, provisional). This allows a second hand to arrive without a search on every
  frame. Tracking duplicates are eliminated. Two hands at most, points normalised to the image and 3D points relative
  to the hand; the latter do not give a distance to the robot. With the whole image scaled down to 192 px, a palm at
  60 cm is ≈ 26 px: plausible; at 1 m (≈ 16 px), doubtful. The real detection distance remains to be measured.
- **Grey/colour**: the models expect RGB; the API receives BGR or grey and repeats the grey over three channels. This
  loses the colour cues. The orchestrator bench of 28 November 2026 finds a hand in 3/3 photos in colour, 1/3 in grey
  (context and command below). Compare recall and camera rate in both modes before choosing a configuration.
- **Privacy**: no MediaPipe telemetry since that package is not used; OpenCV dnn runs locally, with no network
  connection in the detector. No image or video is kept. Training only keeps the necessary points, locally, with
  explicit consent and the possibility of deletion. A traffic check of the full session is still required by the
  protocol.
- **Custom gestures**: from the 21 points, a classifier trained on a single demonstration reaches 90 to 94% for 2 to
  4 gestures (same viewpoint), 82 to 91% from another viewpoint, and rejects movements that are not gestures thanks
  to a "background" class; precision drops as the number of gestures grows (study of 21 people, standard camera, not
  320×240).
- **Outstretched hand** (C1): open palm towards the camera (fingers spread, palm normal towards the robot) and size
  growing from one frame to the next = approach. Computable from the 21 points.
- Verdict: outstretched hand and 3 to 5 gestures **up to ≈ 60 cm**: **M** (step 0, thresholds in
  [`evaluation-protocols.md`](../specs/evaluation-protocols.md)); beyond 60 cm: **N** (out of scope).

## Following an object or a finger (D1, D2, D3)

- A finger at 30 cm is ≈ 17 px wide: trackable as a fingertip (the 21 points obtained by ONNX give the tip of the
  index finger), not as an isolated object beyond 40 cm.
- **OpenCV trackers**: MOSSE (the fastest, coarse localisation), KCF (fast, reports its failures), CSRT (precise,
  slower); all lose the target on occlusion and must be restarted by a detector.
- **The robot's own motion**: the existing motion score reacts to the movements of the head and of the robot; the
  image must be ignored during commanded movements, or compensated with the gyroscope (supplied with each frame).
- Verdict: following a cube (marker) or a hand: **F** on the algorithm side, **C** on the gaze side
  ([`regard.md`](gaze.md)); following an arbitrary object without a marker: **M** (tracker restarted by motion
  detection, robot still).

## Objects and colours (E1, H2)

- Cubes and charger: markers recognised with pose (existing); 12 px at 60 cm limits the precision of the pose
  ([`monde.md`](world.md)).
- Colours: the camera can send colour; automatic white balance and exposure make the hue vary with the light.
  Recognising 4 to 6 distinct colours on an object shown up close: **M** (measured under 3 lighting conditions).

## Compute budget

Per frame (≈ 67 ms at 15 frames/s): faces + markers + tracking. The 17 ms published on a phone cannot be
extrapolated to the available Celeron. Hands must run in a vision worker, outside the robot lock, after the faces,
with frame skipping. The detector refuses concurrent calls and by default imposes **0.5 s of rest after each
processing** (provisional constant), without modifying `cv2.setNumThreads`. The integration must measure that the
faces keep their priority; the throttling alone does not guarantee that rate.

The bench `python -m cozmonaute.mains --bench DOSSIER_IMAGES` (`DOSSIER_IMAGES` = images folder) measures the medians
per stage at 320×240, with one OpenCV thread, in grey and in colour, full search then tracking. **Orchestrator
measurement on 28 November 2026**, on the real Celeron G1840T with one OpenCV thread, using this command: median palm
inference ≈ 64 ms, landmarks ≈ 35 ms per hand, total while tracking ≈ 66 ms; at least one hand found in 3/3 photos in
colour and 1/3 in grey. This series predates the periodic search for the second hand; its extra cost remains to be
measured. See the [report and the separate tests](mediapipe.md). The photos validate neither the distances nor the
robot stream: measure on the PC the per-frame times (median and 95th percentile), the load with faces and markers,
the skipped frames and the recovery after a loss. Compare grey/colour at 20, 30, 40 and 60 cm under three lighting
conditions; the thresholds in [`evaluation-protocols.md`](../specs/evaluation-protocols.md) remain to be verified.
Verdict: **M**.

## Sources

- [YuNet (OpenCV Zoo)](https://huggingface.co/opencv/face_detection_yunet); [SFace (OpenCV
  Zoo)](https://github.com/opencv/opencv_zoo/blob/main/models/face_recognition_sface).
- [Toward Open-Set Face Recognition](https://arxiv.org/pdf/1705.01567).
- [MediaPipe Hand Landmarker](https://developers.google.com/edge/mediapipe/solutions/vision/hand_landmarker).
- [Vision-Based Hand Gesture Customization from a Single Demonstration](https://arxiv.org/html/2402.08420v2).
- [Object Tracking using OpenCV (LearnOpenCV)](https://learnopencv.com/object-tracking-using-opencv-cpp-python/).
- PyCozmo audit; camera calibration in `cozmonaute/perception.py`.
