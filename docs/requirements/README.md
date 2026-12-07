# Requirements

*What Cozmonaute must do to cover the [use cases](../use-cases/README.md), in a verifiable form.
One use case may be covered by several requirements, and one requirement may serve several use cases. Nothing is
implemented beyond what is marked "already exists". Status as of 24 November 2026.*

## Requirement format

```
### PERS-03 — Short title
Statement: "Cozmonaute must …", one verifiable thing.
- Cases: … · Priority: … · Verification: … · Feasibility: … · Spec: …
```

| Field | Values |
|-------|--------|
| Priority | **P1** essential (safety, continuity loop, principles) · **P2** important · **P3** desirable or exploratory |
| Verification | **T** off-robot test (traces, simulated robot) · **R** trial on the robot · **M** measurement according to [`evaluation-protocols.md`](../specs/evaluation-protocols.md) · **I** review or inspection |
| Feasibility | **F**, **C**, **M**, **N** (see [`../feasibility/README.md`](../feasibility/README.md)), with the study supporting the verdict |

## Domains

| File | Prefix | Contents |
|------|--------|----------|
| [`safety.md`](safety.md) | SEC | shared safety layer, stop, edges, battery |
| [`perception.md`](perception.md) | PER | faces, hands, gestures, objects, colors, cube signals, listening for his name |
| [`regard.md`](gaze.md) | REG | following with eyes, head and body; attention |
| [`animation-sound.md`](animation-sound.md) | ANI | custom animations and sounds: format, curves, layers, variation, wordless voice |
| [`personnage.md`](character.md) | PERS | moods, temperament, needs, whims, praise, habituation |
| [`life-cycle.md`](life-cycle.md) | VIE | birth, age and stages, speech, rhythm, anniversaries, absence, vacation |
| [`interactions.md`](interactions.md) | INT | people, hands, touch, gifts, name, another Cozmo |
| [`cubes.md`](cubes.md) | CUB | reactions, lights, manipulation and physical skills |
| [`games.md`](games.md) | JEU | existing and new games |
| [`monde.md`](world.md) | MON | observed, known and moved objects; reference frame |
| [`memoire.md`](memory.md) | MEM | memory per robot, life journal, assistant, erasure |
| [`interface.md`](interface.md) | IHM | state display, explanations, settings, progress |
| [`ethics-privacy.md`](ethics-privacy.md) | ETH | principles, personal data |
| [`performance.md`](performance.md) | NF | latency, computation, offline operation, regression prevention |

[Traceability](traceability.md) links each use case to its requirements and summarizes the verdicts.
