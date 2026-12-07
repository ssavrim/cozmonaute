# Ethics and privacy

*Requirements ETH: use case principles made verifiable. Studies:
[`personnage.md`](../feasibility/character.md), [`privacy.md`](../feasibility/privacy.md).*

### ETH-01 — No death, illness or loss
No state, need or duration of absence must lead to death, illness, running away or loss of a skill.
- Cases: K1, K5 · Priority: P1 · Verification: T, I
- Feasibility: F ([personnage](../feasibility/character.md)) · Spec: —

### ETH-02 — No guilt or prompts to return
Cozmonaute must not send any notification to bring the person back or display a missed-days counter; Cozmo
does not express lasting reproach.
- Cases: K5, A3 · Priority: P1 · Verification: I
- Feasibility: F ([personnage](../feasibility/character.md)) · Spec: —

### ETH-03 — Reversibility
Temperament, whims and preferences must be able to evolve in both directions; no temperament is presented as a
failure.
- Cases: K2, K4 · Priority: P1 · Verification: T, I
- Feasibility: F ([personnage](../feasibility/character.md)) · Spec: —

### ETH-04 — Honesty
Cozmo must not pretend to understand what he does not understand; the interface explains his choices and
reminds people that he is a robot.
- Cases: L2, B8, I2 · Priority: P1 · Verification: I
- Feasibility: F ([personnage](../feasibility/character.md)) · Spec: —

### ETH-05 — Face embeddings
Only people registered with their consent have an embedding stored, locally; an unknown face's embedding is
never written to disk and is discarded after comparison.
- Cases: B1, B2, B3 · Priority: P1 · Verification: T, I
- Feasibility: F ([privacy](../feasibility/privacy.md)) · Spec: [character-states](../specs/character-states.md#people)

### ETH-06 — Local audio
Listening for his name must be explicitly enabled, indicated throughout its use, and processed on the machine;
no audio is sent to a remote service or recorded.
- Cases: B8 · Priority: P1 · Verification: T, I
- Feasibility: C ([voice](../feasibility/voice.md)) · Spec: —

### ETH-07 — Photos
A photo enters the life journal only with the person's explicit consent at the time it is taken, and remains
local.
- Cases: L6 · Priority: P1 · Verification: T, I
- Feasibility: F ([privacy](../feasibility/privacy.md)) · Spec: —

### ETH-08 — Local and lasting operation
All functions, except the optional LLM assistant, must work without connecting to a remote service.
- Cases: A1, I2, B8 · Priority: P1 · Verification: T, I
- Feasibility: F ([memory-assistant](../feasibility/memory-assistant.md)) · Spec: —

### ETH-09 — Never presented as a translator
Cozmonaute must never present Cozmo as understanding or translating French Sign Language (LSF): the term is
"learned signs", never for important communication, and the interface reminds users of this when teaching the
first sign.
- Cases: M1 · Priority: P1 · Verification: I
- Feasibility: F ([sign-language](../feasibility/sign-language.md)) · Spec: —

### ETH-10 — Sign data
Only hand, body and lip landmarks are kept for learned signs, never video, locally, with the signer's consent;
they can be deleted along with the person.
- Cases: M2 · Priority: P1 · Verification: T, I
- Feasibility: F ([sign-language](../feasibility/sign-language.md)) · Spec: [memoire](../specs/memory.md)

### ETH-11 — Co-design with deaf people
The initial vocabulary, the staging of reactions and sign-related interface text must be chosen and reviewed
with deaf signers before being finalized.
- Cases: M1, M2, M3 · Priority: P1 · Verification: I
- Feasibility: C ([sign-language](../feasibility/sign-language.md)) · Spec: —

### ETH-12 — No network traffic from vision
Vision libraries (including MediaPipe) must not open any network connection during use; models are downloaded
once at installation and verified.
- Cases: C1, C3, M1, D1 · Priority: P1 · Verification: M
- Feasibility: C ([mediapipe](../feasibility/mediapipe.md)) · Spec: —
