# E. Cubes

*Use cases, theme E. Overview, status and stage of each case: [`README.md`](README.md).*

## E1. Discovering a cube

- **Situation**: a cube is seen or connected for the first time.
- **What you see**: Cozmo approaches it, examines it from several angles, touches it with his arm, is amazed when it
  lights up.
- **Exists**: curious discovery once per cube type and per robot, `premier_cube` ("first cube") milestone on `cube1` to `cube3`.
  A seen cube can then be examined by the "inspect" game, under the wheel protections. **Stage**: 4.

## E2. Connecting to a cube and changing its color

- **Situation**: Cozmo sees an unconnected cube, or wants to play.
- **What you see**: he "wakes" the cube (connection), lights it in a color that depends on his mood, changes
  color when it is touched.
- **Exists**: explicit connection, decided by the companion or prepared automatically by `game_play`; color choice by session command,
  kept per cube type in the robot's memory and reapplied at connection, with a brief joyful glance.
  With no choice, the color follows the radio slot as before. Games restore this color;
  a choice made during sleep does not trigger a joyful glance.
  Memory reserves the three physical identities and restores each of the three colors.
  Before the game, the cubes used blink for two seconds then recover their color. A sleeping
  cube is named in the wake-up instruction; connections are retried for 20 seconds
  at most. Stop also frees pending requests. Manual colors and the diagnostic
  are folded into "Cube settings".
  The explicit `cubes_diagnostic` diagnostic exposes the three availabilities and keeps in the log the
  radio identifiers, physical identities and replacements observed. The 3 December 2026 probe
  confirmed simultaneous connections in slots `0`, `1`, `2` with `SetPropSlot`. Memory
  is available after automatic confirmation of the three connections at launch; full validation of a game
  remains to be done. The companion keeps its single-cube connection by default.
  **To do**: color tied to mood. **Stage**: 4.

## E3. Startling when a cube is tapped or shaken

- **Situation**: someone taps or shakes a cube while Cozmo is doing something else.
- **What you see**: he startles, turns toward the cube; if he was playing, he is delighted instead.
- **Depending on state**: stronger startle if calm is low; habituation if it happens often.
- **Exists**: reaction to taps and movements, continuous radio recognition, startle at a shake, with a delay
  between reactions and an effect on calm, without contact memory on the robot. The short provisional wait
  after a movement lets the shake take priority over the ordinary cube search. A game consumes the inputs of its cube without a competing startle.
  **Provisional**: the shake thresholds remain to be measured. The other gestures remain disabled without a validated
  threshold report (`COZMONAUTE_CUBE_THRESHOLDS`, see [wiring](../specs/cubes-games-session.md)). **Stage**: 4.
- **Feasibility**: M — tapped and turned over come from the robot; shaken and dropped to be validated physically; "lifted" only
  if it can be told apart from "slid" ([`cubes.md`](../feasibility/cubes.md)).

## E4. The cube taken from him

- **Exists**: a cube that moves out of sight triggers a reaction and a search.
- **To do**: surprise, memory, behavior that changes the next time
  ([`continuity-loop.md`](../specs/continuity-loop.md)). **Stage**: 1.

## E5. Handling: pushing, rolling, carrying

- **Exists**: games with a seen cube: pouncing on it, pushing it, inviting a tap, examining it, carrying it, rolling
  it onto another face.
