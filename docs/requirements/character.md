# Character

*Requirements PERS. Spec: [`character-states.md`](../specs/character-states.md). Study:
[`personnage.md`](../feasibility/character.md).*

### PERS-01 — Four moods
Cozmonaute must maintain four moods (confidence, playfulness, sociability, calmness) with their events, decay
and the bounds in the specification.
- Cases: B4, B5, C4, C5, E3, E4, A2 · Priority: P1 · Verification: T
- Feasibility: F ([personnage](../feasibility/character.md)) · Spec: [character-states](../specs/character-states.md)

### PERS-02 — Moods modulate choices
Moods must modify variant weights, delays, hesitation and calmness as in the specification, without ever
blocking a safety reaction.
- Cases: B1, B4, B5, C4, E3, A4 · Priority: P1 · Verification: T
- Feasibility: F ([personnage](../feasibility/character.md)) · Spec: [character-states](../specs/character-states.md)

### PERS-03 — Temperament
Cozmonaute must maintain four slowly changing traits (affectionate, playful, curious, cautious), derived from
events experienced over weeks, bounded and reversible, which modulate choices like moods but more weakly.
- Cases: K4, B2, C1 · Priority: P2 · Verification: T
- Feasibility: F ([personnage](../feasibility/character.md)) · Spec: [character-states](../specs/character-states.md#temperament)

### PERS-04 — Needs tied to facts
Cozmonaute must maintain three needs (Rest, Play, Care) driven by real facts (battery and time awake, time
without play, calibration needed), using `pycozmo.needs`.
- Cases: K1, A4 · Priority: P2 · Verification: T
- Feasibility: F ([personnage](../feasibility/character.md)) · Spec: —

### PERS-05 — Signs of needs
Each low need must be visible through progressive signs (yawning and slowness, invitations to play, squeaking
and head shaking); a neglected need makes Cozmo less available, never ill or in danger.
- Cases: K1, A4 · Priority: P2 · Verification: R
- Feasibility: F ([personnage](../feasibility/character.md)) · Spec: —

### PERS-06 — Whims
Cozmonaute must produce rare bids for attention without a real need, only when a person is present, at most 3
per hour of presence, with a frequency that adapts slowly to responses (less if the person does not give in,
more if they always do), without escalation or lasting consequences.
- Cases: K2 · Priority: P3 · Verification: T
- Feasibility: F ([personnage](../feasibility/character.md)) · Spec: —

### PERS-07 — Praise
Praise (a tap on the head within 5 s after an action, a recorded gesture, a "Well done" button) must make
Cozmo happy and increase his preference for the praised action in a bounded and temporary way.
- Cases: K3, K4 · Priority: P2 · Verification: T, R
- Feasibility: F ([personnage](../feasibility/character.md)) · Spec: —

### PERS-08 — Habituation
The reaction to a repeated stimulus (cube tap, movement, face) must diminish with each closely spaced
repetition and recover over time.
- Cases: E3, B2, D4, F3 · Priority: P2 · Verification: T
- Feasibility: F ([personnage](../feasibility/character.md)) · Spec: —

### PERS-09 — No reprimands
No event, gesture or button must have a punishing effect; a stop does not lower any mood.
- Cases: K3 · Priority: P1 · Verification: T, I
- Feasibility: F ([personnage](../feasibility/character.md)) · Spec: —

### PERS-10 — Reactions to body events
Picked up, carried, turned over, put down, falling: existing reactions must remain, and these events must
reduce calmness.
- Cases: C5 · Priority: P1 · Verification: T
- Feasibility: F ([personnage](../feasibility/character.md)) · Spec: [character-states](../specs/character-states.md)
