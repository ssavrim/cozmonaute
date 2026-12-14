# F. Games

*Use cases, theme F. Overview, status and stage of each case: [`README.md`](README.md).*

In Games, touching either of the two cards directly starts `game_play` and the
preparation. Cozmonaute connects the cubes needed and makes them blink for two
seconds, while the companion is paused. The list gives way to the game:
"‹ Games", cubes used, large signal, score, "Stop the game" and short rules.
The Companion card is hidden during the game and on the end screen to keep
the signal and score visible on a phone. Stop stays visible and takes priority.

At the end of a game, the score, an accessible badge per attempt and the result replace
the game. Green Light shows the best time and, if recorded, the record for the level played; Memory
counts the sequences recalled. "Play again" restarts
the same game; "Change game" returns to the two cards.

An absent cube receives a short instruction that names it, with retries for
20 seconds at most. The failure stays attached to the game in the server state: reloading
the page brings the instruction back and the Companion page repeats the same sentence. "Try again"
restarts the preparation; "Check the cubes" opens Settings → Cubes.
Stop and disconnection also cancel the retries during preparation, without
leaving a persistent failure. An absent cube shows for example: "Cube 3 is asleep.
Shake it, then touch Try again."

Settings → Games keeps the automatic difficulty by default, the progress and
the history. Settings → Cubes gathers colors and the diagnostic. Instructions stay near the relevant controls.

## F1. Cube reflexes

- **Exists**: a reaction game with a cube, with levels and recorded progress.

## F2. Former Hide-and-seek

Removed from the Games page and from the companion's suggestions on 3 December 2026.
The pure module and the old commands remain compatible; its episodes and reflections
remain viewable. No memory of this game triggers an invitation to play it again.

## F3. Former Wake me up

Removed on 4 December 2026 after a trial. No launch, invitation or suggestion
from memories. The pure module, the old episodes and their reflections
remain readable. The companion's reactions to body shakes remain active.

## F4. Memory on three cubes

- **Situation**: in Games, the person touches the Memory card; the three cubes are
  connected automatically and blink before the start. Cozmo lights one cube at a time; the person taps them in the same order.
- **What you see**: the sequence gets longer each round; Cozmo encourages, rejoices, or commiserates with the person.
- **Memory, available after automatic preparation of the three cubes**: growing sequence spread across the three
  physical identities, speed and length adapted to the stage, score per sequence completed; a wrong cube or
  exceeded delay ends the game with encouragement. The three chosen colors are restored at the
  end or on stop. Losing or replacing any cube interrupts the game with no score recorded.
  The game requires three distinct confirmed connections; the preparation names the missing cube
  and automatically retries the connections within a limited time. The 3 December probe confirms three simultaneous connections
  with `SetPropSlot` in slots `0..2`. **To be validated on the robot**: the full path and one game.

Color sequence is also removed from the interface and from the suggestions. Its pure module,
the historical commands and the reading of its old games are kept.

The page uses `game_play` with `name`, with no cube choice. The diagnostic and manual
colors remain accessible in Settings → Cubes. The old commands
`game_start`, `game_ready`, `game_color` and `game_stop` remain compatible; the historical manual
launch of Memory keeps the prior diagnostic.
When a game ends or its preparation is cancelled, the companion resumes on its own.
Stopping the game remains distinct from the general Stop, which requires "Resume".
The companion only suggests the two current games according to the stage: Green Light according to its
unlocking and Memory at the adult stage, if a person is
present and if his need for play is low. Only new games with presence and at least one input
count as a shared game for growth; the other results are recorded as `jeu_solo` ("solo game"). Stop and disconnection
clean up eyes and lights with no new animation. Explicit commands remain allowed at any stage.
See the [session commands and limits](../specs/cubes-games-session.md).

## F5. Playing against Cozmo — a future development to be designed, not implemented

The person plays against Cozmo: each has their turn and score. Two levels are envisaged:

1. **Without wheels**: the eyes, arm and sounds show Cozmo's turn and result.
   Green Light could become a reaction contest; Memory could alternate the turns
   of Cozmo and the person. The rules and the fair measurement of answers remain to be defined.
2. **With protected movement**: Cozmo approaches and physically taps a cube with his arm,
   building on the existing cube game (`pounce`, `tap`). Each movement uses the common
   protection (`cozmonaute/protection.py`) and Stop always wins. The arm's reach, the approach,
   the contact and the recognition of a tap must be validated on the robot.

These ideas do not change the two current games; no opponent or additional movement
is implemented in this delivery.

## Handling Cozmo during a game

Trial feedback from 5 December 2026: holding or moving Cozmo is part of the game. "Green Light" and
"Memory" do not command the wheels: lifting him or passing near an edge no longer interrupts them,
and they can be started with Cozmo in the hand. Only "Stop", a fall that lasts (at least 0.5 s, provisional
value), a lost link, a disconnected cube, falling asleep or a low battery
stop the game. Animations remain subject to the common motion protection.
