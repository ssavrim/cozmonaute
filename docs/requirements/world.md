# World model

*Requirements MON. Spec: [`world-model.md`](../specs/world-model.md). Study: [`monde.md`](../feasibility/world.md).*

### MON-01 — Four states per object
For each cube and the charger, Cozmonaute must maintain an observed, known, moved or unknown state, with the
transitions in the specification.
- Cases: D4, E4, F2, G3 · Priority: P1 · Verification: T
- Feasibility: F ([monde](../feasibility/world.md)) · Spec: [world-model](../specs/world-model.md)

### MON-02 — Honest responses
No response or sentence must assert that an unobserved position is current.
- Cases: E4, F2 · Priority: P1 · Verification: T, M
- Feasibility: F ([monde](../feasibility/world.md)) · Spec: [world-model](../specs/world-model.md)

### MON-03 — Losing and recovering the reference frame
When the robot is picked up, turned over or his reference frame changes, positions must become unusable for
navigation, then be revalidated by seeing the charger again.
- Cases: G3, C5 · Priority: P1 · Verification: T, R
- Feasibility: F ([monde](../feasibility/world.md)) · Spec: [world-model](../specs/world-model.md)

### MON-04 — Surprise
An object changing from known to moved out of sight, or a new object appearing, must produce a surprise event
(pause, gaze towards the location).
- Cases: D4, E4 · Priority: P2 · Verification: T
- Feasibility: F ([monde](../feasibility/world.md)) · Spec: [continuity-loop](../specs/continuity-loop.md)

### MON-05 — Search the last seen location first
A search must begin at the last seen location when the reference frame is valid.
- Cases: E4, F2, G2 · Priority: P2 · Verification: T, R
- Feasibility: F ([monde](../feasibility/world.md)) · Spec: [world-model](../specs/world-model.md)

### MON-06 — "On" relation
Cozmonaute must detect that a cube is placed on another from their 3D positions, and reject the protocol's
counterexamples.
- Cases: D4 · Priority: P3 · Verification: M
- Feasibility: C ([monde](../feasibility/world.md)) · Spec: [world-model](../specs/world-model.md)

### MON-07 — Quantified uncertainty
Each position must carry an uncertainty in millimeters (measurement and drift), with measured coefficients.
- Cases: F2 · Priority: P3 · Verification: M
- Feasibility: M ([monde](../feasibility/world.md)) · Spec: [world-model](../specs/world-model.md)

### MON-08 — Return to charger
Return to charger must remain available and use the charger's known position in the world model (already
exists in another form).
- Cases: G2, A4, J3 · Priority: P1 · Verification: T, R
- Feasibility: F ([monde](../feasibility/world.md)) · Spec: [world-model](../specs/world-model.md)
