# Autonomous body and tracking in a session

The companion spontaneously discovers its head and arm during quiet moments. It proposes no wheel trials. The physical limits and the model gains remain provisional; software tests do not count as validation on the robot.

## Protected body discovery

The brain's proposals go through `MotionGate.request('apprentissage', ...)` (`apprentissage` = learning), in the strict profile. Each trial reserves the budget before the movement; the actual duration tightens the lease. Renewal belongs to the session loop. The protection checks the reservation at every update; Stop and the physical state remain a priority for all actuators.

At most 20 trials and 10 min per budget, spaced at least 8 s apart. A posture outside the bounds is brought back by small protected steps counted against the budget, with no calibration score. Head and arm do not require a known floor. No route call or human command starts a body session.

The model keeps the telemetry observations; blocked movements or implausible gains never become acquired skills. The `apprentissage.competences` status (`competences` = skills) exposes only the names and dates of the acquired skills for His journal.

## Tracking and stacks

D3 detects a cube moving away from its camera distance, or a face moving away from a drop in apparent width.
The reference is the oldest measurement in a window of 1 to 3 s, with at least three observations and at least
75% of the intervals in the direction of moving away. It takes a 15 mm difference for the cube or a drop of more than 10%
for the face; an isolated variation does not trigger tracking.
It asks `regard` (gaze) for the direction: lateral target or head/body relay first, translation once it is centred.
Each strict `compagnon` (companion) pulse is limited to 25 mm/s, 0.35 s; cumulative cap of 100 mm per cube or person identity.
Changing marker face or alternating targets keeps the individual caps. Only an actual loss
of freshness (more than 1.5 s between observations of that target) allows a new window and its cap to start.
The maximum freshness is 1.5 s; losing the target never renews a lease. Another activity, rest, forbidden
wheels, stale telemetry, a dangerous body and an edge all prevent tracking. The size of a face does not measure its absolute
distance and does not by itself prove a physical movement of the person.
Waiting for a gift or a first name, focusing on a first name, face tracking and the settling delay
after an automatic movement also suspend the tracking pulses, including those already active.
When several faces are present, the size variation is that of the target selected by the gaze.

`CubeWorld.seen_3d` keeps the camera observations in their common frame. `CubeWorld.snapshot(now)['piles']` (`piles` = stacks) contains internal hypotheses
`dessus` (top), `dessous` (bottom), `confiance` (confidence), `nature` (kind) and `phrase`. Freshness, uncertainty, orientation and radio movement filter
the supports through `piles.on_top_of`. A new support produces "Cube 2 is on cube 1" in the changes,
then in the D4 reaction to what Cozmo notices. A movement or a loss of frame invalidates the observations;
old relations are not restored as observations. A motionless hand exactly in contact
remains an indistinguishable counter-example with geometry alone: the stack protocol on the robot is still necessary.

## Memory and verification

The `corps / apprentissage:NNNN` (body / learning) facts atomically keep the traces of the body model, in the existing `faits` (facts) table, with the same size limits. On loading, the model and the criteria are recomputed. A full erase also erases these traces; no monotonic budget is restored from disk. The older extra data is ignored.

Tests: `test_body_learning.py`, `test_body_session.py`, `test_brain.py`, `test_memory.py`, `test_cube_stacks.py` and `test_protection_session.py`. The tests without the robot do not validate physical accuracy.
