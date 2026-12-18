# Single-engine Companion

Decision of 2026-12-18, after field validation: the Companion has **one** decision
engine, the original clean-room free-play engine
([original-engine.md](original-engine.md): `cozmonaute/engine/`, driven by
`cozmonaute/session/engine.py`). Everything that used to decide, filter or
re-filter free-play behavior beside it was removed rather than reconciled.

Automated checks cover this change. None of it is validated on a physical robot yet:
the charger, groggy, face-priority and cube-freshness behavior must be re-run under the
supervised protocols in [docs/protocols/](../protocols/).

## Why

The field run showed two decision systems stacked on one session:

- the legacy cascade (`brain.py`, `CompanionBrain.step`, 1356 lines, observed through
  `session/brain_loop.py`) ran by default; the original engine was an opt-in
  (`COZMONAUTE_MOTEUR=original`) and every reaction crossed both worlds;
- events were consumed, then dropped by a second gate (`_companion_react`, the goal
  bandit, alive-freeplay flags, per-controller goal slots);
- three more planners could pick an activity: the goal bandit, cube curiosity and the
  alive-freeplay scheduler (`freeplay.py`);
- a charger-calm catalog clip carrying a wheel track advanced the robot off the charger;
  the cliff reflex then retreated it.

## What was removed

| Removed | Was |
| --- | --- |
| `CompanionBrain.step` and its ~70 helpers, `Observation` building (`_brain_observation`), the action dispatcher in `_brain_tick` | the legacy cascade |
| `COZMONAUTE_MOTEUR` selector (`engine.original_enabled`), every `moteur is None` branch | the dual mode |
| `freeplay.py`, `COZMONAUTE_ALIVE_FREEPLAY`, `TriggerLibrary.alive` (anti-repeat and cooldown filter) | alive-freeplay planner |
| `goal_bandit.py`, `curiosity.py`, `COZMONAUTE_GOAL_BANDIT`, `COZMONAUTE_CURIOSITY`, memory persistence of their state (`save/load_companion_learning`, curiosity charges) | learning planners |
| goal slots (`_begin_goal`, `_end_goal`, `_goal_tick`, `GOAL_CONTROLLERS`) and `goal_reasons.py` (goal journal) | bookkeeping of the legacy actions |
| gift show (`gift_show` reaction, `gift_lights`, `_gift_show`) | legacy-only offer after greetings |
| brain-only state: `brain.memory`, `tiredness`, `called`/`woke`/`studying`/`acquainted`, `agitated` | legacy memory |
| Tests of the above (`test_alive`, `test_curiosity`, `test_goal_bandit`, `test_goal_reasons`, `test_learning_persistence`, legacy cases of `test_brain`) | |

The French catalog entries that only these messages used were pruned.

## What remains

- **`cozmonaute/engine/`**: the policy (events, queue, families, scored chooser,
  cooldowns, sparks, needs). The only place that decides free-play activity.
- **`session/engine.py` (`MoteurMixin`)**: the session adapter. `_brain_tick` is now
  `_retry_reactions` then `_moteur_tick`, always.
- **`CompanionBrain` (`brain.py`)**: a state adapter of about 40 lines: `enabled`,
  `state`, `reason`, the battery thresholds and a few timing constants. It chooses
  nothing and filters nothing. `Observation` lives on in `world_brief.py` as the
  read-only snapshot the LLM brief summarizes (no production caller builds it).
- **Preserved controllers** (they execute or protect, they do not choose free play):
  games, studio, explorer, navigation, docking and the formal charger exit
  (`session/charger.py`), righting, edge safety, escape after a bump, hands and signs,
  gaze, faces, lifecycle sleep/wake.
- **Public surfaces**: HTTP/WebSocket commands and status fields keep their names.
  `status.freeplay` reports `enabled` (always true), `boredom` and `top` from the
  engine; the legacy `mood`/`frustration` keys are gone. `status.companion.state`
  is `observing` or `off`.
- **Explicit controllers still answer directly**: enrollment, called-by-name,
  hands/signs, games, colour recognition, escape and intention outcomes play
  their reaction without queueing behind free play; they execute a decision
  already taken, they do not choose free play. Slow free-play reactions neither
  queue nor apply their mood during shake/groggy priority.

## Invariants

1. Stop is never delayed or gated; Resume stays explicit. `MotionGate` is the sole
   motor gate (`protection.py`).
2. `pycozmo.brain.Brain` is never directly imported, instantiated or used by
   Cozmonaute code (`tests/test_original_engine.py::test_no_reference_to_client_driving_brain`).
   That is a statement about direct use, not about what the process loads:
   importing `pycozmo` or any submodule runs `pycozmo/__init__.py`, which
   imports the `brain` submodule, so `pycozmo.brain` may be loaded
   transitively even though nothing here touches it. Removing that export
   belongs to the PyCozmo migration (see
   [original-engine.md](original-engine.md#the-brain-exclusion)); it is not
   fixed in the pinned submodule from this repository.
3. No Anki assets or code; no broken parts and no sickness; hiccups and fist bumps kept.
4. A cube tap without a vocal invitation never starts Feu vert. The tap
   invitation arms only at clip admission, when a vocal invitation clip
   (audio track present) is actually admitted and playing
   (`_arm_invitation_if_played`, generation/client/Stop rechecked) — for
   direct, queued and engine-played invitations alike. Requesting, queueing
   or refusing the reaction, or playing it silently, never arms it;
   `_accept_game_invitation` only accepts an armed invitation.
5. Long animations are not truncated; only the wheel track of a clip is dropped on the
   charger.
6. Firmware 2381 only.
7. **Charger calm**: `_charger_calm_clip` strips every wheel packet from any clip played
   while the charger flags (0x1000 | 0x2000) are set, keeping keyframe times, on
   every session playback path — companion/engine reactions, Studio and
   interface animations (`_cmd_animation`, including `creation_play` and
   `motion=True` catalog clips), program face steps, lifecycle, righting and
   intention anticipation. The only way off the charger is the formal charger
   exit (`_start_charger_exit`), which is not a clip and keeps its own limits
   and abort conditions.
8. One owner per event: an event the engine receives is either played, refused with a
   journaled reason, or expired. No second layer re-decides it.

## Autonomous behaviors not wired in the single engine

These were decisions of the legacy cascade. They were **not** reimplemented as
a second planner, and the engine does not do them today; the explicit commands
and controllers behind them remain available:

- autonomous return to the charger on low/critical battery (explicit
  `return_to_charger`/`find_charger` and the rest return still dock; an explicit
  low-battery return still records the weak-charge bookkeeping);
- autonomous charger exit after charging and companion sleep on the charger at
  night or after inactivity (charger calm instead: no wheel track, no leaving;
  wake-on-touch/pickup/charge-complete from a manually slept state remains);
- night/rest/fatigue return home, whim refusals of voluntary activities;
- autonomous body-discovery trials (the learning session and its budget remain,
  opened explicitly);
- known-person greeting variants (`face_known*`, calm/stranger variants) as
  decision outcomes: the engine face event is `face`, `first_face`, `reunion`
  or `reunion_known`;
- the gift show (removed, see above).

Cube movement is a single engine event (`cube_moved`, situation `cube` or
`cube_again`) in every case — no direct reaction bypass — so rank, cooldown
and shake priority arbitrate it; a move owned by a game, cube play, game
preparation or the feed window is dropped, not replayed. Looking for the
moved cube starts only after its reaction clip has played whole.
Automatic relocalisation after a lost frame owns nothing until it starts:
it never halts an explicit owner (navigation, program, game, a
manual/interface/sequence motion lease, hands, docking, charger exit, a
started engine event, a playing clip); it retries on a later tick instead.

## Data left behind

Rows stored by earlier opt-in runs (`compagnon` facts `bandit:*`, `curiosite:*`,
`objectif_termine` events) are no longer read or written. They stay inside the robot's
memory file, readable by the read-only memory MCP server, and are removed by the
existing erasure scopes like every other fact.
