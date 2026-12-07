# Interface

*Requirements IHM. All comply with `DESIGN.md` (four spaces, keyboard accessibility, mobile, light and dark themes,
no CDN). Study: [`personnage.md`](../feasibility/character.md).*

### IHM-01 — Visible states
The Companion space must show three needs (Rest, Play, Care) and a mood sentence in French, without a red
gauge or a table of measurements. The His journal and Teach him links remain visible within the first two
screens at 390 × 844; the page must be less than 2,500 px tall.
- Cases: K1, K4, A2 · Priority: P2 · Verification: T, I
- Feasibility: F ([personnage](../feasibility/character.md)) · Spec: [character-states](../specs/character-states.md)

### IHM-02 — Reason for the choice
The interface must show the reason for the companion's latest choice, citing the mood, trait or memory that
influenced it.
- Cases: K4, E4, B2 · Priority: P2 · Verification: T
- Feasibility: F ([personnage](../feasibility/character.md)) · Spec: [character-states](../specs/character-states.md)

### IHM-03 — Birth and name
At the first face during birth, the interface must offer to get acquainted and give Cozmo a name; the name is
kept in the robot's memory.
- Cases: A1, B3 · Priority: P2 · Verification: T
- Feasibility: F ([memory-assistant](../feasibility/memory-assistant.md)) · Spec: [memoire](../specs/memory.md#life-birth-reunion-name)

### IHM-04 — Praise
The interface must offer a "Praise" button that praises the latest action.
- Cases: K3 · Priority: P2 · Verification: T
- Feasibility: F ([personnage](../feasibility/character.md)) · Spec: —

### IHM-05 — Life journal and progress
His journal must show the life journal, age, stage, birth, words and acquired skills in simple terms, without
a table of technical measurements.
- Cases: L6, H3, L1 · Priority: P3 · Verification: T, I
- Feasibility: F ([memory-assistant](../feasibility/memory-assistant.md)) · Spec: —

### IHM-06 — Life settings
Settings must offer bedtime, vacation mode, listening for his name (disabled by default), sharing names with
the assistant (disabled by default) and memory erasure.
- Cases: L3, K6, B8, I2, I3 · Priority: P2 · Verification: T
- Feasibility: F ([privacy](../feasibility/privacy.md)) · Spec: [memoire](../specs/memory.md)

### IHM-07 — Hide-and-seek and games
The interface must launch unlocked games and give the "ready" signal for hide-and-seek.
- Cases: F2, L5 · Priority: P3 · Verification: T
- Feasibility: F ([cubes](../feasibility/cubes.md)) · Spec: —

### IHM-08 — Recording gestures
Teach him must guide gesture recording (demonstrations, trial, deletion).
- Cases: C3 · Priority: P2 · Verification: T, I
- Feasibility: M ([vision](../feasibility/vision.md)) · Spec: —

### IHM-09 — Teaching and viewing signs
Teach him must guide learning a sign (what it triggers, 3 to 5 demonstrations, trial), list learned signs,
allow their deletion, and display the recognized sign or the confirmation question.
- Cases: M1, M2 · Priority: P2 · Verification: T, I
- Feasibility: F ([sign-language](../feasibility/sign-language.md)) · Spec: —
