# K. Care and needs

*Use cases, theme K. Overview, status and stage of each case: [`README.md`](README.md). Inspired by
virtual pets (Tamagotchi, 1996) and the needs added to Cozmo in 2017, keeping their lessons: no death,
no guilt, real needs rather than simulated ones whenever possible.*

## K1. His needs: rest, play, being looked after

- **Situation**: over the day, Cozmo needs rest (his real battery), play (no game for
  a long time) and sometimes maintenance (a real calibration of the head and arm, or wheels to clean when
  odometry drifts).
- **What you see**: visible, gradual signs: he yawns and slows down when tired, brings a cube
  or circles around when he wants to play, squeaks and shakes his head when he needs maintenance. The interface shows his
  three needs.
- **Depending on state**: a satisfied need makes Cozmo happier; a neglected need makes him less available (he plays
  less well, he demands), never ill or in danger.
- **Exists**: battery and return to the charger; calibration of the head and arm; PyCozmo's needs model
  (`pycozmo.needs`: energy, repair, play), the companion's needs tied to rest on the charger, to games and to
  declared care; values and causes available in the status. Tiredness accumulates 20 minutes of activity in the
  last hour. Returns for rest are distinct from returns for low battery and their attempts are
  bounded; finished games satisfy the need for play, won or lost, once per game. Only shared games
  count for growth. A lack of play encourages play without blocking exploration. Maintenance blocks neither exploration
  nor play and produces no refusal: only a gentle, occasional request.
  The interface places the three needs on the camera: turquoise, amber with a dot,
  coral with "!". The drop declares cleaning immediately, without confirmation,
  then shows "Cleaned" and a sentence with his name; already clean, "All clean"
  with no new recording. **To do**: validation on the robot.
- **Stage**: 4.

## K2. Whims

- **Situation**: from time to time, Cozmo demands attention without a real need.
- **What you see**: he calls out (sound, pleading eyes), turns toward the person. If he is reassured (a pat on the
  head) or
  gently ignored, he calms down; over the days, he does it less if we do not give in every time, and more if
  we always give in.
- **Safeguards**: at most a few whims per hour of presence, never when nobody is there, never
  an escalation; not responding has no lasting consequence.
- **Exists**: occasional refusals of voluntary activities, honest cause in the brain and a bounded persistent budget.
  Only whims actually chosen by the brain consume the budget; an ignored candidate does not count.
  Safety and Stop come first. **To do**: full staging of the wishes for attention. **Stage**: 4.

## K3. Praising him

- **Situation**: Cozmo has just done something (found a cube, succeeded at a trick, come when called).
- **What you see**: the person praises him (a light, isolated contact on the head, or a gesture);
  he is delighted, and more willingly repeats what was praised.
- **Decision**: no reprimand. A stop request (Stop, "stop" gesture) stops without any punishment value.
- **Exists**: `RobotSession.praise(activity)` temporarily reinforces trust and preference for the recent activity.
  A light contact detected at rest waits three seconds of calm then calls this
  path at most once every three minutes (named provisional constant).
  Shakes, repeated contacts, games and programs do not praise. Their usual effects
  are kept. No praise button in Companion.
  The IMU does not locate the head relative to the back; gesture to be validated physically.
  **To do**: validation of the contact and praise gestures. **Stage**: 4.

## K4. Growing according to how he is looked after

- **Situation**: over weeks.
- **What you see**: a lasting temperament takes shape and shows in his choices: cuddly (many contacts and
  praise),
  playful (many games), curious (much novelty), cautious (often lifted, shaken or surprised). It evolves
  slowly and can change if the way of doing things changes.
- **Safeguard**: no temperament is "failed" or punished; all are endearing. The interface explains what
  shaped him.
- **Exists**: traits slowly shaped by events, persisted and used in choices and variants
  ([`character-states.md`](../specs/character-states.md)). **To do**: display and long-term evaluation. **Stage**: 4.
- **Feasibility**: F technically; perceived effect to be evaluated after a few weeks
  ([`personnage.md`](../feasibility/character.md)).

## K5. An absence without guilt

- **Situation**: the person has not connected Cozmo for a long time.
- **What you see**: on return, a slightly slow waking then a joy of reunion (A3); never a pointed reproach,
  lasting sadness or loss.
- **Safeguards**: no notification to demand attention, nothing degrades during the absence, no counter of missed
  days.
- **Exists**: restoration with bounded offline drift, moods returning to neutral and average needs after a
  long absence, temperament preserved, reunion without reproach. **Stage**: 3.

## K6. Going on holiday

- **Situation**: the person indicates in the interface that they are going away.
- **What you see**: Cozmo says goodbye and falls asleep; on return, he picks up exactly where he left off.
- **Exists**: `start_holidays()` / `stop_holidays()` freeze moods, needs and age, including after reconnection,
  with the total of finished holidays persisted. **To do**: commands and goodbye in the interface. **Stage**: 3.
