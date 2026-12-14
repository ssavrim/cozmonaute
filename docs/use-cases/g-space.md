# G. Space

*Use cases, theme G. Overview, status and stage of each case: [`README.md`](README.md).*

## G1. Exploring the table without falling

- **Exists**: exploration with memory of the edges and a backing-away reflex.

## G2. Returning to his charger

- **Exists**: return to the charger when its position is known, visual search otherwise.

## G3. Finding his bearings after being moved

- **Situation**: he was lifted and put down somewhere else.
- **What you see**: he looks around, a little lost, then reorients himself on seeing his charger again.
- **Exists**: positions lose their validity after lifting or a change of reference frame, reaction to being put down, then
  visual search for the charger with wheels allowed and rotation protections. Seeing the charger again revalidates the
  relative memories, without presenting them as new camera observations. This search does not climb onto
  the charger. The attempts are bounded, spaced out, after interactions and only in a rested state;
  then he waits to see the charger again without turning once more. The internal model distinguishes the lost, in-progress and found states.
  **To be validated on the robot**: accuracy of relocalization ([world model](../specs/world-model.md)). **Stage**: 2.
