# Cubes

*Requirements CUB. Study: [`cubes.md`](../feasibility/cubes.md).*

### CUB-01 — Discovering a cube
The first time a cube is seen or connected, Cozmo must examine it (approach, several angles, touching with his
lift) and show surprise at its lights; the event is remembered.
- Cases: E1 · Priority: P3 · Verification: T, R
- Feasibility: F ([cubes](../feasibility/cubes.md)) · Spec: —

### CUB-02 — Connection and color chosen by Cozmo
Cozmo must be able to connect a cube he sees and wants to use himself, and choose its color according to his
mood; the color changes when the cube is tapped.
- Cases: E2 · Priority: P3 · Verification: T, R
- Feasibility: F ([cubes](../feasibility/cubes.md)) · Spec: —

### CUB-03 — Startle and reaction
A cube tapped or shaken while Cozmo is doing something else must startle him and make him turn towards the
cube (with joy if he was playing), with an intensity that depends on calmness and habituation, through an
immediate reaction (lights, head, short sound).
- Cases: E3 · Priority: P2 · Verification: T, M
- Feasibility: M ([cubes](../feasibility/cubes.md)) · Spec: —

### CUB-04 — Existing manipulations
Pouncing on, pushing, examining, carrying and rolling a cube must remain available, under the shared safety
layer.
- Cases: E5 · Priority: P1 · Verification: T
- Feasibility: F ([cubes](../feasibility/cubes.md)) · Spec: [motion-protection](../specs/motion-protection.md)

### CUB-07 — Measured skills
The physical skills displayed in His journal must come from observations by the autonomous model, without
inventing dates or claiming unverified physical accuracy.
- Cases: H1, H3, L5 · Priority: P2 · Verification: T
- Feasibility: F ([memory-assistant](../feasibility/memory-assistant.md)) · Spec: [memoire](../specs/memory.md)
