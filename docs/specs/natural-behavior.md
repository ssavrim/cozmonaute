# Cozmonaute — Natural, environment-driven behavior: specification

*Proposal, 2026-12-10. Nothing in this document is implemented by writing it.
Repository state read on 2026-12-10 at `d1e72ae`. Web facts are dated
2026-12-10 and must be re-checked before implementation, especially the
OpenRouter free catalogue, which rotates quickly.*

*Status, 2026-12-20: the contextual bandit over goals and the curiosity of phase 1 were
implemented, then removed with the legacy companion cascade (see the [single-engine companion](single-engine-companion.md)).
What they had learned is erased when the memory opens.*

## 1. Verdict

Cozmo should not become "an LLM driving a robot". It should become a
**layered embodied agent** in which:

1. deterministic reflexes and the existing `MotionGate` own safety and every
   motor command;
2. the existing companion brain, needs, moods, gaze, reactions and
   exploration keep owning moment-to-moment life;
3. a small, slow, optional LLM acts as an **intention proposer and
   interpreter**: it reads a compact, structured summary of the world,
   proposes one goal from a closed repertoire, explains itself in one short
   sentence, and receives the observed outcome before proposing anything
   else;
4. learning is mostly **local, statistical and inspectable**: body
   calibration that already exists, contextual bandits over behaviors,
   novelty/prediction-error curiosity over a symbolic world state, and
   episodic memory with provenance. No deep RL, no learned video world
   model, no free-form generated code.

The naturalness the user wants — reacting to the environment, trying its
senses, learning from attempts — comes primarily from **closing loops that
already exist** (perception → state → choice → outcome → memory → changed
later choice), not from model size. The LLM adds variety, interpretation
and goal composition at the slowest timescale. If the LLM is absent, slow,
rate-limited or wrong, Cozmo must remain exactly as alive as today.

One-sentence architecture: **the LLM decides *why* and *what to try next*;
the classical controller decides *whether it is possible now*; the reflexes
decide *when to stop immediately*.**

## 2. Current state, anchored in the code

Verified by reading the local clone on 2026-12-10. This proposal extends
these modules; it does not replace them.

### 2.1 What already exists

| Capability | Where | What it already does |
|---|---|---|
| Companion supervisor | `cozmonaute/brain.py:48` (`Observation`), `brain.py:166` (`CompanionBrain`), `brain.py:786` (`step`) | Pure decisions from a rich observation struct (body, cliff, faces, cubes, battery, moods, needs, stage, gestures, world changes) returning bounded action tuples (`react`, `explore`, `play_cube`, `look_for_cube`, `recharge`, …). No I/O; `RobotSession` owns execution. |
| Shared motion protection | `cozmonaute/protection.py:133` (`MotionGate`), `protection.py:457` (`request`), `protection.py:639` (`stop`); contract in `docs/specs/motion-protection.md` | Every wheel/head/lift/clip command goes through one gate with origin priorities (`arret` 0 … `apprentissage` 5), leases renewed at least every 0.6 s, checks for Stop latch, link/state freshness, pickup/falling/overturn, cliff, known edges, battery, observation freshness (1.5 s for perception-guided motion) and learning budget. Stop is absolute, Resume is explicit and user-only. Historical controllers still carry documented migration deviations from the strict profile (`docs/specs/motion-protection.md`); planner-generated goals must meet the strict profile, not the deviations. |
| Body learning | `cozmonaute/body_learning.py:142` (`BodyLearner`), `body_learning.py:157` (`plan`), `body_learning.py:273` (`LearningSession`) | Autonomous head/lift trials, then bounded forward wheel trials on known floor only; affine gain/offset model per actuator with prequential prediction error; session budget 20 trials / 10 min; every accepted trial consumes budget, even on failure. This is already "learning by trying its senses", in miniature. |
| Needs and temperament | `cozmonaute/needs.py:268` (`Besoins`) | Rest/play/care needs with decay, whims, praise, activity preferences, confidence, traits. Pure, serializable, persisted via memory states. |
| Moods | `cozmonaute/moods.py:73` (`Humeurs`) | Confidence, wish to play, sociability, calm; event-driven with decay graphs and repetition penalties; each mood can explain its cause. The brain only reads values. |
| Life stages | `cozmonaute/life.py:407` (`determine_stage`), `life.py:588` (unlocked activities) | Age/experience stages gating activities and games; day phases, absence and holidays handling. |
| Perception | `cozmonaute/perception.py:35` (`Sighting`), `perception.py:59` (`sightings`) | Charger/cube marker detections turned into odometry-frame poses with calibrated geometry (320×240 camera). Face, hand, gesture and colour perception live in their own modules. |
| Cube world model | `cozmonaute/world_model.py:94` (`CubeWorld`) | Observed vs last-known vs displaced cube places, radio movement/stopped/up-axis facts, frame loss and relocalisation, charger-relative memory surviving restart, uncertainty growing with driven distance. Nothing decays silently; absence must be observed. |
| Edge memory | `cozmonaute/edges.py:40` (`TableMemory`), `edges.py:136` (`CliffRetreat`) | Known edges, clear-ahead and backup-room queries, reflex retreat. Learning wheel trials require previously travelled floor and 150 mm clearance. |
| Exploration | `cozmonaute/explore.py:43` (`ExploreRun`) | Pure wander decisions: look-around turns, short drives, pauses with head scans, cliff/stall reflexes, anchor range limit, escape budget. |
| Gaze | `cozmonaute/gaze_decisions.py:200` (`select_target`), `gaze_decisions.py:415` (`step`) | Target selection with familiarity/dwell scoring, motion blobs, smooth gaze, eyes→head→body handoff. Explicitly requires session protections before execution. |
| Reactions | `cozmonaute/reactions.py:18` (`Reaction`), `reactions.py:222` (`choose`) | Situation → animation trigger variants or local fallbacks, mood/stage/trait-aware choice, tap/touch detection. |
| Local memory | `cozmonaute/memory.py:157` (`Memoire`), `memory.py:387` (`record`), `memory.py:441` (`set_fact`), `memory.py:487` (`episodic`) | One SQLite file per robot serial; closed event-type list with importance; facts carry nature (`observation`/`deduction`/`interpretation`), source, confidence, evidence and expiry; an interpretation can never replace an observation; assistant facts are forced to `interpretation`. Episodes and daily reflection in `cozmonaute/episodes.py:252` and `episodes.py:413`. |
| LLM sequence planning | `cozmonaute/llm.py:83` (`parse_plan`), `llm.py:98` (`SequencePlanner`), `llm.py:228` (`_api`) | Already the right shape: natural-language request → JSON program in a closed operation set (drive pulses ≤500 ms at ≤50 mm/s, head, lift, wait, search/wait face, speech, face, sound, lights, wait tap, bounded repeat), validated locally before anything reaches the robot; OpenAI- or Anthropic-compatible HTTP API, or local Claude/Codex CLI with a restricted environment; 90 s timeout, 64 KiB reply cap, no redirects, cancellation, Stop also cancels analysis. |
| Simulator | `cozmonaute/simulator/simulator.py` (RobotState ≈30 Hz, camera 15 fps), `simulator/world.py`, `simulator/scenario.py` | A simulated Cozmo speaking the real protocol: table, charger, cubes, cliff sensor, IMU, contacts, command log. Automated verification belongs here and on fakes. |
| Evaluation discipline | `docs/specs/evaluation-protocols.md`, `docs/ROADMAP-REALISM.md`, `docs/specs/continuity-loop.md` | Thresholds frozen before trials; offline vs on-robot results distinguished; the continuity loop (observe → react by state → remember → later decision changes, even after restart) is already the project's definition of "realistic". |

### 2.2 What is missing

Read against the request ("more natural, acts according to its
environment, evolves in it, learns by trying its senses"):

1. **No closed outcome loop for autonomous choices.** The brain chooses,
   the session executes, moods/needs update — but there is no uniform
   record of *intention → predicted effect → observed effect → success/
   failure* that later choices consult. Body learning has this loop for
   actuators (`body_learning.py:185` `observe`, prequential error at
   `body_learning.py:209`); behavior choice does not.
2. **No curiosity drive.** Exploration is a timed wander with reflexes
   (`explore.py`); nothing scores *what is new or surprising here* —
   an unvisited zone, a cube whose place is uncertain, a face not yet
   known, an action whose outcome is unpredictable.
3. **No slow deliberative layer.** The LLM exists only as a one-shot
   sequence translator for explicit user requests (`llm.py:257` `run`).
   Nothing lets Cozmo itself, occasionally and within budget, interpret
   its situation ("the cube keeps being taken; maybe watch it") and pick
   a goal. Equally, nothing should let it do so continuously.
4. **Perception is not yet summarized as an agent state.** `Observation`
   (`brain.py:48`) is rich but instantaneous and internal. There is no
   compact, versioned, privacy-filtered *world brief* that a planner
   (LLM or bandit) can consume, with freshness and confidence per field.
5. **Preferences are hand-weighted, not learned from outcomes.**
   `needs.py` activity preferences and praise exist; there is no
   contextual statistics layer ("pushing the cube delights when someone
   watches; exploring alone near the edge ends in retreats").
6. **"Natural" is not yet measured as such.** Evaluation protocols cover
   latency, gestures, world model, memory and continuity scenarios, but
   there is no combined protocol for perceived aliveness/coherence over
   repeated sessions.

### 2.3 Non-negotiable constraints inherited from the project

From `AGENTS.md` and `docs/specs/motion-protection.md`; this spec treats
them as axioms, not options:

- Shared motion protection for every motor path; Stop priority; explicit
  user Resume after Stop; 600 ms wheel-command timeout/lease.
- Automated verification on fakes/simulator; physical trials supervised,
  following `docs/protocols/`.
- Explicit consent, local storage and erasure for personal learnings;
  observations, deductions and interpretations kept distinguishable.
- Memory MCP server read-only, never connected to the robot.
- Secrets and original resources out of Git.
- Known PyCozmo audit context (2026-12-08): cliff reaction can be lost or
  delayed in the fork's `Brain`, motor stop is not prioritized when the
  UDP window is full, stale state fails open. Cozmonaute's gate compensates
  at the application level; **nothing in this spec may route around it**,
  and the LLM must never sit in the safety loop or command motors directly.

## 3. Principles

1. **Safety is not a behavior.** Reflexes and the gate preempt everything,
   including a running LLM-proposed goal, without asking the planner.
2. **Life never waits for the network.** While any model call is in flight,
   gaze, micro-expression, reactions and surveillance continue locally.
   A frozen robot waiting for tokens is the opposite of natural.
3. **Closed repertoire, open composition.** The planner chooses and orders
   existing, tested skills; it invents no motor primitive, no code, no
   parameter outside validated bounds.
4. **Affordance before eloquence.** A goal is executable only if a
   deterministic feasibility check (visibility, distance, floor, battery,
   freshness, budget) passes *now*. A fluent but impossible intention is
   refused locally and the refusal is reported back as an outcome.
5. **Every attempt teaches something recorded.** Intention, prediction,
   outcome and surprise are journaled in structured form; later choices
   must be able to cite them ("my cube was taken three times this week").
6. **Curiosity is budgeted and habituating.** Novelty attracts, repetition
   dulls, danger and annoyance repel; curiosity never overrides Stop,
   edges, battery, calm or consent.
7. **Memory with provenance.** Observed, reported, inferred and preferred
   are different natures forever; a model summary never becomes a fact.
8. **Local first, cloud optional.** The full behavior stack runs offline.
   A cloud model is an enhancement with a quota, a timeout and a privacy
   filter — never a dependency for aliveness or safety.
9. **Explainability in the journal.** Every autonomous choice records its
   layer, its reason and its evidence, in the user's language, as the
   brain and moods already do.

## 4. Proposed architecture

### 4.1 Layers and frequencies

Subsumption-style priorities, implemented and journaled as explicit
arbitration (the existing brain already approximates this; the spec names
the layers so new pieces slot in without a rewrite).

| Layer | Role | Rate / trigger | Technology | Existing anchor |
|---|---|---|---|---|
| L0 Safety | Stop latch, cliff, pickup, falling, overturn, stale state, lease expiry | Every robot state (≈30 Hz) + 50 ms gate monitor | Deterministic rules | `protection.py`, `edges.py` |
| L1 Body | Wheels, head, lift, clips, gaze, face | Command leases ≤0.6 s; gaze per camera frame | Classical controllers | `gaze_decisions.py`, `reactions.py`, gate adapters in `robot.py` |
| L2 Behavior | Arbitrate react / search / explore / play / recharge / sleep | Brain tick (session loop) | `CompanionBrain.step` over `Observation` | `brain.py:786` |
| L3 Perception state | Faces, cubes, charger, hands, colours, motion → world brief with freshness/confidence | Event-driven; cube watch ≈1.5 s today | Existing detectors + `CubeWorld` | `perception.py`, `world_model.py` |
| L4 Curiosity & preference | Score candidate goals by novelty, predicted success, learned preference, cost | On goal completion, idleness, or salient event | Contextual bandit + novelty counts + prediction error | New, small, pure module |
| L5 Deliberation | Interpret situation, propose one goal + rationale, replan on outcome | Event-driven, quota-limited, never blocking | Small LLM (OpenRouter free or local) behind a strict contract | Extends `llm.py` pattern |
| L6 Memory & reflection | Episodes, facts, preferences, periodic summaries | Write on event; reflect while charging/idle | SQLite + existing episodic views | `memory.py`, `episodes.py` |

Priority order at any tick: L0 > immediate interaction (touch, shake,
close face, cube manipulated) > user command > current L5 goal while still
feasible > L4 curious exploration > idle expression/rest. A higher layer
preempting a goal produces an outcome record (`interrupted_by`), which L5
receives before any new proposal — the "inner monologue" feedback loop,
with structured outcomes instead of free text.

### 4.2 The world brief (L3 output)

One versioned, JSON-serializable snapshot, built locally, consumed by L4
and L5. It is a *summary*, never raw video, audio or face images.

```json
{
  "version": 1,
  "at": "2026-12-10T20:14:03+01:00",
  "body": {"posture": "upright", "on_charger": false, "battery": "ok",
           "cliff": false, "picked_up": false, "state_age_ms": 40},
  "place": {"frame": "valid", "known_floor": true,
            "charger": "known, 320 mm behind-left"},
  "cubes": [{"id": 1, "state": "observed", "distance_mm": 210,
             "bearing_deg": -15, "seen_ago_s": 2, "moved_since_seen": false}],
  "people": [{"known": true, "visits": 12, "distance": "near"}],
  "self": {"stage": "child", "moods": {"calm": 0.2, "play": 0.6},
           "needs": {"rest": 0.7, "play": 0.4},
           "last_goal": "watch_cube", "last_outcome": "interrupted_by_touch"},
  "recent": ["cube 1 moved out of sight (3rd time this week)",
             "greeted a known person 4 min ago"],
  "affordances": ["look_at_cube_1", "approach_cube_1", "explore_left",
                  "invite_play", "rest"]
}
```

Rules: every field carries or implies freshness; stale fields are omitted
or marked, never silently presented as current (the world-model spec's
rule). Names are included only if the user enabled name sharing (the
memory already has this switch, `memory.py:96`); otherwise people are
"known/unknown, N visits". No image leaves the machine in the default
configuration (see §7).

#### World brief (Phase 0, implemented)

[world_brief.py](../../cozmonaute/world_brief.py) implements
`build_world_brief(observation, cube_world=None, *, moods=None, needs=None,
outcomes=(), include_names=False)`. This pure builder has no session,
deliberation, model or motion integration. It computes no affordances.
The example above remains a proposal.

Version 1 uses a scalar `version` and wraps every fact as
`{value, freshness, age_s, confidence}`. Current snapshots have age zero.
Confidence bands are 1.0 for direct current facts, 0.7 for derived, recent
or historical facts, 0.4 for stale evidence and 0.0 for unknowns (null age
and value, except the explicit cube state `unknown`). Ages use only
`Observation.now` or supplied elapsed seconds. Clamp to 0–31,536,000 s
and round to the nearest second through 60 s, ten seconds through 600 s,
then minute. Counts truncate to
0–9999. No absolute times, images, narrative text or raw memory enter the brief.

- `body` reports current `link_ok` and `camera_ok`. Without a link,
  `posture` (upright, upside_down, on_back, on_face, on_left, on_right),
  `on_charger`, `charging`, `cliff`, `picked_up`, `falling` and `battery`
  are unknown. Off charger, filtered voltage (raw if absent) gives
  critical below 3.6 V, low below 3.7 V and ok otherwise. On charger,
  use `charging` alone and leave the band unknown.
- With a confirmed link, `place.frame` combines both sources, prioritizing
  relocalising over lost over valid. `charger_known` comes from the observation.
  Both fields are unknown without a confirmed link. Only `body.cliff` reports
  cliff evidence. A negative reading cannot establish distance to an edge.
- `cubes` is empty for an unavailable world (unknown coverage), otherwise
  IDs 1–3 in order. `state.age_s` gives sighting age. A valid, undisplaced
  camera sighting under 3 s old remains `observed` with `distance_mm` even
  if the camera or link subsequently drops. It is recent (0.7), never
  current. A lost or relocalising frame precludes observed status.
  Known and displaced sightings are recent (0.7) through 60 s inclusive
  and stale (0.4) thereafter, using elapsed time before rounding.
  Unseen cubes and future sightings (clock mismatch) have unknown state,
  null age and distance, and no movement or uncertainty estimate.
  `moved_since_seen` retains displacement evidence after frame loss.
  Omit `uncertainty_mm` when the cube's position in the frame is invalid
  (`cube.valid` is false). Distances and `uncertainty_mm`
  from `CubeWorld.uncertainty_mm` round to 10 mm up to 100,000 mm.
  `connected` requires a link. Radio `at_rest` and `up_axis` are historical
  with unknown age, independent of sighting validity.
- `people.known_people` is a current local memory count (derived, 0.7)
  even without a camera. Without camera evidence, `face_present`,
  `face_close`, `faces` and the `people` list are unknown. Otherwise scan
  at most 16 entries for up to four recognized people in input order
  (`known`, `visits`, plus at most 32 characters of `name` only with
  explicit opt-in). Skip malformed entries without using a result slot.
- `self` retains native `stage` (bebe/enfant/adulte) and `day_phase`
  (matin/journee/soiree/nuit). Supplied `moods` and `needs` replace
  observation defaults. Only present MOODS/NEEDS keys survive, clamped
  to [−1,1]/[0,1] respectively and rounded to two decimals. Invalid
  numbers become unknown. The builder mirrors `humeurs.MOODS` locally to
  avoid loading PyCozmo and imports `besoins.NEEDS` directly.
- `outcomes` scans at most 50 newest-first rows for up to five valid
  [goal outcomes](memory.md#companion-goal-outcomes)
  (bare payload or row with `donnees`). Each requires a goal. Goal,
  reaction, predicted, observed, status and cause must match
  `[a-z0-9_]{1,32}`. Status additionally requires
  success/interrupted/failed. Malformed tokens become unknown fields.
  Duration in `duration_s` rounds to tenths
  within 0–86400. Context shares one historical wrapper across all flags.
  Context flags inherit the wrapper’s freshness, age and confidence. Its
  `value` keeps boolean face, cube_seen_recently, cliff,
  on_charger and charger_known plus the cube_taken count. Valid evidence,
  including top-level `last_goal` and `last_outcome` (status), is historical
  with null age unless the payload gives `age_s` or `ended_ago_s`.

`canonical_json` sorts keys, uses compact separators and ASCII escapes.
`brief_key` is its UTF-8 SHA-256 hex digest. To stay within **8192 bytes**,
drop older outcomes oldest first, then trailing people (unknown list if
fully removed), then newest context, duration, reaction, predicted,
observed and cause. Finally omit cube up_axis, at_rest, uncertainty_mm,
moved_since_seen and connected in that order, highest ID first per field.
If necessary, remove the remaining outcome and raise `RuntimeError` if
the brief still exceeds the limit. Omissions imply no evidence. The newest
goal and status survive in `last_goal` and `last_outcome`.

### 4.3 Bounded action contract (L5 → L2)

The planner returns exactly one intention object; anything else is
rejected whole, as `parse_plan` already rejects invalid programs.

```json
{
  "goal": "watch_cube",
  "target": {"cube": 1},
  "why": "It was taken three times this week; I want to keep an eye on it.",
  "expect": "cube stays in view for a while",
  "valid_for_s": 120
}
```

- `goal` ∈ closed enum mapped to existing brain/session skills:
  `look_around`, `look_at_cube`, `approach_cube`, `play_cube`,
  `watch_cube`, `search_cube`, `greet_person`, `invite_play`,
  `explore`, `return_charger`, `rest`, `body_trial` (head/lift only,
  through the existing learning budget), `express` (a named reaction),
  `do_nothing`.
- `target` fields are typed and range-checked (cube 1–3, direction enum,
  duration caps). No speeds, no distances, no angles from the model:
  parameters belong to the skill and the gate.
- `why` ≤ 140 chars, shown in the journal; it is an interpretation,
  stored as such, never as an observation.
- `expect` is the prediction scored against the outcome; it feeds
  curiosity (§4.5) and the journal, not control.
- `valid_for_s` ≤ 300; an expired or preempted goal is dropped, not
  resumed blindly. Re-proposal requires a fresh brief.
- Execution path is unchanged: brain/session skill → `MotionGate` origin
  `compagnon` (or `apprentissage` for body trials, `sequence` for
  user-requested programs). The planner gets no new origin and no
  priority above the companion.

This is SayCan's split, with affordances computed deterministically:
`score = planner relevance × feasibility × safety × freshness`, where
only the first factor comes from the model. In practice the model proposes
one goal (or a ranked short list); L4/L2 dispose.

### 4.4 Exact role of the LLM

The LLM is used for three things, and only three:

1. **Goal proposal** (§4.3) on salient events or idleness, within quota.
2. **Interpretation/reflection**: while charging or idle, turn recent
   episodes into candidate preference statements ("seems to enjoy cube
   games when someone watches"), stored as `interpretation` facts with
   evidence event IDs, exactly as `memory.py:441` already enforces.
3. **Wording**: short journal explanations and, if speech is enabled,
   occasional phrases within existing length/voice limits.

It is never used for: reflexes, motor parameters, safety judgments, face
or person identification, deciding consent, rewriting its own rules or
identity, or free-form code. Vision input is off by default; if ever
enabled, it is a single downscaled frame on explicit user action, under
the privacy rules of §7 — the world brief is the normal input, because
local detectors already extract what the skills can act on.

### 4.5 Curiosity and learning by trying (L4)

Three small, inspectable mechanisms, in order of value:

1. **Outcome journal + contextual bandit over goals.** Context = coarse
   symbolic state (cube visible?, person present/known?, battery band,
   calm band, zone/edge proximity, day phase). Arms = the goal enum.
   Reward = observed outcome, defined in advance: human interaction
   (touch, praise, game joined) and physical success positive; retreat,
   cliff stop, failure, repetition and signs of annoyance (calm dropping,
   person leaving) negative. UCB or Thompson sampling; counts persisted
   in memory states; every choice journaled with its scores. This learns
   *when* each behavior is worthwhile here, with this person, on this
   table — the personalization a generic model cannot provide.
2. **Novelty over symbolic states.** Hash the coarse state (zone, cubes
   visible, person present, last event class); visit counts decay;
   rarely-seen states earn a bounded bonus in exploration heading/goal
   choice. Habituation is mandatory: the same novelty cannot attract
   twice in a row, and uncontrollable variation (television, passers-by)
   is excluded by using symbolic state, not pixels — the standard
   "noisy TV" guard.
3. **Prediction error over its own actions.** Extend the body learner's
   prequential idea from actuators to skills: before acting, record a
   simple prediction (cube will stay in view; approach will end within
   reach; lift trial will move the cube marker by ≈X px); after acting,
   score the error. Persistent surprise marks a skill/context as worth
   practising (within budget) or as unreliable (affordance down-weighted).
   This is curiosity-driven exploration reduced to what a tabletop robot
   can measure honestly.

Body discovery continues as-is (`body_learning.py`), with two extensions
proposed: cube-interaction trials (lift height vs cube displacement,
measured by camera in a fixed frame — `CubeObservation` at
`body_learning.py:253` already anticipates this) and head-scan trials
(which scan pattern finds a moved cube fastest). Both stay inside the
existing learning session budget and gate origin; wheel trials remain
known-floor-only.

What is explicitly **not** proposed: deep RL, learned latent world
models, end-to-end vision-to-motor policies. Data is scarce, the home is
non-stationary, and none of it is inspectable enough for this project's
safety and honesty rules. A tabular/geometric world model (edges, cube
places, transition success rates) is the right scale.

### 4.6 Memory and reflection (L6)

Keep the current store and natures. Additions:

- **Outcome records** as first-class events (new closed event types, e.g.
  `objectif_tente`, `objectif_reussi`, `objectif_echoue`,
  `objectif_interrompu`) with goal, context hash, prediction and result —
  the raw material for bandit, curiosity and reflection, and for the
  continuity scenarios.
- **Retrieval for the brief**: recency × importance × relevance over
  structured fields (person, cube, goal, outcome), capped at a few lines.
  The Generative Agents triplet, without free-text memory streams.
- **Reflection while charging**: at most a few candidate interpretations
  per day, each citing evidence IDs, expiring if unconfirmed, erasable
  with the existing scopes. Reflection never edits needs, moods, traits
  or safety parameters directly; at most it proposes, and deterministic
  code disposes within existing bounds.
- **Erasure completeness**: bandit counts, novelty counts and outcome
  records are personal learnings; they live under the same consent,
  local-storage and erasure rules as hand templates and colour vocabulary,
  and the memory MCP remains read-only over all of it.

## 5. Model choice: OpenRouter free, with local/offline fallback

Facts below were read on official OpenRouter pages on **2026-12-10**;
the free catalogue changes frequently and every ID must be re-verified
before implementation. No API key was requested or used for this spec.

### 5.1 What the free tier actually is

- Rate limits: **20 requests/minute** always; **50 requests/day** if the
  account has bought fewer than 10 credits in its lifetime, **1,000/day**
  from 10 credits bought. Failed attempts count toward the daily cap.
  Counter resets at midnight UTC and is readable via `GET /api/v1/key`.
  A negative balance returns 402 even for free models. OpenRouter's own
  FAQ says free models are generally not suited to production.
  (https://openrouter.ai/docs/api_reference/limits,
  https://openrouter.ai/docs/faq)
- Consequence: 50/day is a demo. Even 1,000/day forbids per-frame or
  per-phrase calls. Budget deliberation like a scarce sense: salient
  events and idleness only, with a local daily counter, caching of
  identical briefs, and silence as the default. A one-time 10-credit
  purchase is a user decision (§10), not an implementation detail.
- API: OpenAI-compatible `/chat/completions` at
  `https://openrouter.ai/api/v1`; streaming; images by URL/base64.
  Structured outputs (`response_format` JSON-schema, strict) and tool
  calling exist **per model/endpoint**, and unsupported parameters can be
  silently ignored unless `provider.require_parameters: true` is set —
  set it whenever the contract of §4.3 is required.
  (https://openrouter.ai/docs/guides/routing/provider-selection)
- Fallbacks: `models: [...]` is tried in order on error/rate-limit/
  downtime; billing follows the model that actually served. To stay
  free, list only `:free` IDs. Provider routing supports
  `allow_fallbacks`, `data_collection`, `zdr`, `sort`,
  `preferred_max_latency`, `max_price`.
  (https://openrouter.ai/docs/guides/routing/model-fallbacks)
- The `openrouter/free` router picks a random free model matching the
  requested capabilities. Useful for prototyping; **not** recommended
  here, because behavior must be reproducible and attributable.
  (https://openrouter.ai/docs/guides/routing/routers/free-router)

### 5.2 Candidate free models (read 2026-12-10)

| Model ID | Size | Context | Vision | Tools | Strict JSON-schema | P50 latency (best provider, page value) |
|---|---|---|---|---|---|---|
| `meta/muse-ember-1.1:free` | lightweight, undisclosed | 1,048,576 | yes | yes | **yes** | 2.47 s |
| `google/gemma-4-26b-a4b-it:free` | 25.2B total, 3.8B active (MoE) | 262,144 | yes | yes | no (JSON mode, unenforced) | 1.08 s |
| `google/gemma-4-31b-it:free` | 30.7B dense | 262,144 | yes | yes | no | 1.61 s |
| `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` | 30B, 3B active | 256,000 | yes (+audio) | yes | no | 0.52 s |
| `nvidia/nemotron-3.5-lightning:free` | 30B, 3B active, text only | 1,000,000 | no | yes | no on free endpoint | — |

Sources: the model pages under https://openrouter.ai/ (e.g.
https://openrouter.ai/meta/muse-ember-1.1:free,
https://openrouter.ai/google/gemma-4-26b-a4b-it:free,
https://openrouter.ai/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free)
and https://openrouter.ai/collections/free-models. Latencies are
best-provider medians, not bounds; the free router documentation warns
of higher latency at peak times. There is no free-tier SLA.

Reading for this project: if strict JSON-schema enforcement is wanted,
only the first row offered it among models checked; with the others,
local validation/repair is mandatory — which this spec requires anyway
(§4.3). Latency of 0.5–2.5 s at P50 confirms the placement: deliberation
on events, never in a control loop, with local life continuing meanwhile.

**Privacy warning that decides the shortlist** (§7): the free NVIDIA
endpoint's page explicitly warns not to send confidential or personal
data "such as voices or faces of people", with logging for safety and
product improvement. That is incompatible with camera/microphone content
from a home. Any shortlist must be filtered by data policy first,
capability second.

### 5.3 Integration shape

Reuse `llm.py`'s existing API path: it already speaks OpenAI-compatible
HTTP with a configured base URL, model and key, bounded reply size, no
redirects and cancellation. OpenRouter is then a configuration
(`base_url = https://openrouter.ai/api/v1`, model = a `:free` ID), plus:

- request extras: `models` fallback list (free IDs only),
  `provider: {require_parameters: true, data_collection: "deny",
  sort: "latency"}` and a short timeout (proposed 8 s for deliberation,
  vs 90 s for user sequence planning) with at most one retry, counted
  against the local quota;
- a local quota ledger (per day, persisted, shown in the interface)
  that stops deliberation before the provider cap, reserving calls for
  user-initiated requests;
- strict local validation of the intention object; invalid output =
  no goal, journaled, counted as a model failure for the bandit of
  providers/models if several are configured;
- key storage exactly as today (local config, out of Git), never in the
  brief, the journal or memory.

### 5.4 Local / offline fallback

Three tiers, in order of preference at runtime:

1. **No model at all** — the default and the guarantee: brain + bandit +
   curiosity. This tier must pass every evaluation scenario alone; the
   LLM is measured as an improvement over it, never as a crutch.
2. **Local small model** (e.g. via an OpenAI-compatible local server such
   as Ollama, as the open-source `cozmo-companion` project does with
   PyCozmo): same contract, same validation, no quota, no data leaves
   the home; latency and quality depend on the user's machine and must
   be measured, not assumed.
3. **OpenRouter free** — best quality per euro (zero), worst guarantees
   (quota, rotation, provider data policies). Opt-in, quota-ledgered,
   privacy-filtered.

Switching tiers changes only who proposes intentions; layers L0–L4 and
L6 are identical. That is the test that the architecture is sound.

## 6. Safety and guardrails

- The planner has **no motor path**. Its output is data; execution goes
  through existing skills and `MotionGate` origins with existing limits
  (`compagnon` 100 mm/s, 30 s; `apprentissage` 40 mm/s, 100 mm/90°, 3 s,
  known floor, 150 mm clearance, 20 trials/10 min). No new origin, no
  priority above companion, no exception for "the model asked nicely".
- Stop cancels deliberation in flight (existing rule for LLM analysis)
  and drops any pending goal; Resume remains user-only; a goal proposed
  before Stop is never executed after Resume without a fresh brief.
- Freshness: a goal is checked against the brief it was proposed from;
  if the world changed materially (picked up, cliff, frame lost, person
  left, cube moved) before execution, it is refused and re-proposal
  needs a new brief. Perception-guided motion keeps its 1.5 s
  observation rule inside the gate; where a historical controller is
  exempt under the migration profile, planner goals are not.
- Stale-state fail-closed: deliberation requires fresh robot state;
  unknown posture/frame/battery means `do_nothing` or a look-around
  skill, never a drive. This is the application-level answer to the
  PyCozmo audit's fail-open stale state; the spec adds no path around it.
- Quotas as safety: deliberation rate, goal rate, exploration duration
  and learning trials are all budgeted; exceeding any budget degrades to
  idle/rest, not to retry storms. Failed model calls count against quota
  locally as they do at the provider.
- Annoyance guardrails: calm and needs can veto curiosity and
  deliberation (over-solicited → no new goals; rest need → charger/rest
  wins). Praise and interaction rewards are capped so the bandit cannot
  learn to beg.
- Every refusal, preemption and gate revocation is journaled with its
  reason, and fed back as an outcome. Silence about failure is how
  embodied agents become uncanny; this project already journals reasons.

## 7. Privacy

- Default: **no image, no audio, no name, no raw memory leaves the
  machine.** The world brief (§4.2) is symbolic, minimized and
  name-masked unless name sharing is explicitly enabled.
- OpenRouter itself states it does not store prompts/responses by
  default (opt-in logging and opt-in training-for-discount are off by
  default; metadata is stored; CSAM screening runs in flight). The
  **serving provider's** policy is the binding one: by default
  `provider.data_collection` allows providers that may store and train.
  Therefore deliberation requests must set `data_collection: "deny"`
  (and `zdr: true` if compatible endpoints exist), accepting that some
  free endpoints then become unreachable. Paid/free privacy settings are
  separate in the account; both must be reviewed.
  (https://openrouter.ai/docs/guides/privacy/data-collection,
  https://openrouter.ai/docs/guides/privacy/provider-logging)
- Endpoints whose terms forbid personal data (the free NVIDIA notice
  above) are excluded for any brief containing people, even masked,
  unless the user explicitly accepts those terms for symbolic data.
- Vision-to-cloud is a separate, explicit, per-use consent, off by
  default, and never part of autonomous deliberation in v1.
- Consent, local storage and erasure cover: outcome records, bandit and
  novelty statistics, reflections, quota ledger and any cached briefs.
  Erasure scopes must reach them; the MCP memory server stays read-only
  and model deliberation never writes memory directly — deterministic
  code writes, with nature and evidence, as today.

## 8. Implementation plan (phases, each testable)

Each phase lands with tests on fakes/simulator first, thresholds frozen
before trials per `docs/specs/evaluation-protocols.md`, and supervised
physical validation only where stated. No phase depends on a cloud model
being available.

**Phase 0 — Outcome loop (no LLM).** Outcome records for existing
autonomous goals; world brief builder (pure function over `Observation`,
`CubeWorld`, moods/needs); journal reasons. Simulator scenarios: cube
taken, person enters/leaves, edge approach, charger return. Exit
criterion: continuity-loop scenarios pass with outcome records cited in
decisions; brief contains no stale field presented as current.

**Phase 1 — Curiosity and preference (no LLM).** Contextual bandit over
goals, novelty counts, prediction-error scoring for cube skills; calm/
needs vetoes; persistence + erasure. Simulator A/B: bandit on/off over
scripted days. Exit criterion: measurable change in goal distribution
toward successful/interactive contexts, no increase in gate revocations,
no repetition loop (same goal >N times without outcome change).

**Phase 2 — Deliberation contract, local fake model.** Intention schema,
validator, quota ledger, timeout/cancellation, outcome feedback; a fake
planner (scripted replies, including malformed, late, impossible and
post-Stop replies) in tests. Exit criterion: every malformed/hostile
reply results in no motion; Stop during deliberation leaves no pending
goal; quota exhaustion degrades to Phase 1 behavior.

**Phase 3 — Real model, opt-in.** OpenRouter free configuration through
the existing `llm.py` API path with §5.3 extras, and/or a local
OpenAI-compatible server. Supervised sessions only; briefs symbolic;
journal shows model, latency, quota use and validation result. Exit
criterion: §9 metrics met against Phase 1 baseline, privacy settings
verified in the account, no safety regression.

**Phase 4 — Reflection and body/cube trials.** Charging-time reflection
into interpretation facts; cube-interaction and head-scan learning
trials inside existing budgets. Exit criterion: reflections cite
evidence, expire unconfirmed, and never alter deterministic parameters
directly; trial success prediction improves measurably over sessions.

**Phase 5 — Longitudinal tuning.** Multi-day supervised living-room
trials; threshold review under the evaluation protocol (change = new
protocol, new series). Decide what, if anything, is stable enough to
extract toward PyCozmo, per the roadmap's rule.

## 9. Evaluating "natural"

No single metric; combine three families, thresholds frozen in advance.

**Objective, journaled** (simulator + robot): event→reaction latency by
channel (existing targets: radio/touch ≤300 ms at P95); time frozen
waiting for a model (target: zero visible freeze; deliberation overlaps
idle life); gate revocations, cliff stops, interventions per hour; goal
success/interruption rates; behavior diversity and repetition rate;
quota use and model failure rate; memory coherence (claims correct /
false / unverifiable in briefs and reflections).

**Comparative**: A/B with one difference at a time — Phase 1 vs Phase 3,
curiosity on/off, memory on/off — over scripted scenarios (cube
discovery, cube taken, person enters, edge, pickup, charger, idle
period), anonymized video/order for any human judging, ranking of
credibility rather than absolute scores.

**Perceived**: an adapted Godspeed-style questionnaire — alive,
coherent, expressive, non-threatening, not "human-like" — plus the
continuity criterion already in the project: after restart, a past
experience visibly changes a decision, at least 9/10 repetitions, never
in empty-memory controls. Longitudinal sessions over several days are
mandatory; novelty and cuteness bias single demos.

Failure handling per protocol: continue, retune once, or abandon the
workstream — decided by the frozen thresholds, not by enthusiasm.

## 10. Risks and open questions for Sébastien

Risks, stated plainly:

- **Free-tier fragility**: 50 requests/day without a purchase, catalogue
  rotation, peak latency, no SLA. Mitigated by tier-1 offline behavior
  and quota ledger; not eliminated.
- **Privacy by provider**: default routing may train on inputs; some
  free endpoints forbid personal data outright. Mitigated by
  `data_collection: "deny"`, symbolic briefs and shortlist filtering;
  requires account-settings review by the user.
- **Confident false memory**: model interpretations retrieved later as
  facts. Mitigated by nature/evidence/expiry rules already in
  `memory.py`; reflection quality still needs longitudinal checking.
- **Reward hacking / annoyance**: a bandit optimizing interaction can
  learn to beg or repeat. Mitigated by capped rewards, calm vetoes,
  habituation and repetition penalties; thresholds need robot tuning.
- **Noisy-TV curiosity**: attraction to uncontrollable variation.
  Mitigated by symbolic state and bounded bonuses.
- **Perception limits**: 320×240 camera, marker flicker, approximate
  odometry. The planner reasons over the brief; a wrong brief yields a
  coherent plan for a false world. Affordance checks and outcome
  feedback bound the damage; they do not fix perception.
- **Scope creep**: each layer is small; together they touch brain,
  memory, session and interface. Phases are ordered so each is useful
  alone and stoppable.

Decisions that belong to Sébastien:

1. Buy 10 OpenRouter credits once (50 → 1,000 free requests/day), stay
   at 50/day for trials, or go local-model only?
2. Which data policy is acceptable: symbolic briefs to a
   `data_collection: "deny"` free endpoint, local model only, or no
   deliberation at all (Phases 0–1 only)?
3. Deliberation budget per day and per session, and in which situations
   (idle only, salient events, charging reflection)?
4. May Cozmo use people's names in briefs/journal explanations when name
   sharing is on, or stay masked even then?
5. Reward definition sign-off: what counts as a good outcome worth
   repeating, and what annoyance signals veto curiosity?
6. Vision-to-cloud: permanently off, or a later explicit per-use
   consent experiment?
7. Evaluation appetite: scripted A/B plus questionnaire with household
   members, and over how many days, before calling it "natural"?

## 11. Sources

Repository (read 2026-12-10): `AGENTS.md`, `README.md`,
`docs/ROADMAP-REALISM.md`, `docs/specs/motion-protection.md`,
`docs/specs/continuity-loop.md`, `docs/specs/evaluation-protocols.md`,
and the modules cited in §2.1.

OpenRouter (official pages read 2026-12-10):
https://openrouter.ai/docs/api_reference/limits ·
https://openrouter.ai/docs/faq ·
https://openrouter.ai/docs/guides/privacy/data-collection ·
https://openrouter.ai/docs/guides/privacy/provider-logging ·
https://openrouter.ai/docs/guides/routing/provider-selection ·
https://openrouter.ai/docs/guides/routing/model-fallbacks ·
https://openrouter.ai/docs/guides/routing/routers/free-router ·
https://openrouter.ai/collections/free-models ·
model pages cited in §5.2.

Embodied-agent architecture: Brooks, *A Robust Layered Control System
for a Mobile Robot* (http://www.cs.ru.nl/J.Hooman/DES/BrookesSubsumption.pdf);
Iovino et al., *A Survey of Behavior Trees in Robotics and AI*
(https://ar5iv.labs.arxiv.org/html/2005.05842);
Ahn et al., *Do As I Can, Not As I Say* / SayCan
(https://arxiv.org/pdf/2204.01691);
Liang et al., *Code as Policies* (https://arxiv.org/abs/2209.07753v2);
Huang et al., *Inner Monologue*
(https://proceedings.mlr.press/v205/huang23c.html);
Park et al., *Generative Agents* (https://arxiv.org/abs/2304.03442);
Packer et al., *MemGPT* (http://arxiv.org/pdf/2310.08560v1);
Pathak et al., *Curiosity-driven Exploration*
(https://arxiv.org/abs/1705.05363v1);
Burda et al., *Exploration by Random Network Distillation*
(https://arxiv.org/pdf/1810.12894.pdf);
Wakayama & Ahmed, *Observation-Augmented Contextual Bandits for Robotic
Search and Exploration* (https://arxiv.org/html/2312.12583v2).

Open-source companions (feasibility references, not endorsements):
https://github.com/vicorio27/cozmo-companion ·
https://wiki.seeedstudio.com/reachymini_getting_started/ ·
https://github.com/stack-chan/stack-chan.
Their common pattern — model deported, reflexes and idle life local —
is the one this spec follows.
