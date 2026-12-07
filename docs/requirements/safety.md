# Safety

*Requirements SEC. Spec: [`motion-protection.md`](../specs/motion-protection.md). Studies:
[`robot-capabilities.md`](../feasibility/robot-capabilities.md), [`cubes.md`](../feasibility/cubes.md).*

### SEC-01 — One gate for all movement
Cozmonaute must route every wheel, head, lift, docking or animation command involving wheel movement through
the shared safety layer (`MotionGate`); no other code sends them.
- Cases: D2, D3, B7, C1, C2, C3, E5, H1, G1, G2, I4 · Priority: P1 · Verification: T, I
- Feasibility: F ([robot-capabilities](../feasibility/robot-capabilities.md)) · Spec: [motion-protection](../specs/motion-protection.md)

### SEC-02 — Priority stop and latch
Cozmonaute must stop the wheels, head, lift, animation, sequence and ongoing analysis within the monitoring
period following a Stop, even during another movement, and refuse any movement not requested by the user until
the stop latch is released by an explicit user command.
- Cases: J1, C3 · Priority: P1 · Verification: T, R
- Feasibility: F ([robot-capabilities](../feasibility/robot-capabilities.md)) · Spec: [motion-protection](../specs/motion-protection.md)

### SEC-03 — 0.6 s lease
Cozmonaute must cut power to the wheels if a movement is not renewed within 0.6 s.
- Cases: J1, D3 · Priority: P1 · Verification: T
- Feasibility: F ([robot-capabilities](../feasibility/robot-capabilities.md)) · Spec: [motion-protection](../specs/motion-protection.md)

### SEC-04 — Checks during movement
Cozmonaute must stop an ongoing movement when picked up, falling, turned over, detecting a cliff, receiving
robot state older than 0.6 s, or using a guiding observation older than 1.5 s, and give the reason.
- Cases: D3, B7, C1, J2 · Priority: P1 · Verification: T, R
- Feasibility: F ([robot-capabilities](../feasibility/robot-capabilities.md)) · Spec: [motion-protection](../specs/motion-protection.md)

### SEC-05 — Known edges
Cozmonaute must refuse to advance towards a known edge, turn near an edge, or reverse or turn anywhere other
than ground already traversed, since only the front is monitored.
- Cases: G1, J2, D3, H1, B7 · Priority: P1 · Verification: T, R
- Feasibility: F ([robot-capabilities](../feasibility/robot-capabilities.md)) · Spec: [motion-protection](../specs/motion-protection.md)

### SEC-06 — Visible caution at an edge
When refusing a movement because of an edge, Cozmo must show it (looking down, hesitating, short retreat)
rather than stopping without a sign.
- Cases: J2 · Priority: P2 · Verification: R
- Feasibility: F ([regard](../feasibility/gaze.md)) · Spec: —

### SEC-07 — Battery
Below the critical threshold, Cozmonaute must refuse movements other than stop, safety, manual driving and
return to charger, and suggest or start a return to charger (already exists).
- Cases: J3, A4, G2, K1 · Priority: P1 · Verification: T
- Feasibility: F ([robot-capabilities](../feasibility/robot-capabilities.md)) · Spec: [motion-protection](../specs/motion-protection.md)

### SEC-08 — Limits by source
Cozmonaute must apply each source's speed, distance and duration limits (interface, sequence, companion,
animation, learning), with the strictest limits for learning (40 mm/s, 100 mm, 3 s, known ground, 20 trials
and 10 min per session).
- Cases: H1, D3, I4 · Priority: P1 · Verification: T
- Feasibility: F ([cubes](../feasibility/cubes.md)) · Spec: [motion-protection](../specs/motion-protection.md)

### SEC-09 — Approaching a person
Movement towards a hand or person (outstretched hand, gift, "come") must stop at least 5 cm from the hand or
target point, advance no more than 10 cm per gesture, at no more than 30 mm/s, and stop if the hand disappears
or moves abruptly.
- Cases: C1, C2, C3, B7 · Priority: P1 · Verification: T, R
- Feasibility: C ([vision](../feasibility/vision.md)) · Spec: —

### SEC-10 — Lift near a hand
The lift must rise towards a hand only at reduced speed, and lower as soon as it meets resistance or the hand
disappears. If contact detection fails its protocol, the lift never rises towards a hand (C2 abandoned, C1
without touching).
- Cases: C1, C2 · Priority: P1 · Verification: R
- Feasibility: M ([cubes](../feasibility/cubes.md)) · Spec: —
