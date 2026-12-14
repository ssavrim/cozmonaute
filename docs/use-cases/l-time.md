# L. The passing of time

*Use cases, theme L. Overview, status and stage of each case: [`README.md`](README.md). Inspired by
the Tamagotchi (life stages, real-time pace) and the Furby (it "learns" to speak), two toys whose success came from
the impression that they grew up.*

## L1. His age and stages

- **Situation**: since his birth (A1).
- **What you see**: the first days, a "baby": slower, hesitant movements, babbling, few games.
  Then a livelier, more curious "child", then a more self-assured "adult". The passage from one stage to the next is celebrated and
  visible.
- **Rule**: stages depend on age **and** on what he has experienced (people met, games played,
  skills acquired), not on the calendar alone.
- **Exists**: age and stage computed at connection and periodically, progression without regression according to encounters
  and finished games (won or lost), spontaneous activity and games modulated by stage; conditions for the next stage in the status.
  Skills remain optional as long as their acquisition is not produced. Explicit game commands
  remain independent of the stage. Advanced games are suggested less often to the younger stages; the adult keeps
  the full catalog with no skill prerequisite.
  **To do**: display and celebration of the passage. **Stage**: 4.

## L2. Learning to speak

- **Situation**: over his life.
- **What you see**: first sounds, then a few simple words, then the first names of the people he knows, finally
  short sentences; he sometimes "repeats" a new word. He never says he understands what he does not understand.
- **Exists**: babbling planner, words, known first names and short sentences, according to age and experience;
  factual exposures to people, games, colors, gestures and signs, vocabulary versioned in memory.
  Hesitant repetition possible of a newly acquired word. Reactions speak with Piper installed,
  otherwise produce vocalizations; no claim of understanding. Stop cancels the planned use.
  The "His voice, his words" panel of Companion shows the level, the available vocabulary and its dates
  of first memorization, as well as the last speech or vocalization.
  **To do**: validation by listening on the robot, notably of the distinction between babbling, words,
  first names and short sentences. Full physical validation to be continued. **Stage**: 4.

## L3. The rhythm of the day

- **Situation**: depending on the time.
- **What you see**: livelier in the morning, calmer and drowsy in the evening; he "goes to bed" around an adjustable time
  if he is on his charger.
- **Exists**: rhythm computed from the local time and the remembered bedtime, calm evening, discreet night and
  a single night-time return to the known charger. Sleep respects the delay after waking, even with a full battery,
  with no repeated wake-ups at the end of charging during the night. **To do**: setting in the interface and physical validation.
  **Stage**: 4.

## L4. Birthdays and milestones

- **Situation**: a week, a month, a year after his birth; passage from one stage to the next.
- **What you see**: a small celebration (lights, sound, dance on the spot), mentioned in his life journal.
- **Exists**: birthdays and stage changes added to the journal without duplicates; birthdays missed while
  offline caught up when due, next birthday in the status. Milestones older than the erasure
  limit remain erased.
  **To do**: dedicated small celebration. **Stage**: 4.

## L5. Unlocking games and tricks

- **Situation**: as he grows up.
- **What you see**: new games and tricks appear when he is old enough or has acquired the necessary skill
  (for example pushing a cube before playing at pushing it toward a goal). The interface announces the novelty.
- **Exists**: autonomous cube games limited by stage; full catalog at the adult stage. Explicit
  commands remain available. **To do**: acquisition of skills and announcement in the interface. **Stage**: 7.

## L6. His life journal

- **Situation**: at any time, in the interface.
- **What you see**: his notable milestones (birth, first face, first cube, birthdays, new
  skills, people known), without a photo by default.
- **Privacy**: a photo is only added with the person's explicit agreement, at the time it is taken, and stays
  local.
- **Exists**: persistent milestones (birth, first face/cube, birthdays, stages), journal accessible through the
  existing memory ([`memoire.md`](../specs/memory.md)). **To do**: richer presentation. **Stage**: 3.
