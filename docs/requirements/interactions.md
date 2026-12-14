# Interactions

*Requirements INT. Studies: [`vision.md`](../feasibility/vision.md), [`personnage.md`](../feasibility/character.md),
[`voice.md`](../feasibility/voice.md), [`multi-robots.md`](../feasibility/multi-robots.md).*

### INT-01 — Familiar face
On seeing a recognized face, Cozmo must react with curiosity and playfulness (variants weighted by moods),
greet the person by their first name if he can say it, and be able to suggest the last game they shared.
- Cases: B1, A2, I1 · Priority: P1 · Verification: T, R
- Feasibility: M ([vision](../feasibility/vision.md)) · Spec: [character-states](../specs/character-states.md#people)

### INT-02 — Unknown face
On seeing an unknown face, Cozmo must be wary or shy (distance, averted gaze, a small retreat if the face
approaches quickly), especially when his confidence or calmness is low.
- Cases: B2 · Priority: P2 · Verification: T, R
- Feasibility: M ([vision](../feasibility/vision.md)) · Spec: [character-states](../specs/character-states.md#people)

### INT-03 — Building trust
While the same unknown person remains continuously present, calm encounters must make Cozmo gradually more
confident; nothing is retained afterwards.
- Cases: B2 · Priority: P3 · Verification: T
- Feasibility: F ([privacy](../feasibility/privacy.md)) · Spec: [character-states](../specs/character-states.md#people)

### INT-04 — Get acquainted
On request in the interface, Cozmo must study the face (attentive gaze, small head movements), register it
with the given first name, then show that he remembers it (registration already exists).
- Cases: B3, A1 · Priority: P2 · Verification: R
- Feasibility: F ([vision](../feasibility/vision.md)) · Spec: [character-states](../specs/character-states.md#people)

### INT-05 — Too close, departure
Existing reactions to a face that is too close and to a departure must remain, weighted by moods.
- Cases: B4, B5 · Priority: P1 · Verification: T
- Feasibility: F ([personnage](../feasibility/character.md)) · Spec: [character-states](../specs/character-states.md)

### INT-06 — Several people
With several faces, Cozmo must distribute his gaze, linger on the most familiar person and greet each person
at most once per continuous presence.
- Cases: B6 · Priority: P3 · Verification: T, R
- Feasibility: F ([vision](../feasibility/vision.md)) · Spec: [character-states](../specs/character-states.md#people)

### INT-07 — Outstretched hand
When shown an outstretched hand, Cozmo must be afraid (short retreat) or curious (bounded approach, lift
raised towards the hand) depending on the person, his moods and temperament, and become accustomed to it.
- Cases: C1 · Priority: P2 · Verification: T, R
- Feasibility: M ([vision](../feasibility/vision.md)) · Spec: —

### INT-08 — High five
When shown a fist or hand at lift height, Cozmo must raise his lift to touch it, detect contact and show joy.
- Cases: C2 · Priority: P3 · Verification: R
- Feasibility: M ([cubes](../feasibility/cubes.md)) · Spec: —

### INT-09 — Stop, come, turn gestures
"Stop" must stop him like Stop (without releasing the latch), "come" must make him approach within the limits,
and "turn" must make him pivot.
- Cases: C3 · Priority: P2 · Verification: T, R
- Feasibility: M ([vision](../feasibility/vision.md)) · Spec: [motion-protection](../specs/motion-protection.md)

### INT-10 — Taps on the robot
A tap must make Cozmo turn towards the person, happy if his calmness is high, annoyed after repeated taps.
- Cases: C4 · Priority: P1 · Verification: T, R
- Feasibility: F ([robot-capabilities](../feasibility/robot-capabilities.md)) · Spec: [character-states](../specs/character-states.md)

### INT-11 — Gift
When happy with a person, Cozmo must be able to offer them a show (lights, sound, dancing in place) or bring
them a cube (after pushing is validated), then wait for their reaction.
- Cases: B7 · Priority: P3 · Verification: T, R
- Feasibility: C ([cubes](../feasibility/cubes.md)) · Spec: —

### INT-12 — Responding to his name
When he hears his name, Cozmo must turn towards the person if he sees them, or look for them, and respond.
- Cases: B8 · Priority: P3 · Verification: T, R
- Feasibility: C ([voice](../feasibility/voice.md)) · Spec: —

### INT-13 — Meeting another Cozmo
Two Cozmonaute instances must be able to announce themselves on the local network and exchange their robots'
relative positions; a visual marker placed on each robot lets them recognize each other.
- Cases: I5 · Priority: P3 · Verification: R
- Feasibility: C ([multi-robots](../feasibility/multi-robots.md)) · Spec: —

### INT-14 — Reacting to signs
Each learned sign must trigger its reaction (greet, play, repeat, stop, come, sleep, show joy); FINISHED and
STOP stop him like Stop without releasing the latch; COME remains within the shared safety layer's limits.
- Cases: M1 · Priority: P2 · Verification: T, R
- Feasibility: M ([sign-language](../feasibility/sign-language.md)) · Spec: [motion-protection](../specs/motion-protection.md)

### INT-15 — Uncertain sign
For a sign recognized with a score below the threshold, Cozmo must tilt his head and the interface must ask
for confirmation; he does not act on an uncertain sign, except a stop, which is always executed.
- Cases: M1 · Priority: P1 · Verification: T
- Feasibility: F ([sign-language](../feasibility/sign-language.md)) · Spec: —

### INT-16 — Name sign
The person must be able to record Cozmo's name sign and their own; Cozmo turns towards whoever signs his name,
and greets a person with the reaction associated with their name sign.
- Cases: M2, M3, B8 · Priority: P3 · Verification: T, R
- Feasibility: M ([sign-language](../feasibility/sign-language.md)) · Spec: —

### INT-17 — Attention to the signer
When a person starts signing facing him, Cozmo must interrupt a non-priority activity and watch them sign, as
when called by his name.
- Cases: M3 · Priority: P2 · Verification: T, R
- Feasibility: M ([sign-language](../feasibility/sign-language.md)) · Spec: —
