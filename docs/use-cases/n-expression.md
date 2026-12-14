# N. Expression: original animations and sounds

*Use cases, theme N. Overview, status and stage of each case: [`README.md`](README.md). Cozmo expresses himself
with animations and sounds created for Cozmonaute, without depending on the Cozmo application's resources,
drawing on public character-animation methods and on the robot's real constraints. Study:
[`animations-sons.md`](../feasibility/animations-sounds.md); spec: [`animations-sons.md`](../specs/animations-sounds.md).*

## N1. Alive from the first connection

- **Situation**: the person installs Cozmonaute without having prepared the resources of their Cozmo application.
- **What you see**: Cozmo still has a lively gaze, reactions, sounds and games; nothing is missing at
  birth, in the companion or in the games. The application's resources, if prepared, remain a supplement.
- **Exists**: original sequences and sounds, PyCozmo's procedural face, fallbacks without a catalog modulated by stage
  and moods. **To do**: an original
  library that covers all the reactions.
- **Stage**: in parallel with stages 1 to 4.

## N2. Never the same thing twice

- **Situation**: Cozmo reacts several times to the same event (a tap, a face, a victory).
- **What you see**: the reaction is recognizable but never identical: rhythm, amplitude, small details and sound
  vary a little each time.
- **Exists**: choice of clips and phrases without immediate repetition when several variants exist; bounded variations
  in the rhythm, face, amplitude and sound of the original sequences. **Stage**: 4.

## N3. Expression follows mood and age

- **Situation**: the same reaction played in different states.
- **What you see**: livelier and broader when Cozmo is joyful or playful, slower and more restrained when he is tired or
  cautious; clumsier and higher-pitched at the baby stage.
- **Exists**: variants weighted by moods, stage and traits; parameters of the original sequences modulated within
  bounds, baby without sentences and discreet night-time reactions. **To do**: perceptual validation. **Stage**: 4.

## N4. His voice without words

- **Situation**: Cozmo expresses an emotion through sound (joy, sadness, surprise, anger, fear, tiredness, curiosity).
- **What you see and hear**: small vocalizations, in the manner of movie robots, whose emotion can be recognized
  without explanation; they accompany the eyes and movements, perfectly synchronized.
- **Exists**: seven synthesized emotional contours, persistent vocal identity per robot, synchronization of the peak
  of the sound envelope with an eye change or the start of a head/arm command
  to within one frame (except for a clip that is too short), setting of the vocalizations in "His voice, his words" of Companion
  and the common Stop. First real series of 30 November: the seven emotions and babbling are played;
  after comparison, the trial level of 30% is judged suitable and clean on joy, curiosity and tiredness.
  **To do**: legibility of the emotions, perceived synchronization and physical measurements of the speaker.
  Full physical validation to be continued. **Stage**: 4.

## N5. Smooth transitions

- **Situation**: Cozmo goes from rest to a reaction, from one reaction to another, or is interrupted (Stop, a more
  important event).
- **What you see**: no jump in the face, no jerky movement: the eyes and head glide from one state to the next; an
  interruption is clean but not abrupt; the sound never chops.
- **Exists**: smooth interpolation of the face parameters in procedural reactions and anticipations.
  **To do**: layers (background, gaze, reaction), blends between clips and return to the background. **Stage**: 4.

## N6. He announces what he is going to do and reacts to the result

- **Situation**: before an action (going to a cube, searching, playing) and after its outcome.
- **What you see**: he first looks at the target and gets ready (anticipation), then rejoices or commiserates depending on the
  result.
- **Exists**: visual anticipation and outcome reaction, with the matching mood event, for the search
  for the cube and the return to the charger; Stop cancels the anticipation. **To do**: extend to the other actions. **Stage**: 4.

## N7. Asking for and keeping a personal expression

- **Situation**: the person wants a greeting or a small dance to replay.
- **What you see**: in Studio → Ask, they describe their idea, check the steps,
  run them or save them to Creations. The list offers Play, Export as .json,
  Delete with confirmation and Import a .json file. No import starts the robot.
- **Exists**: bounded sequences, atomic local storage, validation identical to the
  proposal, playback through the common protection and Stop taking priority. The historical composition
  modules and recipes are kept; the editor and the speech panel
  have left the interface. Speech is requested within a sequence.
- **Expressions**: Animations / Sounds library usable without an assistant, search,
  favorites drawn from the available catalog and "See all". Touching a card plays it.
  The wheels remain subject to the existing consent, on the floor and under supervision.
  Without the original resources, the included expressions and sounds remain available.
- **To do**: full physical qualification of the sounds, movements, interruptions
  and transitions. Historical trials of the recipes remain documented in the
  Full physical validation to be continued.
- **Stage**: 4.
