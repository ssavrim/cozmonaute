# World model

*Pure model in `cozmonaute/world_model.py` (`monde` = world), used by the companion for cube search, spatial reactions and relocalisation. The session passes the frame-loss times and the distance travelled. The 3D observations feed the internal support hypotheses; they are not a stacking tool. Physical validation is still necessary.*

## Goal

Know **what Cozmo really knows** about an object, and say so honestly. If someone moves a cube out of the camera's view,
Cozmo only knows the place where he last saw it, and may know that it has moved since. The right
answer to "where is my cube?" is then: "I saw it here 2 min ago; it has moved since; I have to look for it."

## Starting point (code as of 24 November 2026)

- `perception.Sighting`: floor position (x, y) in mm in the odometry frame, candidate orientations, distance,
  heading, time; no height.
- `RobotSession.cube_seen`: a single cube (the nearest), forgotten when that cube signals a movement by radio.
- `cube_moved_at`: time of the last `ObjectMoved` per cube.
- The family of the marker seen is linked to the cube connected by radio (`_target_cube_id`, by cube type).
- Table edges: `cozmonaute/edges.py` and `pycozmo.edges` (`TableMemory`).

## Tracked objects

| Object | Identity | Observations |
|--------|----------|--------------|
| Cube (3 at most) | cube type: marker family ↔ connected cube | camera (marker), radio (tapped, moved, stopped, axis) |
| Charger | charger marker | camera; "on the charger" from the robot state |
| Person | label of the enrolled face, or "unknown" | camera; no lasting position in v1 (only "seen at") |

## What the model knows about an object

For each cube and the charger:

| Field | Content |
|-------|---------|
| `etat` (state) | `observe` (observed), `connu` (known), `deplace` (moved), `inconnu` (unknown) (see below) |
| `position` | (x, y) in mm, and later z; `None` if never seen |
| `repere` (frame) | the identifier of the odometry frame in which the position is expressed, or `chargeur` (charger) if it is relative to the charger |
| `repere_valide` (frame valid) | whether the position is usable for moving around right now |
| `incertitude_mm` (uncertainty) | estimated error of the position (measurement + drift) |
| `vu_a` (seen at) | time of the last observation by the camera |
| `bouge_a` (moved at) | time of the last movement signal received after `vu_a` |
| `raison` (reason) | short sentence that explains the state |

The four states:

- **`observe`**: seen by the camera within the last 3 seconds (two cube-watch periods).
- **`connu`**: seen earlier, with no sign of movement since; its position is the last known one, not a
  certainty.
- **`deplace`**: seen earlier, then it moved (radio signal), or Cozmo looked at the known place without seeing it. The
  last position stays recorded as "last place seen", never as the current position.
- **`inconnu`**: never seen since startup, or no usable information any more.

Confidence does not decay over time according to an assumed law: it changes on **events** (seen, moved, absent
from the expected place, robot lifted). The age of the last observation is always given with the position.

## Transitions

| Event | Before | After |
|-------|--------|-------|
| marker seen | any state | `observe`, position and `vu_a` updated |
| no longer seen for 3 s | `observe` | `connu` |
| `ObjectMoved` while it is seen | `observe` | `observe` (we see it move) |
| `ObjectMoved` without being seen | `connu` | `deplace` ("it has moved since") |
| `ObjectStoppedMoving`, if the robot sends it | `deplace` | `deplace`, `bouge_a` updated |
| known place well within the camera's field (more than 8° from its edges, between 120 and 300 mm), marker absent for 4 watches each less than 30 s apart, cube not seen for at least 10 s | `connu` | `deplace` ("not where I saw it"), reported only once for that place |
| cube disconnected by radio | `connu` | `connu`, with the reason "I would not know if it moves" |
| robot lifted, turned over, or odometry frame changed (`frame_lost(now)`) | any state | `observe` becomes `connu`, the other states stay unchanged; `repere_valide = false`, relocalisation `perdu` (lost) |
| start of the charger search (`start_relocalisation()`) | relocalisation `perdu` | relocalisation `en cours` (in progress), positions still invalid |
| charger seen again after a frame loss (`charger(home, origin)`) | relocalisation `perdu` or `en cours` | relocalisation `retrouvé` (found), positions relative to the charger revalidated in the new frame; no new cube observation |
| cube seen somewhere other than at a camera view since the last frame loss, in a common valid frame (gap ≥ `SAME_PLACE_MM`) | cube already seen | `observe`, event `deplacement` (displacement) subject to the per-cube delay |
| first marker of the cube seen | `inconnu` | `observe`, event `apparition` (appearance) subject to the per-cube delay |
| valid radio top axis different from the previous one, cube already seen | any known state | state unchanged, `retourne = true` (turned over), event `retournement` (flip) subject to the per-cube delay |

Marker detection flickers from far away and near the image edges: on 27 November 2026, a cube seen a few
seconds earlier was reported absent about every 12 s ("I just saw it there; it's not there any more"). Hence the
margins, the number of watches and the delay since the last observation (never "just now" for an absent
cube); an isolated failure far from the others does not count. A cube seen again then absent again at the same place (within
50 mm) is not reported a second time; it is again if it is seen elsewhere or if it signals a movement.
These values are provisional, to be measured (distance and angle at which the marker is still reliably detected).

## Frame and uncertainty

- A position is expressed in the odometry frame in which it was observed. When the robot is lifted, turned over or
  the frame changes, it is no longer usable for moving around: it stays true as a memory ("I saw it near
  the charger"), not as a destination.
- When the charger is known in the same frame, each position is also recorded **relative to the charger**.
  It is the one that survives a frame loss and a restart: it becomes usable again as soon as the charger is
  seen again (or the robot is on its charger).
- `incertitude_mm` = pose measurement error (depending on distance) + odometry drift (proportional to the
  distance travelled by the robot since the observation). Both coefficients are to be measured at step 0; until then,
  `UNCERTAINTY_MM + UNCERTAINTY_RATE × (measurement distance + distance travelled since the view)`, that is
  10 mm + 5% of each of the two distances, marked as provisional.
- The session passes the cumulative trip counter in mm through `odometry(distance_mm)` before the observations.
  It is the length travelled, including backward moves, not the net displacement. A drop in the counter
  opens a new segment without reducing the drift already accumulated; pass the reset before the new
  distances. A new view resets the drift of that cube, not that of the others. Time alone does not make it
  grow, and seeing the charger again does not remove the accumulated error of the memory.
- After restoration from persistent memory, the measurement and trip distances since the observation are
  unknown: `incertitude_mm` is `None`, even after revalidation by the charger, until a new camera view.
- `frame_lost(now)` stores the time of the loss; repeated calls during the search do not reset it.
  Each new loss brings the state back to `perdu`, including during an `en cours` search.
  `relocalisation(now)` returns `etat` (`perdu`, `en cours`, `retrouvé`), `perdu_a` (lost at) and `depuis_s` (age since the loss,
  even after recovery). Without a loss, the initial state is `retrouvé` and the times are `None`; the old call
  `frame_lost()` is still accepted but leaves the age unknown (`None`). The start of the search does not fabricate this time.
  Only seeing the charger restores this state; seeing a cube is not enough. Memories without a position relative to the
  charger stay invalid even after the frame is recovered.

## Queries

`where(objet)` returns a structured answer (`etat`, `position`, `repere_valide`, `depuis_s`, `raison`) and a
sentence built only from these fields:

| State | Sentence |
|-------|----------|
| `observe` | "It is in front of me, 25 cm away." |
| `connu` | "I saw it there 2 min ago; nothing says it has moved." |
| `deplace` | "I saw it there 2 min ago; it has moved since; I have to look for it." |
| `inconnu` | "I haven't seen it." |

When `repere_valide` is false, the sentence adds "but I have been moved since". No sentence asserts a current
position that has not been observed.

The `connu → deplace` transition without Cozmo seeing it produces the event `objet_deplace_hors_vue` (object moved out of sight), used by the character
states and the memory.

### Internal changes and state

`snapshot(now)` returns `cubes` (the three identifiers `LIGHTCUBE1` to `LIGHTCUBE3`, each with the answer from
`where(name, now)` and its `repere`), `changements` (changes) and `relocalisation`. The structures returned are detached from the
model. `changements` keeps the last `CHANGE_HISTORY_SIZE` events (32), without consuming them on read.
The session can acknowledge an event by its cube and its time `a`.

Each event contains `cube`, `numero` (number), `type`, `a`, the useful facts and a `phrase` built from these
fields. `CHANGE_COOLDOWN` (10 s, provisional) limits all the types together, separately for each cube. A suppressed
event does not delay the update of the facts and is not replayed afterwards.

| Type | Additional facts | Sentence |
|------|------------------|----------|
| `apparition` | `position`, `repere` observed | "Oh, I see cube 1." |
| `disparition` (disappearance) | `derniere_position` (last position), `repere`; no new position | "Oh, cube 2 is no longer where I saw it." |
| `deplacement` | `avant` (before), `position`, valid common `repere` | "Oh, I see cube 1 somewhere other than the last place I saw it." |
| `mouvement` (movement) | radio signal out of sight, no new position | "Cube 1 has moved since I saw it." |
| `retournement` | `face_avant`, `face_haut` (previous face, top face) from the radio | "Cube 1 has been turned over." |

An absence uses the same margins and watch series as the existing transition. After a frame loss,
the position revalidated by the charger stays an estimate from memory: it does not allow concluding either a displacement
or a disappearance. A new camera view in the current frame is needed first; it alone provides the reference
for the following comparisons and the `derniere_position` of a disappearance. Two positions from different or
invalid frames do not allow concluding a displacement. A radio change of unknown axis, identical axis,
or concerning a cube never seen produces no event; no additional rest threshold is assumed. The
radio movements made by Cozmo produce no surprise. The events remain facts available to the
session, without triggering an action or input/output in this pure model.

## Use by the companion

- `look_for_cube` starts by looking toward the last place seen when the frame is valid, then turns as
  today.
- The booleans `cube_seen` and `cube_recently_seen` stay compatible with the existing decisions.
  `Observation.world_change` passes the factual sentence of the change to the brain; the `notice` reaction keeps
  this sentence as its reason. Changes older than `WORLD_NOTICE_MAX_AGE = 60 s` (provisional) are
  discarded; those received during sleep or with the companion stopped are consumed without an announcement on waking. A single
  recent sentence per cube stays pending, with `NOTICE_COOLDOWN = 30 s` between two reactions. The radio movement already handled by E4 does not produce a second notice that would mask
  `cube`, `cube_again` or the search for the cube taken away. The first appearance goes through the memorised discovery of the cube. A flip does not
  trigger a reaction without a validated threshold; rest and face remain displayable radio facts.
- The camera views, the radio stops and faces, the frame losses and the charger feed the model in the session.
  The cumulative path travelled feeds its **provisional** uncertainty, without adding the displacement undergone while carried in arms.
- `status.monde` directly exposes `world.snapshot(now)`: cubes, bounded changes and relocalisation. The historical
  `world` field remains available for existing clients.
- A frame loss also invalidates the session's old charger position. After being set down again, the companion
  visually searches for its charger when the wheels are allowed and rotation is safe. This search reuses
  the observations of the return to the charger, but stops when the charger is confirmed, with no approach or docking.
  The relative memories are then revalidated, without being presented as new camera views. On failure,
  the state stays `perdu`. The attempts by movement are limited to four, with increasing delays
  of 90, 150, 240 then 360 seconds, within the `FRAME_LOST_TIMEOUT = 120 s` window (provisional). No search failure recreates a frame loss. Night, drowsiness,
  agitation or a low need for rest forbid these searches; interactions come first. After exhaustion,
  he resumes his resting life (attention, reactions and local exploration allowed) while honestly stating that he
  no longer knows where he is. After this window, the frame loss no longer changes the brain's choices; the old
  positions stay invalid until visual confirmation of the charger. A new displacement rearms the budget.

See [cubes and games in the session](cubes-games-session.md) for the commands and thresholds.

## "On" relation (step 5)

Prerequisite: a 3D position of the cubes. Two markers overlapping in the image are not enough.

1. Keep the marker height from the pose estimate (today only the floor is kept), and measure its
   error according to distance.
2. Stack hypothesis when two cubes have a horizontal gap under a tolerance and a vertical gap close to one
   cube height (44 mm), with measured tolerances.
3. Counter-examples to reject: cubes aligned in the image but at different distances; a cube held in the hand
   above another; cubes side by side; a cube placed on another object.
4. Radio hint: the top cube is motionless and its vertical axis is normal.

## Out of scope for v1

Free-space map (the edges stay in `edges`), objects other than cubes and the charger, position of people.

## Tests without the robot

Replayed traces of signals and observations: each row of the transitions table; no sentence asserts a
position that was not observed; charger-relative positions revalidated after a frame loss; restart without a known
charger → positions not restored as destinations.

### 3D wiring in the session

`seen_3d(positions, now)` receives `CubePosition` centres in a common motionless frame;
`snapshot(now).piles` gives the recent supports according to `piles.on_top_of`. Each relation is a hypothesis,
with confidence and the sentence "Cube 2 is on cube 1". The `pile` (stack) event has its own per-cube delay so as
not to be masked by the appearance of the cubes of the same glance. The 3D observations are invalidated after a radio
movement or a frame loss, and are not restored as observations after a restart.
The camera positions are also used for the protected tracking of targets; details in [body-session.md](body-session.md).
