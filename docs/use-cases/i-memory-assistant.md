# I. Memory and assistant

*Use cases, theme I. Overview, status and stage of each case: [`README.md`](README.md).*

## I1. Remembering what we did together

- **What you see**: on seeing a person again, Cozmo suggests the game they played last time, or avoids the one
  he lost.
- **Exists in the session**: per-person recall before the new visit; suggestion of the last game won,
  exclusion of recent losses and the date of the last visit in the companion's reason. Decisions remain
  subject to calm, rest and unlocked games. Physical validation still to be done.
- **Interface**: Companion → His journal gathers the episodes, milestones,
  his words and his skills. Interpretations remain identified. The last eight
  distinct messages avoid repeated activity entries. Detailed observations
  remain viewable in "All memories".
- **Stage**: 9 ([`memoire.md`](../specs/memory.md)).

## I2. Querying Cozmo's memory with an assistant

- **Situation**: the person asks an LLM assistant "what did Cozmo do this week?".
- **What you see**: an answer drawn from memory, which distinguishes what Cozmo observed from what he infers.
- **Privacy**: names are only shared if the person has allowed it.
- **Exists**: six read-only MCP tools, including `memory_episodes` and `memory_reflections`, with evidence,
  dates, confidence and kind. Daily reflections are interpretations, never observations;
  the current day remains transient until the end of the UTC day. Full names are masked in nested views
  and in texts too, without altering the schema fields; internal fields are not transmitted.
- **Stage**: 9; 20-question protocol and robot trials still to be done.

## I3. Making him forget, letting him be reborn

- **Situation**: erasing a person, a period, or everything.
- **What you see**: after a full erasure, the next connection replays the first awakening (A1).
- **Exists** (in the code, to be validated on the robot): Settings › Memory erases a person, everything before a date or
  everything; after "Erase everything", the next connection replays the birth.
- **Stage**: 3.

## I4. Asking the assistant for a sequence

- **Situation**: asking for a small hello, a dance or an interaction with one or more cubes.
- **What you see**: Studio → Ask, clickable examples, "Suggest steps",
  a readable proposal, "Run", "Save to my creations" and "Change my request".
  With no assistant available, a sentence says so. Expressions and Creations remain accessible.
- **Exists**: proposals and imports share the same strict JSON parser (v1,
  64 KiB, 128 steps, 60 s budget). The assistant chooses cubes 1, 2 or 3 in the
  light or tap steps; with no number, one connected cube is enough.
  Connection in the slots and blinking are automatic; a missing cube is
  named with an instruction to wake it. No selector, no start on import.
  Local creations have a unique name, a date and a number of steps, with Play,
  Export, Delete after confirmation in the list and Import a .json file.
  Movements go through the common protection; Stop also cancels preparation
  and analysis. The companion pauses then resumes on its own. No camera image
  is sent to the assistant. Old recipes stay on disk, outside the list.
- **To be validated**: preparation and identification of the cubes on the physical robot.

## I5. Meeting another Cozmo

- **Situation**: two robots, each with its own Cozmonaute, on the same table (exploratory).
- **What you see**: they notice each other, observe each other, "greet" each other; over time, they become familiar.
- **Constraint**: a Cozmo does not recognize another like the cubes' markers; either a visual marker placed
  on the other robot is needed, or an exchange between the two Cozmonautes on the local network.
- **Access**: Settings › Meeting, with voluntary pairing disabled by default.
- **Exists in the session**: voluntary activation, a specific IPv4 interface and an explicit peer, human comparison
  of the code on both screens, then a declaration "I see the other Cozmo" on each side. The greeting uses the
  existing `rea:bonjour` reaction and MotionGate; no approach. Local familiarity remembered; Stop and
  disconnection close the network and require a new pairing. The explicit human declaration then lifts
  the Stop lock; the network settings keep it. The brain's state is preserved. Disabled by default.
- **To do**: validation on two robots, audit of the protocol and possible visual detection.
  **Stage**: 9, exploratory; the human declaration proves no visual detection.
- **Feasibility**: C — each Cozmo is its own access point at the same address: two PCs, or two isolated
  Wi-Fi interfaces ([`multi-robots.md`](../feasibility/multi-robots.md)).
