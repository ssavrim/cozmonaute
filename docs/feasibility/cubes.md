# Cubes

Decision of 4 December 2026: Wake Me Up is removed from launches and suggestions.
Green Light and Memory remain available; the older studies below are historical.


*Feasibility study. What can we infer from cube signals (E3, E4, F3, F4), and how far can Cozmo
manipulate them (E2, E5, E6, E7, B7, L5)?*

## Signals

| Signal | Origin | Status |
|--------|--------|--------|
| Tapped, filtered tap | computed by the robot | used by Cozmonaute ("cube" reaction) |
| Moved, stopped | computed by the robot | "moved" used; "stopped" kept in the world model, without a reaction |
| Top face changed | computed by the robot | kept in the world model, without a reaction |
| Raw accelerometer | every 30 ms (≈ 33 samples/s) after `StreamObjectAccel` | processed continuously when recognition is needed; provisional thresholds |

These messages are processed without session data collection. Reaction limits are in the
[physical validation protocols](../specs/evaluation-protocols.md#cube-gestures).
| Identity | each cube (1, 2, 3) has its symbols and radio identifier; Cozmonaute already links the two | verified in the code |

What we can infer, based on knowledge of accelerometer-based activity recognition:

| Situation | Evidence | Verdict |
|-----------|----------|---------|
| Tapped | robot event | **F** (existing) |
| Turned over | change of top face | **F**, subject to physical validation (event not yet used) |
| Shaken | acceleration energy over a 0.5 s window, above a threshold, with sign changes | **M** (actual sampling rate to be measured) |
| Dropped | free fall (magnitude close to 0) then impact | **M** (33 samples/s: a 2 cm fall lasts ≈ 64 ms, or 2 samples — marginal) |
| Lifted or slid | vertical vs horizontal acceleration component, after subtracting gravity; slow movements produce weak signals | **M**, high risk; abandoned if it fails the physical validation threshold |

## Manipulation

- **Existing**: pouncing on a cube, pushing it, examining it, carrying it, rolling it onto another face
  (Cozmonaute), returning to the charger using its marker.
- **Picking up a cube**: Cozmo's lift grasps a cube by an accessible face; a cube lying on its side can only be grasped
  from one side. Robotics classes (Carnegie Mellon, 15-494) had Cozmo pick up and place cubes using
  marker poses; the hardware is therefore capable of it. **F** for pickup, subject to pose accuracy.
- **Bringing a cube to a person** (B7): pushing or carrying towards a face, a Companion movement: **C** (shared
  protection, validated pushing).

## Games

- Colour sequence (F4): per-cube lights and taps: **F**.
- Wake Me Up (F3): depends on "shaken": **M**.

### Probe of 3 December 2026: three real slots

The probe on the robot confirmed simultaneous connection of all three cubes. Packet `0x05`,
named `ObjectConnect(factory_id: uint32, connect: bool)` in PyCozmo at the time (upstream renamed the field
`object_id`, the slot, in December 2026), corresponds to
`SetPropSlot(factory_id: uint32, slot: uint8)` in the original protocol. The fifth payload byte
is therefore a slot, not a boolean. See the `0x05` row in the
[protocol gaps](../../third_party/pycozmo/docs/specs/protocol-gaps.md).

- Factory identities sent to slots `0`, `1`, `2` produced three simultaneously connected
  `ObjectConnectionState` reports, with `object_id = slot`, without replacement.
- `factory_id = 0` releases only the requested slot; the cube occupying it is reported disconnected.
- The old `connect=True` always sent `1`: cubes replaced one another in slot `1`.
  The old `connect=False` sent `0` and requested a connection in slot `0`, without disconnecting.
  The replacements observed on 30 November came from this interpretation of the protocol.

Cozmonaute adapts this packet in `cube_slots.py`, without modifying the PyCozmo submodule.
The allocator reserves slots `0..2`, keeps the preference by factory identity, defaults to a limit
of one cube per type and never reuses a slot still reported as connected. An explicit disconnection
sends a zero identity; a manual cube change waits for the release report.

Companion keeps just one cube by default. The explicit `cubes_diagnostic` command pauses him
and tries at most one identity per type, one request at a time, allowing four seconds for each response.
Already connected cubes are retained. The log keeps identities, slots, connections,
disconnections and replacements; `cubes_multi` exposes all three availability states and the result in French.

Memory is available on the robot after diagnostic confirmation: three slots, three distinct physical
identities and all three types connected simultaneously. The light sequence grows, taps
answer in the same order and the chosen colours are restored. Losing or replacing a cube
interrupts the game and revokes confirmation; the diagnostic must be run again.

Simultaneous connection is therefore proven by the probe of 3 December. Full validation of the
Cozmonaute adapter and a game of Memory on the robot remains to be done. Session,
frame and simulator tests do not replace this physical validation.

## Sources

- PyCozmo, [Cozmo Functions](https://pycozmo.readthedocs.io/en/latest/external/functions.html) (cube accelerometer
  signals and sampling rate).
- [Carnegie Mellon 15-494, Cognitive Robotics, Lab
  12](https://www.cs.cmu.edu/afs/cs/academic/class/15494-s18/labs/lab12/lab12.html)
  (Cozmo picking up cubes).
- [A Data-Efficient Approach to Precise and Controlled Pushing](https://arxiv.org/pdf/1807.09904).
- [Let's Push Things Forward: A Survey on Robot Pushing](https://arxiv.org/pdf/1905.05138).
- [Bao and Intille, Activity Recognition from User-Annotated Acceleration
  Data](https://users.ece.cmu.edu/%7Ebfrench/ewatch_files/papers/acceleromter%20activity%20recog/BaoIntille04.pdf).
