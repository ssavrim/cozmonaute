# D. Gaze and attention

*Use cases, theme D. Overview, status and stage of each case: [`README.md`](README.md).*

## D1. The eyes follow an object or a finger

- **Situation**: a finger, a cube or an object moves in the camera's field of view.
- **What you see**: **Cozmo's eyes follow the movement on the screen**, without the head moving as long as the object
  stays in the field. The person must see the gaze move with their finger.
- **Depending on state**: attentive following if curious; shifty gaze if wary.
- **Exists, to be validated on the robot**: motion detection on the camera images, at most 15/s, outside the session
  lock; choice between faces, motion and cube, smoothing and procedural face through `ReactiveFace`. Clips and
  sound keep priority. The `regard` (gaze) status gives the target, the point and a latency estimate.
- **To be measured**: visible lag and sound continuity according to the
  [protocol](../specs/evaluation-protocols.md#gaze-step-4). Motion identifies neither a finger nor an object.
- **Stage**: 4 (after the latency measurements of stage 0).
- **Feasibility**: C — the face images currently go out about 0.23 s early (stream shared with sound)
  ; a "reactive face" mode is needed in PyCozmo, otherwise the eyes only follow slow movements
  ([`regard.md`](../feasibility/gaze.md), [`latencies.md`](../feasibility/latencies.md)).

## D2. The head and body follow what leaves the field of view

- **Situation**: the tracked object approaches the edge of the image.
- **What you see**: the head follows; if it leaves at the side, Cozmo pivots.
- **Exists, to be validated on the robot**: bounded relay from the eyes to the head in height, then a pivot on the spot for a
  lateral target that persists or is lost at the edge of the field. Wheels allowed, recent telemetry, robot set down, no edge
  and `_turn_safe` are mandatory; priority to other activities and to Stop. No tracking in translation.
  [Session contract](../specs/gaze-people-session.md). **Stage**: 4.

## D3. Following an object while moving

- **Situation**: a cube or a hand is slowly moved in front of him.
- **What you see**: Cozmo drives to follow it, at a distance, and stops at the edge of the table or when he loses it.
- **Safety**: a new path that makes the robot drive: it goes through the common protection (low speed,
  recent observation required, edges).
- **Exists in the session, to be validated on the robot**: face or cube target moving away, direction handed to the gaze
  relay, consistent moving-away measured against a 1 to 3 s reference, strict pulses of 25 mm/s for 0.35 s, at most 100 mm per target
  identity until its effective loss; changing the face of the cube or alternating targets does not renew this cap. Observation under 1.5 s old,
  known edges, telemetry and Stop checked by the gate. Waiting for a gift, for a first name, focus,
  face tracking and stabilization after movement suspend the pulses. The size of the face only gives a relative hint
  of distance; no generic hand tracking is inferred from image motion.
  [Session contract](../specs/body-session.md).
- **Feasibility**: C — common protection first; the drop is only monitored at the front.

## D4. Noticing a change

- **Situation**: an object was added, removed or moved while he was looking elsewhere.
- **What you see**: he pauses for a moment, looks at the spot, shows his surprise.
- **Exists**: world-model changes passed to the brain; `notice` reaction with the factual sentence as its
  reason, without inventing a new position. The radio movement of a cube carried off is still handled by E4,
  with no competing notice that would mask its reaction or its search. Throttling per cube; the inputs of a game's cube remain reserved
  for that game. **To be validated on the robot**: absence margins and drift. **Stage**: 2.
