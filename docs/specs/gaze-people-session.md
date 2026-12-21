# Gaze and people in the session

Wiring of 28 November 2026: D1, D2, B6, show B7, command B8 and C4.
Implemented and tested offline; no visible lag measurement or physical validation is claimed.
D3, translation tracking, stays deferred to the shared protection.

## Camera and gaze

`RobotSession._on_image` keeps the monotonic reception time and computes motion outside the session lock.
A separate lock refuses a concurrent computation, with at most 15 processings/s. A first image, a size change,
global lighting, rotation or the robot's own motion provide no motion target. The difference detects a
changed region; it recognises no finger, hand or object. Face recognition stays independent and
keeps the image's entry time for the gaze. A slow recognition is still received by presence,
greetings and memory when the computation ends: the 1.2 s filter only concerns the gaze targets.
The small motion detected here does not trigger the brain's historical `motion` reaction: that one keeps
its threshold of more than 10% of the image, the head in position and more than one second after an automatic movement.
Any image with wheels, head or arm moving clears the difference reference; after the last such
image, `GAZE_SETTLE_S` of rest is required before a new reference, then one image for the comparison.

The normalised centres of the faces, the motion and the recent cube markers feed `regard.step` (`regard` = gaze).
The cubes come from the existing watch every 1.5 s: a stale position is not maintained between two gazes.
Anonymous faces receive proximity identifiers in RAM. The number of visits modulates the gaze duration,
not the order of greetings. A high urge to play favours motion; low confidence or calm favours
evasive gazes. The eyes close more when the life rhythm indicates drowsiness.

A single `ReactiveFace` belongs to the connection and resumes the last full face, bounded by `face_parameters`.
It keeps the controller and its queues; clips, explicit images and sounds take priority. No gaze calls
`cancel_anim` or sends an image directly to the robot. The adapter is cleared on Stop, on loss of target or
of images, on sleep transitions and on activity change; it is dismantled on disconnection.
The historical manual tracking outside companion mode remains available.

The relays are relative requests: head between −20° and 35°, correction at most 15°; pivot limited to 24° requested,
carried out by a short command of opposite wheels at 40 mm/s (lease at most 500 ms). Head and wheels ramp up and may
move together. A target lost at an edge of the image is followed once, sideways by a pivot and up or down by the head.
The angular calibration remains provisional.
After a pivot, frames are not compared for 1 s, since they arrive late and the scenery sliding into view would read as
motion. At most three pivots go the same way in a row until 5 s pass without one. The leftmost 8 columns of the camera
image are ignored: they flicker on the robot even when nothing moves.
Recent telemetry, robot set down, no edge and `_turn_safe` are checked; wheels allowed and off the charger
for a pivot. Enrolment, games, exploration, search, navigation, docking, animations and reactions keep their
motors. The edge watcher and the lease expiry stay active.
The `turn_to_face` and `track_face` requests keep the historical protected tracking, including during a
greeting, when the gaze does not ask for a body relay. A single arbiter and the wheel lease prevent
commands from stacking; tracking uses the face chosen by the gaze when it is available.

`status()['regard']` contains:

| Field | Meaning |
|---|---|
| `target_kind` | `face`, `motion`, `cube` or `null` |
| `point` | normalised, smoothed `[x, y]`, x to the right and y downwards |
| `latency_estimate_ms` | last delay observation → send + estimated lead / 30 Hz; `null` without a recent usable measurement |

This estimate does not include exposure, compression or camera transmission before reception on the PC; it is not
a measurement of the screen lighting up. `ReactiveFace.samples` provides the raw send measurements, limited to 300 entries.
Apply the [latency protocol](evaluation-protocols.md#gaze-step-4), notably at the first gaze and at the end
of a sound. The freshness thresholds (image 0.5 s; face 1.2 s), association, rest and relays are provisional.

## Following an object

Three motion sightings within 2 s, each at least 150 pixels of the frame, make the companion follow what moves.
Spontaneous behaviour is then held back: only physical reactions and battery actions run, and no glance for cubes
is taken. Following ends 3 s after the last sighting, or after 30 s, followed by 15 s during which it cannot start
again. It does not start during exploration, a cube search, a cube game, a program, navigation or learning.

## Show and response

The brain stays pure: it receives the last moment of a praise or a shared game attributable to the recognised
people in view. After the greetings, a sociability > 0.7, a calm > 0.3 and a positive event less than
180 s ago allow a draw with probability 0.25, at most every 30 s. Two shows are separated by at least
600 s. No start at night, when drowsy, at low calm, at an edge or during a game.

`rea:cadeau` (gift) contains a face, back light, synthetic sounds and a head/arm dance, with no tread packet.
The connected cubes light up temporarily; their colours are restored after the clip or on Stop.
The protections are rechecked just before playback. Only a show actually launched is recorded, with
the person's subject and `donnees.spectacle = cadeau` (data.show = gift), in a `humeur` (mood) event of the existing vocabulary.
It is not a game result. Then it waits up to 12 s after the show; a new praise or
a shared game provokes a joyful response. The thresholds are provisional.

`command('called_by_name', {})` requires companion mode and recent telemetry. A request waits at most
10 s from the last call, then expires; responses are spaced at least 4 s apart.
A visible face receives the gaze and a head correction;
with no face, a short head search without wheels. The response is "Yes?" if a voice is available, otherwise a clean
`rea:reponse` signal. A request can wake the sleeping companion and then resets its sleep delay to zero.
While it waits, it prevents falling back asleep on the charger without by itself asking it to leave it.
Searches without a face and periods of focusing on a face are mutually exclusive.
`brain.reason` mentions the visible face or
the absence of a person, without identifying the source of the voice. Local detection of the name and microphone consent belong
to the browser; no listening is added to the robot.

## Touch and games

The two existing tap paths go through the same counter. Over 20 s, three taps trigger annoyance;
calm > 0.4 gives a pleased reaction, calm < −0.3 an annoyed response, and neutral keeps its usual reaction.
The delay between reactions stays 6 s. Impacts during a wheel command remain collisions.
The thresholds are provisional; no stroke is inferred.

An active game refuses any new `game_start` with a user-facing error and keeps its instance. The cube
in use refuses `cube_color`; the companion's autonomous game also protects its target. The session status adds
`game.max_length` for Colour sequence, equal to `total_rounds` according to the stage (3, 5 or 8). The pure game engine
stays in its own file, outside the scope of this wiring.
If a game starts during the show, the gift colours are restored before the game colours are
saved, even without a persistent preference.

## Verification

`tests/integration/test_gaze_session.py` uses synthetic images, a fake robot and the real animation controller:
motion, cadence and lock, alternation, relays and protections, audio priority, Stop, name, taps and show.
It also contains a camera scenario streamed by the simulator on `127.0.0.48:41048`, skipped if UDP sockets
are forbidden, as well as a test of the images produced by its rendering engine without a network. The brain tests
cover the neutral inputs, the name, calm, repetition, the gift conditions
and its wait. The game tests check exclusivity and the maximum-length status.
