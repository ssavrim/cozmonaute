# Roadmap: a more realistic Cozmo

The current variant prioritises Companion, Teach him, Green Light, Memory, Explore and Studio. The steps below describe physical-validation leads; they do not promise tools available in the application. Discovering his body remains autonomous, for the head and the lift only, under the shared protection.

## Guiding idea

*Gaze and people wiring of 28 November 2026: D1/D2 go through the gaze selector and `ReactiveFace`
in the session, with priority given to clips and sound, protected relays and a `regard` (gaze) status. B6 alternates faces and
lingers on familiar people without changing the greetings. B7 offers a clean show without treads,
waits for a reaction and memorises it. B8 exposes `called_by_name` for the browser task; C4 depends on calm and on
recent taps. Concurrent games and colour changes of the cube in use are refused; the maximum
length of Colour sequence appears in the status. Synthetic tests and a simulator camera scenario added;
visible latency, sound continuity and behavioural thresholds remain to be measured on the robot. D3 stays out of scope.
See the [session contract](specs/gaze-people-session.md).*

*Wiring fixes: slow recognition kept for people, tracking requested by the brain
arbitrated with the gaze relays, small differences reserved for the eyes and camera rest after head/lift
movements. Name calls are renewed, expire and prevent falling back asleep while waiting; the
colours of a gift are restored before a game starts. Regressions covered by the session tests.*

*Cubes addition of 28 November 2026: E1 discovery by type and by robot, E2 persistent colour choice with
a joyful reaction, E3 recognition stream and startle; additional gestures closed without an external report of validated thresholds.
F2 Hide and seek, F3 Wake me and F4 Colour sequence linked to the commands and to the session loop: lights,
reactions, exclusive inputs of the game cube, memorised results, moods and needs, invitations according to the stage.
D4 receives the factual changes of the world model; G3 invalidates the marker after a move and searches for the
charger by looks and protected rotations, without docking. Session tests and simulator
scenarios added. Wiring review: inputs filtered by capability and cube, E4/shake priority, raw recognition stream reserved for the current activity, silent cancellation, colours restored, shared games distinguished from solo ones and bounded relocalisation
after interactions; measurements and validation on the robot are still needed. The shake, absence and
uncertainty thresholds remain provisional; the physical force of a shake is not yet estimated. Details and commands in
[`cubes-games-session.md`](specs/cubes-games-session.md).*

*Addition of 28 November 2026: life, needs and expression wired to the companion. In-place SQLite migration 1/2 → 3;
moods and needs saved together; stages without regression, first events, birthdays, local rhythm,
persistent absence and holidays; autonomous advanced games locked according to the stage, rest and temperament influencing the choices.
Variants with no immediate repetition, bounded modulation of the own sequences, face transitions, anticipation
and result for the cube search and the return to the charger. The `vie` (life) and `besoins` (needs) fields and the care methods
are ready for the interface. Missed birthdays caught up on their date, erasure limit persisted,
finished holidays excluded from absence and hello/curious animations kept. Session tests and a reconnection test on the simulator added; physical validation
and interface still to do. Review follow-up: night sleep without a loop, distinct and bounded return to rest,
tantrums consumed at the actual choice, fatigue accumulated over an hour, finished shared games counted once whatever
their result (solo play satisfies the play need without speeding up growth), upkeep limited to a gentle request, manual
commands independent of the stage. A low play need encourages play without blocking exploration; only
a lack of rest limits activity. Care without an open memory explicitly refused; reunions tested
separately for baby and child. Optional skills for progression as long as their acquisition is not
linked; intentions cancelled on stop, on wheel removal or on disconnection, lift modulated between 32 and 48 mm.
Later reviews: milestones computed from the persistent memory, calendar catch-up bounded by the erasure;
life computations outside the robot lock; migration preceded by a check and a v1/v2 copy, a failure keeping
the original; night sleep also with a full battery; priority of fixed reactions and silence of the kept fallbacks.
Disconnection saves moods and needs before suspending the life writes.*

A realistic character **notices**, **remembers**, **learns** and **reacts according to its history**. Its reactions
depend on states that last and on what it remembers, not only on repetition delays: after several
failures, Cozmo hesitates; after a success, he gladly tries again; after too many requests, he calms down.
Each behaviour follows *stimulus → state update → choice of an action → delay before it can
trigger again*, and the eyes carry the expression.

The work is done in Cozmonaute; whatever becomes stable is then extracted to PyCozmo.

## First goal: a small complete loop

Cozmo **observes** a manipulation, **reacts according to his state**, **memorises** it and **adapts a later
interaction**, including after a restart. Example: a cube is moved out of his sight; Cozmo notices, looks
for it, remembers it, and the next time he no longer reacts the same way. This loop directly tests
the impression of continuity, before the most uncertain manipulation skills.
Specification: [`continuity-loop.md`](specs/continuity-loop.md) (`boucle-continuite` = continuity loop).

## Use cases

What the person experiences with Cozmo, case by case, is described in [`use-cases/`](use-cases/README.md): 69 cases in
fourteen themes, with what already exists, what remains to be done and the step concerned. They are covered by 153
verifiable [requirements](requirements/README.md), whose feasibility is studied in [`feasibility/`](feasibility/README.md)
(summary in the [traceability](requirements/traceability.md): no infeasible requirement, 16 conditional, 34 to
be measured).

| Theme | Examples |
|-------|----------|
| Birth and daily life | first waking like a birth; everyday waking; reunion after an absence |
| People | known face: curious and playful; unknown face: wary and shy, then tamed; getting acquainted |
| Hands and touch | outstretched hand: fear or curiosity; high-five with his lift; stop, come, turn gestures |
| Gaze and attention | the eyes follow a finger on the screen; the head then the body follow; following an object while rolling |
| Cubes | discovering a cube; connecting to it and choosing its colour; startling when it is tapped or shaken |
| Games | cube hide and seek; wake me by shaking the cube; colour sequence |
| Space | exploring without falling; finding himself again after being moved |
| Learning and progress | discovering his body; learning a colour; seeing his progress |
| Memory and assistant | remembering what we did together; querying his memory; making him forget, making him reborn |
| Visible safety | Stop, table edge, battery |
| Expression | alive from the first connection; never the same thing twice; expression according to mood and age; voice without words; smooth transitions; creating your own animations and sounds |
| Sign language | understanding a few LSF signs (French Sign Language); teaching him a sign and his name sign; he notices when he is signed to; fingerspelling (exploratory) |
| Care and needs | resting, playing, being looked after; tantrums; praising him; a temperament that takes shape; absence without guilt; holidays |
| Time passing | age and stages; learning to speak; daily rhythm; birthdays; unlocked games; life journal |

## Decisions taken

1. **Hand gestures and signs**: through Cozmo's camera (no webcam). A small vocabulary of gestures, and a few
   isolated LSF signs, learned with the person who signs and chosen with deaf people; never presented
   as a translation of LSF.
2. **Memory**: local. An LLM assistant may **consult** it (read-only via MCP); Cozmonaute remains the only
   writer, and what it has observed stays distinct from what it infers or from what an assistant interprets.
3. **Character states**: a few states that last and can be explained, introduced early, together with memory.
4. **Learning his tools** (wheels, head, lift, cubes) like a child: safe trials, observation of the effects, progress
   measured against a fixed rule.
5. **Learning by observation**: observe the world first; imitation limited to reproducing a *goal* (end
   state), not a gesture.
6. **Colours**: perception remains complete; what progresses is the colour vocabulary that Cozmo learns to
   use. Deliberately restricting the view (grey first) is only an optional experiment, compared with
   colour perception from the start.
7. **A single protection for all movements**: driving, companion, sequences, animations and learning
   go through the same checks, with priority given to stopping.
8. **Thresholds fixed in advance**: each evaluation has its protocol and its continue-or-abandon thresholds, written before
   the trials.
9. **Scope**: Cozmonaute first, generalisation to PyCozmo afterwards.
10. **Character principles**: no death or loss, no guilt or notifications, no scolding,
    everything reversible, honest, local (see [`use-cases/README.md`](use-cases/README.md#principles) and the ETH requirements).

## What already exists

Verified in the code on 24 November 2026:

- **Companion** (`cozmonaute/brain.py`): a pure supervisor, with repetition delays and variants (in front of a face:
  greet, follow with the eyes or invite to play, never the same twice in a row). It has no durable state: everything is
  reset at each start of companion mode.
- **Perception** (`cozmonaute/perception.py`): a marker observation keeps a ground position (x, y) in the
  odometry frame and orientations, without height. A single cube is tracked (`cube_seen`), forgotten when it moves;
  the camera monitors the cubes every 1.5 s.
- **Cube radio signals**: `ObjectTapped` and `ObjectMoved` are used. `ObjectStoppedMoving`,
  `ObjectUpAxisChanged` and `ObjectAccel` exist in PyCozmo's protocol but are not used; what the
  robot actually sends, and at what rate, is not measured.
- **Local data**: event journal bounded in memory (40 entries), faces recorded locally
  (`~/.local/share/cozmo-console/faces`), game progress (`progress.json`).
- **Movements**: animations are played without wheel movement (`motion=False` by default); each wheel
  command has a 0.6 s lease renewed by the loop that drives.
- **PyCozmo** provides `pycozmo.emotions` (emotions, decay, repetition penalty), `pycozmo.needs`,
  `pycozmo.edges` and behaviour selection; Cozmonaute does not use the emotions or needs yet.

## Workstreams

- **Character states**: four states (trust, desire to play, sociability, calm) that modulate the existing
  choices, persistent and visible. [`character-states.md`](specs/character-states.md)
- **World model**: distinguish observed position, last known position and hypothesis; invalidate what must be
  invalidated when the robot is lifted or its frame changes. [`world-model.md`](specs/world-model.md)
- **Memory**: local SQLite; each fact keeps its source, date, confidence and nature (observation,
  deduction, interpretation); articulation with the journal, the faces and the progress; erasure with a defined
  scope; reading via MCP. [`memoire.md`](specs/memory.md)
- **Shared protection**: a single check for any action that moves the robot, with priority stop and
  interruption on stale observations. [`motion-protection.md`](specs/motion-protection.md)
- **Cubes**: shaken, flipped, dropped, and perhaps lifted, if physical validation shows that these situations can be
  told apart. Stacks: only after a validated 3D position of the cubes, with counter-examples.
- **Gestures**: 5 to 8 static gestures (including the outstretched hand), personalised enrolment, rejection threshold. Specification
  after step 0.
- **Sign language**: 10 to 20 isolated LSF signs learned with the person, signs addressed to Cozmo only,
  framing of the person; alphabet letters as exploratory; with local hand landmarks via OpenCV DNN; body and lips remain to be done
  (see [`feasibility/langue-des-signes.md`](feasibility/sign-language.md) and
  [`feasibility/mediapipe.md`](feasibility/mediapipe.md)).
- **Own animations and sounds**: an expression engine (format, curves, keypoint face, layers,
  variation, voice without words) in PyCozmo, a library of own reactions in Cozmonaute, so as to no longer depend
  on the application's resources; in parallel with steps 1 to 4 (see [`specs/animations-sons.md`](specs/animations-sounds.md)).
- **Gaze**: the eyes of the procedural face follow an object or a finger in the image, then the head and body
  take over; requires a detection on every frame and a measured latency.
- **First waking**: a birth played once per robot, without wheels, followed by the discovery of his body; requires
  a memory filed per robot.
- **Colours**: progressive learning of a vocabulary (a colour recognised, then found again in other
  situations).
- **Discovering his body**: small autonomous trials of head and lift, protected and under budget; physical validation to continue.

## Steps

| # | Step | Verifiable output |
|---|------|-------------------|
| 0 | Measurements: faces, outstretched hand and gestures on the robot's camera; external validation of the cube signals; latencies, rates and throughputs; compute load; accuracy of the poses | measurement report; thresholds of steps 1 to 6 confirmed; gesture go/no-go; list of usable cube signals; uncertainty coefficients |
| 1 | Complete loop v1: character states, minimal memory, world model of the cubes | after a restart, a past experience changes a decision of the companion (scenarios of `continuity-loop.md`) |
| 2 | World model v1 | "I saw it here 2 min ago; it has moved since; I must look for it": no position asserted that was not seen; invalidation on lifting and on frame change |
| 3 | Memory v1 + MCP read tools | the assistant finds an event with its source, date and confidence; erasure verified within its scope; an interpretation is never read back as an observation |
| 4 | Lively reactions: cube signals validated at step 0, known and unknown faces, following gaze (after PyCozmo's "reactive face" mode), first waking, stages, speech, needs, tantrums, temperament, new games; following while rolling after the shared protection | each retained signal triggers its reaction, spurious triggers under the threshold; the eyes follow a finger with a measured delay under 250 ms |
| 5 | Stacks: 3D position of the cubes, then the "on top of" relation | stack of 2 detected; counter-examples (aligned in the image but far apart, cube held above another) rejected at the fixed thresholds |
| 6 | Personalised static gestures; colour vocabulary; a few LSF signs (co-designed with deaf people) | evaluation on a session other than the enrolment, with unknown gestures, ordinary hand movements and several lightings; signs recognised and rejected at the thresholds, at most 1 false reaction per 10 min of conversation between people |
| 9 | Rich episodic memory, assistant reflection (marked as interpretation); extraction to PyCozmo | stable modules moved with their tests |

No step is risk-free: as soon as the wheels move, the shared protection applies. Steps 1 to 4
add little or no new movement; steps 7 and 8 are the riskiest (pose accuracy, cube
drops).

## Colours

The camera can send colour (320×240, about 15 frames per second, chrominance at half horizontal
resolution). Perception uses all the information available; what develops is what Cozmo knows how to
do with it: recognise a colour (cube markers, a shown object), then find it again in other situations
(lighting, distance, another object). The learning state is kept in memory.

A vision restricted by stages (grey, then one colour, then full colour) may remain an **experiment**, provided
it is compared with colour perception from the start: CPU cost and bandwidth, effect on the
markers and on the gestures, and effect on the impression the character leaves.

## What we do not know

Within the limits of what was searched for this project:

- The gesture recognition scores found are measured on people already seen during training; we
  have no figure for a new person, nor for a 320×240 camera. Hence step 0.
- We found no applicable law for decaying the confidence in the position of an object not seen again:
  the world model therefore relies first on events (reported movement, observed absence), and the durations
  will be tuned by measurement.
- The imitation work consulted uses arms (PR2, Sawyer) with prior learning; nothing indicates
  that it transposes to a robot of this class. Imitation is limited to a goal.
- Nothing guarantees the convergence of learning with 15 frames per second and drifting odometry: the
  skills stay narrow and are compared with a fixed rule.
- The throughput and reliability of the cube signals (movement, stop, axis, accelerometer) are not measured, nor is the
  possibility of telling a lifted cube from a slid one.
- A visual reaction in under 300 ms requires changing the camera monitoring of the cubes (1.5 s
  today); a reaction to a radio signal may follow another path.
- The eyes are displayed today with about 0.23 s of delay, because PyCozmo keeps 7 frames in advance so that
  the sound stays smooth; a gaze that follows a finger requires a "reactive face" mode (see
  [`feasibility/latences.md`](feasibility/latencies.md)).
- The studies showing that memory strengthens the relationship mostly concern children or are qualitative
  preprints.

## References

Design leads; they do not validate their transfer to Cozmo.

- [Memory, from humans to AI (review)](https://arxiv.org/html/2504.15965)
- [AI Meets Brain, agent memory](https://arxiv.org/html/2512.23343v1)
- [Memory of foundation agents (review)](https://arxiv.org/pdf/2602.06052)
- [Generative Agents](https://arxiv.org/abs/2304.03442): agents in a simulated world; inspiration for memory and
  reflection.
- [Intrinsic motivation (Oudeyer et al.)](https://adapt.informatik.hu-berlin.de/pub/papers/ims.pdf)
- [Goal babbling](https://arxiv.org/html/1301.4862)
- [Learning by watching (review)](https://arxiv.org/html/2402.07127v3)
- [One-shot imitation](https://arxiv.org/abs/1802.01557): PR2 and Sawyer arms, with prior learning.
- [MediaPipe hand tracking](https://research.google/blog/on-device-real-time-hand-tracking-with-mediapipe/)
- [Object permanence filter](https://arxiv.org/abs/2403.08231)

Wave 3 verification follow-up: world notices limited to recent changes during the awake period, a dedicated delay
for notices and bounded relocalisation without blocking life at rest. Single-cube milestone, fallback to
provisional thresholds if the file is invalid, and memory/mood assertions added to the scenarios of the three games.
