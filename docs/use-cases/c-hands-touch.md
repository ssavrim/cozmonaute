# C. Hands and touch

*Use cases, theme C. Overview, status and stage of each case: [`README.md`](README.md).*

## C1. An outstretched hand: fear or curiosity

- **Situation**: an open hand approaches, palm toward him.
- **What you see**: either he is afraid and backs away a few centimeters; or he is curious, approaches gently and
  raises his arm to touch it.
- **Depending on state and memory**: curious if the person is known and trust is high; fearful otherwise, or if he
  has been shaken a lot; with habit, less and less fearful.
- **Safety**: approach of a few centimeters at most, slow arm, stop if the hand disappears or moves abruptly.
  No movement during a game; arm returned to rest at the end or on abandonment, as soon as the posture allows.
  The Stop button triggers no return movement.
- **Exists in the session, to be validated on the robot**: hand points, curiosity/caution and bounded movement;
  [thresholds and limits](../specs/hands-signs-session.md). **Stage**: 6.
- **Feasibility**: M — hand detectable up to about 60 cm with this camera; beyond that, out of scope
  ([`vision.md`](../feasibility/vision.md)).

## C2. High-five with his arm

- **Situation**: the person presents their fist or hand at arm height.
- **What you see**: Cozmo raises his arm and comes to "tap"; he is delighted by the contact (the shock shows up in
  the robot's accelerometer).
- **Exists in the session, to be validated on the robot**: still offer, slow arm, inertial contact and timeout;
  [provisional thresholds](../specs/hands-signs-session.md). **Stage**: 6.
- **Safety**: refused during an active game; framing reserved for the contact, arm returned to rest after
  success, timeout or abandonment, deferred if the posture is dangerous. No return on Stop.
- **Feasibility**: M — detection of contact by the arm to be measured ([`cubes.md`](../feasibility/cubes.md)).

## C3. Learned gestures: stop, come, turn

- **Situation**: a small vocabulary of gestures recorded by the person.
- **What you see**: "stop" stops him, "come" makes him approach (within the limits of the table), "turn" makes him
  pivot.
- **Safety**: "stop" is a stop like any other; a gesture never lifts the Stop lock.
- **Exists in the session, to be validated on the robot**: palm raised and still for several frames for Stop (outside learning), personal gestures mapped to actions,
  consent and erasure; [commands](../specs/hands-signs-session.md). Interface to be wired. **Stage**: 6.
- **Feasibility**: M — 3 to 5 gestures up to 60 cm, based on published results of learning from a single
  demonstration ([`vision.md`](../feasibility/vision.md)).

## C4. Being touched

- **Situation**: his head or back is patted.
- **What you see**: he turns, happy if his calm is high, annoyed after repeated taps.
- **Constraint**: the back sensor always reads 0; only inertial contacts
  at rest are detectable. A single light contact may be interpreted as a
  caress, without distinguishing head from back: thresholds to be validated on the robot.
- **Praise**: three seconds without other contact before validation, then at most
  once per 180 seconds (`PROVISIONAL_CARESS_PRAISE_INTERVAL_S`). A shake,
  game, sequence, carrying or Stop cancels the wait. Repeated taps give
  no reinforcement and keep their usual reactions. The logic is pure and tested.
- **Exists, to be validated on the robot**: joyful reaction when calm is high, usual response when neutral,
  annoyance when calm drops or after repeated taps. Real contacts in the session are counted in
  a short window, including during a reaction; shocks while driving remain obstacles.
  [Provisional thresholds and tests](../specs/gaze-people-session.md). **Stage**: 1 / 4.

## C5. Being lifted, carried, turned over or shaken

- **Exists**: reactions to falling, lifting, prolonged carrying, each orientation, being put down.
- **Exists**: in the hand as on the ground, a shake causes a visible startle of the head and arm,
  with the eyes and voice, without wheels or treads. If it continues, he becomes dizzy then annoyed,
  at the earliest every 1.5 s and at most six times.
- **After the gesture**: still held, he stays briefly stunned. Put down within 6 s, he is groggy
  once only: head swaying, mismatched eyes, a small wordless grunt, then he pulls himself together.
  A brief, light gesture gives a blink of relief; a strong or long one leaves grumpy eyes
  longer and lowers calm further. A new shake interrupts this aftermath.
  The eyes stay mismatched for the 1.5 s of the medium aftermath or the 3 s of the strong one,
  even with a visible face. A brief peak alone is not enough to make the aftermath strong.
  A put-down begun within 6 s keeps its aftermath even if its confirmation arrives later.
  A put-down without a shake keeps the usual "put down" reaction.
- **Priority**: during the story and the 2 s after its recovery, put-down, boredom, hand too close,
  taps, turn-overs, lifts, tiredness and rest produce no competing expression.
  Gaze and face tracking replace neither the eyes nor the head and do not turn the wheels.
  Taps do not count and do not change the mood. Stable put-down and the end of the IMU signal prevent
  intermittent in-hand flags from starting the aftermath. A brief fall signal at put-down
  yields only for the expression; the raw motor stop is immediate. A confirmed fall, a
  lost link and Stop remain prioritized. Any explicit command frees the motors.
- **Verified by replay**: five episodes from 3 December, nine from the first trial of 4 December, then
  synthetic scenarios of a long shake, put-down and Stop. The thresholds remain to be validated physically.
  Thresholds and durations remain provisional; new movements and IMU noise remain to be measured on the robot. See the
  [4 December protocol](../specs/evaluation-protocols.md#vigorous-shaking--4-december-2026).
