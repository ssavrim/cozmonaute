# Shared motion protection

*Contract implemented by `MotionGate`, with an explicit migration profile to preserve existing
behavior (see "Accepted deviations"). Prerequisite for motor learning (step 7). See the
[roadmap](../ROADMAP-REALISM.md).*

## Problem

Today (code as of 24 November 2026), motion commands are scattered: about 90 calls in
`robot.py` (driving, person search, exploration, cube play, retreat, cube search, returning to and leaving the
charger, navigation, sequences, games) and one in `firmware_dock.py`. Each path has its own state
(`charger_exit`, `docking`, `charger_search`, `navigation`, `program`, `game`, `cube_play`, ...) and its own
checks. Stop cancels them one by one. Project rules (Stop always works, wheels cut off after 600 ms
without a command, short and slow movements, handling disconnection, low battery, pickup,
turnover and cliffs) are enforced path by path, rather than by construction.

Since December 2026 these paths live in the session modules of
[`cozmonaute/session/`](../../cozmonaute/session/__init__.py), one per domain (for example `docking.py`,
`companion.py`, `cube_activities.py`, `navigating.py`); `robot.py` keeps `RobotSession`, the motion gate glue,
connection, telemetry, the command pipeline and the watchdog.

Motor learning will add trials decided by Cozmo himself: these must not become another path with
its own checks.

## Rule

**Every command that moves the wheels, head or lift goes through one controller, `MotionGate`.** No other code
calls `drive_wheels`, `set_head_angle`, `set_lift_height`, docking commands or an animation
with wheel motion directly.

## Motion request

`gate.request(origine, mouvement, limites=None)` returns a **lease** (accepted) or a **refusal** with its reason in
French. Here, `origine`, `mouvement`, `limites` and `bail` mean origin, motion, limits and lease.
The lease is renewed by `gate.renew(bail)` at least every 0.6 s; without renewal, the gate
stops the motors (the 0.6 s lease on wheel commands also remains on the command side).

| Origin | Priority | Examples |
|---------|----------|----------|
| `arret` | 0 (absolute) | Stop button, disconnection |
| `securite` | 1 | edge retreat reflex, stop on cliff or pickup |
| `secousse` | 1.5 | short body reaction clips, head and lift only |
| `redressement` | 1.6 | sole original rollover clip from the back, including tracks |
| `interface` | 2 | manual driving, requested navigation |
| `sequence` | 3 | LLM sequence, program, game |
| `compagnon` | 4 | search, exploration, cube play, return to charger |
| `animation` | 4 | animation played with its wheel motion (currently none: `motion=False`) |
| `apprentissage` | 5 | motor learning trials |

Only one motion is active. A higher-priority request interrupts the current motion (which receives the reason);
a request of equal or lower priority is refused while it lasts.

## Checks

On acceptance, then at every renewal and every new robot state during motion, in this order:

1. **Stop**: has the stop latch been released? (see below)
2. **Link**: robot connected; last state received less than 0.6 s ago.
3. **Body**: neither picked up, falling nor overturned.
4. **Cliff**: no cliff detected (except retreat from the `securite` origin).
5. **Known edges**: moving forward, turning or reversing remains compatible with edge memory (`edges`).
6. **Battery**: below the critical threshold, only `arret`, `securite`, `interface` and return to charger are accepted.
7. **Origin limits** (table below).
8. **Freshness**: perception-guided motion (approaching a cube, following a face) stops if its guiding observation
   is more than 1.5 s old.
9. **Budget** (learning): trial count and total session duration.

A check that fails during motion stops the motors immediately and ends the lease with its reason
(`stopped_by`), recorded in the journal.

## Bounded exception for shaking (4 December 2026)

The explicit `secousse` origin (shaking) receives only prepared startle, dizziness, annoyance
and recovery clips **triggered by the body IMU**. Ordinary startles and a shaken cube
keep a clip without motors, including in the vocalized cache. Wake Me is removed. This origin uses the strict profile, even during migration. The only
accepted packets are `AnimHead`, `AnimLift`, `DisplayImage` and `OutputAudio`; both motor tracks are
mandatory. No direct head, lift, wheel or track command receives this exception.

**Provisional** bounds: head from 12 to 26°, lift from 34 to 44 mm; movements lasting 300 to 600 ms, first target
at 0 ms with at least 350 ms of travel, motor tracks ending before 1 s, full clip (including audio)
lasting no more than 2 s. Successive targets stay below 90°/s and 40 mm/s; the first target, from anywhere
in the physical range, stays below 200°/s and 180 mm/s. A 34 ms tolerance at joins accounts for
the 30 Hz grid, without widening duration, position or speed bounds.

Being carried, overturned and cliff sensor readings during handling are explicitly allowed;
low needs, critical battery and disabled wheels do not block these gestures alone.
Falling, link loss, a state older than 0.6 s and Stop refuse or revoke the lease. The monitor
then stops the motors and cancels the animation and its audio. The lease ends at the clip's calculated deadline;
renewing a lease never postpones this deadline. Every new reaction goes through the checks again.
Every explicit command first ends this lease and cancels the clip, including audio; manual driving
therefore cannot be refused because of this reaction. This exception does not extend to other Companion
reactions or life clips. The session test also checks the strict profile during migration.

Tests check all four clips while carried, the limits, refusal of other commands, revocation
on falling, link loss and stale telemetry, and interruption by Stop. Amplitudes and speeds
still need evaluation on the held robot; IMU noise produced by these new clips has not yet been measured.

## Raw cliff readings near the charger (5 December 2026)

The provisional rule named **"charger raw cliff"** is: front sensor
`RobotState.cliff_data_raw[0] < 100` for at least **150 ms** of consecutive
low samples. A value of 100 does not satisfy the rule. A rise or a
missing value restarts observation; missing raw data forbids a
charger maneuver. As a precaution, two low readings separated by a telemetry gap
also confirm a cliff once they span 150 ms: irregular
intervals greater than 100 ms cannot hide a persistent zero.
The existing state age limit still applies.
`ProtocolClient.cliff_raw` exposes this sample before state events,
without modifying PyCozmo; session telemetry also exports it.

Measurements on 5 December give about 920 on the floor and charger,
153 and 179 during the two platform dips lasting 123 and 104 ms in the
`descente` trace (descent), versus a sustained zero at the real edge. Filtering applies to bounded
exit, reversing within 40 mm of the known or visible charger point,
established contacts, then for **at most 2 s and at most 100 mm** after
contact loss, in the same reference frame. Contacts merely flickering while stationary
trigger neither retreat nor edge memory. Platform dips do not create an edge memory
either. Elsewhere, the cliff flag retains the historical immediate stop.

Each state monitors raw readings on exit and near the ramp on return.
A confirmed cliff stops the motors and ends the maneuver with its reason in
the journal. **Only exit suspends `EnableStopOnCliff`**; it restores it
on Stop, failure or link loss too. Acknowledgment and a state later than
restoration remain required before any new wheel motion. **On return,
firmware protection remains enabled throughout every phase**, including
reversing, final push, flickering contacts and retry: only the application's
flag handling uses raw readings within the bounded area. This rule
does not constitute a new general calibration.
During the grace period after contact loss, a confirmed cliff also stops all
Companion activities, cancels any reflex retreat and is reported
once in the journal, even without a charger maneuver in progress. No table
edge is remembered in this area.

## Self-righting exception from the back (5 December 2026)

The active Companion may try to roll over after **3 s continuously
stationary**: raw z acceleration < −7,000 mm/s², |pitch| ≥ 2.6 rad, wheels
< 1 mm/s, each gyro axis ≤ 0.01 rad/s and the range of each acceleration axis
≤ 150 mm/s² over the whole window. A gap longer than 100 ms or handling
noise restarts the 3 s. Thresholds remain provisional. The
"picked up" flag alone cannot distinguish the cases here: captures also show it
when the robot rests on his back; gyro and stability remain mandatory.

The catalog, clip and signal are prepared and retained in a worker
without commanding motion; decoding blocks neither states nor Stop.
The session revalidates stillness before consuming these resources.
Failed preparation is discarded after an upright return is
confirmed; the next episode reloads the resources. Disconnection
also discards preparation, without rearming an attempt on his back.
Before the attempt, eyes and a 120 ms sound announce it, at least
400 ms before motors start. Only `anim_reacttocliff_turtleroll_04` from the
original resources, prepared with its tracks, is allowed. Variants
01 and 03 and any fabricated replacement are excluded. Without these resources, he
asks for help without moving. Playback retains head, lift and tracks;
its original audio is replaced by the short announcement.

The strict `redressement` origin (self-righting) retains an independent lease of **at most 14 s** (the original clip lasts 12.5 s and its tracks only roll after 6.9 s; the lease is cut off as soon as he is upright),
which cannot be renewed beyond the clip's end. It accepts only the object
prepared by the session from this original name, with `AnimBody`, `AnimHead`,
`AnimLift`, `DisplayImage`, `OutputAudio` and `AnimBackpackLights` tracks, and bounded
durations. No direct wheel, head, lift or packet command receives this
exception, nor do other animations or origins. It allows no
upside-down exploration. The 50 ms monitor maintains surveillance without the session
lock: Stop, link loss, a state older than 100 ms, falling, critical
battery, disabling the Companion or his wheels (`companion_wheels`)
revoke the lease and cancel the clip and its motors. Wheels disabled before
starting: ask for help, no attempt. The gyro requires calm before
the clip; **no gyro threshold interrupts a running clip**, because its own
roll produces strong rotation. Handling during this roll
therefore cannot be distinguished from his own motion using the gyro alone;
other refusals and the lease ceiling remain active.

As soon as **three distinct consecutive states have z > 7,000 mm/s²**, the animation and
motors are canceled while processing the third state, without waiting
for periodic monitoring or the clip's end. At most two attempts; after
a failure, another 3 s of calm are required. Two failures or a safety
interruption lead to asking for help, with no further attempt until three
upright states. Stop retains its latch even after this return upright.
The request for help is visible and audible on the robot as soon as triggered:
eyes and a local 220 ms sound, without head, lift or track motion, even without
original resources or wheel permission. Stop and link loss
forbid this transmission. The brain continues processing observations
on his back; physical reactions and help reminders remain motor-free.
The announcement and self-righting clip alone retain control of animation during
playback. The usual reminder after 8 s remains possible while waiting for help.

**Risk accepted by the user: on his back near a table edge, the
cliff sensor cannot protect this rollover.** The lease therefore explicitly
waives cliff and posture checks for this clip alone. Physical validation
must take place on the floor or on a large surface with restraint ready; mock
tests validate neither perfect discrimination of a motionless hand nor
the clip's mechanical result on the robot.

## Limits by origin (initial values)

| Origin | Wheel speed | Distance / angle per lease | Duration per lease | Additional requirement |
|---------|---------------|---------------------------|----------------|------------------|
| `interface` | 220 mm/s | — | renewed by the user | — |
| `sequence` | those of the sequence (128 steps, 60 s) | 200 mm, 180° per step | 60 s total | — |
| `compagnon` | 100 mm/s | those of the behavior | 30 s | — |
| `animation` | that of the animation | not bounded in advance | 20 s | stop on cliff and pickup |
| `apprentissage` | 40 mm/s | 100 mm, 90° | 3 s | wheels: previously traveled floor (`edges`), 150 mm clearance; at most 20 trials and 10 min per session |

## Priority stop

- Stop (button, keyboard shortcut, command) sets the **stop latch**: the gate stops wheels, head and lift, cancels
  the current animation, ends all leases, and also cancels an ongoing LLM analysis (existing rule).
- While latched, every request is refused except `securite`.
- The latch is released only by the Play (resume) button, which replaces Stop in the header while Stop is latched; no other command,
  sequence, automatic reconnection or learning session releases it.
- Stop is processed even if another motion holds the gate's internal lock (it does not wait for it).

## What the gate does not do

- It does not choose motions (behaviors do that).
- It does not replace PyCozmo's MCP server, which has its own limits and runs in another process;
  Cozmonaute and that server do not drive the robot at the same time.

## Migration

1. Introduce the gate, with origins and limits that reproduce current behavior.
2. Migrate paths one by one, keeping their tests; a test fails if a module calls a
   motion command without going through the gate.
3. Only then add `apprentissage` (learning).

## Tests without the robot

With a simulated client and an injected clock: priority and preemption; refusal while the stop latch is set; stop without
renewal at 0.6 s; each check failing during motion (pickup, cliff, turnover, edge, stale state,
stale observation, battery) stops it within the monitoring period; Stop processed during motion; learning
budget exhausted; no direct calls to motion commands outside the gate.

## Integration and API

`cozmonaute/protection.py` implements the contract with an injectable clock and state provider, without a robot
dependency for tests. `Motion` describes wheels (`left`, `right`, in mm/s), head (`kind='head'`, `value` in radians),
lift (`kind='lift'`, `value` in mm), a clip or a docking packet. The `distance_mm`, `angle_deg` and
`duration_s` fields give the planned bounds; `observed_at` and `perception_guided` identify an observation guiding the
motion; `returning_to_charger` and `retreat` identify the contract's two exceptions. `Limits` can only
tighten origin limits. Speeds hidden in packets and clips are also checked in
the strict profile.

An accepted `Lease` retains its origin, dates, `stopped_by`, reason in French and `stop_not_confirmed`. A
`Refusal` is false in a boolean test and exposes `code` and `reason`. `tick()` and `state_updated()` revoke leases
without renewing them. Outside a session, call `start_monitor()` for a real clock, or `tick()` with
a simulated clock; `close()` also stops any active lease. `stop()` works without taking the arbitration lock; the `arret` origin calls this same stop,
without ever sending a movement command. `resume(user=True)` is the only way to release the latch. A transmission that finishes
after Stop is followed by another stop and retains no lease.
Adapters also check the Stop epoch before and after `renew()`, even if it refuses the lease:
no wheel command or docking signal is sent afterward. If the session lock is occupied, the Stop
command performs an initial stop without waiting, then repeats it under the lock to also cut audio queued between
the two. Without concurrency, one stop suffices.

The state provider supplies the link and its timestamp, body, cliff, critical battery, wheel setting,
`edges_safe`, `known_floor` and `clearance_mm`. Both floor checks may be functions of the motion.
In a session, these checks use `TableMemory` and the current pose: known edges, retreat over previously
traveled footprints and rotation clear of edges. The learning floor check samples footprints along the path and
rotation; the 150 mm margin uses known edges. This does not create detection of unknown obstacles.
Physical limits and sampling intervals remain provisional, to be validated on the robot. Composite clips provide no verifiable footprint trajectory and fail the floor check.
Firmware docking through the `apprentissage` origin remains forbidden. Autonomous discovery uses only the head and lift, without requiring known floor. See [the body contract](body-session.md).

`start_learning_session(user=True)` explicitly opens a session. For H1 only,
`start_learning_session(autonomous=True)` may open the first budget without a human command; this session is
limited to head and lift, and all wheel motion is refused (`learning_autonomous`). The two flags are mutually exclusive.
Limits remain 20 trials and 10 min. Autonomous opening never replaces an existing budget; no
refusal, renewal, monitor or reconnection resets the budget. Every accepted request counts as a trial, even if its transmission
fails. The 10 min are elapsed time since the session opened. Travel and angle are also bounded during
the lease, through conservative integration of wheel commands (provisional track width of 45 mm). This integration does not claim
to measure cube displacement or learning success.

`RobotSession.motion` is the sole transport boundary for motion. Autonomous paths (search,
exploration, cubes, charger, gaze, hands), then navigation, sequences, games and driving use its adapters.
`MediaLibrary.play_animation` receives this gate; autonomous playback without a gate cannot start wheels.
An independent monitor checks leases every 50 ms, even if the session lock is occupied. The docking
controller owns its attempt's lease, independently of receiving `DockingErrorSignal`. Interrupting this
controller also sends `AbortDocking`. The static guard tests method references, packets constructed
before transmission and animation playback through `MediaLibrary`.

## Accepted deviations

The rules and tables above remain the strict profile contract, applied to every `request()` and to
the `apprentissage` origin. Session migration explicitly uses `migration=True` for existing
origins. The following deviations preserve their previous behavior; they do not extend to learning.

- **Historical checks and limits.** Existing controllers keep their link, body,
  battery, edge, observation and duration checks, in their current locations and with their current thresholds. The gate does not add
  strict thresholds: telemetry is notably tolerated for 1.5 s on some paths and 3 s on others,
  searches may exceed the table's 30 s, cube observations have their own timeouts, and
  manual driving retains its 80 mm/s limit. Applying 0.6 s freshness, 1.5 s observation age or a new
  pose refusal to manual commands everywhere would have changed behavior. Periodic commands retain the
  0.6 s wheel lease. Shorter historical deadlines remain effective.
- **Single commands with deadlines.** Unlike renewal every 0.6 s in the strict contract, a
  `drive` program step, a "move away" retreat and a motor response to a hand have a lease ending at
  their historical deadline, capped by the origin's duration (60 s for `sequence`, 30 s for `compagnon`). An
  animation with wheels keeps its lease until the last 30 Hz slot, capped at 20 s and by its
  origin's duration. Firmware docking keeps its lease until the attempt deadline (30 s), capped by its origin,
  even if the marker briefly disappears; result and cancellation release the lease, and revocation ends
  the attempt. These controllers previously sent a single command; interrupting them at 0.6 s would shorten
  their movements. No monitoring extends these deadlines. Stop, link or telemetry loss (historical
  threshold of 3 s), pickup, falling, turnover and cliffs still revoke these leases.
  The posture check reads the current IMU without waiting for the brain's next pass.
- **Ordinary wheel expiry.** An expired historical wheel lease stops only the wheels, to
  preserve simultaneous head and lift movements. Failure to send this stop triggers a stop of all motors
  and remains flagged by `stop_not_confirmed`. Safety revocation still stops all motors.
  Ordinary expirations, refusals, requested Stops and voluntary disconnections remain in the gate's
  technical history without filling the user journal; that journal receives unexpected revocations and
  unconfirmed stops. This preserves the quiet behavior and independent actuators of historical controllers.
  Manual driving explicitly retains its former stop of all motors at 0.6 s; its commands did not
  share the `search_wheels_active` distinction of autonomous motion.
- **Successive commands from the same owner.** The strict API refuses a second request of equal priority. Historical
  adapters instead recognize a new explicit command from the current owner as a
  lease renewal, updating speeds. Controllers correcting their
  trajectory on every monitoring pass need this. Monitoring without a command, an image received without a docking signal and a
  simple state update renew nothing.
  If the wheel lease has just expired without a monitor pass, a new explicit command from the same owner
  releases and replaces it without an intermediate stop; the new lease repeats its profile's checks.
- **Head, lift and clips without wheels.** The strict profile has a single lease. Historical head and
  lift commands, along with clips without wheels, are sent and then immediately release their authorization without taking the
  behavior's wheel lease. The controller and animation queue retain their existing duration. This preserves
  gaze during rotation and sequences combining these actuators. Stop blocks these new transmissions and
  cancels the animation queue and its audio. Clips with wheels always have a monitored lease.
- **Held speech.** A clip cancels whatever is queued before it, so speech used to be cut silently by the next
  reaction, by a sequence's final cleanup or by the expiry of a clip lease. `audio()` (interface, Studio sequence
  and companion speech), a companion sentence and an `interface` clip with sound now hold the speech until PyCozmo's
  `sound_pending()` reports that the robot has played it, plus 0.5 s for the frames in flight that PyCozmo's count
  misses (without that report: the sentence plus 1 s; in any case at most 25 % longer plus 3 s; all provisional). Meanwhile `play_clip()` refuses (`speaking`) clips whose origin has the
  same or a lower priority than the speech's, except `interface`; companion reactions, urgent ones included, are
  not played or wait for the end. Stop, `securite`, `secousse`, `redressement`, `interface` and life transitions
  still cut it; Stop clears the hold. Before queueing speech, `audio()` ends an animation lease of the same or a
  lower priority, whose expiry would clear it. A Studio "Say" step ends when the robot has played the sentence
  (evidence `audio_played`, or `elapsed` without a report), and the cleanup of a normally finished sequence does not
  cancel speech still playing.
- **Life transitions after Stop.** The session no longer starts waking or sleeping under
  the Stop latch. An ongoing transition is canceled. Disconnection closes
  the transport directly when Stop is latched; automatic reconnection retains the latch.
  Only the Play (resume) button calls `resume(user=True)`; no other command
  releases it. Activity-ending commands keep their cleanup effects.
- **Disconnection without user Stop.** Disconnection stops motors, animation and audio and invalidates
  ongoing transmissions, but does not set the user latch (unlike the `arret` example in the table). It retains any
  latch already set. Normal disconnection therefore plays the full sleep sequence; after link loss,
  automatic reconnection plays the full wake sequence and the permanent Companion can resume without
  another command. Setting the latch on every link loss prevented this historical resumption.
  A new request during disconnection sleep stops only motors and any active lease;
  it does not empty the current clip's queue.
- **Permanent Companion.** Wheels and exploration are enabled by default. Starting with
  `--no-companion-wheels` or `COZMONAUTE_NO_COMPANION_WHEELS=1` disables both across
  reconnects until the console restarts without the option. The gate refuses wheel motion
  and wheel animations from `compagnon` and `apprentissage`, including autonomous charger
  departures and returns. Head, lift, camera, speech, reactions and journal remain available.
  Manual driving still follows the usual protections. Status reports `companion.wheels`
  and `companion.explore` as false. There is no runtime toggle.
  `companion_settings.wheels` and `.explore` accept booleans from old clients but
  ignore their value; battery thresholds and vocalizations retain their validation.
  Sequences and games are `sequence`; requested driving, manual search and navigation
  are `interface`. Autonomous charger journeys are `compagnon`.
- **Protection confirmed before wheels.** At every connection, the transport acknowledges
  `EnableStopOnCliff(True)` within its reliable window; the session waits for that acknowledgment
  and a state later than the request. Shared protection refuses wheels until then.
  A charger maneuver also requires telemetry less than 0.5 s old and a flat
  posture, without carrying or falling. Exit retains its bounded platform exception,
  then requests and again waits for restoration acknowledgment. Charger wheels
  remain monitored by shared protection throughout the maneuver.
- **Existing reflex retreat.** The historical profile retains the short minimum retreat of `CliffRetreat`, even when
  memory cannot confirm all the floor behind the robot. Changing this reflex would leave his sensor above
  the cliff. Learning never receives this exception.

Program cancellations keep their existing cleanup (`cancel_anim()`, thus stopping audio, motors,
face, lights and cube). Failure to send a stop remains visible under `stop_not_confirmed`, even when the
historical controller catches the exception. A refusal or error retains no fictitious owner; a priority
refusal does not remove another owner's valid lease. Automatic Companion resumption and his
internal search do not release the Stop latch.

H1/E6/E7 integration also checks `learning_motion_allowed(now)` when supplied by the session;
the monitor can thus revoke an expired reservation without waiting for the session lock. Gate and
session budgets are two ceilings, never a measurement of cube displacement. D3 and new trials use
the strict profile even if the session retains `migration=True` for historical controllers.

## Cliff during manual driving (trial on 5 December 2026)

Driven manually to the edge, Cozmo fell: historical commands did not check the
edge sensor. Now a cliff ahead stops all wheel motion, regardless of its source,
except straight reversing; leaving, climbing onto and searching for the charger retain their
rules. During manual driving or a sequence, an encountered cliff remains remembered until straight
reversing or until the person picks Cozmo up. **Limit:** the sensor is underneath the front;
it protects neither reversing nor the side during rotation.

### Handling amendment (15 December 2026)

Pickup and calm held reactions may reuse the prepared startle and recovery
tracks under the strict `secousse` origin while the pickup bit is set.
This makes the gesture visible in hand without changing any packet, speed,
duration or revocation limit. Catalog clips never receive this allowance.
Ground grogginess uses ordinary `compagnon` playback after release.
