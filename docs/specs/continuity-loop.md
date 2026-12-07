# Continuity loop

*Specification, not implemented. Step 1 of the [roadmap](../ROADMAP-REALISM.md): the first continuity
demonstration. It uses a minimal version of the [character states](character-states.md), the
[memory](memory.md) and the [world model](world-model.md) (cubes only).*

## Goal

Show, with what Cozmo can already do, that he **observes** a manipulation, **reacts according to his state**,
**remembers** it, and that a past experience **changes a later decision**, even after Cozmonaute restarts. The loop
adds no new movement: it reuses the existing cube search and reactions.

## Minimal content

- States: the four states, their events and their persistence.
- Memory: the `evenements` (events) and `etats` (states) tables; `dernier_endroit` (last place) facts for the cubes (relative to the charger).
- World model: cubes only, with the states `observe` (observed), `connu` (known), `deplace` (moved), `inconnu` (unknown) and the frame validity.
- Explicit events to add in `RobotSession`: end of a cube search (`cube_retrouve`, cube found, or `cube_perdu`, cube lost).
- Interface: the four states, the reason for the last choice, the list of the latest memories and the erase action.

## Scenario A: the cube that gets taken away

1. Cozmo sees cube 1 on the table (`observe`).
2. He looks away (`connu`), then someone moves the cube out of his sight: radio signal, switch to `deplace`,
   event `objet_deplace_hors_vue` (object moved out of sight), "cube" reaction and search (as today).
3. End of the search: `cube_retrouve` (new place recorded) or `cube_perdu` (confidence goes down).
4. Cozmonaute is closed, then relaunched.
5. The cube is moved out of his sight again.

**Decision that must change**:

| Memory | Expected decision |
|--------|-------------------|
| no `objet_deplace_hors_vue` over 7 days | as today: "cube" reaction, search by turning |
| at least 2 over 7 days | "again!" variant (different reaction), and tighter cube monitoring for 10 min (glance at the cubes every 6 s instead of 12) |
| last found place known and frame valid | the search looks toward that place first |

The displayed reason cites the memory: "My cube has already been taken 3 times this week."

## Scenario B: hesitation

1. Three cube searches fail (`cube_perdu` ×3): confidence drops below −0.3.
2. At the next moved cube, Cozmo plays a hesitation reaction before searching; the reason explains it.
3. After a restart within 10 minutes, the restored confidence still produces the hesitation; after the decay
   (1 h without a new failure), Cozmo searches without hesitating.

## Scenario C: too much handling

1. Within 2 minutes, Cozmo is touched or lifted 8 times: calm drops below −0.5.
2. He no longer explores and no longer looks for a person; the touch reactions take their annoyed variants; the
   reason explains it.
3. Calm rises back over time (or after a sleep on the charger) and normal behaviour returns.

## Success criterion

Defined in [`evaluation-protocols.md`](evaluation-protocols.md#continuity-loop): over 10 repetitions of each
scenario, on the robot, the expected decision is made at least 9 times, and never in the control repetitions (empty memory and
states).

## Tests without the robot

The three scenarios as replayed traces (radio signals, camera observations, clock), with a temporary SQLite memory
and a simulated restart; decisions and reasons checked; a control run with empty memory identical to the current companion.

## Out of scope

Hand gestures, stacks, colours, motor learning, interpretations by an assistant.
