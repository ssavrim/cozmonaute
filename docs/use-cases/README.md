# Use cases: a more realistic Cozmo

*What the person experiences with Cozmo, case by case, one file per theme. Complements the
[roadmap](../ROADMAP-REALISM.md); the sheets keep earlier delivery notes.
The table separates implementation from physical qualification; the removed tooling cases are not part of this variant.*

## Principles

Drawn from the lessons of virtual pets and companion robots (see
[`feasibility/personnage.md`](../feasibility/character.md)):

1. **No death, no illness, no loss**: neglecting Cozmo makes him less available, never in danger.
2. **No guilt**: an absence is never punished; no notification asks for the person; Cozmo
   forgives.
3. **No punishment**: we praise, we do not scold; a stop is not a punishment.
4. **Reversible**: a temperament, a need, a whim can always evolve in the other direction.
5. **Honest**: Cozmo does not pretend to understand what he does not understand; the interface explains his choices.
6. **Local and durable**: everything works without a server; his data stays on the machine and the person can
   erase it.
7. **Safe**: every movement goes through the common protection; Stop always remains operative.

Each case gives: the **situation**, what the person **sees**, what changes **depending on Cozmo's state and memory**,
what **exists** already or is **to do**, and the roadmap **stage**. The safety rules
apply everywhere: every movement goes through the common protection
([`motion-protection.md`](../specs/motion-protection.md)) and Stop always remains operative.

## Overview

| # | Case | Status | Stage |
|---|------|--------|-------|
| **A** | **[Birth and daily life](a-birth-daily-life.md)** | | |
| A1 | First awakening | birth observed on the robot; other variants to be qualified | 4 |
| A2 | Everyday waking | exists | 1 |
| A3 | Reunion after a long absence | partial | 3 |
| A4 | Tiredness and sleep | exists | 1 |
| **B** | **[People](b-people.md)** | | |
| B1 | A known face: curious and playful | exists | 4 |
| B2 | An unknown face: wary and shy, then tamed | exists | 4 |
| B3 | Getting acquainted | exists | 4 |
| B4 | Someone too close | exists | 1 |
| B5 | Someone leaving | exists | 1 |
| B6 | Several people | implemented, to be validated on the robot | 4 |
| B7 | Giving a gift | show implemented, cube to do | 4 / 7 |
| B8 | Calling him by name | command and reaction tried on the robot; microphone to be qualified | 4 |
| **C** | **[Hands and touch](c-hands-touch.md)** | | |
| C1 | An outstretched hand: fear or curiosity | session implemented, to be validated | 6 |
| C2 | High-five with his arm | session implemented, to be validated | 6 |
| C3 | Learned gestures: stop, come, turn | session implemented, to be validated | 6 |
| C4 | Being touched | implemented, to be validated on the robot | 1 / 4 |
| C5 | Being lifted, carried, turned over | exists | 1 |
| **D** | **[Gaze and attention](d-gaze-attention.md)** | | |
| D1 | The eyes follow an object or a finger | implemented, latency to be measured | 4 |
| D2 | The head and body follow what leaves the field of view | implemented, to be validated on the robot | 4 |
| D3 | Following an object while moving | session implemented, to be validated on the robot | 4 |
| D4 | Noticing a change | exists, to be validated on the robot | 2 |
| **E** | **[Cubes](e-cubes.md)** | | |
| E1 | Discovering a cube | exists, to be validated on the robot | 4 |
| E2 | Connecting to a cube and changing its color | three cubes and colors tried on the robot; mood to be qualified | 4 |
| E3 | Startling when a cube is tapped or shaken | exists, shake thresholds provisional | 4 |
| E4 | The cube taken from him | partial | 1 |
| E5 | Handling: pushing, rolling, carrying | exists | — |
| **F** | **[Games](f-games.md)** | | |
| F1 | Cube reflexes | real game succeeded (4/6); quantitative qualification open | — |
| F2 | Cube hide-and-seek | visual search at the baby stage succeeded; full protocol open | 2 |
| F3 | Former Wake me up | removed on 4 December 2026; old memories still readable | — |
| F4 | Color sequence | integration tried on the robot through the API; human game to be qualified | 4 |
| **G** | **[Space](g-space.md)** | | |
| G1 | Exploring the table without falling | exists | — |
| G2 | Returning to his charger | exists | — |
| G3 | Finding his bearings after being moved | exists, to be validated on the robot | 2 |
| **H** | **[Learning and progress](h-learning.md)** | | |
| H1 | Discovering his body | autonomous discovery of the head and arm, to be validated on the robot | 4, 7 |
| H2 | Learning a color that is shown | session implemented, to be validated | 6 |
| H3 | Reading his achievements in His journal | bodily achievements in plain words | 4 |
| **I** | **[Memory and assistant](i-memory-assistant.md)** | | |
| I1 | Remembering what we did together | recall wired: last game won, recent losses, last visit; robot validation open | 9 |
| I2 | Querying Cozmo's memory with an assistant | six MCP tools, episodes and interpretations masked; 20 questions to be run | 9 |
| I3 | Making him forget, letting him be reborn | full erasure verified on a test memory; other scopes to be qualified | 3 |
| I4 | Asking the assistant for a sequence | proposals, local creations and automatic cubes; robot to be qualified | — |
| I5 | Meeting another Cozmo | session wired, voluntary pairing and declared visibility; physical trials open | 9, exploratory |
| **J** | **[Visible safety](j-safety.md)** | | |
| J1 | Stopping Cozmo at any time | exists | — |
| J2 | The edge of the table | exists | — |
| J3 | Low battery | exists | — |
| **K** | **[Care and needs](k-care-needs.md)** | | |
| K1 | His needs: rest, play, being looked after | partial | 4 |
| K2 | Whims | partial | 4 |
| K3 | Praising him | praise tried on the robot; long-term effect to be qualified | 4 |
| K4 | Growing according to how he is looked after | partial | 4 |
| K5 | An absence without guilt | exists | 3 |
| K6 | Going on holiday | activation and end tried on the robot; long absence to be qualified | 3 |
| **L** | **[The passing of time](l-time.md)** | | |
| L1 | His age and stages | partial | 4 |
| L2 | Learning to speak | four levels played on the robot with prepared vocabulary; listening to be qualified | 4 |
| L3 | The rhythm of the day | partial | 4 |
| L4 | Birthdays and milestones | partial | 4 |
| L5 | Unlocking games and tricks | partial | 7 |
| L6 | His life journal | partial | 3 |
| **M** | **[Sign language](m-sign-language.md)** | | |
| M1 | Understanding a few signs | session implemented, to be validated | 6 |
| M2 | Teaching him a sign | session implemented, to be validated | 6 |
| M3 | He notices he is being signed to | session implemented, to be validated | 6 |
| **N** | **[Expression: original animations and sounds](n-expression.md)** | | |
| N1 | Alive from the first connection | partial | 1–4 |
| N2 | Never the same thing twice | partial | 4 |
| N3 | Expression follows mood and age | partial | 4 |
| N4 | His voice without words | first checks and listening at 30% succeeded on the robot; acoustics to be measured | 4 |
| N5 | Smooth transitions | partial | 4 |
| N6 | He announces what he is going to do and reacts to the result | partial | 4 |
| N7 | Asking for and keeping a personal expression | Studio in three tabs; import, export, deletion and playback; robot qualification to be completed | 4 |

## Requirements and feasibility

Each case is covered by verifiable [requirements](../requirements/README.md), whose feasibility is studied in
[`../feasibility/`](../feasibility/README.md); the [traceability](../requirements/traceability.md) gives, for each case,
its requirements and their verdict. The studies settled the earlier open points:

- **Memory per robot**: PyCozmo receives the robot's serial number; one memory per robot (MEM-01).
- **Cozmo's name**: proposed at birth, kept in the robot's memory (IHM-03).
- **Voice**: eSpeak NG can babble, say words and first names (VIE-05); listening for the name must stay local
  (ETH-06).
- **Outstretched hand and gaze**: hand detectable up to about 60 cm (to be measured); the eyes will only truly follow a
  finger with a "reactive face" mode in PyCozmo (REG-05).

The cases marked "exists" were checked in the code, not on the robot within the scope of this document.
