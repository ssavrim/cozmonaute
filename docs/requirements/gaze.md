# Gaze

*Requirements REG. Studies: [`regard.md`](../feasibility/gaze.md), [`latencies.md`](../feasibility/latencies.md).*

### REG-01 — An always lively background gaze
Outside animations, the eyes must blink, make saccades and small movements, at a rhythm that depends on mood
(slower when Cozmo is calm or drowsy).
- Cases: A1, A2, L3, D1 · Priority: P2 · Verification: R
- Feasibility: F ([regard](../feasibility/gaze.md)) · Spec: —

### REG-02 — Layered attention
At all times, Cozmonaute must select an attention target (face, movement, novelty, cube) using a curiosity
score that decreases with habituation, and look at it.
- Cases: B6, D1, D4, E1 · Priority: P2 · Verification: T, R
- Feasibility: F ([regard](../feasibility/gaze.md)) · Spec: —

### REG-03 — Eyes follow the target
The eyes must follow the target in the image (gaze position proportional to its position), anticipating its
movement.
- Cases: D1 · Priority: P2 · Verification: R
- Feasibility: F ([regard](../feasibility/gaze.md)) · Spec: —

### REG-04 — Gaze delay
The delay between target movement and eye movement must be at most 250 ms at the 95th percentile when no sound
is playing; otherwise, eye tracking is restricted to slow targets (≤ 20 cm/s at 30 cm).
- Cases: D1 · Priority: P2 · Verification: M
- Feasibility: C ([latencies](../feasibility/latencies.md)) · Spec: —

### REG-05 — Responsive face mode in PyCozmo
PyCozmo must provide a mode in which, when no sound is playing, the face is sent with 2 to 3 frames of
lookahead, increasing the lookahead before a sound without making it choppy.
- Cases: D1 · Priority: P2 · Verification: R
- Feasibility: C ([latencies](../feasibility/latencies.md)) · Spec: —

### REG-06 — Head then body take over
When the target moves away from the center beyond a threshold, the head must follow it; when it leaves the
field of view to the side, the body must pivot (shared safety layer).
- Cases: D2, B6 · Priority: P2 · Verification: T, R
- Feasibility: F ([regard](../feasibility/gaze.md)) · Spec: [motion-protection](../specs/motion-protection.md)

### REG-07 — Following while driving
Cozmo must be able to follow a slow target while driving, keeping a distance (≥ 15 cm), at no more than 50
mm/s, and stop when he loses it or approaches an edge.
- Cases: D3 · Priority: P3 · Verification: T, R
- Feasibility: C ([vision](../feasibility/vision.md)) · Spec: [motion-protection](../specs/motion-protection.md)

### REG-08 — Gaze by state and person
Gaze must express state: sustained mutual gaze with a familiar person, averted gaze and furtive glances back
with an unknown person when Cozmo is wary, half-closed eyes when tired.
- Cases: B1, B2, A4, K1 · Priority: P2 · Verification: R
- Feasibility: F ([regard](../feasibility/gaze.md)) · Spec: —
