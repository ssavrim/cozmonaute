# Feasibility studies

*One study per technical risk. Each requirement in [`../requirements/`](../requirements/README.md) links to the study that
supports its verdict; when a study concludes that a use case does not work as written, the case and its requirements are reworded
(see [traceability](../requirements/traceability.md)). Catalogue updated on 2 December 2026.*

## Verdicts

| Verdict | Meaning |
|---------|---------|
| **F** — feasible | known techniques, or already present in Cozmonaute or PyCozmo; the risk is effort, not possibility |
| **C** — conditional | feasible if a named condition is met (change to PyCozmo, tuning, hardware) |
| **M** — measurement needed | depends on an unknown figure; decided by step 0 or a named measurement, with a threshold for proceeding |
| **N** — not feasible as written | the case or requirement has been reworded; the study explains why |

Each study distinguishes what is **verified** (in the code, the PyCozmo audit or on the robot), what comes from
**public sources**, and what is an **assumption**.

## Studies

| Study | Question |
|-------|----------|
| [`robot-capabilities.md`](robot-capabilities.md) | What can the robot actually perceive and do? |
| [`latencies.md`](latencies.md) | How long is it from an event to a visible reaction? |
| [`vision.md`](vision.md) | Faces, hands, gestures, objects, colours: what can this camera recognise? |
| [`mediapipe.md`](mediapipe.md) | Can MediaPipe support an outstretched hand, gestures and signs in Cozmonaute? |
| [`sign-language.md`](sign-language.md) | A few French Sign Language signs: what can we recognise, and how can we do it with deaf people? |
| [`regard.md`](gaze.md) | Can the eyes follow a finger convincingly? |
| [`animations-sons.md`](animations-sounds.md) | Can we create our own smooth, realistic animations and sounds without the app's assets? |
| [`cubes.md`](cubes.md) | What can we infer from cube signals, and can we manipulate them to the point of stacking them? |
| [`monde.md`](world.md) | How can we know where objects are without seeing them, and with what confidence? |
| [`personnage.md`](character.md) | Moods, temperament, needs, whims, growth: which models, which pitfalls? |
| [`voice.md`](voice.md) | Babbling, learning to speak, hearing his name, without a microphone on the robot? |
| [`memory-assistant.md`](memory-assistant.md) | Local memory that an assistant can consult, without leaks? |
| [`voyager.md`](voyager.md) | How can we adapt Voyager to learn, qualify and reuse skills in Studio and Companion? |
| [`privacy.md`](privacy.md) | Faces, voices, photos: what can we keep, and under what conditions? |
| [`multi-robots.md`](multi-robots.md) | Can two Cozmo robots meet? |
