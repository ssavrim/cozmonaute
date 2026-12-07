# Perception

*Requirements PER. Studies: [`vision.md`](../feasibility/vision.md), [`cubes.md`](../feasibility/cubes.md),
[`voice.md`](../feasibility/voice.md), [`robot-capabilities.md`](../feasibility/robot-capabilities.md).*

### PER-01 — Face detection on every image
Cozmonaute must detect faces, several at a time, in every processed image, out to at least 1.5 m.
- Cases: B1, B2, B6, A1, D2 · Priority: P1 · Verification: M
- Feasibility: F ([vision](../feasibility/vision.md)) · Spec: —

### PER-02 — Recognizing registered faces
Cozmonaute must recognize a registered face out to 1 m, and classify an unregistered face as "unknown", with
an error rate set before the trial.
- Cases: B1, B2, A2, A3, I1, L2 · Priority: P1 · Verification: M
- Feasibility: M ([vision](../feasibility/vision.md)) · Spec: —

### PER-03 — Tracking a face without identity
Cozmonaute must track the same face from one image to the next throughout its continuous presence, without
identifying it, so that trust can be built with an unknown person during the session.
- Cases: B2, B6 · Priority: P2 · Verification: T, R
- Feasibility: F ([vision](../feasibility/vision.md)) · Spec: —

### PER-04 — Outstretched hand
Cozmonaute must detect an open hand extended towards him, and its approach, out to 60 cm.
- Cases: C1, C2 · Priority: P2 · Verification: M
- Feasibility: M ([vision](../feasibility/vision.md)) · Spec: —

### PER-05 — Recorded gestures
Cozmonaute must recognize 3 to 5 static gestures recorded by the person (including "stop", "come", "turn") out
to 60 cm, and reject other hand movements, at the protocol's thresholds.
- Cases: C3, K3 · Priority: P2 · Verification: M
- Feasibility: M ([vision](../feasibility/vision.md)) · Spec: [evaluation-protocols](../specs/evaluation-protocols.md)

### PER-06 — Target tracking in the image
On each image, Cozmonaute must provide the position of a tracked target (fingertip, hand, cube, face) and its
velocity in the image, and report losing it.
- Cases: D1, D2, D3 · Priority: P2 · Verification: T, M
- Feasibility: F ([vision](../feasibility/vision.md)) · Spec: —

### PER-07 — Ignoring his own movement
Tracking and motion detection must ignore or compensate for images taken during a commanded head or body
movement.
- Cases: D1, D2, D3, D4 · Priority: P2 · Verification: T, R
- Feasibility: F ([vision](../feasibility/vision.md)) · Spec: —

### PER-08 — Any moving object
With the robot stationary, Cozmonaute must detect any object moving in the field of view and track it for at
least 2 s.
- Cases: D1, D4 · Priority: P3 · Verification: M
- Feasibility: M ([vision](../feasibility/vision.md)) · Spec: —

### PER-09 — Marker height
Cozmonaute must retain the height and uncertainty of each observed marker's pose, rather than only its ground
position.
- Cases: F2 · Priority: P2 · Verification: T, M
- Feasibility: C ([monde](../feasibility/world.md)) · Spec: [world-model](../specs/world-model.md)

### PER-10 — Colors
Cozmonaute must recognize 4 to 6 distinct colors on an object shown less than 40 cm away, under 3 lighting
conditions, and learn the name of a shown color.
- Cases: H2, E2 · Priority: P3 · Verification: M
- Feasibility: M ([vision](../feasibility/vision.md)) · Spec: —

### PER-11 — Cube signals
For each cube, Cozmonaute must distinguish tapped, turned over, shaken and dropped, and "picked up" only if it
passes the documented physical validation threshold.
- Cases: E3, F3, F4, E4 · Priority: P2 · Verification: M
- Feasibility: M ([cubes](../feasibility/cubes.md)) · Spec: [evaluation-protocols](../specs/evaluation-protocols.md)

### PER-12 — Taps on the robot
Cozmonaute must detect a tap on the head or back while the robot is stationary, and a press on the back button
(tap detection already exists).
- Cases: C4, K2, K3 · Priority: P1 · Verification: R
- Feasibility: F ([robot-capabilities](../feasibility/robot-capabilities.md)) · Spec: —

### PER-13 — Listening for his name
On explicit request, Cozmonaute must be able to listen for Cozmo's name and 5 to 10 short phrases through the
PC's microphone, with local recognition, and stop listening on request.
- Cases: B8, C3 · Priority: P3 · Verification: T, M
- Feasibility: C ([voice](../feasibility/voice.md)) · Spec: —

### PER-14 — Lift contact
Cozmonaute must detect that the lift meets a hand or object (lift position not following the command, or an
impact detected by the accelerometer).
- Cases: C2 · Priority: P3 · Verification: M
- Feasibility: M ([cubes](../feasibility/cubes.md)) · Spec: —

### PER-15 — Learned isolated signs
Cozmonaute must recognize 10 to 20 isolated signs in French Sign Language (LSF), learned with the signer (3 to
5 demonstrations each), out to about 1 m, and reject other movements, at the protocol's thresholds.
- Cases: M1, M2 · Priority: P2 · Verification: M
- Feasibility: M ([sign-language](../feasibility/sign-language.md)) · Spec: [evaluation-protocols](../specs/evaluation-protocols.md#signs-step-6)

### PER-16 — Signs addressed to Cozmo
Cozmonaute must take a sign into account only if the person is facing him (face and body orientation), to
ignore people signing to each other.
- Cases: M1, M3 · Priority: P2 · Verification: M
- Feasibility: M ([sign-language](../feasibility/sign-language.md)) · Spec: [evaluation-protocols](../specs/evaluation-protocols.md#signs-step-6)

### PER-17 — Framing the signer
When someone signs facing him, Cozmo must frame their face and signing space (head raised, small retreat
within the limits) and indicate in the interface when their hands leave the field of view.
- Cases: M3, M1 · Priority: P2 · Verification: R, M
- Feasibility: M ([sign-language](../feasibility/sign-language.md)) · Spec: [motion-protection](../specs/motion-protection.md)

### PER-19 — Hand landmarks and built-in gestures
Cozmonaute must obtain hand landmarks (and, for signs, body and lip landmarks) and built-in gestures (open
palm, fist, thumbs up, raised index finger) on every image, using MediaPipe or an equivalent alternative.
- Cases: C1, C2, C3, D1, K3, M1 · Priority: P2 · Verification: T, M
- Feasibility: M ([mediapipe](../feasibility/mediapipe.md)) · Spec: —

### PER-20 — Stop or outstretched hand
A stationary raised open palm must mean "stop"; a palm moving towards Cozmo must mean an outstretched hand;
when in doubt, Cozmo stops.
- Cases: C1, C3 · Priority: P1 · Verification: T, M
- Feasibility: M ([mediapipe](../feasibility/mediapipe.md)) · Spec: —
