# Cozmonaute — Alive behavior: interruptive reactions and never-silent freeplay

*Proposal, 2026-12-15. Nothing in this document is implemented by writing it.
Repository state read on 2026-12-15 at `c9d42dc` (`main`, including PR #83
`--no-companion-wheels`). Line references are to that revision; the field
study cited below used `ba465cc`, so some of its line numbers differ by a few
lines.*

*Status, 2026-12-20: superseded for free-play choice by the [single-engine companion](single-engine-companion.md).
Its `cozmonaute/freeplay.py` chooser, the goal bandit and cube curiosity it combined were removed; the original
engine (`cozmonaute/engine/`) is the only place that decides free-play activity.*

*Origin: written by Muse (Kodama, Claude Code, Opus model) at the
maintainer's request, after the supervised field validation of 2026-12-15
evening. It relies on behavioral reverse-engineering **facts only** (public
Anki SDK documentation, official support pages, contemporary press, PyCozmo
specifications reconstructed from the 3.4.0 configuration, trigger names from
the user's own locally installed resources). No original asset, animation,
sound or code is copied or redistributed; GPL projects were read for facts
only.*

Related: [natural behavior](natural-behavior.md) (layered architecture,
outcome loop, bandit, curiosity), [motion protection](motion-protection.md)
(binding contract), [character states](character-states.md),
[animations and sounds](animations-sounds.md),
[cubes and games](cubes-games-session.md),
[evaluation protocols](evaluation-protocols.md). Issues: #84 (Cozmo as a
fellow player), #85 (tap does not start Green Light; PR #88), #86 (behavioral
reverse engineering, P0/P1/P2), #87 (field diagnosis).

## Implementation status

The implementation notes and numbered sections preserve the original branch
rollout, proposal and historical tables. For current behavior, see the
[single-engine contract](single-engine-companion.md). All robot acceptance
tests remain open.

- **A0**. Session reactions use a bounded retry queue with generation checks,
  expiry and Stop cancellation. `robot.reaction` records dispatch outcomes and
  posture on stuck requests. Status `reactions` counts outcomes and reports
  P50/P95 over up to 128 host samples where an immediate face packet exists.
  A played worker means acceptance by playback. Neither playback nor host
  timing confirms a visible display. This ledger starts at dispatch for social
  reactions. Perception filters, cooldowns and controller vetoes before
  dispatch are not exhaustively instrumented. Worker refusals are terminal.
- **A1**. Includes the local change from #88 with duplicate filtering ahead
  of game preparation. Superseded by #91/#93: an idle cube tap never starts a
  game, even during a vocal invitation (§3.6). A prepared face and a
  one-second blink acknowledge a ready cube.
  Voice still depends on the local speech settings and vocabulary.
- **A2–A3**. Graded onset, strict prepared handling, held repeats every
  eight seconds, grounded grogginess and the release fallback are implemented.
  See [detector details](cubes-games-session.md) and the
  [handling amendment](motion-protection.md#handling-amendment-15-december-2026).
  Physical and game triggers are declared. The prepared fast path still owns
  immediate handling and startles, including while carried. Catalog matching
  applies to ordinary workers and ground grogginess. No local original catalog
  or new IMU recordings were available for validation. Rough handling without
  a shake has no separate groggy story.
- **A4–A5**. Cliff expression follows a completed safe retreat. With wheels
  disabled it uses a still clip. Status `cube_states` includes saved silent
  cubes. A returning advertisement clears that cube's retry delay once.
  A missing saved cube can prompt an existing lost-cube expression after two
  minutes. `companion.cube_watch` includes a histogram and 20 recent codes.
  Counts include skipped attempts and detector/catalog errors, while
  `looks` counts completed detections. Camera cadence, marker thresholds,
  move recognition grace period and gaze targeting remain unchanged.
  No frame collection, new cube-light vocabulary or detection-rate claim.
- **A6**. Repeated bumps during a Companion drive outside exploration
  can trigger back-up, alternating pivot and a short probe. Each step has
  a new strict lease. A failed probe retries up to three attempts per minute.
  Help blocks Companion wheels until touch or pickup. Edge, stale-state and
  charger checks constrain recovery. Inverted postures retain self-righting
  or help. No inference from stationary odometry alone, obstacle map or
  claim of recovery behind the physical charger.
- **B1–B4 core**. `COZMONAUTE_ALIVE_FREEPLAY=1` enables the social and idle
  schedules, three boredom thresholds, two frustration responses, play
  and maintenance requests, mood preference and clip cooldowns. The flag
  also controls mood and cooldowns for this trial. Ranking applies to
  in-place expressions and eligible roaming proposals. When enabled, the
  existing bandit and curiosity policy owns its arm and learning attribution.
  Its proposal can compete with idle. Top scores are exposed in `freeplay`
  and logged under `robot.freeplay`. Controllers still own continuation and
  time limits. Unified scoring across all controllers, a general 60 s cap,
  dedicated tantrum and sulk choreography, and richer social gestures remain
  open. The simulator checks decision gaps with no ongoing controller or
  clip. Field silence, power cost and the effect of quiet hours need trials.

## 1. Problem

Field verdict (2026-12-15, firmware 2381, `ba465cc`, bandit and curiosity
flags on): compared with the original app, the robot does not feel alive.
Observed and proven from status, journal and database (#87):

- shake detected in 3.6 ms, reactions dispatched, yet perceived as **no
  reaction**; put-down shows only a small dizzy head movement;
- a connected cube was **never seen** by the camera (447 looks, distance
  always null); every `look_for_cube` failed; no cube play, no game;
- saying "Green Light" and tapping the connected cube did nothing (#85);
- long phases with nothing visible; 73 goals in about 13 minutes, mostly
  reactions, but few readable ones;
- stuck behind the charger: `stuck_over` repeated for 24 s, no escape, the
  user freed the robot by hand.

The study's thesis: the original app was not smarter, it was
**interruptive, redundant and never silent for long**, through three layers:
about 21 interruptive reaction triggers; freeplay activities chosen by score
(repetition penalty, continuation bonus, noise, 60 s default activity cap);
and several hundred animation triggers with weighted variants, per-clip
cooldowns, and filtering by a simple mood (Happy/Default/Sad) and head angle.

The historical baseline table records what the code did during that study:

| Symptom | Mechanism in the code |
|---|---|
| Shake "invisible" | Onset requires window RMS > 5000 mm/s² **and** gyro > 2 rad/s for 3 samples (`shake_detector.py:143-188`). Reactions are prepared procedural clips bounded by the `secousse` exception (head 12–26°, lift 34–44 mm, ≤ 2 s; [motion protection](motion-protection.md#bounded-exception-for-shaking-4-december-2026)); groggy is ≈ 0.95 s with head 14→23° (`sequences.py:201-202`). Routing to the brain requires companion enabled and no game (`session/companion.py:334-336`). |
| Pickup without body | Any clip while the pickup flag is set is built `still` (eyes and sound only): `session/clips.py:353`. |
| Put-down dropped | `_companion_react` returns silently for any non-shake situation during the shake priority window (`session/clips.py:301`); `_shake_story` returns `[]` while `shake_until` is pending (`brain.py:941-947`). No retry, no journal entry. |
| Face present = silence | After a 45 s greeting cooldown, the face branch of `_interactions` ends in `return []` (`brain.py:709-710`), which also prevents idle life (`brain.py:1255-1267`) from ever running. |
| Sparse idle | `IDLE_MIN, IDLE_MAX = 30, 60` s (`brain.py:203`), and idle is reached only when nothing above returned. |
| Historical invitation routing | `face_play` says "shall we play?" without arming the tap window; only `invite_game` and `face_known_replay` arm it (`session/brain_loop.py:405-407, 473-478`). `invite_game` requires `needs.jeu < 0.3` and a face (`brain.py:694`). |
| Cube never seen | Unknown root cause. Candidates: camera duty cycle 4 s on / 12 s off (`session/hands.py:26-27`), glance only when head > 8° (`session/cube_activities.py:60-71`), lighting, distance, marker matching. Looks are counted but not classified. |
| Sleeping cube | Connection is attempted only for cubes advertised in the last 15 s (`session/cubes.py:585-601`); a sleeping cube is never requested and its state is not shown. |
| Stuck | No obstacle map (`obstacles_mm: []`, `session/docking.py:472,543`, `session/cube_activities.py:468`); obstacle reaction only inside exploration; repeated `stuck_over` is a help request, not an escape. |
| Moods unused by animations | `TriggerLibrary.pick` and `.variants` keep only `Mood == 'Default'` entries (`reactions.py:203-229`). |
| Frustration not embodied | Low confidence only produces hesitation or giving up wheel activities (`brain.py:386-412`). |

## 2. Principles

These are normative for every lot below.

1. **Interruptive.** A physical or social event preempts idle life,
   freeplay, exploration and search immediately. Only Stop, safety reflexes,
   an explicit user command, a running game or sequence, and enrollment rank
   above it. A game or sequence that ranks above still records the event
   (rule 4).
2. **Redundant.** Every important state is expressed on at least two
   channels among eyes, head, lift, sound and cube/backpack lights, so that a
   missing channel (night quiet mode, near an edge, held in hand) never makes
   the reaction invisible.
3. **Never silent for long.** While awake, off Stop and not asleep or in
   rest, the robot produces a visible action at least every 30 s, and with a
   face present at least every 20 s (targets for P1; P0 only removes the
   silent drops).
4. **No event consumed then dropped.** A detected event is either turned
   into a visible reaction, **deferred** with a bounded expiry and retried,
   **merged** into a stronger reaction already playing, or **refused** with a
   journaled reason code. Silent `return` on an event path is a defect.
5. **Visible reaction or logged refusal.** The first visible packet of a
   physical reaction (shake, pickup, put-down, tap, cube tapped) targets
   ≤ 300 ms after detection at P95 (the existing touch/radio target in
   [evaluation protocols](evaluation-protocols.md)). Long or catalog
   animations may follow the fast onset.
6. **Readability over subtlety.** Gradations must be perceptibly different:
   a hard shake, a soft shake and a put-down must be recognizable by an
   observer without looking at the journal.
7. **Safety unchanged.** `MotionGate` owns every motor command; Stop is
   absolute and Resume user-only; the 600 ms wheel-command lease is kept;
   animations play whole (never truncated to fit a timer); tracks stay
   removed from companion clips (`motion=False`); no LLM is involved in any
   reaction, choice or motor command; `--no-companion-wheels` removes every
   wheel action introduced here while keeping head, lift, eyes, voice and
   lights.
8. **Deterministic and inspectable.** Choices are deterministic or
   seeded-random over closed repertoires. Every choice journals its reason;
   freeplay journals its top scores.

## 3. P0 — Interruptive, readable reactions

P0 items are defect corrections and are on by default once merged. Every
threshold below is **provisional** until measured on the robot (§8).

### 3.0 Trigger-first animations (SDK lesson)

The Cozmo SDK guidance is explicit: play **animation triggers**
(`play_anim_trigger`), not individual animation names, because a trigger is a
weighted group of variants and that variety is what makes the robot feel
alive; `ignore_body_track` exists to keep a reaction readable while the body
is otherwise engaged, and behaviors are the SDK's freeplay layer. Cozmonaute
already resolves triggers from the user's local `AnimationTriggerMap.json`
(`cozmonaute/reactions.py`, `TriggerLibrary`: weighted pick, head-angle
variants, repeat avoidance), but coverage is the defect: at `c9d42dc`,
**43 of 91 reactions declare no trigger at all** (`Reaction((), ...)`) and
fall back to small home-made sequences — including `robot_shaken`,
`robot_dizzy`, `robot_groggy`, `robot_annoyed` and most `game_*` reactions.
That is exactly the field perception of 2026-12-15: reactions dispatched,
nothing readable seen.

P0 therefore includes a trigger-coverage pass: every physical and game
reaction names at least one trigger (gradations where the catalog has them,
e.g. Dizzy soft/medium/hard), the home-made sequence stays only as the
no-catalog fallback, and a test asserts no P0 reaction is trigger-less.
Variety rules: weighted pick with per-clip cooldown and no immediate repeat
(§4.5), `vary=True` where several trigger families fit. The animation
explorer lesson applies too: when choosing triggers, inspect the local
catalog (names, durations, body track) instead of guessing; durations feed
the ledger so a reaction is never cut by the next one.

### 3.1 Reaction ledger (foundation)

A small pure helper (proposed `cozmonaute/reaction_ledger.py`) and its
session use, making rule 4 enforceable and testable.

- Every physical or social event that should be visible creates an entry
  `{situation, detected_at, expires_at, priority, source}`.
- Dispatch outcomes are closed codes: `played`, `merged`, `deferred`,
  `refused:<reason>`, `expired`. Reasons are closed too: `stop`,
  `not_awake`, `disconnected`, `stale_telemetry`, `companion_off`, `game`,
  `sequence`, `enrollment`, `gate_refused`, `edge`, `quiet_night`,
  `clip_unavailable`, `superseded`, `tap_never_starts`, `game_locked`,
  `shake_priority`.
- A transiently blocked reaction (clip in progress, clip being built, shake
  priority window, gate busy) is **deferred** and retried each tick until
  `expires_at` (default 1.5 s for physical events, 3 s for social ones).
  A landing during a shake triggers the groggy aftermath (§3.2). Both
  groggy and ordinary landings retry transient pickup, fall and cliff flags
  for up to 1.5 s, including placement on the charger. Repeated detections
  share the original deadline. Recovery waits for queued or building groggy
  clips and their playback. A new pickup and landing during grogginess or
  after recovery in hand gets its own landing reaction.
- Expired and refused entries are journaled (category `robot.reaction`) and
  counted in status: per situation, played / merged / refused / expired and
  P50/P95 detection→first packet latency.
- Existing silent returns become ledger outcomes: `session/clips.py:301`
  (shake priority), `:324` (cliff flag), `:317` (greeting busy),
  `_try_play_companion_clip` early returns, `brain_loop` suppression
  (`session/brain_loop.py:358-364`), and `_detect_robot_shake` when the brain
  is disabled or a non-shake game is active (`session/companion.py:334`).

### 3.2 Shake: one relaxed onset, three grades, loop, frank groggy

Detection (`shake_detector.py`):

- Replace the AND of RMS and gyro with a **single onset score**
  `s = max(rms / RMS_ONSET, gyro_peak / GYRO_ONSET)` over the existing 0.5 s
  window, onset when `s ≥ 1` for the existing 3 consecutive samples. Keep
  gravity tracking, own-motion exclusion, fall exclusion and refractory
  logic unchanged. Initial provisional values to be measured: `RMS_ONSET`
  3500 mm/s², `GYRO_ONSET` 1.5 rad/s.
- Expose a **grade** each tick: `soft` (`1 ≤ s < 1.8`), `medium`
  (`1.8 ≤ s < 3`), `hard` (`s ≥ 3`), plus the existing
  `still_shaking`/`shaking_now`/`ended`. The brain already keeps
  `shake_load` and `shake_peak`; grade boundaries reuse them for the
  aftermath (`brain.py:925-926`).
- False-positive guard: walking while carrying the robot, a tap on the
  table and the robot's own animations must stay below onset. Regression
  fixtures are recorded IMU traces (§7).

Reaction (`brain.py` `_shake_story`, `session/clips.py`):

- Onset: the prepared fast clip within 300 ms (existing path, measured
  3.6 ms), chosen by grade: startle (soft, 0.8 s), dizzy (medium, 1.1 s),
  annoyed (hard, 1.3 s). The medium and hard clips move the head through
  12–26° and sweep the lift 8 and 10 mm respectively.
- **Loop while shaken**: renewal every 1.0–1.5 s while `shaking_now`, with
  escalating variants (dizzy → annoyed → protest), capped by the existing
  `SHAKE_MAX_RENEWALS`. Each renewal is a fresh gate request, as today.
- **Clean stop at put-down**: the moment the robot is on its treads and not
  held, the held loop ends (clip cancelled through the gate), then the
  **groggy** phase starts on the ground.
- **Frank groggy, 1.5–3 s**: on the ground the robot is no longer carried,
  so the groggy phase does not need the `secousse` exception. It plays under
  the ordinary `compagnon` origin (head and lift allowed, tracks stripped):
  if the user's catalog provides dizzy-reaction triggers of matching grade,
  play one whole; otherwise a procedural groggy of 1.5 s (soft/medium) or
  3 s (hard) with wobbling head, lowered lift, half-closed eyes and a
  descending vocalization. Then recovery (shake-off, blink, small sound).
- Put-down inside a shake episode is part of the story: it produces the
  groggy, never a silent drop. Put-down outside a shake episode is §3.3.
- Amplitudes and speeds of the **held** clips stay inside the `secousse`
  exception. If robot trials show they are still unreadable, widening the
  exception requires an amendment to
  [motion protection](motion-protection.md) in the same PR (new provisional
  bounds, tests for the strict profile); this spec does not pre-authorize it.

### 3.3 Pickup, held, put-down

- **Pickup**: head and lift move, not only eyes. Because the gate refuses
  ordinary motor commands while carried, held reactions use a **bounded
  handling exception**: same rules as the `secousse` exception (clip-only,
  `AnimHead`/`AnimLift`/`DisplayImage`/`OutputAudio`, strict profile,
  revoked on falling, link loss, stale state and Stop, lease ends at the
  clip deadline). Proposed implementation: allow the prepared pickup and
  held clips under origin `secousse` (renamed in documentation as "handling
  reactions"), with the existing bounds. This is a contract change: the PR
  amends [motion protection](motion-protection.md) and its tests.
  `session/clips.py:353` (`still` when the pickup flag is set) then applies
  only to clips outside that whitelist.
- **Held**: every 6–10 s while held and calm, a held variant (look around,
  lift wiggle, content sound); agitated → wriggle/protest variant. Reuses
  `HELD_REPEAT` (lowered from 10 s) and the ledger.
- **Put-down without shake**: a whole put-down animation on the ground
  (`compagnon`), or the procedural fallback with head and lift; never dropped
  (ledger). Placed on charger keeps its own reaction.
- **Groggy after a long or rough handling** (held > 20 s, or orientation
  changes while held, or a fall): a short groggy (1.5 s) before resuming.

### 3.4 Cliff

- The reflex is unchanged (`edges.py` `CliffRetreat`,
  `session/edge_safety.py`). Expression is added **after** the retreat:
  once the cliff flag clears and the retreat ends, play the `cliff` reaction
  once per episode (startle, look down then up, backing sound). During the
  retreat, eyes and sound only.
- The `flags & 0x4000` drop (`session/clips.py:324`) becomes a ledger
  deferral for the `cliff` reaction and a `refused:edge` outcome for others.
- With wheels disabled the retreat does not exist; the reaction still plays
  (head/eyes/sound only, no lift swing near the edge, as today).

### 3.5 Cube tapped, moved, shaken

- **Tapped** (connected cube), in order of precedence.
  1. A game that owns the cube handles the tap as game input.
  2. Any other tap is an ordinary interaction and feeds the `cube` reaction
     (look toward the cube if its pose is known, eyes and sound otherwise).
     It never starts a game, invitation or not (#91, #93); the ledger
     records `refused:tap_never_starts` for game acceptance.

  Games start only from the interface (§3.6).
- **Moved** (not tapped, not shaken): within 300 ms, turn head and eyes
  toward the cube's last known pose (or a quick look-around if unknown),
  then a short `notice` reaction. Throttle per cube (8 s, as
  `CUBE_COOLDOWN`), not the 30 s `NOTICE_COOLDOWN`.
- **Shaken**: unchanged `cube_startle`, through the ledger.
- Cube lights acknowledge state: blue while Cozmo looks for/at the cube,
  green when it wants an interaction (fact from the original app; exact
  colours remain local choices).

### 3.6 Game invitations are display-only

- A cube tap never starts a game, even during an invitation (#91, #93).
  An invitation reaction
  (`invite_game`, `face_play`, `face_known_play`, `face_known_replay`,
  `sign_play`, `game_invite`), once its audible clip is admitted, publishes an
  18-second display-only offer (`companion.episode.offer`) that points to
  the Games page. Stop, cancellation, interruption and a game started from
  the interface clear it. The set is kept once in `session/brain_loop.py`.
- The game offered is the one named in the phrase when there is one; Green
  Light otherwise.
- `invite_game` is no longer gated on `needs.jeu < 0.3` alone: when a face is
  present and a cube connected, an invitation is eligible on the play
  cooldown with probability rising as `jeu` falls (P1 chooser takes this
  over; P0 lowers the gate to `jeu < 0.6`).

### 3.7 Sleeping cube: wake and visible state

- Cube state is shown in the interface and in status: `connected`,
  `advertising`, `saved but silent` (not advertised for > 30 s),
  `connecting`, `failed`.
- A saved cube that reappears in advertisements after being silent is
  connected **immediately**, bypassing the 30 s per-cube retry backoff once
  (`session/cubes.py:598`), still respecting slot and pending-request rules.
- When no cube is connected for > 2 min while awake and companion-enabled,
  Cozmo expresses it (look-around, "where is my cube?" phrase, at most every
  10 min) and the interface shows "Tap or move your cube to wake it".
- Whether a sleeping cube can be woken by radio from the robot side is
  **unknown** (§8). Until measured, P0 does not attempt it.

### 3.8 Cube-seen reliability: diagnosis first, then criteria

The fix depends on a cause not yet known; this item is diagnostic first.

- Classify every look in `_watch_cubes` with a closed code: `no_image`,
  `stale_image`, `pose_mismatch`, `camera_paused`, `head_too_high`,
  `no_marker_candidate`, `candidate_unmatched`, `matched_not_cube`,
  `pose_rejected`, `seen`. Status exposes counts and the last 20 codes
  beside the existing `cube_watch.looks`.
- Optional local frame capture for diagnosis only: off by default,
  explicit opt-in from the interface, at most 50 frames, stored under the
  user data directory, listed with the other erasable personal data, never
  committed. Frames feed an offline bench through `markers.py`.
- While a cube is connected and not seen for > 60 s, the camera duty cycle
  (`session/hands.py:26-27`) and the head-down glance
  (`session/cube_activities.py:60-71`) must leave at least one fresh frame
  every 3 s with the head between −10° and 0°.
- Acceptance (robot, normal room lighting): cube 15–40 cm ahead within
  ±30° of the camera axis, head −10…0°: `seen` within 3 s in ≥ 9/10
  placements; at 40–60 cm in ≥ 7/10. Below that, the lot ships diagnostics
  only and records the measured failure mode.

### 3.9 Stuck escape: back up and pivot

- A pure escape planner (proposed in `explore.py` or a small
  `cozmonaute/escape.py`) triggered by **stuck evidence** outside
  exploration: repeated bump reports, commanded wheel speed with no pose
  progress for ≥ 1 s, or a tilted posture that is not one of the
  self-righting cases.
- Manoeuvre, at most 3 attempts per 60 s: back up 40–60 mm, pivot 30–60°
  away from the last bump side (or alternate sides), short forward probe;
  each step under origin `compagnon`, ≤ 0.6 s leases, `backup_room` and
  edge checks from `edges.py`, refused near a known edge.
- Visible throughout: effort sounds and eyes; success → relief; three
  failures → a clear help request (existing `stuck_*` reactions) and no
  more wheel attempts until moved or touched.
- `--no-companion-wheels`, on charger, held, Stop or stale telemetry: no
  manoeuvre, help request only.
- The posture actually reported behind the charger in #87 is unknown
  (`stuck_over` implies upside down, on back or on face). L0 must log
  accelerometer, pitch and flags at every `stuck_*` reaction before this
  planner is tuned.

## 4. P1 — Never silent for long

P1 changes the character of the companion. It ships behind one flag,
`COZMONAUTE_ALIVE_FREEPLAY=1` (default off), and becomes the default only
after the robot acceptance of §6 with the maintainer.

### 4.1 Social micro-activities while a face is present

- Replace the terminal `return []` of the face branch
  (`brain.py:709-710`) with a micro-activity scheduler: every 10–20 s with a
  face present, one of: gaze shift between faces or to an object and back,
  blink/squint, head tilt, short vocal comment, glance at a visible cube,
  fist-bump offer (lift free, no cube held), invitation to play
  (display-only offer, §3.6), short "fun" animation.
- Never the same micro-activity twice in a row; variants through the
  existing `VariantChooser`.
- Agitated, night or quiet phase: only calm micro-activities (gaze, blink,
  slow head tilt), never none.
- Greeting rules, stranger shyness and gift logic are unchanged and keep
  their priority.

### 4.2 Idle every 15–30 s

- `IDLE_MIN, IDLE_MAX` become 15–30 s. Idle in place costs little battery;
  wheel activities keep their own cooldowns (the 2026-11-14 battery pace
  decision concerned wheels).
- Idle runs whenever nothing higher returned, including with a face present
  (the face branch no longer swallows the tick).

### 4.3 Embodied boredom

A boredom level `b ∈ [0, 1]` in brain memory rises with time since the last
interaction or successful activity (provisional: +1 over 3 min), resets
partly on interaction (−0.5) or success (−0.3).

| Level | Expression |
|---|---|
| `b ≥ 0.3` | bored intro/outro animations, sighs, looking around for someone or a cube |
| `b ≥ 0.6` | attention request toward the last face or around; game challenge if a cube is connected (display-only offer, §3.6); short "doodle" in the eyes |
| `b ≥ 0.85` and ignored ≥ 30 s | brief tantrum in place (≤ 3 s, head/lift/eyes/sound), then a sulk and a calmer activity; at most once per 10 min |

Boredom feeds the freeplay boredom multiplier (§4.4). Wheel-based boredom
activities (wheelie, cube push) are P2.

### 4.4 Freeplay chooser by score

A pure module (proposed `cozmonaute/freeplay.py`) replacing the fixed order
of sections 4–5 of `_step` (`brain.py:1209-1267`) when the flag is on.

- Candidate activities (closed set): `social_micro`, `idle_anim`, `fun`,
  `look_around`, `explore`, `look_for_cube`, `play_cube`, `invite_game`,
  `search`, `bored_request`, `rest`. Eligibility reuses today's conditions
  (wheels, charger, battery, agitation, night, stage, unlocked games).
- Score:
  `score = base(context, needs, simple mood)
           × (1 − repetition_penalty)
           × boredom_multiplier
           + continuation_bonus + bandit_term + curiosity_term + noise`
  - repetition penalty: decays over the last N choices (provisional
    0.5 for the last, 0.25 for the one before);
  - continuation bonus: for the running activity while it progresses;
  - boredom multiplier: `1 + k·b` on stimulating activities (`k` = 1.5);
  - `bandit_term`: the existing UCB score for its arms
    (`goal_bandit.py`), when `COZMONAUTE_GOAL_BANDIT=1`;
  - `curiosity_term`: the existing bounded bonus for cube skills
    (`curiosity.py`), when `COZMONAUTE_CURIOSITY=1`;
  - noise: seeded, small (σ = 0.1 of the score range).
- Activity cap: 60 s default per activity, then re-choose.
- The top three candidates and their terms are journaled.
- Interruptions (§3) always preempt; the chooser only fills idle time.

### 4.5 Simple mood wired to animation variants

- `moods.py` gains a projection `simple_mood(values) → 'happy' |
  'default' | 'sad'` (provisional: mean of `confiance`, `envie_de_jouer`,
  `calme` > 0.35 → happy, < −0.35 → sad), with hysteresis.
- `TriggerLibrary.pick`/`.variants` (`reactions.py:203-229`) prefer entries
  whose `Mood` matches the simple mood, falling back to `Default`, instead of
  keeping `Default` only.
- Per-clip cooldown: honor a cooldown field when the local group entry
  carries one; otherwise a clip is not replayed within 60 s if another
  variant exists. Extends `VariantChooser` (`expression.py:120`).

### 4.6 Frustration, two levels

- Failures counted in a sliding 5-minute window: `look_for_cube` not found,
  exploration ended by obstacles, cube play failed, escape failed, game lost.
- Level 1 (2 failures, or `confiance < −0.3`): frustrated reaction after the
  failure (sigh, head drop, grumble), then the failed activity gets an extra
  repetition penalty.
- Level 2 (4 failures, or `confiance < −0.6`): short tantrum in place (same
  bounds as §4.3), then a deliberate change of activity or rest.
- Success or praise lowers the count. Hesitation (`_hesitant`) stays.

### 4.7 Needs expressed

- `jeu < 0.3`: play request (look at cube or person, request animation,
  display-only offer), at most every 5 min.
- `entretien < 0.3`: repair/maintenance request, at most hourly (already a
  suggestion at `brain.py:1251-1253`, made visible).
- Energy keeps its battery reactions; low battery is expressed before the
  return, not only stated.

## 5. P2 — Framed, not for immediate implementation

Each needs its own spec update or issue before implementation.

- **Cozmo as a fellow player (#84)**: body reactions on round start,
  success, failure, game end; Green Light anticipation posture, false-start
  reaction, celebration/tantrum; bounded repositioning between rounds;
  comments through i18n; new game action types through `drain_actions()`;
  Stop cancels queued reactions; tap timing unchanged. Prerequisite: P0
  ledger and §4.5 mood variants.
- **Obstacle map including the charger**: charger footprint and known cube
  poses as obstacles in `navigation.FloorMap` (`obstacles_mm`), obstacle
  reaction in every drive, rotation-blocked recovery; replaces the reactive
  escape of §3.9 as the first line.
- **Singing** and **full peekaboo**, using triggers present in the user's
  local catalog; **complete fist bump** (success / left hanging, expiry,
  cooldown, refused when holding a cube); **cube light triggers** per
  reaction; **wheelie** and cube-push boredom activities (wheels, edges and
  cube pose freshness required).

## 6. Architecture and wiring

### 6.1 Where each piece goes

| File | Change |
|---|---|
| `cozmonaute/reaction_ledger.py` (new, pure) | Entries, deferral, expiry, merge, closed outcome codes, counters. |
| `cozmonaute/shake_detector.py` | Onset score, grade, provisional constants; recorded-trace tests. |
| `cozmonaute/brain.py` | `_shake_story` grades, loop and put-down merge; held repeat; face branch no longer terminal (P1); idle constants (P1); boredom and frustration in `_Memory`; call to freeplay when flagged; invitation eligibility (§3.6). Stays pure. |
| `cozmonaute/freeplay.py` (new, pure) | Scoring chooser (§4.4). |
| `cozmonaute/escape.py` or `explore.py` (pure) | Back-up and pivot planner (§3.9). |
| `cozmonaute/reactions.py` | New situations (graded shake, held variants, frank groggy, bored levels, tantrum, frustration, needs requests, cube moved look); mood-aware `TriggerLibrary`. |
| `cozmonaute/expression.py` | Per-clip cooldown in `VariantChooser`. |
| `cozmonaute/moods.py` | `simple_mood` projection. |
| `cozmonaute/sequences.py` | Procedural fallbacks: graded groggy, held, put-down with head and lift. |
| `cozmonaute/protection.py` + [motion-protection.md](motion-protection.md) | Handling-reaction whitelist under the bounded exception (§3.3); no other new origin. |
| `cozmonaute/session/clips.py` | Silent returns → ledger; `still` rule narrowed; groggy under `compagnon`; first-packet latency for all physical reactions. |
| `cozmonaute/session/companion.py` | Shake routing outcomes when brain off or game active; held/put-down timing. |
| `cozmonaute/session/brain_loop.py` | Invitation set publishes the display-only offer (formerly armed the tap window); suppression → ledger; escape and freeplay dispatch. |
| `cozmonaute/session/cubes.py` | PR #88; tap precedence; sleeping-cube state and immediate reconnect. |
| `cozmonaute/session/cube_activities.py`, `session/hands.py` | Look classification, frame capture opt-in, fresh-frame guarantee. |
| `cozmonaute/session/edge_safety.py` | Post-retreat cliff reaction. |
| `cozmonaute/session/status.py` | Ledger counters, look histogram, cube state, boredom, simple mood, freeplay top scores. |
| `frontend/ts/` (+ rebuilt `cozmonaute/static/*.js`) | Cube state and "wake your cube" hint; reaction counters in diagnostics. |
| `cozmonaute/locales/fr/` | Every new source string, through `_()`/`N_()` and `t()`. |
| `README.md`, [character-states.md](character-states.md), [animations-sounds.md](animations-sounds.md) | Behavior documentation once each lot ships. |

### 6.2 Invariants for every lot

- All motion goes through `MotionGate`; reactions reuse `motion.play_clip`,
  `motion.head`, `motion.lift`, `motion.wheels` with existing origins.
  Only the handling-reaction whitelist (§3.3) extends an exception, through
  a contract amendment.
- Stop cancels deferred ledger entries (outcome `refused:stop`), escape
  manoeuvres and freeplay; nothing resumes after Resume without a fresh
  observation.
- Catalog animations play whole; their duration is accounted for by
  `companion_busy_until`, never cut.
- `companion_wheels == False` (`--no-companion-wheels` /
  `COZMONAUTE_NO_COMPANION_WHEELS=1`) sets `wheels_allowed` false: escape,
  exploration, cube approach and wheel-based boredom are ineligible; head,
  lift, eyes, voice and lights remain.
- No LLM call in any path of this spec.
- Original resources only from the user's local installation; procedural
  fallbacks must make every reaction visible without them.

### 6.3 Historical flags and defaults

| Flag | Default | Scope |
|---|---|---|
| none | on | P0 lots (defect corrections). |
| `COZMONAUTE_ALIVE_FREEPLAY=1` | off, then on after §7 acceptance | §4.1–4.4, 4.6, 4.7. Mood variants (§4.5) are on by default since they only change which variant plays. |
| `COZMONAUTE_GOAL_BANDIT`, `COZMONAUTE_CURIOSITY` | unchanged | Feed terms into freeplay when both are on. |
| Cube look frame capture | off, interface opt-in | §3.8, local personal data, erasable. |

## 7. Historical implementation lots

One lot = one PR, with tests on fakes and the simulator. Robot criteria
are checked with the maintainer present, following
[docs/protocols/](../protocols/) and frozen before the trial. Automated
checks never count as robot validation.

| Lot | Content | Depends on |
|---|---|---|
| **A0** | Reaction ledger, silent-return audit, status counters, posture logging at `stuck_*`, cube look classification (diagnostics only) | — |
| **A1** | Tap handling and display-only invitations (§3.6). Game starts require the interface. | A0 (ledger for refusals); can land before A0 if #88 merges first |
| **A2** | Shake grades and loop, frank groggy on the ground, put-down merged | A0 |
| **A3** | Pickup/held/put-down with head and lift; motion-protection amendment | A0, A2 |
| **A4** | Cliff post-retreat reaction; cube moved/tapped/shaken expressions; cube lights | A0 |
| **A5** | Sleeping-cube state and reconnect; cube-seen fix according to A0 findings | A0 |
| **A6** | Stuck escape | A0 (posture data from the robot) |
| **B1** | Face micro-activities, idle 15–30 s (flag) | A0 |
| **B2** | Simple mood variants, per-clip cooldown | — |
| **B3** | Freeplay chooser with bandit/curiosity terms (flag) | B1 |
| **B4** | Boredom, frustration, needs expressed (flag) | B3 |

Suggested order: A1 → A0 → A2 → A3 → A4 → A5 → A6 → B2 → B1 → B3 → B4.

### 7.1 Automated tests per lot

- **A0**: every former silent path yields a ledger outcome (table-driven
  test over `_companion_react` gates); deferral retries then expires; Stop
  clears deferred entries; status exposes counters; look codes for synthetic
  images (no image, stale pose, no marker, marker seen).
- **A1**: PR #88 tests; each invitation situation publishes the display-only
  offer (superseded tap window: no tap starts a game); refusals journaled;
  tap during cube search cancels it; `ObjectMoved` does not start a game.
- **A2**: `test_shake_detector.py` with recorded traces (soft, medium, hard,
  carrying while walking, table tap, own animation) → onset/grade/no onset;
  `test_shake_story.py`: loop renewals capped, put-down inside episode
  → groggy, never dropped; groggy duration by grade; groggy clip under
  `compagnon` with no tracks; first packet ≤ 300 ms in the fake session.
- **A3**: gate accepts only whitelisted handling clips while carried,
  within bounds; revoked on falling, link loss, stale state, Stop; put-down
  outside shake always plays or is journaled.
- **A4**: cliff reaction after retreat only, once per episode; cube moved
  → head toward known pose; tap precedence unchanged for games.
- **A5**: silent saved cube shown; reappearing advertisement connects at
  once; expression throttled.
- **A6**: planner unit tests (bump side, attempts cap, edge refusal);
  session: no wheels with `companion_wheels=False`, on charger, held, Stop;
  simulator scenario robot against an obstacle → escape or help request.
- **B1–B4**: simulator scripted 10-minute sessions with and without a face:
  maximum gap between visible actions ≤ 20 s with a face and ≤ 30 s
  without (flag on); no immediate repetition; chooser deterministic under a
  seed; boredom and frustration thresholds; flag off = today's behavior
  (golden test on `CompanionBrain.step`).

Commands per [AGENTS.md](../../AGENTS.md): focused test file, full Python
suite, interface tests and `npm run check:js` for frontend lots,
`scripts/check_locales.py`, `scripts/check_doc_links.py`.

### 7.2 Robot acceptance with the maintainer (from #86)

| Lot | Criterion |
|---|---|
| A2 | Shake gently then hard: immediate, graded, distinguishable reaction; put-down gives a frank groggy then recovery; 10/10 trials. |
| A3 | Pick up and put down 5 times: head, lift and sound each time, no silence; ledger shows 0 expired. |
| A1 | Superseded (#91/#93): after an invitation, the offer is shown and a tap on any cube starts no game, 5/5; taps feed the ordinary cube reaction 5/5. |
| A4 | Push the robot to an edge (held ready): retreat then visible reaction; move and tap the cube: head turns toward it each time. |
| A5 | Cube asleep: state shown; moving it reconnects within 10 s; §3.8 detection criteria met or failure mode documented. |
| A6 | Robot against the charger or a book: escape or clear help request within 10 s, no block > 10 s without visible recovery attempt. |
| B1–B4 | Seated in front 3 min without touching: ≥ 6 visible micro-reactions, no silence > 30 s. Alone 5 min with cubes: at least one cube interaction. Lose/win a game (after #84): celebration or tantrum and a replay offer. |

Every trial records the ledger counters, latency P50/P95, gate refusals,
battery drop over the session and the maintainer's verdict.

## 8. Risks, unknowns, out of scope

### 8.1 Risks

- **False shake onsets** after relaxing the threshold (carrying, walking,
  table knocks): mitigated by recorded-trace regression tests and own-motion
  exclusion; thresholds stay provisional.
- **Annoyance and battery**: more frequent idle and micro-activities may
  tire people and the battery (3.8 → 3.6 V in 30 min with constant activity,
  2026-11-14). Mitigated by in-place activities, quiet phases, calm
  variants, wheel cooldowns unchanged; measured per session.
- **Tap ambiguity**: removed with the tap window (#91/#93); every cube, lamp
  included, remains an ordinary input.
- **Safety contract drift**: the handling-reaction whitelist widens what
  runs while carried. Mitigated by keeping the `secousse` strict profile,
  bounds and tests, and by amending the contract in the same PR.
- **Escape near edges or the charger**: wheels near unknown geometry.
  Mitigated by short leases, `backup_room`, edge refusal, attempt cap and
  help request; the obstacle map (P2) is the real fix.
- **Interaction with bandit/curiosity**: learning terms could dominate the
  chooser; bounded as additive terms with journaled values.
- **Scope**: P1 changes character; the flag and golden test keep today's
  behavior reachable.

### 8.2 Unknowns to measure on the robot

- Original accelerometer/gyro thresholds and shake grade boundaries; IMU
  noise generated by the new held clips.
- Gaze policy of the original (fixation and saccade timing), boredom onset
  delay, per-trigger timeouts, fist-bump probabilities, frustration
  thresholds; exact behavior → animation-trigger choreographies.
- Posture and flags when stuck behind the charger (`stuck_over` in #87).
- Root cause of the cube never seen (A0 codes); whether lighting, distance,
  head angle or duty cycle dominate.
- Whether a sleeping cube can be woken by radio from the robot side.
- Whether the original returned autonomously to the charger on low battery.
- Battery cost of P1 cadence over a 30-minute session.

### 8.3 Out of scope

- Any LLM in reactions, choices or motors; deliberation stays as in
  [natural behavior](natural-behavior.md).
- New games; Cozmo tapping a cube itself to start or score (#84).
- Changes to the pinned PyCozmo fork.
- Redistribution of original animations, sounds or data; procedural
  fallbacks remain the shipped baseline.
- Unsupervised autonomous use; physical trials stay supervised.
