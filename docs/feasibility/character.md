# Character

*Feasibility study. Moods, temperament, needs, whims, praise, growth, daily rhythm: which models, and which pitfalls?
Cases: A1–A4, B1, B2, B4, B5, C4, C5, K1–K6, L1, L3, L4, L5.*

## Lessons from virtual pets

- **Tamagotchi (1996, ≈ 40 million sold in two years)**: hunger, happiness and discipline gauges; calls for
  attention, including **whims** with no real need; a call ignored for 15 minutes counts as a "care mistake"; the
  mistakes decide the **adult character** (five profiles on some versions); death possible in under half a day on the
  first models. Criticism: schools banning it, real grief. Later versions add pause and a sitter, then remove death on
  some models (a mistake is then cancelled).
- **Furby (1998)**: gradually replaces its invented language with words; this **impression of learning** was the main
  reason for its success. In 2012, its personality changes depending on how it is treated.
- **Cozmo (2017)**: added needs (playing, eating, maintenance); PyCozmo has a spec and a module for them
  (`pycozmo.needs`: energy, repair, play; stepwise decay, actions, broken parts).
- **Tamagotchi effect**: people become attached to machines that have no emotions; documented risks of dependence,
  especially in children; the shutdown of the Moxie robot (2025), when its servers closed, caused distress in
  children; recommendations: work without a server, transparency, no promise of permanence. Robots that manipulate
  through emotion ("dark patterns") are an active research topic.

## What lasts over time

- In homes, social engagement with a robot **drops after the novelty** (study of 30 homes over 6 months: fewer
  conversations with the robot as the months go by), then appreciation can rise again with familiarity (70 robots
  over 6 months). What sustains use: visible effects, routines, personalisation, reliability, expressive movements at
  the start.
- Consequence: **growth** (stages, words, unlocked games, temperament) and **memory** are the best antidotes to the
  wearing off of novelty; they are priorities, not extras.

## Chosen models

| Need | Model | Verdict |
|------|-------|---------|
| Short moods (minutes) | `pycozmo.emotions` ([`character-states.md`](../specs/character-states.md)) | **F** |
| Needs (rest, play, care) | `pycozmo.needs`, fed by real facts (battery, time without play, calibration) | **F** |
| Habituation (startles that fade, novelty) | classic model of a response that decays exponentially with each repetition and recovers with time (used for novelty detection on a mobile robot) | **F** |
| Temperament (weeks) | four slow traits (affectionate, playful, curious, cautious), moving averages over weeks of the events experienced, bounded, which modulate the weights of choices as the moods do; "developing personality" projects exist in research, with no quantified transferable result | **F** technically, **M** on the perceived effect |
| Whims | calls with no need, learned frequency of the response (simple reinforcement), capped | **F** |
| Praise | reinforcement of the preference for the praised action (weight of a choice increased, bounded, decaying) | **F** |
| Stages and age | clock since birth + milestones experienced | **F** |
| Daily rhythm | local time, adjustable bedtime | **F** |

## Safeguards (principles of the use cases)

No death, no guilt, no notifications, no punishment, reversible, honest, local. These safeguards are verifiable
requirements ([`../requirements/ethique-vie-privee.md`](../requirements/ethics-privacy.md)).

## Sources

- [Tamagotchi (Wikipedia)](https://en.wikipedia.org/wiki/Tamagotchi); [Care (Tamagotchi
  Wiki)](https://tamagotchi.fandom.com/wiki/Care);
  [Tamagotchi Connection](https://en.wikipedia.org/wiki/Tamagotchi_Connection); [Tamagotchi
  effect](https://en.wikipedia.org/wiki/Tamagotchi_effect).
- [Furby (Wikipedia)](https://en.wikipedia.org/wiki/Furby).
- [Anki makes its robot way more needy (Engadget,
  2017)](https://www.engadget.com/2017/09/12/anki-cozmo-needs-global-debut/).
- [I don't Want You to Die: child-robot companionship](https://arxiv.org/html/2510.26080);
  [Identifying dark patterns in social robot
  behavior](https://www.deceptive.design/articles/identifying-dark-patterns-in-social-robot-behavior).
- [Sung et al., Domestic Robot Ecology (6 months, 30 homes)](https://faculty.cc.gatech.edu/~beki/j16.pdf);
  [Long-term evaluation of a social robot in real
  homes](https://research-portal.uu.nl/en/publications/long-term-evaluation-of-a-social-robot-in-real-homes/).
- [Marsland et al., Novelty Detection on a Mobile Robot Using Habituation](https://arxiv.org/pdf/cs/0006007).
- [Personality Development of Robots Through Long-Term Interaction with Users
  (Keio)](https://sr.sfc.keio.ac.jp/www/en/?p=1155).
- PyCozmo: `docs/specs/needs.md`, `docs/specs/mood.md`.
