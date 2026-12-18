# Original Companion engine

> **Superseded selector (2026-12-18):** `COZMONAUTE_MOTEUR` no longer exists.
> This engine is the Companion's single decision engine; the legacy policy it
> used to be compared against was removed. See
> [single-engine-companion.md](single-engine-companion.md). The rest of this
> document describes the engine itself; passages that still talk about the
> selector, the legacy default or a future promotion are historical.

The original policy works with procedural expressions
and can read locally installed animation groups when available.

## Ownership boundary

Arbitration between the three codebases. The rule of thumb: reusable,
deterministic mechanism goes to PyCozmo as a pure engine; everything that
observes the robot, decides what this product does, or can move the robot
stays in Cozmonaute.

Status labels are used throughout this section. **Current** is implemented
today, in this repository or in the pinned `third_party/pycozmo` submodule.
**Target** is the migration destination decided here; it is not implemented
yet and must not be described, tested or retested as present behavior. The
table below is the target boundary. Current state, for reference: the
original policy in `cozmonaute/engine/` already calls the pinned primitives
named in the left column, while queueing, eligibility, cooldown stores and
feature enablement still live in Cozmonaute code that has not been split
along this boundary yet.

"Flagship freeplay" means the original-engine companion experience —
interruptive reactions plus the freeplay activity families — as the intended
primary companion mode. Current: it exists only behind
`COZMONAUTE_MOTEUR=original`, and the existing Companion policy is the
default. Target: flagship freeplay becomes the default only after hardware
validation promotes it; that promotion is a Cozmonaute decision, never a
side effect of an engine or submodule upgrade.

### What "pure" means

Target definition. A pure engine is a deterministic decision function over
explicit inputs and explicit state:

- Inputs are values: observations, configuration, the current time as
  monotonic seconds, and random draws (see parity below). No hidden wall
  clock, no platform RNG, no reading of files, environment or sockets.
- State is an explicit object owned by the caller. The caller creates it,
  passes it in, and controls its lifetime; the engine keeps no global or
  module-level mutable state and persists nothing. Each engine documents
  its state lifecycle: creation, reset, and whether state survives Stop,
  Resume and reconnect. The default target is fresh state per
  RobotSession, with no hidden carry-over between sessions; any deviation
  is documented per engine, not assumed.
- The engine performs no I/O, owns no transport, threads or session, and
  never issues a robot command. It returns a decision; the session admits
  or refuses it through the existing gate. Safety authority never moves
  into an engine.

Current state differs: the pinned primitives take injected `clock`/`rng`
callables and hold mutable state internally (chooser repetition history,
needs levels, mood), constructed once per original-policy instance. That is
deterministic given the same clock and RNG sequence, but it is not yet the
explicit-input, explicit-state form above; converting it is migration work,
not a property to claim today.

| Area | PyCozmo: reusable pure engine (target) | Cozmonaute: product policy |
| --- | --- | --- |
| Activity and behavior | `FreeplayActivity` face/cube routes; `BehaviorChooser` scoring, repetition penalties, running bonuses, strict priority for critical needs | Which activity families exist here, their eligibility, minimum/maximum duration, cooldowns and silence thresholds |
| Needs | `NeedsModel` mechanics: brackets, decay and feed actions | The synthetic rate and threshold values, and which observed events feed or drain a need |
| Emotions | Decay graph and `Mood.simple_mood` classification | Mapping session observations (playfulness, confidence, praise, handling) onto emotion events |
| Animation selection | Strict `select_member`: mood match, Default fallback, head-angle and weighted choice | The catalog adapter over the locally installed layout, local clip cooldowns, media loading and playback |
| Event scheduling | `ReactionTriggerManager` probability draws and trigger/cooldown mechanics | Queue identity, rank, timing, merge/expiry, the single cooldown ledger, and admission to playback |
| Freeplay primitives | Route and scoring primitives the chooser composes | Flagship freeplay enablement: which families and features are on, and under which selector |

Cozmonaute additionally owns, with no PyCozmo counterpart: session
observations (telemetry, cube gestures, face presence), MotionGate, Stop
and explicit Resume, session and controller ownership, the UI, games,
studio and explorer, persistence of learnings and needs, and voice.

Transport is not delegated to any engine and is outside this arbitration.
Current and target alike: PyCozmo provides the transport implementation
(protocol encode/decode, connection, send window and pacing) as a library,
and the Cozmonaute session owns the connection lifecycle and decides what
may be sent. A pure engine only receives observations and returns
decisions; no engine migration step may require a transport change, and
cozmo-rs parity below covers pure engines only, not transport semantics,
which are governed separately.

### Cooldowns: one ledger, committed at admission

Target: there is a single cooldown ledger, owned by the Cozmonaute policy,
and it is the only authoritative cooldown store. Engines may compute a
proposed cooldown duration and may read a snapshot of the ledger, but they
keep no cooldown state of their own that admission depends on. Trigger and
clip cooldowns are written to the ledger exactly once, at admission —
after the gate accepts playback or the exploration controller sends its
first accepted wheel command. Reservation, selection, probability
rejection, refusal, expiry and merge write nothing; selection runs against
a scratch copy. Family rest periods after a family ends are recorded in
the same ledger, not in a second store.

Current state differs: trigger, family and clip cooldowns live in separate
dictionaries in the policy, freeplay and variant code, plus session-side
timers, and the trigger
manager is rebuilt per probability draw so it retains nothing. Unifying
them into the single admission-committed ledger is migration work; until
then, do not claim a single ledger exists.

### Configuration provenance: synthetic shipped values, local runtime data

Two kinds of values must never be confused:

- **Synthetic, shipped.** Needs rates and thresholds, family scores,
  trigger probabilities and cooldown durations, repetition curves and
  similar tuning constants are authored for Cozmonaute, live in
  Cozmonaute code, and ship with it. They are not extracted from the
  original application, and an engine must not smuggle in original values
  as defaults: any default an engine ships is synthetic and documented as
  such.
- **Local runtime configuration, never shipped.** Animation groups and
  their metadata — including clip cooldown times and mood/head-angle
  fields — come only from the user's locally installed resources, read at
  runtime through the catalog adapter. No original assets or extracted
  configuration ship in any of the three repositories, and local metadata
  is not copied into code, fixtures or test vectors. Where local metadata
  is absent, a synthetic shipped default applies (for example the
  60-second clip cooldown), never a recovered original value.

### Product choices

Fixed here, not engine defaults, so an engine upgrade cannot silently
change them:

- **Target, not yet implemented — cube taps never start a game.** Decision
  by Sébastien: in every companion mode, default Companion and original
  alike, a cube tap must not start any game, Feu vert included, with no
  lamp-cube or invitation exception; games start only through the explicit
  UI/game flow. Current code does the opposite: a lamp-cube tap starts
  Feu vert and a tap during a game invitation accepts it, in both modes,
  through the shared session cube handling. Removing that is a separate
  chantier with its own change and tests; this document and the engine
  migration do not remove it, and nothing here may be read as claiming the
  removal has happened. This concerns game *starts* only: taps that are
  input to a game already running — Feu vert green-light and ready taps,
  and the equivalent inputs of other games — are unaffected.
- **Current** — no broken parts and no illness state, whatever the needs
  model could express; Repair is maintenance only.
- **Current** — hiccups and fist bumps are enabled in original mode, drawn
  through the trigger manager.
- **Current** — flagship freeplay stays behind
  `COZMONAUTE_MOTEUR=original` until hardware validation promotes it.
- **Current** — the media watchdog releases a clip event if media is still
  busy three seconds after the later of its estimated playback end and
  event hold. With no active event, 20 continuous seconds of media busy
  also unblocks scheduling. The watchdog journals the timeout once per busy
  episode and leaves playback and motion protection to their existing controllers.
  Cube-watch diagnostic counts and recent codes are available in status.
- **Current** — interruptive reactions (rank 65+) interrupt any playing
  clip, including one no moteur event owns, and soft owners (face search,
  following, exploration) yield to them; hard owners (game, program,
  docking, hands, safety) still block. They expire after 10 s, not 4 s.
  Anti-silence: freeplay cadence 2–4 s, a waiting reaction never blocks
  background scheduling, and a fallback expression fires after 12 s with a
  face or 15 s alone without an expression.
- **Current** — in original mode the camera does not duty-cycle while a
  reaction is pending/active or a connected cube has not been seen within
  8 s. The head glances down to −12° every 6 s when raised, marker
  detection is skipped with the head up or on a frame older than 1 s, and
  a cube top marker counts as a sighting. Status cube-watch diagnostics
  carry image age, camera-paused and glance timing.

### The Brain exclusion

`pycozmo.brain.Brain`, the original application's session-owning brain, is
never directly imported, instantiated or used by Cozmonaute code: only the
pure engines are reused. That is a statement about direct use, not about
what the process loads. Current: importing `pycozmo` or any of its
submodules runs `pycozmo/__init__.py`, which imports the `brain` submodule,
so `pycozmo.brain` may be loaded transitively even though nothing in
Cozmonaute touches it; do not claim Brain is absent from the process
today. Target: the PyCozmo migration removes `brain` from the package
initialization exports (dropped or made lazy), after which importing
Cozmonaute and the engine modules must leave `pycozmo.brain` unloaded,
verified by a `sys.modules` check in tests. cozmo-rs has no Brain
equivalent and must not grow one.

### Pure-engine adoption point (current)

The pinned `third_party/pycozmo` submodule (449c09c) has no
`freeplay_engine` module. What it does provide, and what Cozmonaute already
adopts, is `pycozmo.activity` (`BehaviorChooser`, `ActivityStrategy`,
`FreeplayActivity`, `SelectionContext`), `pycozmo.behavior`
(`ReactionTriggerManager`), `pycozmo.emotions` and `pycozmo.needs`. The
single adoption point is `cozmonaute/engine/policy.py`: `Freeplay.__init__`
constructs the routes and the scoring/strict-priority choosers, and `Policy`
owns queueing, eligibility, cooldowns and feature enablement around them.
`cozmonaute/engine/activities.py` (pyramid/gather planners, Sparks) is
Cozmonaute product policy, not an engine fork: it plans and accounts, it
does not choose behaviors or move the robot.

The submodule pin is deliberately not bumped toward any unmerged PyCozmo
work. When a merged pure freeplay engine lands in PyCozmo and its cozmo-rs
parity port has merged, adoption replaces the chooser construction inside
`Freeplay.__init__` and the draw plumbing around it, behind the same
`COZMONAUTE_MOTEUR=original` selector; session observations, MotionGate
admission and journaling stay where they are. Until then the policy keeps
its semantics aligned with the chooser contract: running bonus with the
0.01 floor, half-open `[0, 0.1)` noise from the injected RNG, strict argmax
in family-name order, multiplicative repetition/running graphs, 1-second
repetition suppression after a clean stop, and activity cooldown
base + uniform re-drawn at expiry. One known pinned-chooser gap is worked
around in `Freeplay.end`: an immediate-penalty stop does not clear a
previous clean stop's suppression deadline, so the policy clears it
explicitly; that workaround is removed when the engine owns the state.

### cozmo-rs parity

Parity is mandatory, not a follow-up nicety, and it gates adoption: every
pure engine added or changed in PyCozmo is ported to cozmo-rs with the same
semantics, and vice versa, and Cozmonaute must not adopt or enable a new
or changed engine primitive until its cozmo-rs parity port has merged. A
behavior that exists in only one of them is a bug in the boundary, and
Cozmonaute must not grow a private fork of engine logic to work around a
missing port; the fix lands in the engine repositories first.

Parity is defined over shared test vectors, not over similar-looking code:

- Randomness enters as injected uniform draws: a sequence of values in
  [0, 1) supplied by the caller, consumed in a documented order and count.
  Engines never call a platform RNG. Current code injects an RNG object
  and calls `uniform()` on it; converting to explicit uniform draws is
  part of the migration, because draw order and count are then identical
  across languages.
- Time enters as explicit monotonic seconds; vectors state it per step.
- Each vector lists the inputs, the draw sequence, and the expected
  decision and resulting state. Discrete outputs — chosen behavior,
  bracket, trigger fired or not, tie-breaks — must match exactly, and
  consuming one draw more or fewer than the vector specifies is a failure.
- Floating-point outputs match within tolerance: 1e-9 absolute for
  unit-scale values such as scores and probabilities, 1e-6 absolute for
  needs levels on their 0–100 scale. Threshold behavior is pinned by
  vectors straddling each boundary, so tolerance never decides a bracket
  or a probability outcome.

### Migration sequence

Each step is its own pull request, separately reviewable and revertible,
in this order:

1. PyCozmo: add or extract the pure engine, with deterministic unit tests
   over shared vectors. No Cozmonaute policy, no direct `Brain` use, no
   assets or extracted configuration. Removing `brain` from the package
   initialization exports belongs to this step.
2. cozmo-rs: the parity port, passing the same vectors within the
   tolerances above. Adoption in Cozmonaute is gated on this step merging.
3. Cozmonaute: bump the pinned `third_party/pycozmo` submodule, only to a
   merged PyCozmo commit and only after step 1 has merged. The bump pull
   request contains the pin change and its audit, nothing else: an audit
   of the diff between the old and new pins (commits, changed modules, new
   imports or exports including `brain`, any assets or configuration, and
   license changes), plus regression evidence that the bump alone changes
   no behavior — the test suite green with the selector unset, so the
   default Companion policy, its game-start behavior and Stop/Resume are
   unchanged, and green in original mode. If the audit finds a behavior
   change, the bump stops and the change is split out; enablement never
   rides along with a pin bump.
4. Cozmonaute: adopt the engine behind the existing policy and selector,
   wiring observations, gate admission, the single cooldown ledger and
   feature enablement. Gated on step 2: no adoption before parity merges.

Until step 3 lands, Cozmonaute depends only on the currently pinned
submodule revision: no import or call may rely on unmerged PyCozmo work,
and documentation describes future primitives as migration targets, not as
available API.

## Decisions and execution

The session polls the original policy in place of the existing Companion brain
step. Transport observations, cube gesture recognition, manual controls, game
controllers, edge protection and lifecycle playback are shared. Game controller
cues are part of their existing explicit sequences. Cube-tap game starts
are governed by the target decision in the ownership boundary above: not
yet implemented, scoped to every companion mode, and removed by a separate
chantier, so current lamp-cube and invitation tap starts remain current
behavior until then. Taps that are input to a game already running are
unaffected in both states.

The policy owns queue identity, rank, timing, cooldowns and activity state.
It uses PyCozmo's ReactionTriggerManager for the objective probability draws
for fist bumps and hiccups. Session observations and controller state determine
eligibility for the other triggers. The policy journal retains each
occurrence; cooldowns commit at admission, in the separate current stores
described above until the single-ledger target lands. Legacy controller cues that
enter the deferred reaction queue keep their existing retry, expiry and
journal handling in original mode.

PyCozmo's FreeplayActivity holds the four face/cube routes. BehaviorChooser
provides scoring and strict priority for critical needs. At clip boundaries,
an eligible running family can continue without competing until its minimum
can-end duration. The family ends at its configured maximum or the 60-second
ceiling, whichever comes first, and can be interrupted sooner.

The shipped numeric settings are synthetic Cozmonaute calibration. The
chooser multiplies the flat score by the applicable temporal graph. Repetition
recovers linearly from 0.12 at the stop to 1 at 45 seconds, and the running
multiplier falls from 1 at start to 0.1 at the configured maximum duration.
A clean family stop suppresses repetition penalties for the first second.
Interruptions apply the penalty immediately. An ordinary clip completion can
leave its family running.

The scoring chooser skips nonpositive raw scores. It adds uniform noise in
`[0, 0.1)` to a non-running candidate. For a running candidate it uses
`max(score + bonus(running_duration) + 0.1, 0.01)`, with a linear bonus of
0.2 at start and 0 at 12 seconds. The highest adjusted score wins. Families
are evaluated in name order and the first wins an exact tie.

Each family starts with a 3-second cooldown duration. A stop or refusal uses
the stored duration. The first eligibility check at or after expiry releases
the family and draws the duration for its next cooldown as
`3 seconds + uniform[0, 6 seconds)`.

The seven families use social glances, amusement, object inspection, the
existing exploration controller, calm maintenance, game expressions and
physical cube play.
A procedural expression becomes eligible after 20 seconds of silence with a
face or 30 seconds alone. Safety, explicit activities and active clips can
delay execution. After a fallback is refused, the policy waits five seconds
before trying another fallback. This delay leaves the last expression time and
reaction cooldowns untouched.

Animation selection uses PyCozmo's strict select_member with the current mood,
Default fallback, measured head angle and weighted selection. It excludes the
previous clip when another eligible clip exists. A local clip
cooldown takes precedence over the synthetic 60-second default. The catalog
adapter normalizes metadata from the existing local layout — local runtime
configuration, never shipped — and uses the existing media loader to prepare
playback. Fork AnimationLibrary's filesystem loader assumes a fixed layout
and mandatory cooldown metadata. Catalog files stay local.

Mood.simple_mood supplies Happy above Happy 0.33 and Sad below Happy −0.33
or Confidence −0.29, with Sad taking precedence and Default otherwise.
The adapter takes its inputs from the existing playfulness and confidence
observations. NeedsModel tracks Energy, Play and Repair with synthetic,
repository-owned rates shipped in Cozmonaute code — not extracted original
configuration — and Full, Normal, Warning and Critical brackets.
Disconnected drift is limited to two hours per outage. Completed games,
including cube play, use the model's feed action to fill Play and Energy.
Face presence, sustained interaction and praise restore some Play. Connected
charging restores Energy in one-minute steps, and declared maintenance fills
Repair. These needs affect activity selection and are independent of the
physical battery level. Repair has no broken-part thresholds, and there is no
illness state.

Two failures in five minutes produce a minor protest. Four produce a stronger
protest and clear the count. With vocalizations enabled, the existing voice
synthesizer adds a short sigh before the whole protest. After the protest the
policy changes family. Game outcomes and bounded exploration supply outcomes.

## Scheduled activities

After 30 seconds without interaction, an admitted bored expression starts
the boredom progression. After 60 seconds, the policy can try cube play or
exploration if Energy and the activity gates allow it. After 120 seconds, it
can show a stronger protest even if the activity was unavailable. Face
arrival, taps, pokes and qualified cube movement reset the progression.
The usual silence fallback still applies between opportunities.

Peekaboo first becomes eligible after 12 seconds and can recur after 90
seconds. It requires a visible face when reserved and when played. The
packaged song first becomes eligible after 45 seconds and can recur after
10 minutes. It uses procedural eyes and synthesized tones. Both wait for a
freeplay opportunity and may be delayed by other reactions and controllers.

Energy requests distinguish Warning from Critical. A low Play request needs
a face, and low Repair can cue maintenance. Each request is offered once
per bracket visit with a five-minute minimum between offers for the same
need and bracket. Recovery or a bracket change invalidates the previous
request. Low Energy or Play with a connected cube can also offer feeding
at two-minute intervals. Admission temporarily lights one connected cube
blue and opens a 20-second window. A qualified shake of that cube during the
window fills the two virtual needs. Completion, timeout, interruption or
Stop closes the window and restores the prior light if the same cube
connection is still displaying blue. Radio loss ends the window.

Autonomous carry and roll reuse the shared cube controller, choosing roll
after carry and carry otherwise. Eligibility requires a sighting no older
than eight seconds, available Companion wheels, sufficient battery and a
safe body state off the charger. The controller approaches the cube and uses
the existing firmware docking and put-down paths. The policy admits the
activity when the motion gate accepts navigation wheels, direct wheels or a
docking lease. Stop and urgent reactions cancel controller ownership. The
controller reports completed attempts to the policy and keeps its own
success and failure cues.

### Hiking, gather, pyramid and Sparks

Status labels: **implemented, simulated tests only** unless stated; none of
this has been validated on a robot. All numbers below are Cozmonaute
calibrations of our own, not values read from any original resource. The pure
planners and the Sparks economy live in `cozmonaute/engine/activities.py`.

| Activity | Live behavior | Status |
| --- | --- | --- |
| Hiking (`hiking`, exploration routes) | Bounded exploration (40 s, with a look-back every 15 s: an in-place turn toward the start or charger, then a head scan). Same gate, edge memory and Stop paths as exploration. Offered only when exploration is not blocked and wheels are allowed. | Runs live; hardware validation pending |
| Gather (`gather`, cube routes) | Offered with at least two cubes localized within 3 s. `plan_gather` orders the fresh cubes outside an 80 mm zone radius nearest first, then the step is **refused** (`gather_carry_navigation_unvalidated`). Navigating to a zone while carrying a cube is not validated. | Planner only; execution refused |
| Pyramid (`pyramid`, cube routes) | Offered with at least three localized cubes. `plan_pyramid` needs three distinct cubes, each seen within 3 s and at least 65 mm apart (refusals: `pyramid_needs_3_seen_cubes`, `pyramid_cubes_stale`, `pyramid_cubes_too_close`), then the attempt is **refused** (`high_placement_identity_not_guaranteed`). | Planner only; execution refused |
| Stack command | `CubePlay` has a pure `stack` controller, but the session refuses it with the same reason and a message naming the cause. | Refused |
| Sparks | Virtual balance (cap 100). Earned at admission only: +1 freeplay family (once per real interaction), +2 face reaction, +1 qualified cube movement. Spent at admission of an occasional `trick` (10 Sparks, at most every 240 s, first after 90 s) played as a `fun` idle expression. A `sing` cost exists but singing is not gated by it. | Implemented; no hardware needed |

Why high placement is refused: the shared firmware docking worker
re-detects the nearest cube marker each run, so it is not locked to the cube
the plan chose, and starting a dock clears the session carry flag and sends a
carry-state reset. Which cube is carried and which is placed is therefore not
guaranteed. `high_placement_refusal` returns no reason only when both an
identity lock and carry preservation are asserted, and nothing asserts them.
No movement toward a cube starts unless it is freshly seen and localized in
the current frame, and refusals happen before any wheel, lift or dock command.

A structural refusal (high placement, gather navigation) keeps the family out
of scheduling for five minutes, so the journal shows one explicit refusal
rather than a retry every few seconds. Other refusals use the ordinary 3 to
9 s family cooldown. Opt-in families are never chosen unless the session
reports them available, so existing callers keep their behavior and the
anti-silence fallback is unchanged. Stop and urgent reactions cancel hiking
through the existing exploration paths.

Sparks changes are reported through a policy callback (not journal events).
The session logs `sparks +N kind balance=B` as a robot.engine event and
writes `sparks.json` under the per-user data directory
(`<data home>/cozmonaute/`) through a temporary file and a rename. A missing or
corrupt file starts the balance at zero; `COZMONAUTE_SPARKS=0` disables
earning, spending and the file. Sparks hold no personal data.

## Reaction table

| Event | Rank | Scheduling |
| --- | ---: | --- |
| Fall | 100 | Onset of falling or free fall |
| Pickup | 95 | Pickup onset |
| Cliff | 90 | Cliff onset outside the charger and handling |
| Shake | 85 | Graded by the IMU and repetition, 1.5 s cooldown |
| Orientation | 80 | Stable lying pose for 0.5 s, re-arms after 0.5 s upright, 10 s cooldown |
| Impact | 75 | Grounded IMU knock, 2 s detector refractory period, 5 s reaction cooldown |
| Landing | 70 | Put-down or stable charger contact, may merge into ground grogginess |
| Cube moved | 45 | Qualified movement, 8 s per cube |
| Face | 40 | Presence within 3 s, 45 s after admission before resubmission; holds background scheduling while pending and preempts a background clip |
| Pet | 35 | Detected contact, 8 s shared cooldown across touch expressions |
| Fist bump | 30 | Probabilistic after a successful outcome |
| Hiccup | 20 | Probabilistic during idle opportunities |

A sustained strong shake can repeat twice. After three shake signals in 20
seconds, more shakes merge into grogginess. A landing
that becomes grogginess records the replacement event ID. Ground recovery waits
for stable flags and reserves a 1.5–3 second window or the whole clip if longer.
Admitted ground recovery applies the existing mild or strong groggy mood.
Landing reactions wait for the raw playback safety flags to clear. A transient
playback block waits half a second before retrying within the original deadline.
The fist-bump reaction is an expression. Its locally installed variant can
show the invitation animation. A queued face greeting or fist bump requires a face at
reservation and playback. The face reaction uses the first-face or reunion
expression when that milestone is pending. Admission records the milestone.
Physical and cube observations continue to apply their existing mood events.

Orientation uses the existing body classifier for back, face, left, right and
upside down. The lying expression plays with motor tracks stripped. Held,
falling and charger samples cannot trigger it, and self-righting has priority.
Changing sides during one lying episode does not trigger another expression.

An isolated gentle still contact selects `touch_happy`. Other touches select
`poked`, and the third and subsequent touches in the existing 20 s window
select `touch_annoyed`. The IMU cannot locate contact on the head or back.
Touches still reset boredom, including during the reaction cooldown.

Impact selects `robot_stunned` when one sample deviates at least 3500 mm/s²
from nominal gravity (9810 mm/s²) and gyro magnitude is below 1.5 rad/s. The
acceleration threshold clears the measured gentle-contact bound of 2500 mm/s².
The gyro limit uses the shake detector's onset threshold. Impact detection
excludes handling, falling, active shaking and the robot's own body motion.
Orientation and impact can interrupt freeplay, while pet waits for admission.

### Field fixes, 18 December 2026

A capture on the charger (firmware 2381) showed four failures. The fixes use
Cozmonaute-calibrated values, not original-app values, and still need
hardware validation.

- **Self-sustained grogginess.** The IMU sits in the head, so our own groggy
  head track (3°↔34° every 375 ms) was detected as a new shake. The shake
  detector is blind on the charger contacts unless the robot is held. During
  our own reaction tracks it starts an episode only with body evidence: the
  robot is held or rotates outside the head-pitch axis. A shake repeat also
  requires an episode in progress. At most two groggy aftermaths are admitted
  per 60 s. The window counts admitted aftermaths plus queued ones still
  live, so a refused or expired aftermath does not use it up. Later ones are
  refused with `groggy_cap` before they enter the queue, so they never evict
  a queued reaction from a full queue. The groggy mood applies at most once
  per minute.
- **Cube perception.** `stale_image` now uses the frame age when detection is
  dispatched, not the age after detection finishes on a slow host. Every
  detection records `last_look` (`frame_age_s`, `detect_s`) in the cube watch
  status. In original mode, the glance lowers the head to −12° whenever it is
  above −8°. The objects family plays `cube_inspect` only if the camera saw a
  cube within 10 s. Freshness is checked when the event is queued, again at
  reservation and again at playback. If the sighting expired or was
  invalidated at reservation, the event becomes `look_for_cube`
  (`cube_not_fresh:look_for_cube`). If it expired at playback, the event is
  requeued with `cube_not_fresh` and becomes `look_for_cube` at its next
  reservation. `look_for_cube` lowers the head and requests a detection
  without using the wheels. The detection waits 0.8 s for the head to come
  down and uses only a frame captured after that, with the head at most −8°.
  If no such frame arrives within 1 s, the look ends with `stale_image`.
- **Face starvation.** A pending face greeting blocks scheduling and
  reservation of background expressions. Background expressions are
  freeplay, fallback, boredom, song, peekaboo and trick. The greeting
  preempts a background clip, whether it is still being built or already
  playing (including the 3.4 s `look_for_cube`). The interrupted clip is
  journaled `interrupted_by_face`. The greeting still waits for urgent
  reactions and the cube game. It never overrides game, docking, safety or
  Stop owners. A face seen within the last 3 s is still greeted. If no
  face has been seen for 3 s, the greeting is refused with `face_lost`. Face
  events expire after 10 s instead of 35 s. Admission logs `latency_ms`.
- **Charger calm.** On the charger, freeplay offers only `calm` and `social`.
  Each family plays one clip, then cools down for 60–120 s. Peekaboo is
  face-directed: it waits while `social` cools down. There is no
  anti-silence fallback, song, trick, boredom expression or cube game.
  The rules also apply to work started before docking. A queued expression
  that is no longer eligible is refused at reservation with `on_charger`
  (`charger_social_rest` for peekaboo), without a family penalty. A clip
  still being built is refused the same way. Playback rechecks the live
  charger contact.
  Hiccups, face reactions and contact reactions remain. Boredom still rises
  after 30 s without interaction. Freeplay admissions earn Sparks only once
  after each real interaction. The `companion.charger_calm` status reports this
  mode. It also reports `auto_exit: false` because the original engine has no
  automatic charger exit. Leaving the charger is manual in this mode.

The first body sample after startup, Stop, a link interruption or a Companion
pause seeds edge detection. Charger contact changes require 300 ms of stable
telemetry, and landing events are spaced at least two seconds apart.

## Queue and safety

Events progress through received, pending, reserved, admitted and done.
The `robot.engine` journal records the ID, situation, transition and reason.
Expiry, overflow, merge, cooldown, probability rejection, wheel refusal and
gate refusal have explicit terminal entries. Pending events wait within a
bounded window. Higher-ranked arrivals can displace lower-ranked work when the
queue fills. A reservation spends neither the trigger nor the animation
cooldown: both commit only at admission, into the single ledger once that
target lands and into the current separate stores until then. Admission
happens after the gate accepts playback or the activity controller first
has motion accepted.

Stop is synchronous and precedes the policy. Explicit Resume remains required.
A reaction needs rank 65 or higher and priority over the active reaction to
interrupt it. An urgent reaction cancels the current original expression or
ends its exploration before requesting playback, so the handling lease or media
queue can release ownership. A subsequent gate refusal can therefore leave
silence after an interruption. Freeplay duration limits apply between clips.
Search, bump escape, cube activity, game preparation and other active
controllers retain their motion or media ownership while the policy waits.
Starting face search ends exploration before search takes motion ownership.
Manual drive, navigation, docking, game preparation and start, and programmed
sequences already stop exploration through the shared search cleanup before
establishing their own motion. These handoffs do not count as failed exploration.
Explicit controls,
transport failure and shared safety revocations retain their authority over
motion. Wheel-disabled sessions refuse exploration with a journal entry.
Head, lift, eyes and audio remain available under the existing checks. The
600 ms wheel-command timeout remains enforced by MotionGate. The edge reflex
still stops motion and cancels other animations on a cliff. It leaves an
already-admitted cliff expression alone because that clip is built still,
with eyes and audio only. Cliff retreat retains priority and the shared
motor checks still apply. Cliff requests within six seconds of an admitted
cliff expression merge into its journal entry, including a request from
retreat completion.

## Deferred and hardware retest

Cube stacking has a pure decision controller and an explicit eligibility
gate. It requires two distinct cube identities separated by at least 65 mm
with current-frame visual positions no older than three seconds. It
reacquires each intended cube before docking and requires a fresh visual
confirmation after placement. Pickup, placement or verification failure
requests put-down if the lift may be loaded. Cliff detection takes priority
and requests a stop.

The session refuses stack requests even with an eligible pair, with the
explicit reason `high_placement_identity_not_guaranteed`; freeplay pyramid
attempts are refused the same way (see the activities table above). The shared
firmware docking worker can reacquire a different cube and clears carry
state at startup. High placement needs identity-locked tracking, a
carry-preserving setup and supervised validation of lift clearances and
placement results before it can be enabled. Neither explicit commands nor
freeplay can send a high-placement packet.

Contact-triggered pet and lying-pose help expressions are implemented.
Proactive touch-idle behavior remains deferred. The debounce, impact
threshold and reaction cooldowns are provisional Cozmonaute values.
Supervised hardware retests are pending for pose transitions, contact versus
impact separation, and priority during recovery. The policy has no persisted
native needs or scheduling state or hardware timing calibration. Autonomous charger scheduling stays with the default policy
in this increment. Manual charger operations still use the shared controllers. It uses no language model. No original assets or extracted
configuration ship with the implementation.

Use the [supervised protocol](../protocols/supervised-companion-charger.md)
and the [shared motion contract](motion-protection.md). Start on a clear,
bounded surface with Companion wheels disabled, a supervisor within reach,
and the console Stop control ready. Verify whole playback, pickup and ground
recovery, Stop during playback, silence after Stop and explicit Resume.
Compare two cubes and two face appearances against the journal. Verify
that tapping either cube without an active invitation never starts Feu
vert, that a tap during an active invitation may start it, and that games
also start through the explicit UI flow. Then repeat with wheels enabled,
checking exploration and cube play admission, carry and roll outcomes, loss
of telemetry, edge retreat and the wheel watchdog. Check peekaboo on face
loss, the song, and feeding with both the selected and a different cube.
Keep a hand ready to catch the robot during fall or cliff
checks. Record the hardware, resource availability and journal traces with the
trial results.
