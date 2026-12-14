# Robot capabilities

*Feasibility study. The basis of all the others: what the robot perceives and does, based on the PyCozmo audit
(`docs/robot_support_audit.md`), the PyCozmo and Cozmonaute code, and the public PyCozmo documentation.*

## Perception

| Capability | Status | Source |
|------------|--------|--------|
| Camera | 320×240 at most (also 160×120, 80×60, 40×30), grey or colour, about 15 frames/s; field of view of about 58° × 45° (Cozmonaute calibration matrix: focal length ≈ 288 px) | PyCozmo documentation; `perception.py` |
| Cube and charger markers | recognised, with 3D pose (`estimate_marker_pose`); 25 mm cube marker | PyCozmo `markers`, checked in the code |
| Faces | local Haar detection and LBPH recognition (Cozmonaute and PyCozmo); "not a reliable identity" according to the audit | PyCozmo audit |
| Motion in the image | score of pixels changed between two frames, sensitive to the robot's own movements; not object tracking | PyCozmo audit |
| Robot accelerometer and gyroscope | in every robot state; orientation (including upside down), lift, fall | audit (checked on a robot) |
| Touch | **no usable capacitive touch**: the back sensor value stays at 0; a clear **tap** on the head or the back, with the robot still, is detected by the accelerometer (6 taps out of 6, no false detection, on one robot); the back button (models 1.5 and later) sends an event | audit; PyCozmo documentation |
| Cliff | a single sensor, **at the front**: nothing watches the sides or the back | audit (`edges`) |
| Microphone | **no usable microphone on the robot**; listening goes through the PC | PyCozmo documentation; audit (voice commands = PC microphone) |
| Battery | voltage and indicative percentage (curve from one robot); unavailable on the charger | audit |
| Cubes | tapped, moved, stopped, change of upward face (computed by the robot); raw accelerometer every 30 ms (≈ 33 samples/s) on request; battery level; **not validated end to end** | PyCozmo documentation; audit |

## Action

| Capability | Status | Source |
|------------|--------|--------|
| Wheels | speed per wheel, turning on the spot; odometry (pose in a frame that changes when the robot is lifted) | PyCozmo, Cozmonaute |
| Head and arms | head angle, lift height; calibration | PyCozmo telemetry and standalone body model (`apprentissage.py`, `apprentissage` = learning) |
| Screen | 128×64, but only every other line at a time (128×32 effective, to limit wear); procedural face at 30 frames/s, with blinks and saccades, parameters for the position, scale and angle of the face and of each eye | PyCozmo documentation; `procedural_face.py` |
| Sound | speaker, 8-bit, ≈ 22 kHz; eSpeak NG speech synthesis (stand-in voice); 7 frames of lead (14 cut sentences short) | audit (checked by ear) |
| Lights | 3 back lights, 4 per cube, colours and patterns | PyCozmo |
| Link | Wi-Fi: the robot is the access point (172.31.1.1), the PC a client | PyCozmo documentation |

## Consequences for the use cases

| Finding | Cases affected | Consequence |
|---------|----------------|-------------|
| No detectable stroking, only taps | C4, K2, K3, K4 | "stroke" replaced by "tap on the head"; the back button and the interface complete it |
| No microphone on the robot | B8 | listening through the PC, explicit and local ([`voice.md`](voice.md)) |
| Cliff watched at the front only | D3, B7, H1, E6, E7, C1 | back up or turn only on ground already travelled (`edges`); shared protection |
| Screen at 128×32 effective | D1, A1 | eyes without fine detail; broad eye movements rather than small ones |
| Procedural face sent with 7 frames of lead | D1 | delay ≈ 0.25 s ([`latencies.md`](latencies.md), [`regard.md`](gaze.md)) |
| Cube signals not validated | E3, F3, F4, E4 | external physical validation ([`cubes.md`](cubes.md)) |
| Single access point, same address for every robot | I5 | two Wi-Fi interfaces or two PCs ([`multi-robots.md`](multi-robots.md)) |

## Sources

- PyCozmo, [Cozmo Functions](https://pycozmo.readthedocs.io/en/latest/external/functions.html) and
  [Capturing Cozmo Communication](https://pycozmo.readthedocs.io/en/latest/external/capturing.html).
- PyCozmo audit (`docs/robot_support_audit.md`, `master` branch as of 24 November 2026).
