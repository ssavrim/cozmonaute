# Life cycle

*Requirements VIE. Studies: [`personnage.md`](../feasibility/character.md), [`voice.md`](../feasibility/voice.md),
[`memory-assistant.md`](../feasibility/memory-assistant.md).*

### VIE-01 — Birth once per robot
On the first connection of a robot with no memory, Cozmonaute must play the birth sequence, and never play it
again for that robot unless its memory is completely erased.
- Cases: A1, I3 · Priority: P2 · Verification: T
- Feasibility: F ([memory-assistant](../feasibility/memory-assistant.md)) · Spec: [memoire](../specs/memory.md#life-birth-reunion-name)

### VIE-02 — Birth sequence
Birth must proceed through: screen off, eyes opening slowly, blinking, discovering the head and then the lift,
looking around, then a startle followed by curiosity at the first face; without wheel movement.
- Cases: A1, H1 · Priority: P2 · Verification: R
- Feasibility: F ([regard](../feasibility/gaze.md)) · Spec: [memoire](../specs/memory.md#life-birth-reunion-name)

### VIE-03 — Age and stages
Cozmonaute must track age since birth and three stages (baby, child, adult), where progression requires both
elapsed time **and** experienced milestones (people met, games, skills).
- Cases: L1, L4, L5 · Priority: P2 · Verification: T
- Feasibility: F ([personnage](../feasibility/character.md)) · Spec: —

### VIE-04 — Behavior by stage
The stage must change movement speed and confidence, speech and available games (slower and more hesitant as a
baby).
- Cases: L1, L2, L5 · Priority: P2 · Verification: T, R
- Feasibility: F ([personnage](../feasibility/character.md)) · Spec: —

### VIE-05 — Speech that grows
Cozmo must babble as a baby, then say words unlocked by milestones, then the first names of familiar people,
then short sentences, without ever pretending to understand what he does not understand.
- Cases: L2, B1, A1 · Priority: P2 · Verification: T, R
- Feasibility: F ([voice](../feasibility/voice.md)) · Spec: —

### VIE-06 — Daily rhythm
Local time and an adjustable bedtime must modulate energy: livelier in the morning, drowsy in the evening,
going to bed on the charger at the set time.
- Cases: L3, A4 · Priority: P3 · Verification: T
- Feasibility: F ([personnage](../feasibility/character.md)) · Spec: —

### VIE-07 — Anniversaries and milestones
Cozmo must celebrate one week, one month, one year and each stage transition (lights, sound, dancing in
place), and record it in the life journal.
- Cases: L4, L6 · Priority: P3 · Verification: T
- Feasibility: F ([personnage](../feasibility/character.md)) · Spec: —

### VIE-08 — Unlocking games and tricks
Each game and trick must declare the stage and skills it requires; Cozmonaute offers it and announces it as
soon as these are reached.
- Cases: L5, F1, F2, F3, F4 · Priority: P3 · Verification: T
- Feasibility: F ([personnage](../feasibility/character.md)) · Spec: —

### VIE-09 — Waking up
On connection, Cozmo must wake up, restore moods, needs and temperament, then greet a familiar person if he
sees one.
- Cases: A2, A3 · Priority: P1 · Verification: T, R
- Feasibility: F ([memory-assistant](../feasibility/memory-assistant.md)) · Spec: [character-states](../specs/character-states.md)

### VIE-10 — Reunion
After more than 2 days without a connection, waking up must be slower, then followed by marked joy on
recognizing a person, without reproach.
- Cases: A3, K5 · Priority: P2 · Verification: T
- Feasibility: F ([memory-assistant](../feasibility/memory-assistant.md)) · Spec: [memoire](../specs/memory.md#life-birth-reunion-name)

### VIE-11 — Absence without deterioration
During an absence, nothing must deteriorate beyond neutral values: moods return to zero, needs return to a
medium level, temperament remains unchanged.
- Cases: K5 · Priority: P1 · Verification: T
- Feasibility: F ([memory-assistant](../feasibility/memory-assistant.md)) · Spec: —

### VIE-12 — Vacation mode
The person must be able to declare an absence; Cozmo says goodbye and falls asleep; moods, needs and displayed
age are frozen until their return.
- Cases: K6 · Priority: P3 · Verification: T
- Feasibility: F ([memory-assistant](../feasibility/memory-assistant.md)) · Spec: —

### VIE-13 — Discovering his body
During quiet moments in the first few days, Cozmo must try small head and lift movements and observe their
effect in telemetry; autonomous physical trials command only the head and lift.
- Cases: H1 · Priority: P3 · Verification: T, R
- Feasibility: F ([cubes](../feasibility/cubes.md)) · Spec: [motion-protection](../specs/motion-protection.md)
