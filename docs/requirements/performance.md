# Performance and robustness

*Requirements NF. Studies: [`latencies.md`](../feasibility/latencies.md), [`vision.md`](../feasibility/vision.md).*

### NF-01 — Reaction to a radio signal
A visible reaction to a cube tap (light, head or short sound) must begin within 300 ms at the 95th percentile.
- Cases: E3, F1, F4 · Priority: P2 · Verification: M
- Feasibility: M ([latencies](../feasibility/latencies.md)) · Spec: [evaluation-protocols](../specs/evaluation-protocols.md#latency)

### NF-02 — Reaction to a tap on the robot
The same target applies to a tap on the head or back.
- Cases: C4, K3 · Priority: P2 · Verification: M
- Feasibility: M ([latencies](../feasibility/latencies.md)) · Spec: [evaluation-protocols](../specs/evaluation-protocols.md#latency)

### NF-03 — Immediate reactions outside the animation stream
A reaction that must be immediate must start with a direct command (lights, head, short sound) before any
animation, which is subject to the stream's lookahead.
- Cases: E3, C4, C1 · Priority: P2 · Verification: T
- Feasibility: F ([latencies](../feasibility/latencies.md)) · Spec: —

### NF-04 — Vision workload
Face, hand and marker detection and tracking must sustain 15 frames/s on one processor core of an ordinary PC,
alternating detectors if necessary.
- Cases: B1, C1, D1, D2 · Priority: P2 · Verification: M
- Feasibility: M ([vision](../feasibility/vision.md)) · Spec: —

### NF-05 — Companion regression prevention
With neutral moods, traits and needs and an empty memory, companion decisions must remain as they were before.
- Cases: B4, B5, A4, G1, F1, E5 · Priority: P1 · Verification: T
- Feasibility: F ([personnage](../feasibility/character.md)) · Spec: [evaluation-protocols](../specs/evaluation-protocols.md#companion-regression-testing)

### NF-06 — Recovery after disconnection
After a lost connection, Cozmonaute must stop everything, then restore moods, needs and memory without loss on
reconnection.
- Cases: J1, A2 · Priority: P1 · Verification: T
- Feasibility: F ([robot-capabilities](../feasibility/robot-capabilities.md)) · Spec: [motion-protection](../specs/motion-protection.md)

### NF-07 — MediaPipe installation
Hand vision must install as an optional dependency without conflicting with PyCozmo's OpenCV, on Linux, macOS
and Windows, with Python 3.12 and later.
- Cases: C1, C3, M1 · Priority: P2 · Verification: T
- Feasibility: C ([mediapipe](../feasibility/mediapipe.md)) · Spec: —

### NF-08 — Sign workload
Hand, body and lip landmarks and sign recognition must sustain 15 frames/s on one core of an ordinary PC, in
addition to faces.
- Cases: M1, M3 · Priority: P2 · Verification: M
- Feasibility: M ([mediapipe](../feasibility/mediapipe.md)) · Spec: [evaluation-protocols](../specs/evaluation-protocols.md#computational-load-step-0)
