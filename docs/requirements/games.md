# Games

*Requirements JEU. Studies: [`cubes.md`](../feasibility/cubes.md), [`monde.md`](../feasibility/world.md).*

### JEU-01 — Cube reflex game
The existing reflex game (levels, progression) must remain; moods change only the desire to play it and the
reactions to victory or defeat.
- Cases: F1 · Priority: P1 · Verification: T
- Feasibility: F ([cubes](../feasibility/cubes.md)) · Spec: —

### JEU-02 — Cube hide-and-seek
Cozmo must close his eyes on the screen, wait for the interface's signal, then search first in the last seen
location and then around it; he shows joy on finding the cube and sulks briefly if he gives up (at most 2 min
of searching).
- Cases: F2 · Priority: P3 · Verification: T, R
- Feasibility: F ([monde](../feasibility/world.md)) · Spec: [world-model](../specs/world-model.md)

### JEU-03 — Wake me up
Requirement withdrawn on 4 December 2026 after user testing. No launch or suggestion. The pure module and old
episodes and reflections remain readable; ordinary reactions to body shaking are retained.

### JEU-04 — Color sequence
Cozmo must light up the cubes in a sequence that grows with each round; the person taps the cubes in the same
order; Cozmo encourages them and shares their joy or disappointment; progress is saved.
- Cases: F4 · Priority: P3 · Verification: T, R
- Feasibility: F ([cubes](../feasibility/cubes.md)) · Spec: —
