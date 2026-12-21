# Evaluation protocols

> **Note.** The validation scripts, robot recordings and measurement records cited in this
> document were used to validate the project; they are retained on the development branch and are not
> part of this branch.

*Test specification for the [roadmap](../ROADMAP-REALISM.md). The thresholds below are
proposals: they are reviewed, then frozen **before** testing. A threshold changed after seeing results creates a
new protocol, with a new test series.*

## Common rules

- Every trial is recorded (date, person, lighting, code version, result) in a separate local report, outside the repository; raw traces remain local.
- Always distinguish "tested offline" (replayed traces, simulated robot) from "verified on the robot".
- A criterion applies to **new** trials: neither those used for tuning nor those used for enrollment.
- Every protocol states what happens on failure: continue, retune (once), or abandon the workstream.

## Latency

Delay is measured between two PC timestamps, by channel:

| Channel | Start | End |
|------|--------|---------|
| Radio (cube) | receipt of `ObjectTapped` or `ObjectMoved` | transmission of the reaction's first command (light, animation) |
| Touch | touch detection by `RobotSession` | transmission of the reaction's first command |
| Camera | timestamp of the image where the object or face is detected | transmission of the reaction's first command |

Delay until visible robot movement (Wi-Fi + robot) is measured separately once, using video at 60 frames per
second, to establish how much it adds.

| Channel | Proposed target | Measurement |
|------|------------------|--------|
| Radio | ≤ 300 ms at the 95th percentile | 50 trials |
| Touch | ≤ 300 ms at the 95th percentile | 50 trials |
| Camera | no v1 target: cube monitoring runs every 1.5 s; measure and decide whether to change it | 50 trials |

## Cube gestures

Tap and shake reactions use continuous classifiers. Shake thresholds are provisional. Other gestures remain disabled without explicit external validation: recall and precision of at least 0.9, at most one false trigger per 10 min, on new trials (two people, twenty trials each per gesture). An unvalidated movement must not receive a specific reaction. These checks take place outside the application; no collection tool is shipped.

## Hand gestures (steps 0 and 6)

- **Enrollment**: session A, the person performs each gesture.
- **Test**: session B, on another day, 3 lighting conditions (daylight, lamp, dim light), distances of 30 and 60 cm.
- **Contents**: 20 trials per known gesture; 40 unenrolled gestures; 10 minutes of ordinary hand movements (talking,
  drinking, pointing); 5 minutes without a hand.
- **Measurements**: recognition per gesture, rejection of unknown gestures, false triggers per minute, compared in
  grayscale and color.
- **Step 0 (feasibility)**: proceed if, for at least 5 gestures, recognition ≥ 0.85, rejection of unknowns ≥ 0.9 and at most
  1 false trigger per 10 minutes; otherwise the workstream is put on hold.
- **Step 6**: same thresholds, with the integrated version and a second person.

## World model (step 2)

20 scenarios on the robot: cube moved out of view, cube removed, robot picked up and set down elsewhere, cube seen again elsewhere,
restart with and without a known charger.

**Criterion**: no response asserts an unobserved position as current (0 out of 20); correct reference-frame
state and validity in at least 19 out of 20 scenarios.

## Memory (step 3)

- Every deletion scope: no trace remaining (direct query on the file, including indexes).
- Through MCP: 20 questions about known events; the expected event appears in the first 5 results at least
  18 times; every result carries source, nature, confidence and date.
- No interpretation returned with nature `observation` (0 cases).

## Stacks (step 5)

- 20 stacks of 2 cubes, at different distances and orientations.
- 20 trials of each counterexample: cubes aligned in the image but separated in depth; cube held in a hand
  above another; cubes side by side; cube placed on another object.
- **Criterion**: at least 18 stacks detected out of 20, at most 1 false positive across the 80 counterexamples.

## Faces (steps 0 and 4)

- **People**: all registered household members (session A); at least 3 unregistered people.
- **Test** (session B, on another day): 0.5, 1 and 1.5 m; frontal and three-quarter views; 3 lighting conditions; 20 passes per
  person and condition.
- **Measurements**: detection by distance; recognition of registered people; unknowns classified as "unknown";
  confusion between registered people.
- **Criterion**: detection ≥ 0.95 up to 1.5 m; up to 1 m, recognition ≥ 0.9, unknown rejection ≥ 0.95, confusion
  between registered people ≤ 0.02. Below this, recognition is restricted to 0.5 m and INT-01 / INT-02 are
  reviewed.
- **Privacy**: no fingerprint of an unregistered participant is retained after the trial (inspection of the
  faces directory).

## Outstretched hand (step 0)

Using the gesture protocol: 20 outstretched hands approaching from 60 to 30 cm, 20 hands passing without approaching,
20 closed hands. **Criterion**: outstretched-hand detection ≥ 0.9, at most 1 false detection among the other 40.

## Gaze (step 4)

The [session integration](gaze-people-session.md) is available. `regard.latency_estimate_ms` is an
estimate of PC observation → transmission + buffering, rather than a measurement of visible delay. Retain the camera input timestamp,
`ReactiveFace.samples` (`requested_at`, `selected_at`, `sent_at`, `frames_ahead`), the point and video.
`regard` means gaze.
The detailed [reactive validation](../feasibility/gaze.md#validation-of-the-reactive-path-on-a-robot) protocol
distinguishes first gaze, stabilized rest and sound ending. Freshness, handoff and lead constants remain
provisional; synthetic and simulator tests validate no percentile on the robot.

- **Measurement**: 60 frames/s video of Cozmo's screen and a finger moving in front of the camera; delay between
  finger and eye movement, 30 movements, with and without reactive face mode.
- **Criterion**: delay ≤ 250 ms at the 95th percentile with no sound playing, in reactive mode; sound remains smooth when a
  sound starts immediately afterward (10 trials, no audible gap). Otherwise eye tracking is restricted to slow targets (REG-04).

## Listening for the name (step 4)

- **Measurement**: 50 name calls by 2 people, at 1 and 3 m from the microphone; 1 hour of ordinary conversation and
  television without the name.
- **Criterion**: name recognition ≥ 0.85 at 1 m; at most 1 false detection per hour. No network packet emitted by
  recognition during the trial (traffic monitoring).

## Colors (step 6)

5 distinct colors (red, green, blue, yellow, white) on 3 objects each, at 20 and 40 cm, under 3 lighting conditions, 10
presentations per case. **Criterion**: ≥ 0.85 per color; otherwise vocabulary is reduced to colors that pass.

## Moving object (step 4)

Stationary robot: 20 unmarked objects moved in front of the camera between 20 and 60 cm; 10 minutes without movement
(varying light, person passing in the distance). **Criterion**: object tracked for at least 2 s in ≥ 0.8 of trials; at most
2 false triggers over the 10 minutes.

## Lift contact (step 6)

20 hand or fist contacts with the slowly rising lift, 20 raises without contact. **Criterion**: contact
detection ≥ 0.9, at most 1 false detection; the lift lowers within 300 ms after contact.

## Computational load (step 0)

On the person's PC: load on one core and frames processed per second with faces, hand, markers and tracking
active, 5 minutes, then with body and lip points for signs; meanwhile, no network connection
may originate from vision libraries (traffic monitoring, ETH-12). **Criterion**: ≥ 14 frames/s processed,
busiest core ≤ 80%. Otherwise, alternate detectors (every other frame for the hand), then measure again.

## Pose accuracy (step 0)

A cube placed at known positions (ruler) at 20, 30, 40 and 60 cm, frontal and at 45°, 10 measurements per position.
**Result**: position and height error by distance and angle, establishing the world model's uncertainty
coefficients and maximum protected approach distance.

## Frequencies and data rates (step 0)

Robot state frequency, cube accelerometer data rate and image arrival delay, measured over 5 minutes;
they form the basis for latency targets.

## Signs (step 6)

- **Prerequisite**: vocabulary and reactions chosen with deaf signers (ETH-11); every participant
  consents to use of the points from their signs.
- **Learning**: session A, every signer records the vocabulary signs (3 to 5 demonstrations).
- **Test**: session B, on another day, 3 lighting conditions, at 0.6, 0.8 and 1 m, person seated facing Cozmo; 20 isolated occurrences of
  each sign; 40 signs outside the vocabulary; **10 minutes of conversation in French Sign Language (LSF) between two people**, next
  to Cozmo, without addressing him; 10 minutes of ordinary gestures.
- **Measurements**: recognition per sign and distance; rejection of signs outside the vocabulary; false reactions during
  conversation and gestures; proportion of cases where hands leave the frame.
- **Criterion**: recognition ≥ 0.9 and rejection ≥ 0.9 up to the selected distance; at most 1 false reaction per
  10 minutes of conversation between people; otherwise vocabulary is reduced to signs that pass, or distance
  reduced to one that passes.
- **Feedback**: deaf participants assess Cozmo's reactions and interface text (yes / needs revision).

## Motor limits (step 0)

Head and lift commanded through their full ranges at increasing speeds, 10 times per setting, recording angle or height in
robot states. **Result**: speeds and accelerations achievable without overshoot or vibration, which become the
animation format limits.

## Speaker (step 0)

Frequency sweep from 100 Hz to 10 kHz and sounds at increasing levels played by Cozmo, recorded at 30 cm by a
phone microphone. **Result**: usable band (within −10 dB of maximum), maximum level without audible distortion; these
bound sound design.

## Smoothness (step 4)

10 minutes of Companion with frequent reactions: missing or late frames in the stream, visible face judder
(60 frames/s video), choppy audio. **Criterion**: no missing frames, no audible gaps; an interruption becomes
visible within the stream lead time plus 100 ms.

## Expression readability (step 4)

12 people unfamiliar with Cozmo see and hear 7 reactions (joy, curiosity, surprise, sadness,
anger, fear, tiredness), 3 times each in random order, then choose an emotion from the list. **Criterion**:
every emotion recognized in at least 70% of responses (chance is 14%); a confused emotion is revised.
Variant: sound alone, then animation alone, to establish what conveys emotion.

## Wave 7 validation — voice, speech and editor

**Status as of 30 November 2026**: session and interface implemented on `develop`, automated validation passed
on `06c644b`. After Wi-Fi was restored, the first technical series on Cozmo passed its 13 checks.
Sound at 15% was judged "a little quiet"; after comparison at 20%, 25% then 30%, the person chose
30% for testing, with sound judged clean. Full acoustic criteria remain open.
The assessment (archive outside the repository) records evidence obtained without the robot; the
initial-trial tracking (archive outside the repository) distinguishes real results,
listening feedback, simulated repetitions and the initial network blockage.

### Preparation without the robot

Create a reproducible listening set (seven emotions and babbling, three takes each):

```bash
.venv/bin/python scripts/listen_vocalizations.py /tmp/cozmonaute-vague7-ecoute --variants 3 --seed 0
```

The directory contains 24 mono WAV files at 22,320 Hz and `reperes.json` (parameters, seeds, start, peak and end).
Listening in a browser or on a computer helps tuning; it does not validate Cozmo's speaker.
The corpus measured on 29 November is described in
a local record kept outside the repository.

### First short series

`scripts/valider_vague7_robot.py` prepares a technical check series: eight synthesized sounds
(seven emotions and babbling) at hardware volume 15%, saving/reopening a creation,
preview, playback of the five tracks, then audio and motor interruption by Stop. Ordinary waking
on connection keeps the session's initial volume (25%), then trials switch to 15%.
Trial movements are limited to about 6° of head and 5 mm of lift from the measured pose,
with a return to that pose. Wheels are not commanded. Telemetry is monitored during trials;
a stale link, wheel movement, pickup, an edge or excessively low battery interrupts the series.

Repeat first on the simulator, with a fresh report path:

```bash
.venv/bin/python scripts/valider_vague7_robot.py --simulate --report /tmp/vague7-simulation.json
```

Once robot access is restored and clear floor is confirmed:

```bash
.venv/bin/python scripts/valider_vague7_robot.py --robot-ip 172.31.1.1 --report /tmp/vague7-robot.json
```

Robot mode first checks network access, then suspends the user service running cozmonaute (`cozmo-console.service` on the reference machine)
to use code from the current checkout and isolated data. During trials, the usual console
exposes status and Stop; other commands are refused. The service is restored at session end,
with Stop requested to prevent spontaneous Companion resumption. SIGINT/SIGTERM also cancel the series.
The report strictly distinguishes `simulation` and `robot`, keeps the script fingerprint and certifies
neither listening nor acoustics. This series does not yet check the four speech levels,
persistent vocal personality, automatic reactions or smoothness over ten minutes.

To compare sound levels without motor tracks, `--audio-only` mode also keeps waking stationary
and uses the first volume from connection onward. Volumes in this first series are capped at 30%,
a level tested at the person's request and then retained for upcoming trials:

```bash
.venv/bin/python scripts/valider_vague7_robot.py --audio-only --volumes 20 25 --emotions joie curiosite fatigue --report /tmp/vague7-comparaison-volumes.json
.venv/bin/python scripts/valider_vague7_robot.py --audio-only --volumes 30 --emotions joie curiosite fatigue --report /tmp/vague7-volume30.json
```

The report names every check with its volume. The usual console's initial automatic reconnection pause
is preserved on restoration. A failure retains its connection and telemetry snapshot.

### Session on Cozmo, to be performed later

Record revision, robot, voice and volume settings, microphone distance and recording
conditions. Use isolated memory and a creations directory to prepare stages and
deletions, without changing personal memory. Start without movement, then use only head and
lift, with the robot on the floor in a clear space. V2 timelines do not use wheels.

| Area | Expected trials and traces | Completion condition |
|-------|---------------------------|----------------------|
| N4, acoustics | Play seven emotions and babbling; record at 30 cm; measure usable band, level and distortion according to "Speaker" | Acoustic bounds reviewed then frozen before the validation series; acoustic report available |
| N4, readability | Sound alone, face alone, then together, according to "Expression readability" | Every emotion recognized in at least 70% of responses; a confused emotion is revised |
| N4, synchronization | Film ten reactions with their sound at 60 frames/s; compare sound peak with eye changes and movements; note overly short clips separately | Observed offsets and uncertainty recorded; perceptual threshold set before the series, then evaluated; packet alignment does not mean physical movement achieved |
| N4, silence and Stop | Disable vocalizations before a reaction and during preparation; check that intrinsic sounds are retained; interrupt a reaction and a creation | Current volume respected, no disabled vocalization and shared stop; visible delay according to "Smoothness" |
| L2, progression | With isolated memory, prepare four levels; check words actually exposed, registered first name, fallback without Piper and dated vocabulary display | Reaction appropriate to level; no deleted first name reused; no use remembered after canceled speech |
| N7, editing and playback | Create an animation with five tracks, curves and sounds; preview, save, reopen, export then play | Document retained; silent preview and separate listening understood; actual rendering and applied limits recorded |
| N7, protection | Play from several measured poses; Stop during preparation and playback; try playing during a game, program or navigation | Concurrent activities refused, no wheel command, shared stop and head/lift limits respected |
| Smoothness | Ten minutes of Companion with frequent reactions and speech | "Smoothness" criteria met; no audible gap or unexplained judder |

Head/lift speed limits (60°/s and 60 mm/s), pose tolerances (3° and 3 mm) and acoustic constants
remain provisional until the corresponding measurements. A failure stays visible in the assessment; retuning requires
a new series with frozen parameters. No synthetic result or computer listening feedback closes
a physical validation item.

## Continuity loop

For every scenario in [`continuity-loop.md`](continuity-loop.md), 10 repetitions on the robot with prepared memory and
states, and 10 control repetitions with empty memory and states.

**Criterion**: the expected decision is made at least 9 times out of 10, and never in control repetitions.

## Companion regression testing

### Cube and game integration of 28 November 2026

Additional gestures require an external validated-threshold report through `COZMONAUTE_CUBE_THRESHOLDS`. Shake margins
`PROVISIONAL_SHAKE_ENERGY_FACTOR` and `PROVISIONAL_SHAKE_EXTRA_ALTERNATIONS` remain **provisional** even when
synthetic tests pass. Do not confuse classifier confidence with physical strength: the game currently receives
a neutral strength.

Session tests check unique discovery per type, color persistence, separation between game inputs and
startle, camera outcome of Hide-and-seek, end of all three games, single result, stop and relocalization without translation.
Simulator scenarios in `tests/system/test_games_session.py` check a start and end per game and a radio shake reaching the
Companion. They replace neither false-positive measurements nor marker and uncertainty validation on
the robot. They are skipped when the sandbox forbids UDP sockets.

With zero states and empty memory, Companion decisions are identical to previous ones (existing tests and
traces replayed).

### Autonomous body discovery

Check head and lift on the robot, under supervision, without wheel movement. Stop, dangerous posture, old telemetry and an exhausted budget must block or interrupt every trial. Details are in [body-session.md](body-session.md).

## Autonomous validation on the charger, without wheels (3 December 2026)

`scripts/valider_robot_autonome.py` performs an unsupervised session, limited to 20 minutes by default,
with a mandatory fresh JSON report path. The robot stays on his charger throughout the session.
The guard is installed before client startup and allows only an explicit packet list
(bounded head/lift, face, sound, lights, camera, cubes, state reads and stops). Every other packet
interrupts the session before transmission, including firmware placement, pickup, rollover,
alignment, trajectory and edge-crossing actions. Emergency docking cancellation remains allowed;
firmware storage writes and disabling edge protection are refused. The Companion, exploration and learning with wheels remain disabled.
Absence of the initial `IS_ON_CHARGER` flag forbids waking; leaving the charger, pickup,
falling, an edge, measured wheel movement or telemetry more than one second stale
immediately triggers Stop and animation cancellation. The report retains the flag chronology.

The head stays between −12° and 18°, the lift between 32 and 48 mm. Direct movements go through
MotionGate at no more than 0.15 rad/s and clips are checked at no more than 20°/s and 20 mm/s. Waking and
sleep use lifecycle clips without motor tracks. H1 trials explicitly renew
their lease after a safety check until the target (tolerance of 0.25° or 0.25 mm)
or the recorded duration limit, then end it without cutting motors. The procedural face
is disabled before each sleep; the final image remains displayed even after a late
animation-end confirmation. Sleep is declared only if an image was actually sent. The gift show reuses
the catalog expression with a small bounded head/lift choreography; its social triggering
remains unverified, since the Companion stays off. After a terminal Stop or budget expiry,
only the last silent sleep image may be sent, if posture on the charger is still safe.

```bash
.venv/bin/python scripts/valider_robot_autonome.py --simulate --stop-port 41001 --report /tmp/autonome-simulation-neuf.json
.venv/bin/python scripts/valider_robot_autonome.py --volume 30 --report /tmp/autonome-robot-neuf.json
```

The twelve checks cover connection and telemetry, waking/sleep, H1 head/lift body trials,
grayscale then color camera (20 seconds each, received encoding recorded), face and hand pipelines,
seven emotions and babbling, five-track v2 creation with Stop and resume, gift expression,
cube radio diagnostics, memory and Stop/console restoration. Every verdict is `reussi`,
`echoue` or `non_verifiable`, with measurements. Without usable local models, hands remain
`non_verifiable`; without a cube response, diagnostics also remain unverifiable. Pipeline times and
detections are recorded without waiting for a face or hand; an absent gaze latency
remains explicitly unverifiable. Images are not saved.

Default real memory is `~/.local/share/cozmonaute/memoire/<serial>.sqlite`; `--memory`
allows a file or directory to be chosen. The original is opened read-only and copied, including the SQLite
journal, into the report's private directory; only these isolated files receive session writes.
Simulation prepares a synthetic history. Recall concerns every known person in the copy;
MCP reader outputs are checked with name sharing disabled. The report exports only
"person N" aliases in free text (word boundaries, without changing keys or report enumeration
values), episode counts and sources of reflections with nature "interpretation".
It also retains revision, script fingerprint, robot serial, packets and starting and ending voltages.

On the robot, the usual console is stopped through `systemctl --user`, then temporarily replaced by
status and Stop on **127.0.0.1:8766**. Only `POST /api/command/stop` is allowed; SIGINT and SIGTERM
also interrupt the session. The console is restored in `finally`, then receives Stop; its initial
reconnection pause is preserved, as with the wave 7 validator. The simulator has
its own loopback address; if port 8766 is occupied, it automatically chooses a free port
in 41000–41019. The real robot uses port 8766 exclusively. The first telemetry timeout
starts at connection, independently of service stop time. If the session
stops before Stop latency is measured, that check remains unverifiable unless restoration fails.

This session validates neither face, hand, sign or color recognition, nor touch and taps,
nor perception, listening, emotion readability or physical qualities deduced from synthetic images.
It validates no wheel movement, charger exit/return, docking, exploration, D3,
pushing or stacking. Packet counters, telemetry and software outputs are technical
traces; they certify no perceptual result. An interruption retains unexecuted checks
as unverifiable. UDP repetition tests are skipped if the sandbox forbids loopback.


## Cozmo's body shaking — 3 December 2026

Thresholds remain provisional; synthetic scenarios do not constitute independent physical validation.

**Provisional** rule: vector RMS after gravity removal > 5,000 mm/s² **and** peak gyro magnitude
> 2 rad/s over the last 0.5 s, three consecutive samples. Gravity follows only calm
samples. The refractory period is 1.5 s and rearming requires 0.5 s of calm, to avoid recounting a long
shake. Any gap > 0.25 s clears the window. Commanded wheel, head or lift movement
inhibits the window, without excluding carrying. The episode latch and refractory period survive these exclusions.
Shared protection observes accepted commands and provides 0.25 s of settling (provisional).
Wheel speeds measured during shaking may be nonzero without a command; they must not
inhibit the detector. The window is bounded to 128 samples.

Synthetic tests cover five separate shakes and calm controls, with the real brain and protection. Independent physical series remain necessary: taps, isolated impacts, gentle carrying, commanded movements and false positives.

The initial PC measurement gave about 475 ms of synthesis per vocalization and 150 ms of clip construction
per reaction. Startles and shakes now use a bounded cache prepared by the connection
worker outside the session lock, after the wake transition and only for the current stage.
A stage change prepares its three reactions on demand; disconnection cancels and joins the worker.
The mock-clock/client test measures 2 ms to the first packet
with 2 ms injected into cancellation; it checks that no synthesis or construction occurs during
detection. This is not a physical latency measurement. On the robot, capture the `robot.latence` journal
at INFO level and film the gesture and screen to also measure Wi-Fi, buffering and display delay.
Test Stop just before/after detection and check that no reaction packet follows latching.

For the Wake Me cube, provisional margins change from ×1.5 to ×1.25 for energy and from two to one
extra alternation: threshold 0.625 g, five alternations within 0.5 s, minimum duration 0.18 s. Detection
may start with the cube in hand, without prior rest; synthetic tests exclude a tap or isolated
impact. This cube threshold change still requires independent physical trials.


## Vigorous shaking — 4 December 2026

The feedback "I shook him several times but Cozmo is not very responsive" concerns expression and
behavior concurrency. The reaction then moved neither head nor lift: eyes for
0.8 s and a vocalization. The journal also showed accumulated taps, turnovers and a rest
intention, while Rest and Care needs were at zero. Two detection → first-packet latencies
were visible: 2 and 53 ms. This does not measure the delay between the physical gesture and detection.

Synthetic scenarios cover nine onsets, including brief gestures and a long shake with a calm pause. Reactions go through the session and brain ticks; only recent strong gestures authorize renewals.

Triggering remains at three samples, RMS > 5,000 mm/s² and gyro peak > 2 rad/s over 0.5 s.
Episode ending now requires 1.5 s of continuous calm; brief releases during a long shake
no longer count as another onset. The strong window requires RMS > 6,000 mm/s² and gyro peak > 2 rad/s; without
this evidence for 2.5 s, tracking stops. This episode tracking retains priority and triggers
recovery; it does not authorize renewal on its own. The "shaken now" signal also requires
instantaneous relative acceleration > 6,000 mm/s² and gyro magnitude > 2 rad/s within the last
0.25 s. Shaking clips and interruptible head/lift expressions without wheels do not mask the IMU.
A synthetic self-motion envelope (alternating acceleration ±1,600 mm/s², gyro 0.6 then 1 rad/s)
creates no onset and cannot sustain tracking; a strong shake remains detected during the clip.
The ceiling of six renewals forbids an unlimited expressive loop. All these thresholds remain
**provisional**, from the same robot and person; this envelope is not a measurement of the
new gestures. A new trial must capture their IMU noise unloaded and held, film head/lift and eyes,
then mix self-motion with real shakes to check false positives and missed episodes.

Tests also check reactions despite Rest/Care at zero, suppression of taps and
their mood effects during priority, concurrent turnovers, Stop and falling, as well as
Wake Me. Silent clips are prepared with motor tracks when the session is created;
the single worker synthesizes only three vocalizations for the current stage. Detection constructs
no image, motor track or vocalization. Protection tests for the carrying exception are described
[in the shared contract](motion-protection.md#bounded-exception-for-shaking-4-december-2026).

Tests check pauses without restarting, brief episodes, reactions without motors and release of leases by explicit commands.

### Natural shaking and set-down story — 4 December 2026

The [reaction contract](cubes-games-session.md) describes startle, restarts only during
the strong gesture, the dazed moment in the hand, then a single aftereffect on set-down. [Case C5](../use-cases/c-hands-touch.md#c5-being-lifted-carried-turned-over-or-shaken)
also covers shaking on the floor and set-down without shaking. Protection limits do not change.

Synthetic tests cover set-down after shaking, set-down without shaking, shaking on the floor,
shaking during the aftereffect, real falling, a brief set-down flag and Stop. Onset thresholds
remain 5,000 mm/s² and 2 rad/s, three high windows; only onsets after set-down are filtered.
Still to be checked physically: sway amplitude, the small grunt, perceived durations
and self-generated IMU noise, as well as a real supervised fall under the safety protocol.
