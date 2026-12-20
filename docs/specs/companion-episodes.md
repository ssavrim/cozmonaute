# Companion episodes

The single original engine still owns selection and dispatch. Bounded episodes
track the evidence needed by a goal. They share the existing reaction queue
and motion protection. Stop, disconnection and controller takeover cancel
pending episode work. Stop still requires explicit Resume.

- `companion.engine` reports the effective engine, control owner, wheels and
  exploration settings, and camera and catalog availability. It also reports
  the active MotionGate lease origin as `motion_owner` and whether the
  animation library and marker catalog are loaded.
- `companion.episode` shows the current episode or its last outcome, including
  phase, target, evidence, reason and milliseconds remaining. It can also show
  an 18-second display-only game invitation, also shown in the console. Start
  games on the Games page. Stop, any cancellation or interruption, and a game
  started from the interface clear the invitation.
- `cube_perception` reports radio, marker and usable pose separately. Camera
  ages refer to capture time and are never negative. Tapping or moving a cube
  invalidates its camera pose. A detection captured before that event cannot
  restore the pose.
- Episodes only gate their own credit, never generic perception. A detection
  whose episode ended, whose viewpoint expired or that finishes under a
  latched Stop still records the sighting, world model, marker time and
  diagnostics. Under Stop it changes no motor; only a connection, client or
  pose-reference change discards it.
- Reacquisition uses at most three head viewpoints in 12 seconds. Each needs a
  frame captured after settling. A frame captured in a viewpoint whose
  detection finishes after that viewpoint's wait still counts. The next
  viewpoint waits for it, and a sighting from an earlier viewpoint still
  succeeds, until the 12-second deadline.
- Some looks never use up a viewpoint. These include a frame of the target
  captured before its last radio move and a frame at the wrong head pitch.
  They also include a missing, old or pre-settle frame, a camera paused by
  the duty cycle and woken, and a pose-reference change. Each is journaled
  at once and a fresh frame is requested every 0.3 seconds within the
  viewpoint's budget. A viewpoint without any usable frame counts as camera
  starvation. A search that looked and found nothing ends `timed_out`.
- A user camera-off or a missing marker catalog refuses the search at once.
  Another cube in view is a real look without the target. It uses up the
  viewpoint, but not while the target's own frame is stale after a move.
- The journal distinguishes camera starvation, unmatched markers and
  unavailable capabilities. After two failed searches on the same hint, wait
  45 seconds or for fresh evidence. The hint is the target's own radio signal
  and a marker sighting under 8 seconds old. A cube moved while its reaction
  played is searched only if it is still connected. A search ends `failed`
  if its target disconnects. An old sighting no longer keeps the objects
  family eligible. Stable set-down can schedule one stationary scan.
- A cube game locks its cube at start. Fresh sightings and taps count only
  for that cube. A carry earns `cube_task_verified` only when that cube
  reported motion during the pickup. Otherwise the success is journaled as
  unverified and offers nothing. With no locked cube, any tap still counts
  but never verifies the game.
- Peekaboo uses a session-local face track. Two labels must agree. When one
  side is anonymous, as recognition arrives or drops out, the position and
  size decide. Two fresh frames spanning at least 0.4 seconds establish
  disappearance, and two fresh confirmations establish the return. An
  acquired hide stays acquired. Another person or a camera gap only
  restarts the return chain. The wait windows are six seconds, with one
  reminder and a 24-second overall budget. A reminder refused after
  admission ends the episode `unanswered`.
- A confirmed social interaction or verified cube task can earn one stationary
  fist-bump offer. An objective is used up only when its offer is queued. A
  probability refusal leaves it unused. The offer needs the robot upright on
  the floor and off the charger, with no cube game, navigation or docking.
  Episodes keep their own rest ledger, apart from the engine's per-event
  cooldowns. A refusal names `episode_busy` or `episode_rest` truthfully.
  Stop advances the episode epoch even when no episode is live. Respond with the Companion button while the offer is open.
  The journal records the response as a console acknowledgement. Physical
  contact detection is unsupported.

Search and social evidence use provisional Cozmonaute thresholds. The
[supervised protocol](../protocols/supervised-companion-charger.md) applies to
physical validation.
