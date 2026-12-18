# Cozmo simulator

The `cozmonaute/simulateur/` package (`simulateur` = simulator) provides a simulated Cozmo that Cozmonaute connects to **exactly as it would to a real
robot**: same PyCozmo client, same UDP, same port 5551, same messages. It is used to validate the behaviour of the console
and of companion mode without the robot: automated tests, manual trials, reproducing a problem.

It does not replace validation on the robot. The physical values are approximations chosen to resemble what Cozmonaute
reads on the real Cozmo (see "What is simulated" and "Known gaps"); they say nothing about the real
mechanics.

## Starting the simulator and connecting the console to it

```bash
# 1. The simulated robot (leave it running; Ctrl-C to stop it)
.venv/bin/python -m cozmonaute.simulateur --host 127.0.0.2

# 2. The console, in another terminal
.venv/bin/cozmonaute --host 127.0.0.1 --robot-ip 127.0.0.2
```

Then open `http://127.0.0.1:8766` and click "Connect". Without `--robot-ip`, enter `127.0.0.2` in the robot address
field (or in Settings) before connecting. The console's `--host` remains the listening address of the web page;
the simulator's is the robot's address.

Any loopback address works (`127.0.0.1` too). Using a dedicated address, `127.0.0.2` for example,
avoids any conflict with another program that might already occupy port 5551 on `127.0.0.1`.

The simulator prints its state every 5 s (`--quiet` to turn that off). Options:

| Option | Effect |
| --- | --- |
| `--host ADDRESS` | listening address (default `127.0.0.1`) |
| `--serial N` | serial number of the body (default `0x51c0de00`, specific to the simulator) |
| `--battery 0..1` | battery charge at the start (default 0.8) |
| `--charge-duration S` | duration of the "charging" flag once placed on the charger (default 1800 s) |
| `--off-charger` | start on the table, in front of the charger, rather than on it |
| `--cubes 0..3` | number of cubes (default 3) |
| `--cube-slots 1..3` | simultaneous capacity (default 3; reduce it to simulate a fault) |
| `--markers FILE` | marker library used to draw the symbols of the cubes and the charger |

**Robot memory.** The console keeps one memory per serial number (birth, people, cubes seen...). The simulator's default
number is that of no real robot: trying the simulator writes nothing into the memory of your own
Cozmo. `--serial 0x00c0ffee` (for example) impersonates a specific robot, **memory included**.

## What is simulated

### Link

- PyCozmo's reliable transport on the robot side (`transport.py`): `Connect` reply to the reset frame, sequence numbers,
  acknowledgements, resending of unacknowledged packets after 0.1 s, replies to pings, clean disconnection
  (`Disconnect`, end frame) or by client silence for 5 s. The packets are those of
  `pycozmo.protocol_encoder` and the frames those of `pycozmo.frame`: the bytes are exactly those that PyCozmo
  decodes.
- Robot introduction: `HardwareInfo`, `FirmwareSignature` version 2381 (build `SIMULATOR`), `BodyInfo` with the
  chosen serial number in reply to `Enable`.
- NV reads: camera calibration (the intrinsics that Cozmonaute assumes), identifiers of the registered cubes
  (entry `OMZC`, configurable with `saved_cubes=`), "not found" for everything else. Each read receives the requested
  length, as on the robot.
- After `SyncTime`: `RobotState` about every 33 ms, `AnimationState` with it once the animation state has been
  requested, `ObjectAvailable` announcements of the unconnected cubes every second, `ObjectPowerLevel` of the connected cubes
  every 10 s.

### Physical world (`monde.py`)

World frame in millimetres, angles in radians (counter-clockwise). The charger is described by the pose of the robot
when it sits on it (it reverses onto it and faces outwards); by default at the centre of a 600 × 400 mm table,
robot placed on it, cubes in front of him.

- **Wheels**: `DriveWheels` (with acceleration if given), `TurnInPlace`, `TurnInPlaceAtSpeed`,
  `TurnInPlaceAtAngularSpeed`, `StopAllMotors`. The robot keeps the last wheel setpoint **with no time limit**:
  the 0.6 s lease belongs to the client (Cozmonaute stops the wheels if it is not renewed), and that is what the
  tests verify.
- **Head and lift**: `SetHeadAngle`, `MoveHead`, `SetLiftHeight`, `MoveLift`, bounded speed (10 rad/s at most, or the
  requested speed and duration), real end stops (−25° to 44.5°, 32 to 92 mm). `HEAD_IN_POS` and `LIFT_IN_POS` flags.
- **Battery**: voltage drawn from Cozmonaute's curve (`reactions.BATTERY_CURVE`, inverted). Off the charger it
  discharges (about 90 min at rest, three times faster with the wheels at full speed) and drops a little under the wheel load. On the
  charger it reads 4.6 V with `IS_ON_CHARGER` (0x1000), and `IS_CHARGING` (0x2000) for the adjustable charge duration.
- **Charger**: contacts as long as the robot is within 15 mm of its charging pose, roughly aligned. The front edge of
  the platform reads as a void to the cliff sensor (like the 22 mm observed on the robot on 2026-11-12):
  this is why Cozmonaute's descent from the charger suspends the cliff protection, and the simulator reproduces it.
- **Table and edge**: void sensor 20 mm in front of the robot's origin; `CLIFF_DETECTED` (0x4000) when it goes past the
  table. With `EnableStopOnCliff`, the robot stops as soon as the sensor sees the void while moving forward, sends `CliffEvent`
  then `RobotStopped`; reversing remains possible. Without protection, the robot falls when its centre of gravity goes past the
  edge (`fell_off`, it no longer moves).
- **Body**: lifted (`IS_PICKED_UP`, and the cliff sensor then sees air), fall (`IS_FALLING`, `FallingStarted`
  and `FallingStopped`), orientation (`upright`, `upside_down`, `on_back`, `on_face`, `on_left`, `on_right`) rendered
  by the accelerometer and the pitch as `reactions.orientation()` interprets them, taps on the body (a brief shake of
  the IMU, above the detection thresholds of PyCozmo and of Cozmonaute), `RobotPoked`.
- **Odometry**: the pose sent follows `SetOrigin`; when set down elsewhere, PyCozmo changes frame as it does with the robot.

### Cubes

Up to three cubes (`Block_LIGHTCUBE1` to `3`, factory identifiers configurable) announced as long as they are not
connected. Packet `0x05` is decoded as `SetPropSlot`: a four-byte little-endian identity,
then a slot `0..2` on one byte, preserved without conversion to a boolean. An identity connects into the
requested slot, replacing only its occupant; a null identity frees it. The reports
carry `object_id = slot`. The three slots work simultaneously by default, as confirmed
by the probe of 3 December 2026. The old byte `1` always targets the same slot `1`.
Reducing `cube_slots` limits the capacity to test a refusal, without remapping the slots.
The companion keeps a single cube; the explicit diagnostic opens all three connections and allows Memory.
Injectable events: tap (`ObjectTapped`), movement
(`ObjectMoved` then `ObjectStoppedMoving`), face change (`ObjectUpAxisChanged`), `ObjectAccel` stream every
30 ms when `StreamObjectAccel` asks for it. The lights (`CubeId`, `CubeLights`, `SetCubeGamma`) are accepted and
kept per cube.

### Camera (`rendu.py`)

After `EnableCamera`, 15 frames per second in `ImageChunk` of 1000 bytes, 320 × 240, in `JPEGMinimizedGray` like the
robot (JPEG quality 50 without its headers, which PyCozmo puts back). Synthetic view: wall, table, darker floor beyond the
edges, cubes as light boxes with their marker on each face, the charger marker. Perspective from the pose of the
robot and the head angle, with the intrinsics that Cozmonaute assumes (no distortion).

The marker symbols are not shipped with Cozmonaute: they come from a local library, searched for in
this order: the `markers=` option (or `--markers`), the `COZMONAUTE_SIM_MARKERS` variable, then the library of
PyCozmo's prepared resources (`markers.npz`). Cozmonaute's JSON catalog (`marker-catalog-local.json`) and `markers.npz`
are accepted. Without a library, the cubes are drawn without a symbol and `sim.markers_available` is `False`: the tests
that need it are then skipped.

Faces are not drawn: `inject_faces(session, [(x, y, w, h)])` hands a detection directly back to the session.

### Animations and sound

The animation stream (`OutputAudio`, `OutputSilence`, `DisplayImage`, `AnimHead`, `AnimLift`, `AnimBody`, lights,
`StartAnimation`, `EndAnimation`, `AnimEvent`) is accepted, counted and logged, without rendering. Each packet is
timestamped on receipt (monotonic time and world time). Large audio and image arrays are represented by
their length in the log, whose size stays bounded by `log_size` (20,000 entries by default). The simulated robot "plays" one animation
frame every 1/30 s: `AnimationState` reports the bytes and frames played (PyCozmo's animation controller
adjusts to it), `AnimationStarted`, `AnimationEnded` and `AnimationEvent` are sent at the right time,
`IS_ANIMATING` is raised between the start and the end of an animation, and `AnimHead` and `AnimLift` move the head and the
lift. The last face image is kept (`sim.face()` renders it as a 128 × 32 image).

## Scenario API (tests)

```python
from cozmonaute.simulateur import connected_session, simulated_robot, wait_until

with simulated_robot(markers=False) as sim, connected_session(sim) as session:
    sim.place_robot(-150, 0, math.pi)               # off the charger, in millimetres
    session.command('drive', {'left': 50, 'right': 50})
    sim.wait_for(lambda s: s.world.robot.x < -160)
    stop = sim.wait_for_command('StopAllMotors', timeout=2)   # the 0.6 s lease
```

- Starting: `simulated_robot(host=None, **options)` (context), `start_simulator(...)`, or
  `SimulatedCozmo(host).start()` / `.stop()`. Without an address, a free `127.0.0.x` address is taken: several
  simulators run at the same time, one per address (PyCozmo always targets port 5551).
- Session: `connected_session(sim, wake=False)` (context), `connect_session(session, sim)`, `close_session(session)`.
  `wake=False` skips the wake-up animation played on connection; `close_session` disconnects without the
  going-to-sleep animation.
- Time: by default the world advances with the clock. `SimulatedCozmo(realtime=False)` freezes it; `sim.advance(seconds)`
  advances it in one go (in both modes). Telemetry continues to be sent in real time.
- Staging: `place_robot`, `place_robot_on_charger`, `place_charger`, `set_table`, `place_cube`,
  `set_cube_available`, `set_battery(charge=… or voltage=…)`, `set_charge_duration`, `pick_up`, `put_down`,
  `set_falling`, `set_orientation`, `tap_robot`, `poke`, `tap_cube`, `move_cube`, `flip_cube`, `disconnect_client`.
- Playback: `commands(name=None, since=None)` (timestamped log of everything the client sent, including the animation,
  audio and face stream; `since` uses the monotonic time), `wait_for(predicate)`, `wait_for_command(name, where=…)`, `snapshot()`, `face()`,
  `status_flags()`, `odometry_pose()`, and the world itself in `sim.world`.
- Environment checks: `loopback_available()` says whether UDP on the loopback is allowed (the tests are
  skipped otherwise, with the reason).

Tests: `tests/test_simulateur_monde.py` (world, rendering, encoding, no network) and `tests/test_simulateur.py` (real
session against the simulator), about 40 s in all:

```bash
.venv/bin/python -m unittest discover -s tests -p 'test_simulateur*.py' -v
# With the markers (local catalog, not shipped):
COZMONAUTE_SIM_MARKERS=path/to/marker-catalog-local.json .venv/bin/python -m unittest discover -s tests -p 'test_simulateur*.py'
```

`tests/test_scenarios_vie.py` (`vie` = life) adds five companion scenarios: first connection and full birth followed by
three simulated minutes of activity, evening then night sleep on the charger, reunion after three days,
ten days of holiday with age and needs preserved, and Stop taking priority during a tantrum. Each scenario uses
a dedicated loopback address and a temporary memory folder. The civil clock injected into `Memoire` (`Memoire` = memory)
allows jumps of days; the explicit needs ticks allow the minutes of activity without speeding up
the transport delays. The wait before sleep is shortened on the brain of this test session.
The other transitions are played over the real link, with bounded waits on the states and the commands.
An additional test, with no network, checks the timestamps, the compact fields, the counters and the log bound.

```bash
.venv/bin/python -m unittest discover -s tests -p 'test_scenarios_vie.py' -v
```

If the sandbox forbids local UDP, the five scenarios are explicitly skipped; the log test still runs.

## Known gaps

- `AnimBody` (the treads of an animation) is counted and logged but does not move the robot.
- Robot path following (`AppendPathSeg…`, `ExecutePath`) is not simulated; `DockWithObject` always replies with a
  failure (`PickAndPlaceResult`).
- No collisions: the robot passes through the cubes and the body of the charger; a lifted cube disappears from the image, a cube
  turned over stays drawn upright.
- Colour images are sent as full JPEG (`JPEGColor`, which PyCozmo also reads) and not as `JPEGMinimizedColor`;
  Cozmonaute only uses grey.
- Noise-free sensors: perfect IMU at rest, `cliff_data_raw` with two values (void or table); cube accelerometer
  units assumed to be mm/s².
- No faces drawn, no voice recognition or back-touch (`backpack_touch` at 0, as on the
  robot tested).
- Tread slip is not modelled: the robot turns exactly by (right − left) / 47.7 mm.

## Hooks to add

The simulator has not modified any existing module. These small hooks would make the tests simpler or more
complete:

1. **Robot port.** `RobotSession._connect` creates the client with `robot_addr=(ip, 5551)`. A port parameter
   would allow several simulators on `127.0.0.1`; today each simulator takes its own
   `127.0.0.x` address, which works on Linux but not everywhere (macOS only answers on `127.0.0.1` by default).
2. **Face injection.** `RobotSession._on_detection` is private and ignores detections when `vision` is
   `None`. `inject_faces` therefore installs a replacement vision and then calls this method. A public method (or
   a vision factory passed to the constructor) would be safer.
3. **Immediate disconnection and skipped wake-up.** `disconnect()` plays the going-to-sleep animation and the connection plays the
   wake-up one (several seconds each). The test helpers call `_disconnect_now()` and replace
   `_start_lifecycle` on the instance. An `animate=False` parameter (or equivalent) would avoid using the internals
   of the session.
4. **NV read of the registered cubes.** Right after the camera calibration reply, PyCozmo itself requests
   the entry of the registered cubes (28 bytes), just when `_read_saved_cubes` reads the same entry (1024 bytes). The
   replies carry no transaction number: Cozmonaute may take the 28-byte reply and note "Registered cubes
   unreadable". The simulator replies like the robot (the requested length), so the problem appears there;
   it is probably present on the robot too (to be checked). Possible fix: keep only the replies whose
   length matches the request in `nv_storage.read_nv_records`, or do not let PyCozmo read this entry.
5. **Marker catalog.** The session loads its catalog from the folder of the original resources or, without it, from
   the marker library of PyCozmo's prepared resources (`_marker_catalog_loaded`). To test the charger search or the
   camera's monitoring of the cubes with another catalog, it would need to be given its path; the current tests pass
   the received images straight to Cozmonaute's detector.
6. **Clock.** The session reads `time.monotonic()` directly: the simulator's manual time (`realtime=False`) cannot
   speed up its delays (lease, telemetry, sleep). An injectable clock would allow long scenarios
   (discharge, nap on the charger) in a few seconds.

## Companion goal bandit (experimental, #60)

Set `COZMONAUTE_GOAL_BANDIT=1` before starting the console to opt in.
Unset it and restart to restore the original priorities and idle wandering.
The brain can rank three eligible activities after higher-priority decisions
have run — looking for a cube, exploring and searching for a person. It
keeps the existing controllers and cooldowns. In this mode all spontaneous
wandering goes through the scheduled exploration decision. A quiet, tired
or agitated companion can decline all candidates.

The policy uses the same symbolic observations as the world brief. It
groups outcomes by day phase, charger location known, rest and calm bands,
visible people (without identities), and cube visibility and connection.
Compared with [the proposed context in §4.5](specs/natural-behavior.md#45-curiosity-and-learning-by-trying-l4),
this trial uses a rest band and tracks charger knowledge and cube connection.
Battery and cliff checks restrict eligibility without splitting the counts
by battery band or edge proximity. The trial has no zone feature.

For each context UCB tries unseen goals first, then scores mean reward plus
`sqrt(2 * log(context trials) / goal trials)`. A separate generator seeded
with 0 at session start breaks ties reproducibly. The console goal journal
shows candidate scores rounded to three decimals or marked as untried.
It omits the context key.

A face found earns 1 as an opportunity for interaction. A finished route
or found cube earns 0.75. Only cliff, pickup, obstacles and search
timeout earn −1. Other causes, including user Stop, disconnection and
controller errors, leave both counts and repetition history unchanged.
Each consecutive identical goal, status and cause costs another 0.125,
with a floor of −1. After three identical outcomes the goal is excluded
until a different arm records a scored outcome. With no alternative the
robot can stay idle.

Inspect `session.brain.bandit.snapshot()` under the session lock. It returns
detached counts and cumulative rewards by context and arm, the last outcome
and its run length. The policy consumes the terminal outcome before the
existing memory write. It survives companion restarts within a session.
Erasing all memory interrupts active goals and resets the counts, repetition
history, pending choice and tie breaker. Closing the session discards the
policy. No learned state is loaded from the journal or written to the
database (#62).

Run `uv run python -m unittest discover -s tests -p 'test_goal_bandit.py'`.
The A/B test scripts 16 days with two independent awake windows per day.
A person appears during morning searches and picks up the exploring robot
while a wheel command is active so the motion gate records the pickup.
Evening searches time out and exploration can finish. Both runs use the
same script and fake transport. The test compares goal counts and gate
revocations excluding normal finishes. A separate simulated cliff trial
checks that revocation overrides subsequent cleanup exactly once.
These accelerated controller tests do not measure physical route quality.

## Cube curiosity (experimental, #61)

Set `COZMONAUTE_CURIOSITY=1` **together with** `COZMONAUTE_GOAL_BANDIT=1` to opt in. Curiosity is a term of
the bandit's shared scoring, not a second policy: without the bandit the variable is ignored, and with it
unset (the default) scores, tie-breaking and records are exactly those of the bandit alone (which, with or without curiosity,
counts a completed `look_for_cube` scan that found nothing as a zero-reward trial, so the arm does not
stay untried forever). It stays
opt-in because the bandit is opt-in and no physical trial has validated it.

**What it does.** When the eligible goals have all been tried in a context, a bounded bonus (at most 0.5,
against rewards of 0.75–1) is added to the cube skills among them (`look_for_cube`; `play_cube` is
scored and recorded but is a reaction, not a selectable goal). It never adds a candidate, starts or
stops a controller, or touches needs and moods, so it can only choose among goals the brain already
found eligible. Untried goals still come first.

**Signals** (symbolic only, never pixels, so a television or a passer-by cannot attract it):

- *Novelty*: the coarse state `day phase / cube (seen, recent, connected, none) / person` has a visit count
  that decays by 5 % at each recorded goal. Bonus `0.4 / sqrt(1 + visits)`.
- *Prediction error*: for each state and cube skill, the success rate predicted from earlier outcomes
  (`cube_found`, `cube_not_found`, or the status of a finished game) is scored before it is learned. The
  first outcome only seeds it. After three, the mean squared error earns up to 0.3: a skill that is
  *inconsistent* here is worth practising, one that always succeeds or always fails earns nothing. A
  cliff, pickup or obstacle stop marks the skill unreliable in that state and removes its bonus. Stop,
  disconnection, erasure and revocation teach nothing.

**Limits.** Curiosity stays silent on any sign of discomfort: calm below 0, rest need below 0.6, upkeep (`entretien`) need below 0.3, quiet,
sleepy, rest requested, cliff, pickup, falling, charger, wheels not allowed, a Stop gesture. These come
on top of the bandit's own vetoes (agitation, battery, search, docking), which return before
the bandit is consulted. A bonus only counts when it changes the winning set; it is then charged, when the goal is
actually dispatched, to a
budget of 6 per session and 12 per UTC day, with 300 s between two and never twice in a row in the same
state (habituation). A running goal or a playing animation is never interrupted: the brain returns
before choosing a goal while one is active, so long animations are never truncated.

**Records.** With curiosity on, each goal outcome carries `curiosity: {state, curious}` next to the
existing fields. The scores and the day budget are rebuilt from the last 100 outcome records the first
time they are needed, so a restart keeps habituation and the day budget; a full erasure resets them and
does not rebuild them. A partial erasure (person, people) rebuilds the budget and the recent outcomes
from memory and keeps the counts, which are symbolic; a full erasure and an erasure of old memories handle
them as described under Persistence below. The console goal journal appends the bonus split (`novelty+surprise`) and whether
it changed the choice. `session.brain.bandit.snapshot()['curiosity']` shows visits, skills and budgets.

Run `uv run python -m unittest discover -s tests -p 'test_curiosity.py'`. The scripted scenario plays 14 days
of four windows with a connected, out-of-sight cube (found two times in three, one pickup while
turning) in real controllers and a simulated table, with and without curiosity. It checks that curious
picks happen in several cube contexts within the budgets, that no goal repeats beyond the bandit's run
limit, and that gate revocations equal the bandit-only run. These accelerated tests do not measure
cube interaction in the room; the physical trial protocol still applies.

## Persistence of bandit and curiosity state (#62)

Under the same opt-in flags (`COZMONAUTE_GOAL_BANDIT=1`, plus `COZMONAUTE_CURIOSITY=1` for curiosity), the
learned state is kept in the robot's own memory file, so it is per robot serial and survives restarts. Nothing is stored,
read or restored when the bandit is off.

* **Where.** Rows of the existing `faits` table, subject `compagnon`: `bandit:<context>` (counts and rewards per
  arm), `curiosite:visite:<state>` and `curiosite:competence:<state>|<skill>`. Each is a **deduction** of source
  `cozmonaute` (computed from recorded outcomes, never an observation), with a confidence that grows with the
  number of trials. The memory MCP server can read them, as it reads every fact, and stays read-only.
* **Expiry.** A row expires 30 days after its last change, so a context nobody revisits is forgotten on its own;
  an unchanged row is never rewritten, which keeps its date.
* **Restart.** On connection the state is loaded before the first decision. A remembered count changes the UCB scores
  of that context (`untried` becomes a number), and the goal journal then adds `scores include earlier sessions`.
  An empty memory, another robot or an unseen context yields exactly the previous (Phase 0) scoring.
  Restored curiosity counts are not counted again from the outcome records, which still restore the day budget and
  habituation.
* **Corrupt or stale.** A row with another nature or source, a date in the future, unreadable JSON or an impossible
  value (negative count, reward larger than its count, unknown goal or context) discards the whole part it
  belongs to: the policy forgets and scores as Phase 0 (curiosity then rebuilds from records as before). The state
  is only read by the scoring step that comes after every veto, so it can change which eligible goal is picked,
  never whether the robot moves, and it never goes through the motion gate.
* **Erasure.** The Settings erasure of everything deletes these rows with the rest of the memory and resets the live
  state without rebuilding it. Erasing what is older than a date deletes the rows created before it (their date is the
  first write), then reloads what is left. Erasing people leaves them: they hold no personal data.

Run `uv run python -m unittest discover -s tests -p 'test_learning_persistence.py'`. Automated checks do not establish
that the remembered scores help on a physical robot.
