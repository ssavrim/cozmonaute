# Simplifying Cozmonaute with PyCozmo and onboard functions

> **Superseded on 30 December 2026.** Cozmonaute now runs on zayfod's PyCozmo and keeps its additions in
> `cozmonaute/pycozmo_ext/`; see [PyCozmo and what Cozmonaute adds to it](../specs/pycozmo/README.md). Kept for the inventory.

Study dated 6 December 2026. Code analysis only; no extraction, PyCozmo modification or robot experiments were performed.

## 1. Proposed decision and method

**Porting to the PyCozmo library (A) offers the largest and most predictable simplification.** Start by fixing its transport gaps, reuse its edge memory, then extract a motion executor with leases and clip primitives. The existing firmware (B) already provides motor control loops, cliff stops and an animation stream player. It does not provide the complete autonomous companion that the application sometimes seems to attribute to it. Delegating more to it can simplify some controllers, but does not currently allow the companion's safeguards, vision or decisions to be removed.

**Estimated** scale, after retaining adapters: **1,315 to 1,755 fewer net lines** in Cozmonaute production code for the first six work packages below, then a further **1,750 to 1,900** if the generic simulator moves to another repository. These transfer maintenance to PyCozmo; they do not remove that much code from the two projects combined. Firmware functions already in use provide **no demonstrated additional removal**; a later path-following study could save around 100 to 180 controller lines, without removing the planner or monitoring.

Most of `robot.py` remains application-specific. It therefore needs to be broken up even if every port succeeds. Moving 800 lines into another Cozmonaute module reduces the size of `robot.py`, but saves zero lines across the backend.

### Baseline and counting

- Initial reading: `docs/pycozmo-extraction.md:3–46`, `docs/specs/motion-protection.md:20–64,93–187,228–311`, `DESIGN.md:19–76` and the sources cited below. The first document proposes extractions without establishing parity with the current fork.
- Reference: gitlink `third_party/pycozmo` at `a36c93007c27dc938646b51abdb37a015d8d7478`. `.gitmodules:1–3` points to the `ssavrim/pycozmo` fork; `pyproject.toml` loads it through a local editable path. Pinning the gitlink and using an editable installation are separate properties.
- Line references to `client.py` below are to that revision. Since the fork was rebuilt as upstream plus a stack of theme commits (pin fe7a675), upstream's client is `pycozmo/client_upstream.py` and the fork's additions are mixins in the `pycozmo/client/` package that compose `Client`; module names, counts and line numbers cited here may have moved.
- **Lines = physical lines**, including comments, docstrings and blanks, measured with `len(Path(...).read_text().splitlines())`. Ranges are inclusive. Figures measure the volume to review, not complexity or executed lines. Future savings are net ranges after adding facades and configuration.
- **Tests = `test_*` function/method definitions**, counted with `ast.walk(ast.parse(...))`, without execution or expansion of parametrization and `subTest`. This is neither a coverage rate nor a count of validated hardware scenarios. A suite of 52 tests does not exercise every line of its associated responsibility.
- The [measurements table](porting-to-pycozmo-measurements.csv) contains the ranges and associated suites. The 23 rows for `robot.py` form an exhaustive, non-overlapping partition. Suites are deliberately **non-exclusive**: do not sum test counts in the tables.
- Measured baseline: **83 Python files, 37,252 lines** under `cozmonaute/`; **107 suites, 2,246 test definitions** under `tests/`. `robot.py`: **10,312 lines**, or 27.7% of production Python; **375 methods** in `RobotSession`, **286 distinct attributes assigned to `self` in its constructor**. The last figure excludes attributes created later.
- Detailed scope: **17,168 lines**, comprising `robot.py`, the 18 modules in the following inventory and the simulator's seven files. Other product modules were not all audited line by line.

Minimal reproduction of the measurements, from the repository root, without importing the backend:

```python
import ast
from pathlib import Path

p = Path('cozmonaute/robot.py')
print(len(p.read_text().splitlines()))
p = Path('tests/test_protection.py')
print(sum(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
          and n.name.startswith('test_')
          for n in ast.walk(ast.parse(p.read_text()))))
```

## 2. Measured inventory

In the verdicts, **A** means a PyCozmo candidate, **B** an existing onboard function or possible delegation through the protocol, and **app** code to keep in Cozmonaute. "Remove" refers to a copy or workaround made unnecessary by migration, never a safeguard removed solely on the strength of a command name.

### Modules around the session

Suite names omit the `tests/test_` prefix and `.py` suffix. `U` denotes an identified unit-test subset, `I` integration; a number without this distinction covers the entire suite.

| Responsibility / source | Lines | Associated existing tests | Actual coupling | Verdict |
|---|---:|---|---|---|
| Transport, ACK and raw telemetry — `protocol_client.py:1–95` | 95 | `protocol_client` 6; ACK: 2 in `companion_always:603–622` | PyCozmo, threads, clock; local import of `cube_slots` | **A, high priority**; remove subclassing and private-method replacement after upstream integration |
| Radio command 0x05 and reservations — `cube_slots.py:1–116` | 116 | `cube_slots` 11; `cubes_session` 42; 2 packet tests in `simulator_cubes3` | Protocol and radio identities; no need for the brain, memory or web | **A**; selecting cubes for a game and colors remain in the app |
| Rendering compatibility — `face_compat.py:1–44` | 44 | `face_compat` 3 | Pillow and a PyCozmo module reference only | **A**, then **remove** the runtime patch |
| Motion, arbitration, leases — `protection.py:1–904` | 904 | `protection` 43 = 41 engine + 2 static guards; `protection_session` 44 | Only one application import: `self_righting`. But priorities, French text, budgets, exceptions and the legacy profile are product policies | **Partial A** for the executor; policies **app**; motor control loop **B** |
| Raw cliff detection on a platform — `edge_sensor.py:1–46` | 46 | `edge_raw` 11 = 4 U + 7 I | `math` only; thresholds of 100 / 150 ms and grace of 2 s / 100 mm come from a specific hardware context | **Configurable A**, retain the measured profile and activation context in the app |
| Edge memory, retreat reflex — `edges.py:1–180` | 180 | `edges` 7; PyCozmo already has 17 tests in `test_edges.py` | Standard library only | Already **A** in the fork; **remove the copy** after parity checks. Immediate cliff stop **B**, spatial memory off robot |
| Self-righting decision — `self_righting.py:1–105` | 105 | `self_righting` 29 = 6 policy + 5 gate + 18 session | Pure computation; animation name, thresholds and implicit announcements are fixed | **Partial A**, explicit parameters; permission and assistance **app**. No "right yourself" firmware command identified |
| Product library and media — `media.py:1–572` | 572 | `media` 14; 3 library tests in `original_media` | Directories, creations, voice, selected assets, lifecycle, gate | **App**; extract only the generic clip loader and decoder. Motor playback **B** |
| Original catalog, mixing and timing grid — `original_media.py:1–286` | 286 | `original_media` 19, including 3 library I, 10 creations, 3 catalog and 3 grid/DSP | `.audio`, Anki asset paths, sound resolver for creations; no brain or personal memory | **Partial A / reuse** of existing `anim_audio`; do not copy a second Wwise pipeline |
| Choreography, voice composition and reactions — `sequences.py:1–207` | 207 | `sequence_catalog` 10; binary reference `fixtures/sequences-v1-wire.json` | Product catalog, sounds and expression choices; `with_voice:109–166` is more generic | Choreography **app**; track composition **A**; stream playback **B** |
| Face and tone rendering — `sequence_render.py:1–81` | 81 | `visage_reactif` 19, shared suite, not 19 tests specific to this module | `.audio`, Pillow, NumPy and PyCozmo renderer; no memory | **Partial A** for conversions and primitives; character appearance and presets app |
| PCM, resampling and effects — `audio.py:1–158` | 158 | `audio` 4; 2 DSP tests in `original_media:80–112` | NumPy and packets only | **A** by extending `pycozmo.audio`, with codec and filter comparisons |
| Gaze target, geometry and smoothing — `gaze_decisions.py:1–443` (`regard` = gaze) | 443 | `regard` 46; `regard_session` 39 | NumPy, explicit state; familiarity and mood weights in `:165–244` | **Partial A** for geometry/smoothing/eye-to-head handoff; social preference app |
| Navigation on a declared map — `navigation.py:1–505` | 505 | `navigation` 14; `navigation_session` 11 | Pure computation; command parser, session reference and French messages mixed into the core | **Partial A**; segment following possibly **B**; map, product validation and session cancellation app |
| Docking geometry — `firmware_dock.py:1–83` | 83 | `firmware_dock` 5 | `.perception`, `.markers`, OpenCV, calibration and factor 1/1.058 | **Partial A** if calibration is injected; visual loop still off robot, motor action **B** |
| Marker-to-object transform — `localization.py:1–251` | 251 | `localization` 15 | `.markers`, `.navigation` validators, OpenCV, NumPy; CLI and native geometries | **A** for `:25–179`, CLI and asset selection app |
| Observations and charger — `perception.py:1–173` | 173 | `perception` 6 | `.markers`, locally calibrated sizes and offsets `:20–32` | **Partial A**, explicit dimensions and confidence; local calibrations app |
| Marker catalog — `markers.py:1–453` | 453 | `markers` 18 | OpenCV, NumPy, local catalog and CLI; PyCozmo already has a module with the same name | **App for now**; reuse only pose calculations after comparison. No savings counted for the whole catalog |
| Complete simulator — seven files, details in §5 | 2,154 | 57 in the five `simulator*` suites | Three dependencies on the app to sever; session scenarios and specific assets | **Partial A** for the protocol robot; companion scenarios **app** |

The absence of imports from `brain`, `vie` (life), `memoire` (memory) or the web was established by reading imports and calls in the modules mentioned. It does not suffice to prove neutrality: `regard` weights a mood, `protection` knows about learning and `self_righting` chooses a specific clip. Conversely, lease mechanics, coordinate conversions and PCM primitives intrinsically require no companion data.

### The 10,312 lines of `robot.py`

The aggregated disjoint ranges are detailed in the CSV; test counts are those of **associated suites**, shared across several rows. They avoid claiming line-by-line coverage that this analysis does not establish.

| Responsibility (locations in `cozmonaute/robot.py`) | Lines | Associated tests | Coupling and verdict |
|---|---:|---:|---|
| Foundation, gate adapter, constants, constructor `:1–576` | 576 | 52 (`robot`) | 286 initialized attributes; **app**, except motion-tracking adapter **A** after decoupling |
| Body learning and stacking `:577–1148` | 572 | 81 (`apprentissage`, `corps_session`) | Budget, skills, memory; **app** |
| Tracking and gaze `:1149–1260,5469–5714` | 358 | 85 | Target policy and activities; **app**, consumes geometry **A** |
| Protection state and edge reflexes `:1261–1366,2004–2016,6884–7074` | 310 | 51 | Activities and world; **app**, trajectory calculation candidate **A** |
| Connection, state, monitoring and shutdown `:1367–1520,2017–2094,9997–10312` | 548 | 60 | Generation management, pause/resume and cleanup; **app**, generic link health **A** |
| Life, memory, people, speech, events `:1521–1935,2209–2481,2683–2876` | 882 | 62 | **App**, product data and decisions |
| Cube storage, carried charger and world `:1936–2003,2877–3008` | 200 | 29 | Persistence, identity association and provenance; **app** |
| Battery and charging duration `:2095–2208` | 114 | 52 (`robot`, mixed suite) | Reusable filtering, charging strategy and narrative **app**; voltage/contact **B** |
| Meeting (`rencontre` = meeting) `:2482–2682` | 201 | 7 | Social protocol, memories, consent; **app** |
| Session navigation `:3009–3154` | 146 | 11 | Cancellation, map, commands; **app** |
| Waking and sleeping `:3155–3301` | 147 | 11 | Identity, chosen clips, memory, disconnection; **app**, clip player **B** |
| Charger: raw data, departure, search, return `:3302–3468,3654–4344` | 858 | 73 | Vision, landmarks, rest and battery; **app**, generic bounded departure possible **A** after stabilization |
| Session self-righting `:3469–3653` | 185 | 29 | Permissions, media preparation and assistance; **app** |
| Radio, test bench, cube perception, physical play `:4345–4721,5416–5468,7075–7572,8931–9083` | 1,081 | 55 | Mix of reservation **A**, activities/test bench/world **app** |
| Games, preparation, temporary lights `:4722–5242` | 521 | 63 | Rules, score and memories; **app** |
| Program execution `:5243–5415` | 173 | 30 | Studio language and evidence of completion; **app** |
| Hands, signs, colors, camera policy `:5715–6601` | 887 | 57 | Personal learning and arbitration; **app**, limited generic camera state **A** |
| Images, diagnostics, UI state, faces `:6602–6883` | 282 | 71 | Serialization and people; **app** |
| Session firmware docking `:7573–7866` | 294 | 49 | Vision, activities, evidence of pickup and journal; **app**, motor controller **B** already used |
| Companion, brain, search, exploration `:7867–8480,9084–9202` | 733 | 125 | Product decisions; **app** |
| Cached expressions and reactions `:8481–8930` | 450 | 54 | Character, voice and context; **app**, clip primitives **A** |
| Commands and numeric validation `:9203–9846,9991–9996` | 650 | 99 | Public backend contract; **app** |
| Face enrollment and voice selection `:9847–9990` | 144 | 46 | Personal data and preferences; **app** |
| **Total without double-counting code** | **10,312** | **Not summable** | No transfer of the entire session to PyCozmo |

## 3. What the firmware can actually handle

The accessible protocol describes commands and telemetry. A suggestive name demonstrates neither complete autonomy nor hardware compatibility. Observations from the fork are summarized in `third_party/pycozmo/docs/robot_support_audit.md:9–31` and `third_party/pycozmo/docs/specs/protocol-gaps.md:125–139`. The [public PyCozmo repository](https://github.com/ssavrim/pycozmo) also distinguishes onboard functions from off-robot computation; the detailed conclusions here rely on the pinned local revision.

| Accessible onboard function | What it can handle | What must remain on the host / realistic savings |
|---|---|---|
| `DriveWheels`, head, lift, calibration, in-position indicators | Motor control loops and reaching targets; do not reimplement a high-frequency position loop | The wheel packet carries no lease. `Client.drive_wheels(duration=...)` sleeps on the host then stops (`client.py:492–500`). No demonstrated 600 ms firmware watchdog. Keep leases, contextual limits, Stop and send-failure handling. New savings: 0 |
| `EnableStopOnCliff`, `CliffEvent`, `RobotStopped` | Initial local cliff stop, without waiting for the network; explicit activation each session | Transport ACK ≠ proof of correct sensor configuration. Also keep subsequent state, raw data, floor memory, controlled retreat and platform exceptions. Only one useful front sensor on the hardware studied; no guaranteed side/rear monitoring. New savings: 0 |
| `IS_PICKED_UP`, `IS_FALLING`, contacts/charging, positions and speeds in `RobotState` | Onboard detection and measurement feedback | Flags are not a permission policy; "On his back" is inferred from gravity and pitch, not an equivalent posture flag in `RobotStatusFlag`. Keep freshness checks, rejection of old clients and activity cutoff |
| `EnableBraceWhenFalling`, adjustable cliff threshold | Reflex option and configuration documented by the protocol | Effect and safe values not established here. Does not replace the gate; no savings credited. The threshold trial in the fork showed no effect on raw data at rest |
| `StartAnimation`, `AnimHead`, `AnimLift`, `AnimBody`, `DisplayImage`, `OutputAudio`, `EndAnimation` | Synchronized playback clock and buffer, motor interpolation | FlatBuffers clips, procedural rendering, Wwise resolution and synthesis are on the host. No API identified for permanently installing a named clip then replaying it offline. Keep stream feeding, buffer management, cancellation and track control; already largely in PyCozmo |
| `DockWithObject`, `DockingErrorSignal`, `AbortDocking`, results | Motor approach to a target and pickup/placement/roll according to the action; the low-level controller exists in the protocol `protocol_declaration.py:420–455` | Vision still supplies the error every frame. `robot.py:7769–7865` handles detection, tracking, calibration and reporting. The declaration describes the structures as not hardware-validated; the simulator returns failure. No quantifiable replacement of Return to charger before trials |
| Returning to and leaving the charger | Contacts and charging are onboard; motor commands enable the maneuver | No complete return through a single command was identified. `BehaviorDriveOffCharger` is an **unfinished** Python class, not a firmware behavior (`behavior.py:211–222`). Visual search, pre-docking, reversing, contact bounce and protection restoration remain necessary |
| Odometric pose, `SetOrigin`, path segments and `ExecutePath` | Odometry computation and following lines/arcs/rotations already onboard | Obstacle map, A* plan, valid origins, monitoring and observed arrival remain on the host. `Client.go_to_pose:515–543` waits without a timeout and registers its handler after sending: unsuitable as a direct replacement for monitored navigation. Potential savings of 100–180 lines of following logic in `navigation.py:306–480`, yet to be demonstrated |
| Self-righting | Execution of roll clip tracks | No safe, bounded, autonomous reflex identified. A 3 s calm period, three upright states, two attempts, immediate stop and request for help are host rules. The gyro does not distinguish handling from rotation produced by the clip itself |

Sources for limits and conversions: `third_party/pycozmo/pycozmo/robot.py:63–172`, `client.py:309–349,472–543,572–591,628–683`, `anim.py:145–253` and `third_party/pycozmo/docs/functions.md:112–292`. The encoding bounds of `AnimHead` / `AnimLift` (`anim.py:167–178`) are not a mechanical envelope or permission to move. Keep explicit software bounds even though the motors have their own end stops and calibrations.

### What cannot be ported to the stock robot

This interface has no onboard Python environment, application-code loading or general scene memory that would allow `MotionGate`, OpenCV, personal memory, needs or the brain to move onto the robot. `NvStorageOp` accesses specific storage tags, not a deployment filesystem (`third_party/pycozmo/docs/functions.md:298–324`). OTA transfers existing firmware images; it is not a behavior extension (`:330–368`).

**Within the project's supported scope, the firmware therefore cannot be modified to host these modules.** The repository does not provide a toolchain, sources or deployment procedure for custom firmware. This does not prove absolute hardware impossibility: the structure and signatures are partially documented, and `cozmonaute/firmware.py:1–6,63–83` states that the reported identity proves neither authenticity nor compatibility. Do not turn this uncertainty into a claim of a demonstrated cryptographic lock. A firmware replacement project would be separate research, with no guaranteed backend savings here.

## 4. PyCozmo candidates: boundaries, APIs and migrations

All signatures below are **proposed**, except APIs explicitly identified as existing. Types, units and the monotonic clock must be public; library errors carry a stable code, translated into French by Cozmonaute. Effort is in working days for someone familiar with the repository, including adaptation and automated tests; upstream review, release and robot availability delays are excluded. Savings are repeated in §7 without adding the subparts again.

### A1 — Transport, acknowledgments, raw sensors, slots and robust rendering

**Move.** `pace_blocked_sender:35–53`, `AcknowledgedWindow:13–32`, exposure of raw values before callbacks in `ProtocolClient:63–95`, then `cube_slots.py:1–116`. Fix `SendThread._collect_messages` directly (`pycozmo/conn.py:78–111`): when the window is full or after Disconnect, wait interruptibly, preserving the retransmission check before each collection. Stop replacing an instance method from the application. Port the inverted-shape safeguard from `face_compat.py` to the faulty rendering location, without globally replacing Pillow.

Proposed API, compatible with existing calls:

```python
Connection.send_with_receipt(packet: Packet) -> CommandReceipt
CommandReceipt.wait(timeout: float | None = None) -> bool
CommandReceipt.done() -> bool
CommandReceipt.result() -> None  # exception on reset, shutdown or failure
Client.enable_stop_on_cliff(enable: bool = True) -> CommandReceipt
Client.set_prop_slot(factory_id: int, slot: int) -> None
SlotAllocator.allocate(factory_id: int, cube_type: int | None = None,
                       *, one_per_type: bool = False,
                       preferred_slot: int | None = None) -> int
SlotAllocator.observe(slot: int, factory_id: int, connected: bool,
                      cube_type: int | None = None) -> None
SlotAllocator.free(slot: int) -> None
Client.cliff_data_raw: tuple[int, ...] | None
Client.backpack_touch_raw: int | None
```

Preserve the legacy `set_object_connection` boolean during a documented transition, but do not present its final byte as the correct three-slot protocol. Declare 0x05 in the generator and protocol references rather than maintaining the `SetPropSlot` subclass. On reset, complete receipts as failures, never successes; the current `threading.Event` cannot represent that failure. A cumulative ACK must confirm the packets actually removed, including at sequence-number wraparound. Enabling protection still requires subsequent telemetry; the receipt does not prove mechanical execution.

**Migration.** First characterize event order and 0x05 bytes; modify the library in its own repository; adopt a pinned revision; convert the receipt in the connection wiring; then remove subclassing. Slots and rendering can ship separately from the receipt mechanism.

**Tests that follow.** The 2 `BlockedSenderTests` in `test_protocol_client.py:89–125`, the raw-data test `:11–19`, the 2 `ProtectionReceiptTests` in `test_companion_always.py:603–622`, the 2 lift conversion/command tests in `test_protocol_client.py:30–49` as PyCozmo regression tests, the 11 in `test_cube_slots.py` and the 3 in `test_face_compat.py`. The program/state test in `test_protocol_client.py:51–85`, the other 24 tests in `companion_always` and the 42 in `cubes_session` remain in the app. Add lost/duplicate/cumulative ACK, wraparound, reset with pending receipts and sender stop-response time; the two existing pacing tests do not measure actual CPU usage.

**Backend reduction.** 255 source lines involved, **200–240 net lines** removable after a facade; elimination of three dependencies on private details. **Effort 2–4 days; medium risk**, mainly ACK semantics, 0x05 compatibility and shutdown races.

### A2 — Reuse `pycozmo.edges`, expose a configurable cliff filter

`pycozmo.edges` already exists: 263 lines versus 180 in the local copy. Its `TableMemory` and `CliffRetreat` have the required methods; `observe(...)` also provides post-pickup grace rules. The app already applies them in `_edge_tick:6925–6991`, with more precise charger and self-righting context. **Do not call both grace mechanisms simultaneously.** First step: import the classes and keep explicit calls to `note_pose`, `note_edge`, `forget_edges_since` and session decisions.

Existing API to reuse:

```python
TableMemory.note_pose(x, y, heading, origin) -> None
TableMemory.note_edge(x, y, heading, origin, now) -> None
TableMemory.backup_room(x, y, heading, origin, limit_mm=100.0, step_mm=5.0) -> float
TableMemory.can_turn(x, y, origin, now) -> bool
CliffRetreat.step(x, y, heading, cliff, now, can_turn) -> list[tuple]
```

Current argument types and names must be preserved; the typed public signature can be clarified without silently renaming keywords. New filter from `edge_sensor.py`, in a second small work package:

```python
RawCliffFilter(*, low_threshold: float, confirm_s: float,
               departure_grace_s: float, departure_grace_mm: float)
RawCliffFilter.update(now: float, raw: float | None, contacts: bool,
                     pose: tuple[float, float, int] | None = None) -> CliffReading
RawCliffFilter.near(now: float,
                   pose: tuple[float, float, int] | None = None) -> bool
# CliffReading: available, confirmed_void; no motor decisions
```

The 100 / 150 ms / 2 s / 100 mm profile remains in Cozmonaute. Missing raw data must continue to prevent departure; two low values more than 100 ms apart conservatively confirm a persistent cliff after 150 ms. Do not use the timed filter away from the charger: the immediate flag retains priority there. The "near charger" decision calculated in `robot.py:3321–3340` remains application-specific.

**Migration/tests.** Replay the 7 tests in `test_edges.py` against both implementations before switching, supplement PyCozmo's 17 tests without duplicating equivalent ones, then remove the local copy. The 4 `RawRuleTests:17–59` follow the filter; the 7 `RawEdgeSessionTests:62–210` remain in the app. In the lightweight variant, these tests use synthetic signals; old hardware captures remain outside the repository. Session tests in `test_robot.py:620–777` check policies that remain local.

**Savings/effort/risk.** Edge reuse: **165–175 net lines**, **1–2 days**, low to medium risk. Filter: 46 raw lines, **20–35 net**, **1–2 days**, medium risk related to the hardware domain; included in work package A4 in the ranking to avoid multiplying budgets.

### A3 — A motion executor with injected policies

**Move.** Types `Limits`, `Motion`, `Lease`, `Refusal` (`protection.py:62–128`), arbitration and Stop epoch, renewal/expiration, dispatch, stop/fallback, docking cancellation, independent monitoring (`:131–186,204–239,368–375,408–827,847–904`, separating application-specific branches within them). The list of motor packets and computation of bounds hidden in clips also belong in PyCozmo. `AnimBody` conventions and the special radius must have a single definition.

**Keep.** Table of French priorities and limits, `REASONS` text, budgets of 20 attempts/600 s, wheel permission, battery/return, `migration` profile, shaking rules and self-righting clip identity (`:14–59,70–79,187–202,240–365,377–405,828–845`). Generic freshness and body checks can become reusable rules, but Cozmonaute's composition and exceptions remain explicit. This separation is not yet a mechanical extraction of entire ranges.

Target API:

```python
MotionController(client: MotionClient, *, state: Callable[[], MotionSnapshot],
                 policy: MotionPolicy, clock: Callable[[], float],
                 on_event: Callable[[MotionEvent], None] | None = None)
MotionController.request(origin: str, motion: Motion,
                         limits: Limits | None = None) -> Lease | Refusal
MotionController.renew(lease: Lease) -> Lease | Refusal
MotionController.finish(lease: Lease, *, stop: bool = True) -> bool
MotionController.stop(*, latch: bool = True, motors_first: bool = False) -> bool
MotionController.resume(*, explicit: bool = False) -> bool
MotionController.state_updated() -> None
MotionController.tick() -> None
MotionController.start_monitor(*, interval_s: float = 0.05) -> None
MotionController.close() -> None
MotionPolicy.check(snapshot: MotionSnapshot, motion: Motion,
                   lease: Lease, now: float) -> str | None
MotionPolicy.priority(origin: str) -> float
MotionPolicy.limits(origin: str) -> Limits
```

`MotionClient` defines `drive_wheels`, head/lift, `stop_all_motors`, `play_anim_ppclip`, `cancel_anim` and sending allowed packets. `MotionSnapshot` is immutable and does not depend on a session lock; `MotionEvent` exposes code, origin, timestamp and `stop_not_confirmed`. The `wheels/head/lift/play_clip/send` adapters can be retained for a compatible migration before names stabilize.

**Safe migration.** (1) Extract policy into the app without changing dependencies or thresholds. (2) Inject a consistent state copy and test strict/legacy profiles, including one-time deadlines. (3) Port the executor and its tests to PyCozmo. (4) Keep `cozmonaute.protection` as a facade, then remove only re-exports that have become unnecessary. Never activate two real executors in parallel; an observation-only comparison must not dispatch a second command. Monitoring never renews a lease, and Stop must continue to act before acquiring the session lock.

The motion tracking in `SessionMotionGate` (`robot.py:87–154`, 68 lines) can become an observer of accepted commands. It shields detectors from the robot's own movements, without depending on the brain. Keep this observer in the app for now; observed head/lift completion and flag delays must be characterized before generalization.

**Tests.** The 41 engine tests in `test_protection.py:12–519` are a starting point to split: concurrency, deadlines and failures follow the executor; threshold/origin tests also retain a local contract version. The 2 static guards `:641–681` and their analyzer remain app-specific because they check the repository and single-gate constraint. The 44 tests in `test_protection_session.py` remain in the app. Add Stop during sending, refused renewal, requeued audio and late dispatch, already exercised by the session (`:597–692`), to the PyCozmo contract, replacing only the application setup with a fake client.

**Savings.** Of 904 mixed lines, the transferable core is estimated at 600–750 lines, followed by additional facade/policy code; **450–600 net lines** saved, with the observer included in this range. **Effort 6–10 days; high risk.** Do not simultaneously change the legacy 0.5/0.6/1.5/3 s thresholds, clip deadlines or safety exceptions.

### A4 — Link health, pose samples and camera state

Currently `Client._on_robot_state:309–349` decodes pose, lift and flags, while Cozmonaute timestamps state in `_on_state:2017–2029`, reconstructs a `PoseSample:3009–3020` and checks telemetry loss in `_watchdog:10012–10038`. PyCozmo's state event currently precedes its orientation computation: moving orientation before the callback would change observable order. Characterize that order before enriching the event.

Proposed API:

```python
Client.state_snapshot() -> RobotStateSnapshot | None
RobotStateSnapshot.is_fresh(now: float, max_age_s: float) -> bool
RobotStateSnapshot.pose: PoseSample  # mm, radians, origin_id, frame_id, received_at
RobotStateSnapshot.cliff_data_raw: tuple[int, ...] | None
LinkMonitor.update(received_at: float) -> None
LinkMonitor.tick(now: float, *, max_age_s: float) -> LinkHealth
CameraStreamStats(*, window_s: float, gap_s: float)
CameraStreamStats.observe(received_at: float, mode: str) -> None
CameraStreamStats.fps(now: float) -> float | None
```

PyCozmo already has `enable_camera(enable=True, color=False)` and `camera_settle_remaining(color=False)` (`client.py:572–591`). Do not create a second color/grayscale protocol. Generic camera state is limited to the mode actually requested, throughput measurement and settling; choices based on sleep, hands and spectators remain in the app (`robot.py:5847–5867,5876–5917`). A requested mode does not guarantee that the next image received is RGB; retain format observation and worker generations.

**Migration/tests.** Provide timestamped snapshots and raw sensors in the client, then have controllers consume the same snapshots. The app still decides what to cancel, log and resume after link loss. Keep the 8 tests in `test_connection.py`, the 44 session protection tests and the 57 hand tests; isolate throughput and gap calculations (`test_hands_session.py:546–553,746–786`, 4 tests) to test the library utility as well. State-loss and recovery regression tests remain in `test_robot.py:238–270,847–861`. Adding snapshots to the API also requires tests for negative age, out-of-order data, replaced clients, changed reference frames and late images.

**Savings.** Excluding the A2 filter, **60–110 net lines**, across several mixed blocks; not the 548 connection/monitoring lines. With the filter, **80–145 net** in the ranking. **Effort 3–5 days** with filter; medium risk. These utilities cannot detect a lost packet in silent firmware beyond what received observations reveal, and do not replace the lease monitor.

### A5 — Clips, audio and bounds, reusing the current fork

`OriginalCatalog` still loads and renders clips itself, but the fork now offers `AnimAudioRenderer` (583 lines, 12 tests) and `PreprocessedClip.from_anim_clip(..., audio=...)`. The local "RobotAudio TODO" docstring (`original_media.py:8–10`) therefore no longer accurately describes the pinned library. PyCozmo rendering handles probabilities, containers, Stop/Seek; the app chooses its media from an index and static parameters, and uses creation identifiers greater than `1 << 40`. These are different semantics, not a simple import change.

*Update (December 2026).* The sound of original clips now comes from the fork's `AnimAudioRenderer`, built once per catalog from the resources' `sound/` directory; the wwiser index, the static Wwise parameters and the app's Wwise effect chain are gone. `OriginalCatalog` still loads clips, places the track on its 33 ms grid and mixes the creation media (identifiers from `1 << 40`); creation sounds made of a sound event are rendered by PyCozmo with the clip.

*Update (December 2026, later).* Settings installs into PyCozmo's resource directory (`$PYCOZMO_DIR/assets`), shared with its tools. `OriginalCatalog` takes clips from the fork's `AnimationLibrary`, and the companion's trigger library reads triggers and animation groups through it. Clips moved from the 33 ms grid to PyCozmo's frame timing (keyframes at `round(i * 1000 / 30)` ms, `frame_index()`/`frame_time()` in `original_media.py`), which answers question 4 below for the grid: no slot shares a frame any more, so no audio packet is lost, and the 1000/990 scaling of sound times is gone. The sound list, `decode_voice` and creation media come from the sound banks through PyCozmo (`soundbanksinfo`, `MediaStore`) instead of `audio-index.csv`, and marker detection, docking and the cube symbols use PyCozmo's marker library only.

**Move/reuse.** Metadata/FlatBuffers loading and caching, PCM codec, resampling, track placement/mixing, type filtering and bounds analysis. Sources: `original_media.py:36–108,123–170,259–286`, `audio.py:25–158`, `sequences.py:109–166`, primitives in `sequence_render.py`. Keep asset selection, Studio recipes, creation identifiers, waking/birth, voice selection, motor permission and style in the app (`media.py:121–354,364–441`).

Proposed API, extending existing modules:

```python
ClipLibrary(root: Path, *, audio_renderer: AudioRenderer | None = None)
ClipLibrary.metadata() -> Mapping[str, ClipMetadata]
ClipLibrary.load(name: str) -> AnimClip
ClipLibrary.prepare(name: str, *, tracks: TrackMask,
                    rng: Random | None = None) -> PreprocessedClip
inspect_clip(clip: PreprocessedClip, *, track_width_mm: float) -> ClipBounds
validate_clip(clip: PreprocessedClip, limits: ClipLimits) -> None
pcm_to_packets(pcm: ArrayLike, *, sample_rate: int = 22320) -> list[OutputAudio]
mix_tracks(sounds: Sequence[tuple[float, ArrayLike, float]]) -> PcmTrack
replace_audio(clip: PreprocessedClip, audio: Sequence[OutputAudio], *,
              peak_ms: float | None = None, max_visual_shift_ms: float = 100,
              shift_visuals: bool = True) -> PreprocessedClip
```

`ClipBounds` distinguishes total duration, motor-track end, wheel presence, maxima and **unknown** bounds; an unknown track is never declared safe. `ClipLimits` receives positions/durations/speeds and allowed types, without naming "shaking" or a rollover clip. Identity checks on the prepared object remain local: exposing a simple `allow_unsafe=True` would weaken the current contract.

**Migration.** (1) Make the timing grid, audio end and track inventory observable. (2) Compare codecs and audio bytes with the same PCM. (3) Keep a legacy resolver adapter for creations, and introduce the existing Wwise renderer only with an explicit audio-compatibility decision. (4) Centralize bounds, leaving the gate as the only sender of motor tracks. (5) Remove duplication proven equivalent. Expensive rendering/loading must remain outside session locks.

**Pitfall to retain in tests.** `original_media.FRAME_MS` is 33, whereas `anim_audio.FRAME_MS` is `1000/30`; `with_voice` also uses 30 Hz. Unifying them without a decision can shift transitions. Likewise, the app's 20 trailing silent frames prevent buffer truncation; do not remove them solely because a new renderer produces valid packets. A timing or audio correction is a separate work package from extraction.

**Tests.** The 4 tests in `test_audio.py`, the 3 grid/DSP tests in `test_original_media.py:65–112`, the 3 catalog tests `:115–153` and the 3 robust-rendering tests in A1 are library starting points. The 10 creation tests `:156–252` split: generic WAV/bin/mixing follow; Studio identifier resolution remains app-specific. The 14 tests in `test_media.py`, the 10 in `test_sequence_catalog.py`, the 19 in `test_reactive_face.py` remain product contracts, with targeted extraction of primitives only. Keep `tests/fixtures/sequences-v1-wire.json` and the 2 reference tests in `test_sequence_catalog.py:24–55` **unchanged** during transfer. With a fixed seed, compare packets, times, amplitudes, filters, trailing audio and stopping; listening on hardware remains necessary for a renderer change.

**Savings.** **150–250 net lines** for primitives alone; **350–500** for the complete work package including the loader and reduction of the legacy catalog, subject to parity. **Effort 4–7 days; medium to high risk** (timing and audio). No transfer of Anki media into the library.

### A6 — Configurable self-righting policy

`self_righting.py:1–105` is a pure state machine. Keep observation/confirmation and transitions; make the 3 s, 100 ms, two attempts, gyro/accel thresholds and announcement delay explicit. The choice of `anim_reacttocliff_turtleroll_04`, gate exception, help messages, permissions and loading remain in Cozmonaute (`robot.py:3484–3653`, `protection.py:828–845`).

```python
SelfRightingPolicy(config: SelfRightingConfig)
SelfRightingPolicy.update(now: float, *, accel: tuple[float, float, float],
                         gyro: tuple[float, float, float], pitch_rad: float,
                         permitted: bool, wheels_still: bool) -> RecoveryAction | None
SelfRightingPolicy.started() -> None
SelfRightingPolicy.finished() -> RecoveryAction
SelfRightingPolicy.interrupt() -> bool
```

**Migration/tests.** Port the 6 pure tests in `test_self_righting.py:22–107`, then replace the constructor in the session; keep the 5 gate tests and 18 session tests. Thresholds remain provisional; no handling detection during the roll is added. Do not remove the three-sample upright check or cancellation in the state callback.

**Savings 70–95 net lines; 1–2 days; medium risk.** Savings are small: a standalone extraction can wait until the executor and sample format stabilize.

### A7 — Geometry, navigation and gaze: optional extension

These subpackages are technically plausible but barely reduce orchestration in `robot.py`. They follow the local decomposition, to avoid moving its coupling into a library.

| Subpackage | Exact scope / proposed API | Tests and migration | Estimated net savings / effort / risk |
|---|---|---|---|
| Pose geometry and visual docking | `localization.py:25–179`, calculations in `perception.py:35–130`, `firmware_dock.py:30–83`, rectangular solver in `markers.py:342–405`. `object_pose_hypotheses(observation, catalog, models, calibration, image_size, world_from_camera=None) -> list[PoseHypothesis]`; `docking_error(corners, *, head_rad, marker_size_mm, calibration, height_mm, scale, x_offset_mm=0, previous_angle=None) -> DockingError | None` | Inject dimensions, camera pivot, scale factor and catalog; document mm/radian units and axis directions. Starting point: 15 localization tests, 6 perception, 5 docking and 18 marker tests, suites to split rather than transfer wholesale; CLI and calibration remain app-specific | **220–320 lines; 3–5 days; medium**, ambiguous pose hypotheses and calibration still tied to hardware |
| Declared map and planar controller | Geometry `navigation.py:67–178`, plan `:214–303`, controller `:306–480`. `plan_path(floor: FloorMap, start: PoseSample, goal: Pose2D, limits: NavigationLimits) -> Path`; `PathFollower.step(pose: PoseSample, now: float) -> DriveIntent | NavigationResult` | Separate `NavigationRequest.parse` parser, text and session reference. Split the 14 `navigation` tests; the 11 session tests stay. Preserve lack-of-progress handling, origin checks, planner cancellation and target unreachability through a thin obstacle. Study firmware following as an alternative implementation, never as removal of these guarantees | **280–350 lines; 4–6 days; medium to high**, geometry and concurrency |
| Generic gaze | Detection `gaze_decisions.py:54–145`, smoothing/conversion/handoff `:246–395`; social selection `:165–244` remains local. `detect_motion(previous, current) -> MotionBlob | None`; `smooth_gaze(point, now, state) -> tuple[Point, SmoothState]`; `handoff(target, now, state, *, config) -> Handoff` | Parameterize amplitudes and keep declarative outputs; no motor I/O. Starting point: 46 pure tests to split by algorithm, 39 session tests stay; familiarity and mood supplied by product policy | **200–280 lines; 2–4 days; low to medium**, personality variation if thresholds change |

The optional total is **700–950 net lines**, excluding the simulator. Do not add savings from replacing following logic with firmware: that would be another implementation of the same subpackage. The complete marker catalog and other candidates from the old study (stacks, cube gestures, vocalizations) remain for separate study; no additional savings are assigned here.

## 5. Simulator and wire-level tests

### Boundary to move

| File in `cozmonaute/simulator/` | Lines | Destination / action |
|---|---:|---|
| `transport.py:1–301` | 301 | **PyCozmo**: RESET, reliable windows, ACK, sequences, retransmission, ping and peer loss. Replace import of `..cube_slots.SetPropSlot:27` after the 0x05 fix |
| `simulator.py:1–799` | 799 | **PyCozmo**: packet dispatch, clock, RobotState, images, animation stream and cubes. Explicit version, capability and fault configuration |
| `world_model.py:1–442` (`monde` = world) | 442 | **PyCozmo**: kinematics, actuators, contacts, front sensor and synthetic IMU. Inject the battery curve, currently imported from `..reactions:15` |
| `render.py:1–326` (`rendu` = rendering) | 326 | **Optional PyCozmo**: camera projection and encoding; inject textures/catalogs, preserve their provenance. Pillow/NumPy optional for transport-only tests |
| `scenario.py:1–191` | 191 | **App** for `RobotSession`, skipped waking and `inject_faces`. Move only independent network/clock helpers, if this actually reduces dependencies |
| `__main__.py:1–84`, `__init__.py:1–11` | 95 | CLI/app and facade to retain or rewrite; do not automatically import product scenarios from `pycozmo.simulator` |
| **Total** | **2,154** | Raw core 1,868 lines (the first four files); estimated net savings **1,750–1,900** with a small set of transferred helpers |

Minimal target API:

```python
SimulatedRobot(*, host: str, port: int, world: World,
               firmware_profile: FirmwareProfile,
               clock: Callable[[], float] | None = None,
               fault_profile: FaultProfile | None = None)
SimulatedRobot.start() -> None
SimulatedRobot.stop() -> None
SimulatedRobot.commands() -> list[Command]
SimulatedRobot.snapshot() -> RobotSnapshot
SimulatedRobot.step(dt: float) -> None  # deterministic evolution outside network threads
```

**Effort 5–8 days; medium risk.** Move transport and a minimal state response first, then the world, images and animations. Keep the API of Cozmonaute's test helpers to limit scattered changes. The whole currently does not have zero product dependencies: transport → slots, world → reaction curve, scenario → RobotSession. These three links are identified, not assumed.

### Distribution of the 57 existing tests

- `test_simulator.py`: **19** tests; several go through `RobotSession`. Tests of the PyCozmo client alone, wire protocol and sensors go to the library; waking, companion leases, recovery and images exposed to the session remain app integration. Do not blindly move the entire file.
- `test_simulator_world.py`: **24**, including **19** world/state, **3** image, **1** localization through Cozmonaute and **1** CLI test. The first 22 can follow the core; the localization and product CLI tests remain in the app or are adapted separately.
- `test_simulator_cubes3.py`: **9**, including **2** transferable `SimulateurSlotPacketsTests:20–52` tests; the other 7 check the Memory flow and remain app-specific.
- `test_simulator_body.py`: **3** and `test_simulator_voice.py`: **2**, integrations for learning, reactions and creations: remain app-specific.
- Other suites contain additional simulated integrations, notably `test_hands_session.py:906–953` and `test_gaze_session.py`; the 57 therefore do not represent all coverage using the simulator.

### What wire-level tests must prove

Keep a real PyCozmo client and real `Frame.to_bytes`/decoders over UDP; replacing all these tests with fake clients would hide slot and timing errors. Add ACK loss and duplication, full window, wraparound, reset/reconnection, invalidated receipt, telemetry silence with ping still alive, stop during animation, camera mode change with an image in flight, origin changes and out-of-order sequences. The fork's suites `test_protocol_reference.py` (8 definitions), `test_anim_protocol.py` (9), `test_anim_audio.py` (12) and `test_edges.py` (17) complement these contracts; they do not make product tests redundant.

Separate three levels: **packet bytes and order**, **deterministic synthetic dynamics**, **observed application behavior**. Also keep hardware traces for edges and self-righting, with units and provenance; do not replace their measurements with simulator outputs.

Major limitation: `_cmd_DockWithObject` (`simulator.py:419–421`) explicitly returns `did_succeed=False`. The simulator therefore proves neither firmware pickup/placement nor actual visual-tracking quality. Its sensor, limits and battery are models; a rule shared by client and simulator could be wrong on both sides. Docking choices, thresholds and edge stops still require a supervised procedure on the robot.

**Verification for this study: no socket or robot/simulator test was started.** Existing tests often hardcode port 5551 (`test_simulator.py:1–5,52–55`, `robot.py:1429`); they would not respect the port range authorized for this work. Future work can make the complete address injectable in the session wiring and use isolated ports. This report changes no code for that purpose.

## 6. Breaking up `robot.py` within the application

### Separation contracts

Keep `RobotSession` as a compatibility facade for `connect`, `disconnect`, `command`, `status`, memory and shutdown. Avoid mixins that would continue freely writing to the 286 constructor attributes. Extract through composition, with controllers owning their state; a small temporary facade can retain private names used by tests.

Proposed internal interfaces, without web dependencies:

```python
ConnectionContext(client, generation, pose_reference)
ObservationSnapshot(received_at, pose, flags, accel, gyro, battery, camera)
ActivityController.tick(observation: ObservationSnapshot, now: float) -> None
ActivityController.cancel(reason: str) -> None
ActivityController.snapshot(now: float) -> Mapping[str, object]
ActivityCoordinator.request(activity: str, *, origin: str) -> ActivityResult
ActivityCoordinator.stop_all(reason: str) -> None
EventSink.emit(code: str, data: Mapping[str, object]) -> None
```

The coordinator resolves activity incompatibilities; the gate retains motor authority. An `ActivityResult` indicates completed/refused/cancelled and the reason; avoid multiplying interdependent booleans. Each worker result carries client + generation + activity token, as existing safeguards do. State for the gate is read without a session lock; events and persistence do not acquire the gate lock in reverse order. Do not move slow I/O into `tick`.

### Recommended order, in reviewable changes

| Step / proposed internal module | Current sources and source volume | Interface and first safe boundary | Validation retained |
|---|---|---|---|
| 1. `session_motion.py` | `SessionMotionGate:87–154`, **68 lines** | Mechanical class move, compatibility import from `robot`; no policy or state change | `protection_session`, `self_righting`, reactions and hands; static guard adapted to the new allowed path |
| 2. `session_battery.py` | `:2095–2208`, **114 lines** | `ChargeTracker.update(flags, voltage, now)`, `snapshot(now)`; explicit callbacks for journal/departure. Move the pure filter calculation first, retain the return decision | Battery/charging tests in `test_robot.py:385–531` and `companion_always` |
| 3. `session_status.py` | `status:6691–6808`, **118 lines**, then diagnostics and effects in the 282-line block | `build_status(snapshot, now)` receives an immutable view. Must start neither workers nor asset loading | `robot`, `http`, `camera_effects`; exact JSON shape and expiry times |
| 4. `session_connection.py` | Part of **548 lines**, including state and cleanup | `connect/disconnect`, context/generation, listeners and link health; the session keeps memory initialization and waking as callbacks. Move only state capture before touching shutdown | `connection` 8, recovery and Stop in `protection_session`; worker from an old connection ignored |
| 5. `session_camera.py` then `session_hands.py` | Camera `:5847–5867,5876–5917`, hands within **887 lines**, capture `:6602–6627` | Single authority over camera mode; bounded workers outside the lock. `HandSession` owns enrollment/tokens, receives memory/events through explicit ports | `mains_session` 57, `regard_session` 39, `camera_effects` 19; Stop by sign without deadlock |
| 6. `session_games.py`, `session_programs.py` | Games **521 lines**, programs **173** | `start/input/tick/cancel/snapshot`; shared cube reservation service and restoration by physical identity | `game_session`, `jeux_session`, `program_session`, `program_flow`, cubes3 |
| 7. `session_cubes.py` and `session_world.py` | Radio/perception/physical play **1,081 lines**, storage/world **200** | Separate radio link and game selection, observations and persisted facts. Timestamped events and explicit source; no direct brain access in the codec | `cubes_session`, `cube_play`, `nv_storage`, `monde`, localization and recovery after slot replacement |
| 8. `session_navigation.py`, `session_charger.py`, `session_recovery.py` | Navigation **146**, charger **858**, self-righting **185**, firmware docking **294** | Start with typed state structures and `cancel`, then transfer one state machine at a time. Shared pose/camera/gate services; protection restoration on every maneuver exit | `navigation_session`, `docking`, `charger_exit`, `edge_raw`, `self_righting`, session protection; supervised trials required for any motion change |
| 9. `session_life.py`, `session_memory.py`, `session_expression.py`, `session_learning.py` | Life/memory/events **882**, expressions **450**, learning **572**, lifecycle **147** | Decisions, data and assets remain local. Expressions produce a clip/intent, not unrestricted motor access. Persistence through a service, identified asynchronous operations | Life, memory, birth, voice, shaking, needs and body; privacy invariants |
| 10. `session_activities.py`, `session_commands.py` | Commands **650**, companion/search orchestration **733**, tracking/gaze **358**, meeting **201**, enrollment/voice **144** | Extract handlers by domain after their controllers. Preserve synchronous validation and Stop → cancellations → activity order; explicit command catalog | `robot`/`http` contracts, activities, French errors and companion recovery |

Volumes indicate source blocks and sometimes overlap with a camera/status subset; they do not promise sizes for the new modules. Steps 1–3 can remove around **250–300 lines from `robot.py`** in 2–3 days combined, with **almost no reduction in total production code**. The rest is approximately 15–25 days of work depending on interface scope, not mechanically additive to PyCozmo extractions. Do not target an arbitrary final line count before separating state.

**Smallest safe first change:** move the 68 lines of `SessionMotionGate` without changing a signature, keep the name importable from `cozmonaute.robot`, and update the static check that authorizes the transport boundary. Then isolate the voltage filter in an object tested with a supplied clock. This reduces the risk of simultaneously rewriting connection, scheduling, safety and personality.

When splitting `_watchdog:10012–10100`, first preserve **the current order** of ticks and their safeguards. A generic task scheduler or global async conversion is unnecessary for porting. Shutdown `:10154–10291` must cancel all controllers, workers and leases; moving it before they own their state would make omissions more likely.

## 7. Ranked recommendation and expected savings

Savings concern only **production** lines still maintained in Cozmonaute; transferred tests are excluded. Estimates include retained facades and policies, with boundaries detailed in §4. The sum does not include subtotals repeated in paragraphs.

| Rank | Work package | Estimated net savings | Effort | Risk / prerequisite |
|---:|---|---:|---|---|
| 1 | A1: sender, receipts, raw data, slots, rendering | **200–240** | 2–4 days | Medium; bytes and shutdown characterized, upstream version pinned |
| 2 | A2: reuse existing edge memory | **165–175** | 1–2 days | Low to medium; keep local grace policy initially |
| 3 | A5: generic clips and audio | **350–500** | 4–7 days | Medium to high; start with 150–250 lines of primitives, extend after audio parity |
| 4 | A3: injectable executor and leases | **450–600** | 6–10 days | High; decouple policy in the app before transfer |
| 5 | A4 + A2 filter: fresh state, pose, camera statistics | **80–145** | 3–5 days | Medium; no change to recovery policy, callback order or thresholds |
| 6 | A6: self-righting state machine | **70–95** | 1–2 days | Medium; small savings, parameters and local permission retained |
| | **Work packages 1–6** | **1,315–1,755** | **17–30 days** | Conditional target, not an already achieved result |
| 7 | Generic simulator | **1,750–1,900** | 5–8 days | Medium; substantial maintenance benefit, almost no reduction in actual runtime |
| 8 | A7: geometry, navigation, gaze | **700–950** | 9–15 days | Optional; profiles and pure calculations separated |
| 9 | Firmware path following | **0 secured; 100–180 potential** | 3–5 days of feasibility work | High; prove preemption/stopping, telemetry and arrival before replacement |

The total for the six detailed work packages is **1,315–1,755 lines**, or 3.5–4.7% of the 37,252 production lines. With the simulator, the target becomes **3,065–3,655 lines** (8.2–9.8%); the three optional subpackages are not needed to benefit. These ranges remain conditional on parity: an incompatibility requiring a larger adapter would reduce savings. After each prototype, replace the estimate with the measured net diff before planning the next work package.

Expected savings **within `robot.py` from these ports alone** are much more modest: around 100–250 lines of state tracking, adaptation and calculations. The rest of the savings concern peripheral modules. A large reduction in the size of `robot.py` comes from internal decomposition, not from migrating all its activities to firmware.

Do not immediately delete anything on the grounds of an old game or redundant threshold. `DESIGN.md:44–47` removes certain games from the interface but retains historical episodes; the disappearance of a card does not establish that the backend has no users. The only recommended "retirement" without further product study is of copies and private patches **once their replacement has been demonstrated**.

## 8. Questions for the owner to resolve

These questions remain open; they do not block measurements or small local decompositions.

1. **License of transferred code.** `third_party/pycozmo/LICENSE.md:1–21` carries MIT. This inventory found no Cozmonaute-specific license file at the root. Confirm rights and the intended license for each contribution, notices to retain and historical provenance before transfer. The library's license does not settle rights for media, templates and captures.
2. **Fork policy.** Does the fork accept safety APIs, a simulator and OpenCV/Pillow/NumPy extras, or should it remain lower-level? Who maintains contracts and decides on breaking changes? Should these changes be proposed to the original project, or should only this fork be maintained?
3. **Pinning and delivery.** Keep the submodule pinned, including during editable development, or switch to a published version? Provisional recommendation: retain gitlink pinning during migrations, updating one work package at a time; a published wheel can follow with a compatibility matrix. No need to remove the submodule to obtain the first savings.
4. **Timing and audio compatibility.** Strictly preserve the legacy 33 ms grid and current mixing, or accept a move to exact 30 Hz and the fork's Wwise semantics? What listening tests and hardware references validate that change?
5. **Legacy safety profile.** At what step can its tolerances be unified with the strict profile? Porting does not authorize changing the behaviors described in `motion-protection.md:275–311`.
6. **Target hardware.** Version 2381 only, or multiple versions/bodies? Acknowledgments, raw data, slots and flags must remain declared "verified on this profile" without assuming nonexistent schema negotiation.
7. **Firmware delegation.** Does path following warrant a dedicated floor-level test campaign to measure stopping, network delay, end state, drift and origin loss? Cube docking and charger docking are two distinct objectives; what level of evidence would justify removing a host controller?
8. **Test data and dependencies.** Which hardware traces can be published, and in what anonymized form? Which extras and minimum Python version does the fork accept? Keep proprietary assets prepared locally, never packaged with public tests.

## 9. Study checks and limitations

Static counting with standard Python, AST inspection of test definitions, comparison of the two `edges` modules, inspection of the pinned fork's APIs and verification of the exhaustive partition of `robot.py`'s 10,312 lines. CSV references and calculations were checked without importing the application. The requested existence check is `test -s docs/studies/porting-to-pycozmo.md`.

**Not run:** unit suites, UDP tests, visual validation, audio listening and physical trials. Test counts therefore do not mean "tests passed". Days and future reductions are engineering estimates; an executor prototype, binary clip comparison and firmware trials are still necessary before any code removal. Only this report and its small measurements table are added.
