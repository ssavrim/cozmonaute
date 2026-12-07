# Animations and sounds

*Requirements ANI. Spec: [`animations-sons.md`](../specs/animations-sounds.md). Study:
[`animations-sons.md`](../feasibility/animations-sounds.md).*

### ANI-01 — Custom validated format
Cozmonaute must describe its animations in a custom format (face, eyes, head, lift, body, lights, sound and
event tracks), validated against the robot's limits before use, with errors in French.
- Cases: N1, N7 · Priority: P1 · Verification: T
- Feasibility: F ([animations-sons](../feasibility/animations-sounds.md)) · Spec: [animations-sons](../specs/animations-sounds.md)

### ANI-02 — Keyframed face and curves
The face and eyes must support keyframe animation (named expressions, parameters, blending), with curves
(`linear`, `in`, `out`, `in_out`, `back_out`, `elastic_out`, `step`), rendered on every frame.
- Cases: N1, N5, N7 · Priority: P1 · Verification: T
- Feasibility: F ([animations-sons](../feasibility/animations-sounds.md)) · Spec: [animations-sons](../specs/animations-sounds.md)

### ANI-03 — Motor limits
Head and lift movements must respect the robot's measured angles, heights, speeds and accelerations; a segment
that is too fast is lengthened and reported.
- Cases: N5, N7 · Priority: P1 · Verification: T, M
- Feasibility: M ([animations-sons](../feasibility/animations-sounds.md)) · Spec: [evaluation-protocols](../specs/evaluation-protocols.md#motor-limits-step-0)

### ANI-04 — Layers and blending
Cozmonaute must combine a background layer (breathing, blinking, saccades), a gaze layer and a reaction layer,
with 100 to 200 ms of blending at the start and end of a reaction, without jumps in the face or jerky
movements.
- Cases: N5, A2, D1 · Priority: P1 · Verification: T, R
- Feasibility: F ([animations-sons](../feasibility/animations-sounds.md)) · Spec: [animations-sons](../specs/animations-sounds.md)

### ANI-05 — Interruption
A reaction must be interruptible on the next outgoing frame, with a 100 ms transition to the background
(immediate for Stop); the visible delay is measured.
- Cases: N5, J1 · Priority: P1 · Verification: T, M
- Feasibility: C ([latencies](../feasibility/latencies.md)) · Spec: [animations-sons](../specs/animations-sounds.md)

### ANI-06 — Variation
Each playback must vary within limits (tempo, amplitude, pitch), and frequent reactions must have at least 3
variants.
- Cases: N2 · Priority: P2 · Verification: T
- Feasibility: F ([animations-sons](../feasibility/animations-sounds.md)) · Spec: [animations-sons](../specs/animations-sounds.md)

### ANI-07 — State modulation
Moods, temperament and stage must modulate tempo, amplitude and pitch within the specification's bounds,
before motor limits are applied.
- Cases: N3, L1 · Priority: P2 · Verification: T
- Feasibility: F ([animations-sons](../feasibility/animations-sounds.md)) · Spec: [animations-sons](../specs/animations-sounds.md)

### ANI-08 — Anticipation and reaction to the outcome
Before a companion action, Cozmo must look at the target and prepare; after its outcome, he must react with a
success or failure animation.
- Cases: N6, E4 · Priority: P2 · Verification: T, R
- Feasibility: F ([animations-sons](../feasibility/animations-sounds.md)) · Spec: —

### ANI-09 — Vocalizations by emotion
Cozmonaute must synthesize nonverbal vocalizations for at least 7 emotions (joy, curiosity, surprise, sadness,
anger, fear, tiredness), with clearly distinct presets.
- Cases: N4, L2 · Priority: P2 · Verification: T
- Feasibility: F ([animations-sons](../feasibility/animations-sounds.md)) · Spec: [animations-sons](../specs/animations-sounds.md)

### ANI-10 — Sounds suited to the speaker
Sounds must be designed within the speaker's measured usable frequency range, normalized, and free from
clipping after encoding.
- Cases: N4 · Priority: P2 · Verification: T, M
- Feasibility: M ([animations-sons](../feasibility/animations-sounds.md)) · Spec: [evaluation-protocols](../specs/evaluation-protocols.md#speaker-step-0)

### ANI-11 — Synchronization
An animation's sound must be placed on the same frames as its face and movements, with frame accuracy.
- Cases: N4, N5 · Priority: P1 · Verification: T
- Feasibility: F ([animations-sons](../feasibility/animations-sounds.md)) · Spec: [animations-sons](../specs/animations-sounds.md)

### ANI-12 — Negligible cost
Compiling a 2 s animation must take less than 20 ms, and rendering each frame less than 2 ms; no frame must be
missing from the stream during 10 minutes of play.
- Cases: N1, N5 · Priority: P1 · Verification: T, M
- Feasibility: F ([animations-sons](../feasibility/animations-sounds.md)) · Spec: [evaluation-protocols](../specs/evaluation-protocols.md#smoothness-step-4)

### ANI-13 — Without the app's assets
All companion, game, life cycle and interaction reactions must have a custom version; the app's assets remain
optional.
- Cases: N1 · Priority: P1 · Verification: T, I
- Feasibility: F ([animations-sons](../feasibility/animations-sounds.md)) · Spec: [animations-sons](../specs/animations-sounds.md)

### ANI-14 — Original content
The library's animations and sounds must be created for Cozmonaute (synthesis or original recordings under a
compatible license), never copied from the app's assets.
- Cases: N1, N4 · Priority: P1 · Verification: I
- Feasibility: F ([animations-sons](../feasibility/animations-sounds.md)) · Spec: —

### ANI-15 — Creations editor
Creations must support face and eye tracks, curves and synthesized sounds, with a preview on the simulated
robot and then on Cozmo; the current format must remain readable.
- Cases: N7 · Priority: P2 · Verification: T, I
- Feasibility: F ([animations-sons](../feasibility/animations-sounds.md)) · Spec: [animations-sons](../specs/animations-sounds.md)

### ANI-16 — Division between PyCozmo and Cozmonaute
The generic engine (format, curves, keyframed face, layers, synthesis, compilation) must go into PyCozmo with
its specification; the library, modulation and editor remain in Cozmonaute.
- Cases: N1, N7 · Priority: P2 · Verification: I
- Feasibility: F ([animations-sons](../feasibility/animations-sounds.md)) · Spec: —

### ANI-17 — Recognizable emotions
People unfamiliar with Cozmo must recognize the emotion in his reactions (animation and sound), at the
protocol's threshold.
- Cases: N3, N4, B1, B2 · Priority: P2 · Verification: M
- Feasibility: M ([animations-sons](../feasibility/animations-sounds.md)) · Spec: [evaluation-protocols](../specs/evaluation-protocols.md#expression-readability-step-4)
