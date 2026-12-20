# Hands, gestures, signs and colours in the session

Status as of 28 November 2026: session implemented, synthetic trials available; gesture accuracy,
arm contact, framing and physical safety **to be validated on the robot**. The commands are ready to be
wired to the interface. No synthetic result constitutes a validation of LSF (French Sign Language) comprehension.
The texts, the vocabulary and the reactions remain to be reviewed with Deaf signing people (ETH-11).

## Computation and camera

The OpenCV DNN engine loads the local ONNX files at the first human activity. The catalogue
fingerprints are verified; no download, no network connection and no image recording.
An engine incompatible with the measured processor instructions is never imported. Measurements passed on
by the orchestrator on the robot's PC: about 64 ms for the palms, 35 ms per hand, 66 ms in total with
tracking; hands found in 3/3 colour photos against 1/3 in grey. These are not session measurements.

A single worker keeps at most one transient image. It drops the images received while it is working,
processes at most 3 images/s, 1 image/s during face enrolment, and processes nothing during a return,
a search or a descent from the charger. It requires an awake companion, a fresh camera, link and telemetry,
and a recent person or movement (or an explicit learning). The palms are searched for
periodically; the previous points allow tracking between these searches.

Face detection receives the image first. Its computation lock is shared: the hands worker
waits at most 200 ms then gives up, and also gives up if a face image is still waiting.
The session limits OpenCV to one thread. The computations of points, gestures, signs and colours are outside the robot
lock; the results carry the connection/companion/learning generations to reject a late return.
The inference lock is released after the models, before the interpretation of the points and the publication.

The camera switches to colour when the detector becomes available. The colour statistics wait 2 s of settling. Faces and markers always use
a grey conversion. `mains.camera_fps` (`mains` = hands) measures camera arrivals, `mains.fps` the processed images;
`ms_par_image` (ms per image) includes inference, interpretation and publication. The camera mode is centralised, goes back to grey when the hand features stop, then returns to colour when they resume.
After 5 s, with at least 4 s of continuous measurements below 5 camera images/s,
the session goes back to grey and honestly suspends hands and colours. The companion's automatic resumption after an activity allows a
new attempt. After Stop, "Resume" must be touched first. An interruption of more than 5 s resets the measurement, without causing a false fallback on a single image.
Missing or invalid models: `disponible: false` (available: false), a user-facing explanation and no action.

## Actions and protections

- C3: a **raised** open palm, whose centre is in the upper half of the image, is the built-in Stop
  only after four consecutive images over at least 0.9 s, almost motionless
  (points within 0.025 of their initial position, size variation under 10%, maximum interval 0.55 s).
  It is inhibited during any learning. A palm that moves in the signing space is not enough. A low palm is a hand offer; its growth must confirm the approach for C1.
  This provisional separation prevents a C1/C2 offer from systematically triggering Stop before it is recognised.
  A personal gesture associated with `stop` wins in any region, as soon as it is recognised with the competitors rejected.
- All Stops use `command('stop', {})`: navigation, games, programs, search and animations cancelled,
  scheduler cancelled by the session callback registered at transport startup (one line in the entry point),
  without waiting for its lock under the robot's; Stop is reapplied after this cancellation if a plan was in progress,
  motors stopped, companion deactivated and automatic resumption forbidden. No gesture, sign, confirmation or letter
  reactivates the companion. Even while moving, the raised palm is still analysed for Stop.
- `viens` (come): 20 mm/s for at most 0.6 s, that is 12 mm; `tourne` (turn): opposite wheels at 20 mm/s for 0.3 s.
  The C1 backing off is also limited to 12 mm and requires floor already travelled. The wheels must be allowed,
  robot upright, fresh telemetry, off the charger, no lifting/fall/edge; `_turn_safe`, the edge memory,
  delays after being set down and the edge protection remain active. No blind continuation if the hand is lost,
  changes association or moves fast; the watchdog also cancels at the deadline or if the observation becomes stale.
  During an active game, hand and arm movements are refused, including VIENS and the high five;
  they do not take control of the motors from the game. Stop remains available.
- C1: curiosity with a recognised person, reliable points and sufficient confidence, otherwise caution; the number
  of encounters is a local fact about the person. After several encounters, caution decreases. A strong
  recent shake blocks curiosity. The arm rises to 60 mm at limited speed, with no competing motor animation.
  At the deadline, on loss of the hand or on an abort, it slowly returns to rest at 32 mm. If the posture or
  another activity forbids this return, it is deferred until telemetry and posture are safe. This cleanup
  remains possible without a working detector or camera. Stop cancels the deferred return and never lowers the arm.
- C2: a low hand or a motionless fist held long enough offers contact. Outside an active game, the wheels are
  stopped and the arm rises slowly. After settling, a variation in the acceleration norm **and** a rotation
  detect a contact; joyful success and arm lowered. The shock is not also counted as an ordinary tap.
  Loss of the hand, timeout or abort: return to rest at 32 mm, deferred if the posture has become dangerous, never on Stop.
- M3: a single person facing him, hands in their signing space and three consecutive movement
  intervals over at least 0.6 s allow requesting attention, camera motionless. The first image,
  a motionless hand and the C1/C2 offers are excluded.
  If the wheels are already rolling, an addressed candidate hand, outside a C1/C2 offer, first requests a wheel pause
  of at most 2 s. That first image confirms no sign and does not move the head. Gaze tracking is
  suspended during the pause; after settling, the sustained movement must be confirmed with the camera motionless.
  Without confirmation, the reservation expires; a new pause requires the 8 s delay between events.
  After confirmation: wheels stopped, animation cancelled, head raised by 5° within the 35° bound, `ReactiveFace` gaze.
  During an active game, this motor interruption is refused.
  There is no automatic backing up to reframe. 2D geometry proves neither the gaze nor the identity of a hand.
- M1: only the recognised person's models are compared. Segmentation of isolated signs, rejection if several
  people, face absent or hands that cannot be associated. BONJOUR (hello) greets, JOUER (play) proposes, ENCORE (again) repeats the last
  available sign reaction, FINI/STOP (finished/stop) stops, OUI/NON (yes/no) answers a pending game question, VIENS uses
  the bounded approach, DORMIR (sleep) calls the existing sleep cycle, BRAVO praises; `recognize` only recognises.
  `recognize`, OUI/NON without a question and ENCORE with no reaction to repeat only write to the journal;
  they interrupt no game, animation or movement in progress.
  An uncertain candidate produces `Did you sign …?` with no significant action. The confirmation expires, and is no longer
  valid after a change of person, Stop or a change of session.
- M4: explicit activation, only personally learned static letters; dynamic J/Z refused.
  Stable hold, one letter per hold, release required to repeat. The last 60 letters stay in RAM.
- H2: sample beside the hand (square of 20% of the image, on the widest available side),
  otherwise the central third of the colour image; lighting correction and statistics of the colours module.
  A colour reappearing after disappearing and a delay allows "I recognise red!". No object identity
  is inferred: a new presentation is the conservative control for trying another object.

A single interpretation is retained per image: sign, personal gesture, high five, offered hand,
attention, then colour. One decision consumes all the competing events, including a refused movement.
During a hand movement, an arm reservation or a high five, the other hand events
are ignored; Stop keeps its priority. The hand clips move neither head nor arm: their animation state
does not cancel the reservation that triggered them. For signs and attention, the current animation is cancelled
before applying the reaction. Critical battery precedes any hand interaction other than Stop.
Learning a gesture/sign, collecting a colour, the high five and the hand reservations
exclude all the motor gaze tracking, face tracking (head and body) and glances toward the cubes.

## Command contract

The learning commands require at **each step** `consent: true`, a `name` (or `label`) and
`person`/`owner`, or the currently recognised person. Without consent: user-facing error, no collection.
The consent covers the points, locally; it never authorises persistent images.

| Command | Data and result |
|---|---|
| `gesture_enroll_start` | name, person, consent, `action`: `stop`, `viens`, `tourne` or `recognize` |
| `gesture_enroll_sample` | closes the small buffer of points collected since the previous demonstration |
| `gesture_enroll_finish` | requires 3 to 5 demonstrations; records the normalised points and the action |
| `gesture_delete` | name and person; deletion of a single model, without new consent |
| `sign_enroll_start/sample/finish/delete` | same data; M1 vocabulary action or `recognize` |
| `sign_enroll_sample` with `self_check: true` | new demonstration after the 3 to 5 examples; must be recognised in the presence of this person's other signs, before `finish` |
| `sign_confirm` | `yes: true` or `false`; resolves only the still-valid confirmation |
| `colour_learn` | name, person, consent; prepares a sample on the next colour image |
| `colour_delete` | name and person; deletes the statistics of that colour |

The colour names are validated and normalised from the command onward (lowercase, spaces, accents and variants
noire/noir, blanche/blanc, grise/gris (French black, white, grey in feminine/masculine forms)), at learning as at deletion. Digits and unauthorised punctuation
immediately produce a user-facing error, without disabling hand processing.

During a collection, the companion starts no ordinary activity. Physical events and Stop remain
a priority. Enrolment timeout 120 s, buffer bounded to 32 observations; a sign must respect the maximum duration
of the pure module. A manual activity in progress must be stopped before a learning starts. The vocabulary
is bounded to 24 models of each type per person.

## Memory and erasure

Schema v4: `modeles_mains(kind, label, owner, created_at, action, landmarks)` (hand models) and
`vocabulaire_couleurs(owner, created_at, statistiques)` (colour vocabulary). The JSON is validated by the pure modules and re-exported
before writing: no image, video, face-print field or opaque payload. A model is tied to a person;
the colour statistics keep no pixel. Vocabulary updates preserve its oldest
creation date: erasing before a date conservatively deletes all this vocabulary.
A deletion requires the memory to be open and an existing entry. Writes use the existing memory worker.
Deleting the last colour also erases the vocabulary row and its owner; the other memories are kept.
Transactional v3 migration after a SQLite backup `<serial>.v3.sqlite`, private permissions; atomic failure,
without starting over with an empty memory. The old v1/v2 migrations stay chained with their original backup.
The full erase, of one person, of the people, or before a date includes these tables, and invalidates the buffers
and models in RAM. Disconnection: learnings in RAM removed, restoration from the robot's memory next.
The MCP server stays read-only and uses the version exported by `memory.py`.

## Provisional thresholds

**All the following numbers are provisional**, without physical validation, except the measurements cited above.
Invalid demonstrations are rejected before being added; their buffer is emptied to allow a new attempt.
The buffer keeps the last continuous images over four seconds at most.

The existing common telemetry, edge and life-cycle limits also apply. The constants of the
pure modules are listed to make the evaluation reproducible; the units are in the code and in the
[evaluation protocols](evaluation-protocols.md). No change after measurement keeps the same protocol.

### `session/limits.py`

Read by the session's hand modules ([`session/hands.py`](../../cozmonaute/session/hands.py) for perception,
[`session/hand_actions.py`](../../cozmonaute/session/hand_actions.py) for the actions) and re-exported by `robot.py`.

| Constant | Value |
|---|---|
| `PROVISIONAL_HAND_FPS` | `3.0` |
| `PROVISIONAL_HAND_ENROLL_FPS` | `1.0` |
| `PROVISIONAL_HAND_FRESH_S` | `0.8` |
| `PROVISIONAL_HAND_ACTIVITY_S` | `3.0` |
| `PROVISIONAL_HAND_CAMERA_SETTLE_S` | `0.25` |
| `PROVISIONAL_SIGN_HEAD_NUDGE_DEG` | `5.0` |
| `PROVISIONAL_SIGN_PAUSE_S` | `2.0` |
| `PROVISIONAL_HAND_MOVE_MMPS` | `20.0` |
| `PROVISIONAL_HAND_MOVE_S` | `0.6` |
| `PROVISIONAL_HAND_TURN_S` | `0.3` |
| `PROVISIONAL_HAND_LIFT_MM` | `60.0` |
| `PROVISIONAL_HAND_REST_MM` | `32.0` |
| `PROVISIONAL_HAND_LIFT_SPEED` | `0.5` |
| `PROVISIONAL_HAND_LIFT_LEASE_S` | `1.5` |
| `PROVISIONAL_COLOUR_CAMERA_SETTLE_S` | `2.0` |
| `PROVISIONAL_HAND_CONFIDENCE` | `0.8` |
| `PROVISIONAL_HAND_CURIOSITY` | `0.3` |
| `PROVISIONAL_HAND_ABORT_SPEED` | `0.9` |
| `PROVISIONAL_HAND_SHAKE_GYRO` | `0.8` |
| `PROVISIONAL_HAND_SHAKE_ACCEL` | `3000.0` |
| `PROVISIONAL_HAND_COOLDOWN_S` | `8.0` |
| `PROVISIONAL_HAND_HABITUATION` | `3` |
| `PROVISIONAL_HAND_SHAKEN_S` | `30.0` |
| `PROVISIONAL_HIGH_FIVE_TIMEOUT_S` | `4.0` |
| `PROVISIONAL_HIGH_FIVE_SETTLE_S` | `0.8` |
| `PROVISIONAL_HIGH_FIVE_ACCEL` | `500.0` |
| `PROVISIONAL_HIGH_FIVE_GYRO` | `0.06` |
| `PROVISIONAL_COLOUR_COOLDOWN_S` | `30.0` |
| `PROVISIONAL_COLOUR_SCAN_S` | `2.0` |
| `PROVISIONAL_COLOUR_MIN_CAMERA_FPS` | `5.0` |
| `PROVISIONAL_COLOUR_CAMERA_WINDOW_S` | `5.0` |
| `PROVISIONAL_COLOUR_RATE_MIN_SPAN_S` | `4.0` |
| `PROVISIONAL_CAMERA_GAP_S` | `5.0` |
| `PROVISIONAL_COLOUR_HAND_REGION` | `0.20` |
| `PROVISIONAL_HAND_FRAME_WAIT_S` | `0.2` |
| `PROVISIONAL_ENROLL_TIMEOUT_S` | `120.0` |
| `PROVISIONAL_ENROLL_MAX_FRAMES` | `32` |
| `PROVISIONAL_SIGN_CONFIRM_S` | `15.0` |

### `hand_landmarks.py`

| Constant | Value |
|---|---|
| `PROVISIONAL_PALM_SCORE` | `0.5` |
| `PROVISIONAL_HAND_SCORE` | `0.5` |
| `PROVISIONAL_MIN_INTERVAL` | `0.5` |
| `PROVISIONAL_TRACK_MAX_GAP` | `1.5` |
| `PROVISIONAL_PALM_RECHECK_FRAMES` | `10` |

### `hand_gestures.py`

| Constant | Value |
|---|---|
| `PROVISIONAL_MIN_SCORE` | `0.5` |
| `PROVISIONAL_STOP_HOLD_S` | `0.9` |
| `PROVISIONAL_STOP_MIN_FRAMES` | `4` |
| `PROVISIONAL_STOP_MAX_Y` | `0.5` |
| `PROVISIONAL_STRAIGHT_ANGLE` | `150.0` |
| `PROVISIONAL_FINGER_OUTWARD` | `0.15` |
| `PROVISIONAL_V_SEPARATION` | `0.35` |
| `PROVISIONAL_UP_SLOPE` | `0.5` |
| `PROVISIONAL_WINDOW_S` | `0.65` |
| `PROVISIONAL_MIN_WINDOW_S` | `0.25` |
| `PROVISIONAL_MAX_GAP_S` | `0.55` |
| `PROVISIONAL_STILL_DISTANCE` | `0.025` |
| `PROVISIONAL_STILL_SCALE_CHANGE` | `0.1` |
| `PROVISIONAL_APPROACH_GROWTH` | `0.25` |
| `PROVISIONAL_APPROACH_STEP_TOLERANCE` | `0.03` |
| `PROVISIONAL_LEAVING_SHRINK` | `0.15` |
| `PROVISIONAL_FAST_SPEED` | `0.9` |
| `PROVISIONAL_LATERAL_SPEED` | `0.22` |
| `PROVISIONAL_EDGE_MARGIN` | `0.025` |
| `PROVISIONAL_LIFT_REGION` | `(0.25, 0.5, 0.75, 0.9)` |
| `PROVISIONAL_HIGH_FIVE_HOLD_S` | `0.45` |
| `PROVISIONAL_RELEASE_S` | `0.2` |
| `PROVISIONAL_GESTURE_HOLD_S` | `0.2` |
| `PROVISIONAL_GESTURE_RADIUS_MIN` | `0.045` |
| `PROVISIONAL_GESTURE_RADIUS_MAX` | `0.22` |
| `PROVISIONAL_MIN_MARGIN` | `0.15` |

### `sign_recognition.py`

| Constant | Value |
|---|---|
| `PROVISIONAL_REST_S` | `0.35` |
| `PROVISIONAL_MIN_BURST_S` | `0.25` |
| `PROVISIONAL_MAX_BURST_S` | `4.0` |
| `PROVISIONAL_MAX_FRAME_GAP_S` | `0.55` |
| `PROVISIONAL_MOTION_SPEED` | `0.18` |
| `PROVISIONAL_ATTENTION_MOTION_S` | `0.6` |
| `PROVISIONAL_ATTENTION_MOTION_FRAMES` | `3` |
| `PROVISIONAL_MIN_FRAMES` | `3` |
| `PROVISIONAL_MAX_FRAMES` | `32` |
| `PROVISIONAL_DTW_BAND` | `0.25` |
| `PROVISIONAL_SIGN_RADIUS_MIN` | `0.055` |
| `PROVISIONAL_SIGN_RADIUS_MAX` | `0.28` |
| `PROVISIONAL_UNCERTAIN_FACTOR` | `1.5` |
| `PROVISIONAL_SIGN_MARGIN` | `0.2` |
| `PROVISIONAL_LETTER_HOLD_S` | `0.5` |
| `PROVISIONAL_LETTER_STILL_SPEED` | `0.1` |
| `PROVISIONAL_FACE_HORIZONTAL_REACH` | `2.5` |
| `PROVISIONAL_TWO_HAND_HORIZONTAL_REACH` | `1.25` |
| `PROVISIONAL_FACE_VERTICAL_REACH` | `5.0` |

### `colors.py`

| Constant | Value |
|---|---|
| `PROVISIONAL_CHROMA_MIN` | `12.0` |
| `PROVISIONAL_BLACK_L` | `23.0` |
| `PROVISIONAL_WHITE_L` | `80.0` |
| `PROVISIONAL_MAX_DISTANCE` | `24.0` |
| `PROVISIONAL_NAME_SEPARATION` | `16.0` |
| `PROVISIONAL_AMBIGUITY_MARGIN` | `5.0` |
| `PROVISIONAL_MAX_DISPERSION` | `18.0` |
| `PROVISIONAL_MIN_PURITY` | `0.65` |
| `PROVISIONAL_GAIN_LIMIT` | `2.0` |
| `PROVISIONAL_ESTIMATE_AGREEMENT` | `0.18` |
| `PROVISIONAL_VALID_RGB_MIN` | `0.02` |
| `PROVISIONAL_VALID_RGB_MAX` | `0.98` |
| `PROVISIONAL_SCENE_DIVERSITY` | `0.035` |
| `PROVISIONAL_WHITE_GAIN_RATIO` | `1.8` |
| `PROVISIONAL_BRIGHT_PERCENTILE` | `80` |
| `PROVISIONAL_WHITE_PERCENTILE` | `95` |
| `PROVISIONAL_GRID_STEP` | `16` |
| `PROVISIONAL_WINDOW` | `32` |
| `PROVISIONAL_MIN_PIXELS` | `16` |
| `PROVISIONAL_MAX_SAMPLES` | `10000` |

## Verification and limits

`tests/integration/test_hands_session.py` injects `HandObservation`s at the detector's entry point, without models: single
worker outside the lock, cadence, unavailability, Stop and late returns, protected approach/backing off/turn, contact/delay,
attention, confirmation, consent, self-check, colours and camera fallback. A UDP scenario uses
`127.0.0.68:41068` and is skipped when the sandbox forbids sockets. The memory tests check the v3 migration,
backup, recovery after failure, restoration, deletion and all the erase scopes.
The regressions also cover an active game, the immediate or deferred arm return with no movement on Stop,
exclusive owners against gaze, M3 with wheels already moving, signs with no action and colour names.

To measure on the robot: false positives (including conversation between people), real cadence in colour, Stop
latency, arm contact, accuracy and generalisation of colours and gestures, usable distance, framing comfort.
Body and lip points are not available in this session: only the hand points and a transient geometric
face reference serve these isolated signs. No general translation is claimed.
