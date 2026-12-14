# Memory

*Specification. Steps 1 (minimal), 3 and 9 of the [roadmap](../ROADMAP-REALISM.md). Implemented:
`cozmonaute/memoire.py` (tables, forgetting, deletion), events written by the session, and the MCP server
`cozmonaute/memoire_mcp.py`, with an additional `memory_robots` tool to choose the robot. The
"Memory" tab in Settings shows recent memories, the name and life journal, controls name sharing and
deletes data. Birth, reunion and name ("Life" section) are in the code, to be validated on the robot. Remaining
work: validation on the robot and explicitly accepted external proposals. Episodes, recall,
local reflections and exploratory meetings are integrated with the session; their commands and views are
described below.
Since 28 November 2026, stage, birthdays, local rhythm, holidays, needs and temperament have been integrated into
the session; schema 3, with in-place migration of version 1 and 2 memories.*

## Goal

Past experiences should **change Cozmo's behavior**, including after a restart, and an assistant
should be able to **consult** them without rewriting them. Consultation is not enough: the step 1 demonstration is a
Companion decision changed by a memory (see [`continuity-loop.md`](continuity-loop.md)).

## Principles

- **Local and per robot**: one SQLite file per robot, `~/.local/share/cozmo-console/memoire/<serial-number>.sqlite`
  (serial number received on connection through PyCozmo, in hexadecimal), in a user-only directory (0700) that
  also protects SQLite's auxiliary files, and with file permissions 0600. Dates are UTC, fixed-width ISO 8601
  (text order is chronological order). Changing robots changes memory; a robot without a file experiences his birth. Nothing leaves the machine except
  what an assistant reads through
  MCP.
- **Single writer**: Cozmonaute. The MCP server opens the file read-only and never connects to the robot.
- **Provenance**: every fact retains its source, date, confidence and **nature**: robot observation, Cozmonaute
  deduction, or interpretation proposed by a person or assistant.
- **An interpretation is never read back as an observation.**

## Tables

### `evenements` (what happened)

| Column | Contents |
|---------|---------|
| `id` | integer |
| `a` | UTC date (ISO 8601) |
| `type` | closed list: `objet_deplace_hors_vue`, `cube_retrouve`, `cube_perdu`, `jeu_fini`, `jeu_solo`, `visage_vu`, `souleve`, `retourne`, `retour_chargeur`, `etat_change`, `objectif_termine`, ... |
| `sujet` | object (`cube:2`, `chargeur`) or person (face label), or empty |
| `donnees` | bounded JSON (4 KiB), specific to each type |
| `source` | `robot`, `interface` |
| `importance` | 0 to 1, fixed by type |

A solo cube game is a `jeu_solo` event: it satisfies the Play need without counting toward
growth. `jeu_fini` counts shared games (person present or Green Light through the interface).
Here, `evenements` means events, `sujet` subject, `donnees` data, and `jeu_fini` game finished.

#### Companion goal outcomes

The session records one `objectif_termine` event per autonomous action emitted
by `CompanionBrain.step`. A stop instruction or budget update does not start a
goal. A reaction and a search requested together have separate outcomes. The
event ID, UTC completion time and `robot` source provide provenance.

| Field in `donnees` | Meaning |
| --- | --- |
| `goal` | Brain action code, with a separate `reaction` code for expressions |
| `context` | Start snapshot of face presence, recent cube sighting, cube taken count, cliff and charger flags |
| `predicted` | Expected result assigned before dispatch |
| `duration_s` | Elapsed seconds from goal start to termination on the monotonic clock. Only the duration is stored. |
| `observed` | Completion signal, `failed` or `stopped` |
| `status` | `success`, `interrupted` or `failed` |
| `cause` | Stable controller or interruption code, such as `timeout`, `stop` or `cliff` |

Recovery and object following can suppress an action before dispatch. It gets
status `failed` and cause `suppressed` without replacing an active goal.
Stop uses `stop` with or without an active motion lease.

Searches, exploration, cube play, body trials, sleep, high fives and charger
operations use the controller's terminal result. Timed face following checks
face presence at the end of its window. Timed moves report elapsed time,
without claiming a measured distance. A return includes the initial wait,
search and docking. For one-shot requests such as expressions and invitations, success
means dispatch only. It says nothing about playback or a person's response.

The session removes a pending goal before enqueueing its event. A gate revocation
can mark the first interruption before controller cleanup. Attribution is by
motion origin, so concurrent motion goals can share a revocation. Normal wheel command
expiry alone does not end a goal. Pending goals live in RAM. The usual memory
write, retention and erasure rules apply, including discarding pending goals on
full erasure. No names, speech, images or free-form reasons are stored here.

#### Journal reasons for goals

Before each `brain.step()`, the session captures one reference to the latest
committed window of up to 100 `objectif_termine` events across **all** goals,
ordered by descending timestamp and ID. Opening memory, retention and erasure
rebuild this window. The memory writer updates it after each outcome commit.
Pending writes and results committed during the decision are excluded.

For each unsuppressed goal, the session offers the snapshot, goal and reaction
codes and observed cube count to a 32-entry queue without waiting for space.
A separate worker [formats the console line](../../cozmonaute/goal_reasons.py)
and emits it. No SQLite query, memory lock, translation or console write is
needed on the control thread for this annotation. Overload, shutdown or errors
can drop lines. They are not persisted. Free-form brain reasons and speech
are never copied into them.

Counts, latest status and cause refer only to the three newest matching
records (same goal and, for reactions, same reaction code). The line cites
their IDs. An empty store, no match in the window and unavailable history
have distinct messages. A missing match says nothing about older records.

These citations describe **associated history**. Phase 0 does not use
`objectif_termine` to rank or select actions. In
[continuity scenario A](continuity-loop.md#scenario-a-the-cube-that-gets-taken-away),
the `cube_again` line also reports the actual decision input, the seven-day
count of out-of-view moves (prior `objet_deplace_hors_vue` events plus the
current move). That count selects the reaction variant. Reopening the store
and citing a previous reaction does not demonstrate an outcome-driven choice.

### `faits` (what Cozmo believes)

| Column | Contents |
|---------|---------|
| `id`, `sujet`, `predicat`, `valeur` | e.g. `cube:2`, `dernier_endroit`, `{"x":…, "y":…, "repere":"chargeur"}` |
| `nature` | `observation`, `deduction`, `interpretation` |
| `source` | `robot`, `cozmonaute`, `personne`, `assistant` |
| `confiance` | 0 to 1 |
| `cree_a`, `confirme_a` | dates |
| `preuves` | event identifiers |
| `expire_a` | date, or empty |

### `etats`

Moods (value, age), temperament traits, need levels, with their recording date
([`character-states.md`](character-states.md)).
The optional `donnees` column keeps the full JSON needs state (histories, budgets, praise), bounded to
256 KiB, in the `besoins` row. `save_states` replaces the whole table: the session passes moods and needs
together, with their details, in a single transaction.
Here, `faits` means facts, `etats` states, and `besoins` needs.

### `vie`

One row: birth date, name given to Cozmo, current stage and entry date, holiday mode (since when), bedtime,
and `vacances_cumul_s REAL NOT NULL DEFAULT 0` (duration of completed holidays).
`activite_vacances_cumul_s` retains the counter at the last activity to calculate absence excluding holidays;
`oubli_avant` retains the ISO deletion cutoff (initially NULL), even after complete deletion.
`start_holidays()` and `stop_holidays()` persist the departure and result of `vie.end_holidays`; the total is used to
calculate age, and a reference to the total accompanies every needs save. `status()['vie']` exposes age,
stage, next-stage conditions, local phase, holidays and next birthday. Refresh on opening,
every 60 seconds and after a meeting or game; no return to an earlier stage.
`vie` means life.

### `jalons` (life journal)

Date, type (`naissance`, `premier_visage`, `premier_cube`, `anniversaire`, `stade`, `competence`, `personne`), subject,
short text; photo only if the person consented when it was taken (local file, path in the row).
`jalons` means milestones.

### `signes` and `gestes` (step 6)

For every learned sign or gesture: name, what it triggers, person who recorded it, and the hand,
body and lip **points** of every demonstration (never the video). Deleted with the person.
`signes` and `gestes` mean signs and gestures.

### `competences` (step 7 onward)

Name, number of trials and successes, learned parameters (bounded JSON), date. Empty in v1.
`competences` means skills.

Schema 3 migrates versions 1 and 2 in place, within a transaction (`ALTER TABLE`), without moving or recreating the file and without
losing birth, people, events, states or milestones. Before this migration, `quick_check` checks the file and
a `<serial-number>.v1.sqlite` or `.v2.sqlite` copy retains the initial version. A failed migration leaves the original file
in place and memory closed for that connection, with a message; the next connection retries.
An unknown version is set aside (renamed), then memory starts empty, with a message in the interface.

## Integration with existing systems

| Existing system | Retained role | Link to memory |
|----------|---------------|----------------------|
| Event journal (40 entries, in RAM) | session diagnostics | memory receives a **selection** of events (closed list above), not a copy of the journal |
| Faces (`faces/`, OpenCV LBPH) | sole storage for images and model | memory keeps only the label; deleting a face also deletes its memory rows |
| Game progression (`progress.json`) | level and scores | a game's end is an event; progression remains the reference for scores |

## Writing

- Cozmonaute writes **observations** (what the robot perceived) and **deductions** (e.g. "cube 2 is often
  moved while I sleep", with evidence).
- In v1, neither a person nor an assistant writes to memory.
- At step 9, an assistant will be able to **propose** an interpretation: it goes into a `propositions` table, appears
  in the interface, and enters `faits` (nature `interpretation`, source `assistant`) only after explicit
  acceptance. It never influences a safety decision.

## Forgetting

- Events: retained for 30 days; those with importance ≥ 0.7, one year; at most 50,000 rows (the least important and
  oldest are removed first).
- Facts: a fact that expires without confirmation is deleted; a deduction loses its expired evidence and disappears
  when none remains.
- Adjustable durations and limits; forgetting runs at startup, then once a day.

## Deletion

From the interface (Settings), with confirmation:

| Scope | Effect |
|--------|-------|
| Everything | all tables emptied, including states, life and milestones: the next connection replays birth |
| One person | events and facts for that subject; the registered face is deleted or kept according to the displayed choice |
| Before a date | events, facts and milestones created before that date |

Deletion removes rows and the search index, then compacts the file (`VACUUM`). The MCP server sees the
result on its next read.

Before deletion, the session suspends life calculations and invalidates calculations already in progress under the robot
lock; deletion waits for disk outside that lock. Complete deletion also removes life from RAM.
Periodic milestones are calculated from persisted `life()` and `milestones()`: birthdays missed
while offline are caught up at their due dates, after the `oubli_avant` cutoff. Observations remain limited
to the last two minutes. Entries before the deletion cutoff are never reconstructed. An internal record of deleted signatures and the cutoff prevents their reappearance after
reconnection; it contains no memory text. Moods and needs are saved together on
disconnection. Periodic life reads and calculations run outside the robot lock.

## Reading through MCP

A separate MCP server (`cozmonaute-memoire`, stdio transport), read-only:

| Tool | Contents |
|-------|---------|
| `memory_recent(limit=20, type=None)` | latest events (at most 100) |
| `memory_search(query, since=None, limit=20)` | full-text search (SQLite FTS5) over events and facts |
| `memory_facts(sujet)` | facts for a subject |
| `memory_episodes(limit=20)` | episodes deduced from the latest 100 events, with explicit sources and completeness |
| `memory_reflections(limit=20)` | persisted daily reflections, nature `interprétation` (interpretation), with sources |

Every result carries `source`, `nature`, confidence (`confiance` for historical rows, `confidence`
for derived views) and `date`. Derived views also expose `sources` (event identifiers). Person labels (subjects `personne:<label>`) are transmitted only if the
"Share names with the assistant" setting is enabled (disabled by default, `partage.json` file in the memory
directory); otherwise they are replaced by `personne:1`, `personne:2`, stable while the server runs, and a masked
name can neither be searched nor requested. Search uses an FTS5 index built in RAM on every call:
nothing remains on disk after deletion.

## Use by the Companion

Short, synchronous reads made by `RobotSession` and passed to `brain.py` in `Observation`: for example
the last place a cube was seen (relative to the charger), the number of `objet_deplace_hors_vue` events over 7 days, recent
failures. `brain.py` does not read the database.

People (B1, B6): when a person is first recognized during a visit, the session reads the count of
their `visage_vu` events (before writing this visit's event) and their last game (`jeu_fini` for that subject), then keeps them
until the visit ends. A finished Green Light game takes as its subject the person recognized during the visit
(at the beginning or end of the game) when they are alone, and records `personnes_reconnues` (their count) when any are present:
never a first name in `donnees`. Deleting a person therefore also deletes their games. An unknown face leaves only
the visit's subjectless `visage_vu`.

Charger (J3): a successful `retour_chargeur` (return to charger) keeps in `donnees` what preceded it, to measure what "charged" means
on this robot: `charge_precedente_s` (duration of the charger stay before the last exit),
`charge_terminee` (the robot charged then stopped charging during that stay), `charge_longue` (extended stay after a
quick return), `hors_chargeur_s`, `tension_10s_v` and `tension_60s_v` (filtered voltage after exit),
`batterie_faible` (return decided for low battery) and `tension_retour_v`.

## Life: birth, reunion, name

Cases A1, A3 and I3; requirements VIE-01, VIE-02, VIE-10, MEM-07, IHM-03. Code: `RobotSession` reads memory on opening
([`session/life.py`](../../cozmonaute/session/life.py)); `brain.py` receives `first_face`, `reunion_days` and
`reunion_known` in `Observation`.

- **Birth**: a robot whose `vie` table has no birth date is born the first time **Companion
  mode** runs with him. Waking on connection waits for memory to be read, without falling back to an
  ordinary wake if reading is slow. The Companion is always intended to be active after connection,
  except after Stop; "Resume" then authorizes his first awakening. Disconnection during birth interrupts it
  directly, without adding a sleep animation or recording an unfinished birth.
  A uniform random draw chooses one of our four stories (about 19 to 21 s):
  "One eye wakes the other", "The little spark", "He discovers his voice" or "The cautious little explorer".
  They use the procedural face, head, lift and synthesized sounds, never wheels or an original
  clip. The choice remains in RAM after Stop, pickup or reconnection of the same robot; a new attempt
  after a full application restart may choose another story. "Delete everything" cancels the choice and
  allows a new draw at the next birth. No ordinary wake repeats this draw.
  Played to completion, the story writes `vie.naissance_a`, a `naissance` event whose `donnees.sequence` gives
  its identifier (`yeux`, `etincelle`, `voix`, `explorateur`) and a `naissance` milestone; if interrupted, no birth
  is written and it replays next time. The SQLite schema is version 3 (migration of versions 1 and 2). The first face seen afterward
  triggers `first_face` (startle then curious gaze,
  `rea:sursaut`) and the `premier_visage` milestone; while this milestone is missing, the next face triggers it.
- **Reunion**: on opening, `Memoire.last_activity` is the latest date written to memory
  (events, states, milestones), read before any connection writes and before forgetting. If it is more than
  **2 days** old (`RobotSession.REUNION_AFTER`), the first wake is slow (`rea:reveil_lent`), then the first face
  encountered receives marked joy (`reunion`, `rea:joie`), stronger for a recognized person already known to
  memory (`reunion_known`, `rea:joie_forte`, with their first name). An unknown face allows 1.5 s for
  recognition. Then: `retrouvailles` mood (desire to play +0.5, sociability +0.3),
  `retrouvailles` event (days, recognized or not), invitation to play at the next meeting, immediate game if a cube is
  visible. No sad reaction or reproach.
- **Name**: `vie.nom`, at most 24 characters, given from the "Cozmo has just been born" card (shown for 7 days
  after birth while he has no name or no face is registered) or Settings › Memory;
  the interface uses it instead of "Cozmo". Registering a face records `personne_connue` and the `personne` milestone.
- **Rebirth**: "Delete everything" also empties `vie` and `jalons`; birth replays on the **next connection**,
  rather than midway through the current one.

Accepted deviations: birth waits for Companion mode (case A1 says "first connection") so it does not play
while driving; no schema change (the last connection date is deduced from writes, within 60 s
since moods are recorded every minute); the naming invitation appears at birth, without waiting for
the first face; these sequences remain our own even when an original catalog is selected.

## Tests without the robot

Creation, migration and invalid file; permissions 0600; forgetting; every deletion scope (no trace remaining,
including indexes); read-only MCP server (all writes refused); name masking; an interpretation is
never returned as an observation; Companion decision changed by memory (see `continuity-loop.md`).


## Step 9: episodes, recall and reflection

`Memoire.episodic()` lazily computes episodes from **at most the latest 100 events**. The cache
is tied to the robot, deletion generation, evidence identifiers and dates, and UTC day. A truncated
window carries `complete: false` and reduced confidence; it never describes the robot's entire life. Explicitly
deduced or interpreted events are excluded from calculation inputs. Episodes remain disposable views,
without a new table. Visits, games, learning sessions and sleeps follow explicit evidence; no
sleep is deduced from silence or the charger.

Before recording the first observation of a new visit, `RobotSession` calls `recall_person` on the
subject's latest 100 events and passes the result in `Observation.recall` (empty dictionary by default).
The brain remains pure. It suggests the last game **won**, if unlocked, unless it was also lost in the provisional
recent seven-day window. A recent defeat also prevents reuse of the old `last_game` field.
The last visit and recall reasons appear in `brain.reason`. Low calm, rest and safety retain
their priority. Without recall, existing decisions and random draws are preserved. A game without a subject is never
assigned a person by proximity; subjectless cube games therefore remain anonymous for this recall.

A reflection is persisted **once per completed UTC day and per subject**: the first calculation after midnight UTC
summarizes retained evidence from the previous day (earlier days present in the window are caught up).
The current day's view remains transient (`transient: true`) and incorporates subsequent events; it is
never recorded on the first event. The subject is a single person, or `episodes`
for anonymous evidence. Reflections involving multiple people are separated to keep deletion
accurate. The predicate is `reflexion:AAAA-MM-JJ`; SQLite nature is `interpretation`, displayed as
`interprétation`, and the source is `cozmonaute`. The compact fact contains no first name, prose or personal fingerprint;
it keeps evidence identifiers, date, confidence and counters. Text is reconstructed in the interface language only
from this retained evidence. It never enters observations or brain recall.

Calculation is requested by memory reads and a dedicated thread every 60 seconds, outside the robot
lock and safety monitoring loop. Every refresh error is logged; the thread
keeps trying. Status returns only an already masked snapshot detached from internal views, without
SQLite queries or waiting for the memory lock. Deletion, robot change and sharing settings invalidate
this snapshot; a calculation started before invalidation cannot republish it.
Reflection facts where **even one piece of evidence disappears** are deleted in the forgetting or
deletion transaction; they can then be recalculated from remaining events. A deletion generation
prevents an already started calculation from rewriting deleted evidence. Other producers of derived views retain
the `affected_view_facts` contract from `episodes.py`.

Fields starting with `_`, including `_person_binding` (internal check for `as_fact`), are removed recursively
before status, interface or MCP output, even with sharing consent. Personal subjects of episodes and recall
remain internal; every published view passes through `public_view`, with name masking in nested lists, values and texts
if sharing is disabled. Historical people-management screens retain their local selection function
for deletion. MCP applies the same filter to rows and their search index in RAM.
Masking recognizes whole words with Unicode boundaries and `personne:X` subjects as structured
values. Schema fields (source, type, nature, label, dates and identifiers) remain unchanged:
the first name "Rob" therefore does not modify the source `robot`.

## I5: exploratory meeting commands

The `rencontre` status (meeting) is independent of brain state (including rest and disabled Companion).
It contains neither secrets nor personal data: activation, pairing, selected interface,
code to compare during pairing, meeting state, familiarity and error in French. No datagram is sent
and no socket exists before activation. Default interface: `127.0.0.1`, never `0.0.0.0`. Peer address and port
are explicit; for LAN, choose a private IPv4 address separate from the robot network. Session commands:

| Command | Data and effect |
|----------|-----------------|
| `rencontre_interface` | `interface`, optionally `port`, `peer_address`, `peer_port`; selection only, without opening a socket |
| `rencontre_settings` | `enabled: true`, `interface`, `port`, `peer_address`, `peer_port`; opens a specific unicast endpoint and starts new pairing |
| `rencontre_code` | shows the comparison code, available after exchanging commitments and reveals |
| `rencontre_pair` | `code` copied after comparing both screens; human confirmation required on both sides |
| `rencontre_seen` | "I see the other Cozmo" action; releases the Stop latch through explicit human action after re-pairing; declaration valid briefly, no visual detection |
| `rencontre_settings` | `enabled: false`; closes and destroys cryptographic states and intentions |

Both signed declarations and their references must cross for greetings to be exchanged. A counter of
mutual meetings is recorded under a local subject `robot_pair:<empreinte de l’endpoint>` and the predicate
`rencontres`. The saved counter is reread and merged before writing, even after network activation while disconnected.
The endpoint is a reference chosen by the person, **not a persistent authenticated identity**:
reusing this familiarity always requires new human pairing. The familiarity threshold and timeouts
remain provisional. Messages share only the robot pseudonym "Cozmo", his stage and a neutral mood;
no face, first name, episode or reflection is sent to the peer. Authentication does not encrypt LAN traffic.

The `robot_greeting` greeting reuses `rea:bonjour`, goes through existing reactions and `MotionGate`, and starts
no approach. It may play after meeting activation even if the Companion is disabled; rest,
current activity, telemetry and shared protection may refuse it. Stop closes transport and destroys
pairing; network commands alone never release its motor latch. Disconnection, complete deletion or
deletion by period also interrupt the meeting. Restarting networking requires new pairing.

Tests: `test_memoire_riche_session.py`, `test_memoire_mcp.py` and `test_rencontre_session.py`; both sessions are
exercised with simulated datagrams and over UDP loopback (explicitly skipped if the sandbox forbids UDP).
Measurements on two robots, protocol audit and all visual recognition remain open.
