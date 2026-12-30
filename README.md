# Cozmonaute

*Companion for Cozmo.* A local app, in the browser, for playing with the
little Cozmo robot from a computer connected to his Wi-Fi: drive him, let him
live in companion mode, play with his cubes and create sequences.

*A local, browser-based companion app for the Cozmo robot, built on
[PyCozmo](https://github.com/zayfod/pycozmo).*

> Unofficial project, not affiliated with Anki or Digital Dream Labs.
> "Cozmo" is a trademark of its owner. No file from the original application
> is included in this repository.

The screenshots use simulated data, fictional names and an illustrated camera view.

![Cozmonaute: the Companion space, light theme](assets/screenshots/readme-companion.png)

<p align="center">
  <img src="assets/screenshots/readme-phone-light.png" width="260" alt="The Companion page on a phone, light theme">
  &nbsp;&nbsp;
  <img src="assets/screenshots/readme-phone-dark.png" width="260" alt="The Companion page on a phone, dark theme">
</p>

| Studio, dark theme | Games |
|---|---|
| ![Studio: request and suggestion](assets/screenshots/readme-studio.png) | ![Games: choosing a game](assets/screenshots/readme-games.png) |

## What the app does

- **His voice, his words**: in Companion → His journal, turn the emotional
  vocalisations on or off; see his speech level, his available words, the date
  they were first memorised and his last speech or vocalisation. A missing date
  is shown as not recorded. His vocabulary does not prove an
  understanding of language.
- **Studio on demand**: in **Ask**, describe an idea or tap an example,
  then "Suggest steps" prepares a readable plan without commanding Cozmo.
  Check the actions and the limits, then tap "Run" or "Save to
  my creations". "Change my request" lets you start over. Stop stays a
  priority; no camera image is sent to the assistant. With no engine available,
  a sentence says so; Expressions and Creations remain accessible.
- **Expressions and sounds**: in **Expressions**, search for an animation or a
  sound, tap a favourite to play it or "See all" to browse the catalog.
  The favourites are limited to the resources present, with the included expressions
  as a fallback. Speech is requested in a sequence; the volume is in Settings → Voice.
- **Assistant creations**: keep a suggestion to replay it,
  export it as `.json` or delete it after confirmation in the list. Import
  a `.json` file without triggering playback. The old hand-composed
  animations stay on disk, outside this list.

- **Hands and signs**: in Companion → Teach him, see the availability of the models,
  the gesture seen and the last sign.
  Local installation: `uv run python scripts/hand_models.py` (hand models).
  Teach a personal gesture or sign with a first name,
  an explicit consent and 3 to 5 demonstrations with a countdown.
  Signs require an additional self-check. Choose an action
  or "just recognise it", then erase or relearn each model from
  the list. An uncertain recognition asks "Did you sign PLAY?"
  with Yes / No. This personal vocabulary
  does not translate LSF (French Sign Language). No gesture or sign lifts the Stop lock.
- **Colours**: give a colour a free-form name, consent to its memorisation,
  then show the object to the colour camera. The learned vocabulary can be erased
  for each person. Each line shows the associated first name.

- **Home**: Cozmo's eyes, his state in one sentence and the useful action of the
  moment (connect, wake him, resume after Stop, return to charger...).
- **Companion**: always active after connection and wake-up, with no activation button
  or move checkbox. Games, Studio, learning, recording and diagnostics
  pause it; it then resumes on its own, after two seconds of calm in
  manual driving. **Stop** suspends it until **Play** (the Stop button turns into Play, icon only, labelled "Resume" for assistive technology),
  including after an automatic reconnection. Cozmo reacts when he is touched, lifted or turned over,
  detects and recognises faces, explores around the charger and returns to it
  on his own when his battery runs low. On the charger, he comes down from it once charged,
  or when he is called (a tap, a cube handled): right away if he
  charged then stopped charging during this stay, otherwise after at least 2 minutes
  on the charger (he then says he still has to charge); put the charger
  on the floor, the cliff protection being briefly suspended during the bounded descent.
  Before any charger manoeuvre, the protection must be acknowledged and a recent
  telemetry must confirm his posture. The camera turns off during sleep. While awake, an unwatched,
  idle companion [samples the scene in bursts](docs/specs/realtime-channel.md#idle-camera)
  unless you explicitly enable continuous capture or turn the camera off.
  Disabling camera, detection, tracking or search suspends the automatic resumption until each command is re-enabled or a new explicit
  connection. After Stop, disabling and erasing stay available without
  restarting the motors.
  The [supervised protocol](docs/protocols/supervised-companion-charger.md) remains to be run on the robot. He judges his
  battery on a filtered voltage (median over a few seconds), ignores the
  drop due to the wheels just after coming down and, if he has to return for
  a low battery shortly after coming down, charges longer the next
  time ("My battery is still low: I'm recharging"). The journal notes the
  duration of each charge and the voltage 10 s and 60 s after coming down. He
  remembers where he saw each cube (relative to the charger, even after a
  restart), notices when it is moved out of his sight, looks for it
  first where he saw it and, the next time, protests and watches it more
  closely, without ever asserting a position he has not seen.
- **Gaze and calls**: in Explore, "He is looking" shows the target
  (face, movement or cube) and whether the eyes, head or body are following;
  from the Companion home, explicitly activate the microphone to say his current name
  (accents and case ignored), "come" or "shall we play?" in companion mode.
  Listening favours local recognition when it is available. Depending on
  the browser, the transcript may be sent to an external service.
  It stops after one sentence or on request. Calls command no approach by rolling.
  A praise or a shared game may encourage a spontaneous gift:
  lights, sound and a dance on the spot, without pushing a cube.
- **Life and needs**: Companion shows three rings (Rest, Play, Care), a
  mood sentence and the Praise and I cleaned him actions. His journal gathers
  age, stage, birth, rhythm, milestones, words and skills in simple words.
  Teach him opens the face, gesture, sign and colour flows, with their
  consents.
- **Memory and reflection**: His journal presents what we did together,
  the dates, the game results and the inferred feelings. The interpretations
  stay separate from the observations; the current UTC day remains provisional.
  Recent activity shows the last eight distinct messages.
  Settings → Memory and privacy keeps the name, holidays, the voluntary sharing
  of names and the erasure by person, period or in full.
- **Meeting another Cozmo**: Settings › Meeting offers an exploratory
  trial, disabled by default. Choose the precise IPv4 address of the
  local interface, the peer and the ports, then enable pairing. Compare
  the code on both screens, copy it and confirm on both sides. After
  pairing, "I see the other Cozmo" briefly declares the presence of each
  robot; this is not a visual detection. The greeting stays in place and is
  subject to the protections. Stop or disconnection closes the meeting and requires
  a new pairing. Trials on two robots remain to be done.
- **Birth and reunions**: on the first connection with
  a robot (fresh memory), Cozmo is born instead of waking up:
  a story is drawn at random from four: one eye wakes the other,
  a little spark becomes his eyes, he discovers his voice, or he cautiously
  explores his body. Each has its expressions, its head and lift movements
  and its sounds, without ever rolling. Stop, a lift or a disconnection
  interrupts it; he replays the same story as long as the app stays open. The
  first face he sees makes him startle, then he fixes on it with curiosity.
  The interface then offers to give him a name (shown everywhere in place
  of "Cozmo") and to get acquainted by recording his face. After more
  than two days without a connection, he wakes up more slowly, greets the
  first face with marked joy (stronger for someone he
  remembers) and offers to play; never a reproach for the absence.
- **People**: someone whose face is recorded is greeted by
  first name once per visit, his eyes widening with joy, often with
  an invitation to play, to the last game played together if there is one ("Shall we
  play Green Light again, Léa?"); calmer when Cozmo needs quiet.
  An unknown face makes him shy: he keeps his distance and looks at it from
  below, then, after a few calm meetings, trusts it and
  treats it as a friend until it leaves; nothing of this face is recorded and the
  trust is forgotten with the visit. To get acquainted, Cozmo studies the
  face for a few seconds (small head movements), then shows his joy and
  says the first name. With several people, he greets each and mostly follows
  the one he knows best. Companion mode always explains its choice
  ("I know Léa: shall we play?", "I don't know you yet...").
- **Explore**: driving by keyboard or on screen, head, lift, live camera,
  coming down from the charger and returning to the charger.
- **Games**: tap a card to start the preparation and the game. The cubes connect automatically,
  during the companion's pause, then blink for two seconds to show which to use.
  A cube tap never starts a game, even during a spoken invitation. Cube taps
  remain available as ordinary interactions and as inputs to active games.
  Settings → Cubes identifies a silent saved cube. Tap or move it to make it advertise again.
  Two games: *Green Light* (tap on green) and *Memory* (replay the sequence on three cubes). Memory prepares and confirms the three slots
  without a manual diagnostic. Wake me is removed; its pure module and its old
  memories remain readable. An absent cube receives a wake-up instruction that names it; the
  connections resume for 20 seconds at most. **Stop** also cancels the preparation.
  The game replaces the list, then the end screen shows the score, the attempts and **Play again**.
  Colours and diagnostics are in **Settings → Cubes**; difficulty, progress and
  history are in **Settings → Games**. `/#cubes` redirects to `/#jeux` (`jeux` = games).
  The probe of 3 December confirms three simultaneous connections; a full game on the robot
  remains to be validated. The shake thresholds remain provisional. The historical commands remain
  available, and the memories of the old games remain readable. Hide and seek and Color Sequence
  are no longer displayed or offered; the stage limits the companion's suggestions, not explicit launches.
- **What Cozmo notices**: the latest observed changes and his bearings
  after being moved by hand (lost, search in progress or bearings found again).
- **Studio**: suggest steps from a natural-language request, then
  run or save them; browse Expressions and manage Creations. The voice
  (eSpeak NG or Piper) and the volume are set in Settings → Voice.
- Light and dark themes, diagnostics in the settings, usable
  on a phone and installable as an app.

## User guide

A complete guide in English, with reproducible screenshots, accompanies
the app: [getting started](docs/guide/01-getting-started.md), [Companion](docs/guide/02-companion.md),
[games](docs/guide/03-games.md), [Explore](docs/guide/04-explore.md),
[Studio](docs/guide/05-studio.md), [settings and memory](docs/guide/06-settings-and-memory.md),
[safety](docs/guide/07-safety.md), [troubleshooting](docs/guide/08-troubleshooting.md) and
[glossary](docs/guide/09-glossary.md). Start with the [table of contents](docs/guide/README.md).
The images are regenerated with `scripts/guide_screenshots.py`, without a robot.

## Installation

The project is managed with [uv](https://docs.astral.sh/uv/getting-started/installation/),
which also installs the right version of Python (3.12 or later). The PyCozmo fork
is a submodule:

```bash
git clone --recursive https://github.com/ssavrim/cozmonaute.git
cd cozmonaute
uv sync
```

`uv sync` creates the `.venv` environment with the versions locked in
`uv.lock`, those tested with the robot. After updating the submodule
(`git submodule update`), run `uv sync` again.

Note: a plain `uv sync` removes optional extras. If you use Piper, repeat
`--extra piper` on every sync (`uv sync --extra piper`; likewise `--extra mcp` for the
MCP server). Without the extra, a saved Piper choice falls back to eSpeak NG for that run;
the saved choice is kept, so reinstalling the extra restores it.

For Cozmo to speak, there are two engines to choose from:

- **eSpeak NG** (default, lighter): `sudo apt install espeak-ng`.
- **Piper** (optional, natural voice) is not installed by default. Opt in with
  `uv sync --extra piper`. Warning: `piper-tts` is licensed under GPL-3.0-or-later; installing it
  is your choice and its terms apply to your copy. Voice models are downloaded separately
  and carry their own licences. At least one voice must be
  downloaded: **Settings → Voice**, *Download* button (60 to 80 MB per voice, once only; the
  voices are stored in `~/.local/share/cozmonaute/voices`). Three pitch and
  timbre settings are offered: natural, clear, high.

The choice of engine and voice is made in **Settings → Voice** and is remembered.

## Getting started

1. Turn on Cozmo and connect the computer to his Wi-Fi (`Cozmo_XXXXXX`).
   On Linux, set the MTU of this connection to 1500, otherwise the link freezes
   after a few seconds:
   `nmcli con mod <connection> 802-11-wireless.mtu 1500`.
2. Start the console:

   ```bash
   uv run cozmonaute
   ```

3. Open <http://127.0.0.1:8766> and click **Connect Cozmo**.

Free play is decided by one engine, the [original Companion engine](docs/specs/single-engine-companion.md).
There is no selector or experimental freeplay flag.

Useful options:

| Option | Effect |
|---|---|
| `--auto-connect` | Connects as soon as the robot responds, and after a loss of link. |
| `--no-companion-wheels` | Keeps Companion active but disables autonomous driving and exploration across reconnects. Manual driving remains available. Equivalent to `COZMONAUTE_NO_COMPANION_WHEELS=1`. |
| `--companion` | Legacy option, ignored: the companion always starts on its own. |
| `--host 0.0.0.0` | Opens the console to the local network (phone, tablet). The computer itself needs nothing; another device opens once a link carrying the access key, shown in Settings → Information and at startup. The connection is not encrypted: use a network you trust, and never expose it to the Internet. Delete `~/.config/cozmonaute/access-key` and restart to replace the key. The page also uses a WebSocket (`/api/live`) with the same key and an Origin check, and polls the HTTP API if it drops; see the [realtime channel](docs/specs/realtime-channel.md). |
| `--no-access-key` | With `--host`, asks no key: anyone on the network can drive the robot, see its camera, read and erase its memory, and change settings and API keys. |
| `--allow-host NAME` | Adds an accepted host name (repeatable). |
| `--resources [FOLDER]` | Uses the original resources prepared locally (see below). |
| `--port`, `--robot-ip` | Console port (8766) and robot address (172.31.1.1). |

Only one console runs per user: a second launch, even on another port, is refused (exit code 2) and names the
running one. A separate data directory (`XDG_DATA_HOME=/some/dir`) gives an independent console, for example for the
[simulator](docs/simulator.md).

The **Settings** page, reached through the wrench in the header or at `/settings`,
offers Connection, Voice, LLM engine, Memory, Meeting, Information, Games and Cubes. Information gathers
telemetry, firmware, the exportable diagnostics and the display options
(theme). Choose English or French in **Settings → Information → Language**.
English is the source language; the selection is saved locally and also sets the
response language for Studio requests.
The camera widget stays visible, not collapsed, in Companion and Explore.
In Companion, a single centred column presents the 4:3 frame, a sentence and
the His journal and Teach him links. The three need icons are buttons:
Rest describes his state, the controller opens Games, the drop declares the cleaning and
answers "Cleaned" (or "All clean" if he already is). No primary button
for playing; only the states that call for an action offer one.
Without an image, touching his eyes activates the camera; the label allows turning it off
even without a received image. In Explore, the 4:3 frame stays to the left of the controls
on desktop.
Showing the widget does not activate the camera. The settings tabs can be navigated
by keyboard; `/settings#robot` opens the information directly. The links
`/#journal` and `/#teach` open the companion's sub-pages.
The saved address is used for manual and automatic connection;
`--robot-ip` allows overriding it for one launch.

The `Cozmo_…` networks detected by NetworkManager are offered in the Wi-Fi
field. With no saved network, the Cozmo network currently connected is
prefilled; failing that, a single detected network is offered. **Refresh
networks** rereads the system's known list without changing connection or starting
a radio scan. The saved network and any input in progress are preserved.

**Save connection** does not change network. **Connect to Wi-Fi**
explicitly joins the robot's network via NetworkManager (`nmcli`, on Linux),
with the permissions of the account running the console. Disconnect Cozmo before
this change. From a phone, a network change on the computer
may interrupt access to the console. Without NetworkManager, join the Wi-Fi
from the system's network settings.

The connection parameters stay in `~/.config/cozmonaute/connection.json`
(or under `XDG_CONFIG_HOME`), accessible only to the user account. The
password is not sent back to the browser nor passed in process arguments.
Leaving the field empty keeps the password of the same network; changing the network
name requires entering a new one. The Wi-Fi profile specific to Cozmonaute
uses an MTU of 1500 and does not reconnect automatically at the system level.

The hand learnings are personal and require an explicit consent:
only the hand landmarks and their derived model are kept,
in the local SQLite memory on this PC, in Cozmonaute's data
folder, never the video nor the images of these demonstrations. The colours
are local statistics associated with the consented first name, with no image. The "Hands and signs" lists allow
erasing a model or a colour; erasing a person or the whole
memory also deletes their learnings. The models can be erased individually.

The recorded faces and the game progress stay on the computer,
in `~/.local/share/cozmonaute/`. Each robot's memory (what he has lived through,
his moods, his life) is a SQLite file per serial number, in
`~/.local/share/cozmonaute/memoire/` (or under `XDG_DATA_HOME`, or
`COZMO_MEMORY_DIR`), readable only by the user account. Data from older versions
(`~/.local/share/cozmo-console/`) is moved automatically, item by item, the first time
each item is used (do not delete the old folder before the items you need have been
moved); if both the old and the new folder exist, the old one is left
untouched with a log warning and you merge them by hand
(see [settings and memory](docs/guide/06-settings-and-memory.md)). Cozmo notes there
what matters: contacts, lifts, turn-overs, returns to the charger,
visits (a face, then the departure after a minute without a face), games
(with the recognised person who played, where applicable) and cubes taken out of his
sight. Erasing the recorded faces also erases what
his memory knows about these people. In **Settings › Memory**: the latest
memories, the inferred episodes and the reflections explicitly marked as
interpretations, his name, his life journal (birth, first face, people
met), the sharing of names with an assistant, and the erasure of a
person, of what precedes a date or of everything (Cozmo is then reborn at the
next connection).

The network meeting is voluntary, with no automatic discovery and no listening
on all interfaces: only the chosen interface and peer are used.
The two computers must have a local network between them in addition to
their link to their own robot (see [multi-robots](docs/feasibility/multi-robots.md)).
They exchange only pairing messages, presence (generic alias
"Cozmo", stage, neutral mood), declared visibility and greeting: no
first name, custom name, face, image or personal memory. A familiarity
counter associated with the peer's local fingerprint stays on this computer and
is erased with the memory. The pairing expires; the codes must be compared
again after Stop, disconnection or restart of the network.

## Memory and assistant

An MCP-compatible assistant (Claude Code, Claude Desktop...) can **read**
Cozmo's memory, never write it: the `cozmonaute-memory` server (`memoire` = memory) opens the
file read-only, does not connect to the robot and does not listen on the network
(standard input and output). Tools: `memory_robots`, `memory_recent`,
`memory_search` (full-text search, accents ignored), `memory_facts`,
`memory_episodes` and `memory_reflections`. The episodes are deductions;
the daily reflections are always interpretations, with their sources.
Each result gives its source, its nature (observation, deduction,
interpretation), its confidence and its date. People appear there as `personne:1`,
`personne:2`... (`personne` = person): their names are passed on only if "Share names with
the assistant" is ticked in Settings › Memory.

```bash
claude mcp add cozmonaute-memory -- uv run --directory "$PWD" --extra mcp cozmonaute-memory
```

## Natural-language sequences

In **Studio → Ask**, write a request or tap an example.
Example: *Move forward, turn left, look for a face and say "Hi, how are you?"*.
**Suggest steps** analyses the text and validates the suggestion without running it.
**Run** then sends the verified steps to Cozmo. The steps and the progress are shown in the Studio. The movements
stay short and slow; angles and distances are not guaranteed.

The request field appears when an engine is available; otherwise a sentence
states its absence. Expressions and Creations remain usable. Open
**Settings → LLM engine** to choose:

- **Claude** or **Codex**: their command must be installed in the `PATH` of
  the computer running Cozmonaute, with working authentication.
  The CLIs run in a temporary folder, with no command tools enabled.
  Installed on this computer does not mean the model works offline.
- **LLM API**: choose the OpenAI-compatible or Anthropic protocol, the base
  address (with `/v1` if needed), the model and optionally a key. Local
  example: `http://localhost:1234/v1` or `http://localhost:11434/v1`; remote API:
  `https://api.openai.com/v1` or `https://api.anthropic.com/v1`.
  The protocols follow the official references
  [Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)
  and [Messages](https://platform.claude.com/docs/en/api/messages/create).
- **Automatic**: Claude, then Codex, then the configured API, depending on availability.

CLI detection checks their installation; an authentication or connection
error appears at run time. No key or model is
provided by Cozmonaute. The settings are kept in
`~/.config/cozmonaute/llm.json` (or under `XDG_CONFIG_HOME`), with permissions
restricted to the user account. The API key is never sent back to the browser.

The LLM receives the text and the available capabilities, without camera images.
The server runs only recognised JSON steps, within the limit of 128 steps
and 60 seconds. The face search activates local detection; if no
face is found before its timeout, the rest is interrupted. Speech uses
the engine and voice chosen in the settings (eSpeak NG or Piper). **Stop**
also cancels an analysis in progress: a late reply does not start a sequence.
The assistant chooses the cubes according to the request: `cube` and `wait_tap` accept
an optional `cube` field, an integer 1, 2 or 3. Without a number, a connected cube is
used. At launch, the application connects the cubes needed in the slots
and makes them blink. If a cube is missing, it says which to wake; shake it,
then tap Run or Play again. No cube selector is needed.
The companion pauses during the sequence and resumes on its own afterwards.

## Creations (experimental)

**Studio → Creations** lists only the sequences saved from
the assistant or imported in the same format. Each card gives the name, the number
of steps and the date, with **Play**, **Export** (`.json`) and **Delete**
(confirmation in the card). **Import a .json file** validates without running anything.

The parser is exactly that of the suggestions: `cozmo-rea.program` format,
version 1, known operations and fields only, 128 steps after repetition,
60 seconds, file of 64 KiB at most. The cubes follow the same rules on
import. The atomic storage accepts 100 creations at most, with unique names
(80 characters at most) and file identifiers independent of the titles.
Folder: `~/.local/share/cozmonaute/creations/studio/`, under `XDG_DATA_HOME`
or `COZMO_CREATIONS` if these paths are customised. The old recipes
stay in `sounds/` and `animations/`, without appearing in the new list.

Studio API: `GET /api/studio/creations`, `POST /api/studio/creations/save`
with `{ "program": … }`, `/import` with `{ "json": "contents of the file" }`,
`/play` and `/delete` with `{ "id": "identifier" }`;
`GET /api/studio/creations/<id>.json` exports the sequence.
Playback goes through `program_start`, the shared movement protection and Stop.

The composition modules and their historical API remain available for
the old recipes, with no editor in the interface:

With a local catalog selected (see below), you can write your own
sounds and animations as JSON recipes. A recipe never copies your
resources: it designates them by name or identifier, and the sound is
recomposed at each playback.

Historical composition routes (outside the interface): `POST /api/creations/preview`, `/load`, `/save` and
`/play` forward the `creation_*` commands and return their result.
Preview and save expect `{ "document": … }`, loading
`{ "kind": "animation", "name": "mon_salut" }`. The bodies are limited to
256 KiB, like the creation documents. `POST /api/creations/sound` returns
a WAV generated from `emotion`, `intensity` and `pitch_hz`; the values are
validated and bounded by the same timeline parser.

Storage folder: `~/.local/share/cozmonaute/creations` (`sounds/` and
`animations/`), changeable with `COZMO_CREATIONS`. Names are in lowercase,
digits and underscores (40 characters at most).

The JSON stays the source you edit. Each animation is also compiled into a
FlatBuffers clip, the format of the original `.bin` animation files, made of
PyCozmo's keyframe classes, and plays from it exactly like an original clip
(PyCozmo renders the tracks and mixes the sound), through the same motion
protection. Next to `animations/<name>.json` are `<name>.bin` (the clip),
`<name>.bin.json` (which compiler made it from which JSON, and what its own
sound ids are) and one `<name>.<id>.wav` per synthesized voice or console
signal. Sound creations and media of your resources are only named in the clip
and resolved at each playback: your resources are never copied. The clip is
written atomically on save, and compiled again on first use when it is missing,
damaged, older than its JSON or made by an earlier compiler, so existing
creations need nothing. The stored sounds of one animation are limited to
60 seconds. Details: [the animation spec](docs/specs/animations-sounds.md#creations-as-flatbuffers-clips).

A sound: variants drawn at random according to their weight (a medium or a
sound event, volume from 0 to 1).

```json
{"version": 1, "kind": "sound", "name": "salut", "label": "Salut",
 "variants": [{"media": "123456", "weight": 2, "volume": 0.8},
              {"event": "Play__Robot_Vo__Greeting", "weight": 1}]}
```

An animation: tracks cut and offset from an existing animation
(`face`, `head`, `lift`, `lights`, `audio`, `wheels`, `events`), hand-written
keyframes (head, lift, lights) and sounds placed in time.

```json
{"version": 1, "kind": "animation", "name": "bonjour_long", "label": "Bonjour long",
 "parts": [{"clip": "anim_greeting_happy_01", "tracks": ["face", "head"], "from_ms": 0, "to_ms": 1500},
           {"keyframes": [{"track": "lights", "at_ms": 0, "duration_ms": 300, "color": [0, 255, 0]}]},
           {"sound": "salut", "at_ms": 200, "volume": 1}]}
```

The API: `GET /api/creations` lists the recipes, `POST /api/creations`
saves a valid recipe, `POST /api/creations/delete` (`kind`, `name`) deletes
it. They are played with the usual `animation` (`name`) and
`voice` (`id`) commands, identifier `mine:<name>`.

Exports: `GET /api/creations/animation/<name>.bin` (the stored FlatBuffers
clip: `uv run pycozmo_anim info <name>.bin` reads it), `/api/creations/animation/<name>.zip`
(the clip, a WAV of each of its own sounds, `sounds.json` mapping their ids from
2^40 to the files, and a README that shows how PyCozmo plays the clip, without these sounds), `/api/creations/animation/<name>.wav`
(mixed soundtrack) and `/api/creations/sound/<name>.wav`.

## Catalog of own sequences

The animations, the four birth variants and the sound signals are
described in [`cozmonaute/resources/sequences/`](cozmonaute/resources/sequences/README.md).
An index loads the JSON files; each sequence has timestamped tracks
for the face, head, lift, lights and sound, modelled on
the Anki `.bin` clips. Adding or modifying a choreography is done in these
resources, without writing a Python function. They ship with the application
and work without the original resources.

## Safety

- The **Stop** button (at the top, or the round red one on a phone) stops all
  motors. The wheels also stop on their own after 600 ms without a command.
- Cozmo has no general obstacle detection: use him on the floor, in a
  clear space, away from edges and under supervision, especially in companion mode
  and during the return to the charger.
- Connecting initialises the robot and may recalibrate his head and lift.

## Original resources (optional)

Cozmonaute works with its own expressions, lights and sounds. To add original
animations, open **Settings → Information → Original Anki resources**. Select
the APK and `main.1204.com.anki.cozmo.obb` from your own copy of the Cozmo
3.4.0 Android application, then choose **Install resources**. Use the computer
running the console or a trusted network. The upload goes to that computer
over the console's unencrypted HTTP connection.

Cozmonaute never downloads or distributes these files. Only use files you
have the right to use and keep the extracted assets private. See [NOTICE](NOTICE).
Cozmonaute extracts data without running the application. By default it checks
the version, the presence of Anki's certificate and both reference SHA-256
hashes. The unverified option relaxes all three checks. Leave it off unless
you trust the files and understand the risk of malformed or incompatible data.

The upload limits are 256 MiB for the APK and 768 MiB for the OBB. Allow
several GiB of free disk space for staging. On success the catalog updates
immediately and loads again at startup. **Remove resources** deletes the
web installation after confirmation.

There is one resource location, shared with PyCozmo: Settings installs into
PyCozmo's resource directory, `$PYCOZMO_DIR/assets` (usually `~/.pycozmo/assets`).
PyCozmo's own tools use the same files, and resources prepared there with
`uv run cozmonaute-resources prepare` are used by Cozmonaute too. Settings shows
them but neither replaces nor deletes them: manage them with `cozmonaute-resources`.
An explicit `--resources` or `COZMO_RESOURCES` selects another directory instead.
Use a dedicated empty directory. Settings refuses to replace or delete a
manual catalog. It only replaces or deletes a directory it installed itself
(it leaves a `.cozmonaute-web-install` marker there). Replacing or removing such
an installation deletes the entire directory, including any files added by hand.

Earlier versions installed into `$XDG_DATA_HOME/cozmonaute/resources` (usually
`~/.local/share/cozmonaute/resources`). At startup, such an installation moves
once into PyCozmo's directory, with a single rename, when that directory is empty
or missing. Nothing is copied or deleted. If the rename fails (another disk, no
permission), Cozmonaute keeps using the old location and Settings says so. If
PyCozmo's directory already holds resources, those are used, and Settings
reports the old installation, which you can then delete.

Original animations play their sound: Cozmonaute renders it from the Wwise sound
banks of the resources (sound events, random and sequence containers, volume,
pitch, filters, loops; see [the contract](docs/specs/pycozmo/animation-audio.md)). The
sound list (voices) and the sounds of creations are the media that
`SoundbanksInfo.xml` names, read from the sound banks by PyCozmo too (a `.wem`
file, or a media embedded in a bank). PyCozmo decodes the sounds; most
of them need the Wwise Vorbis codebooks (74 KB from the ww2ogg project, checked
by hash), which installing resources downloads once into `$PYCOZMO_DIR/wwise`.
Until they are present, the catalog shows original animations without sound.
If the computer was offline then, or with a manual catalog, run
`uv run cozmonaute-resources download` once with Internet access.

### Getting the files from your Android device

You need version **3.4.0** of the Cozmo app installed on your own Android
phone or tablet. This guide does not link to any download. You copy two
files from your device to your computer, then select them in Settings.

Some other Cozmo projects make this a one-command download from a third-party
archive. That is simpler, but it redistributes Anki's files, so Cozmonaute
does not do it. Copying from your own device takes a few minutes once, and
keeps the files yours.

**Step 1: prepare the computer.** Install `adb`, Google's free tool for
talking to an Android device. Download the Android SDK Platform-Tools from
developer.android.com, unzip them, and open a terminal in the
`platform-tools` folder, so `adb` is found. On Linux your package manager
may provide it instead.

**Step 2: prepare the device.** In its Settings, search for **Build
number** and tap it seven times to unlock Developer options. Then search
for **Developer options** and turn on **USB debugging**. Menu names vary by
brand, the Settings search finds them everywhere.

**Step 3: copy both files.** Connect the device with a USB cable that
carries data, unlock it, and run in the terminal:

```sh
adb shell pm path com.anki.cozmo
```

Accept the "Allow USB debugging?" prompt on the device when it appears, then
run the command again if needed. It prints a line such as
`package:/data/app/~~abc==/com.anki.cozmo-xyz==/base.apk`. Copy the path
without `package:` and run, with your own path exactly as printed:

```sh
adb pull /data/app/~~abc==/com.anki.cozmo-xyz==/base.apk cozmo.apk
adb pull /sdcard/Android/obb/com.anki.cozmo/main.1204.com.anki.cozmo.obb
```

You now have both files. Turn USB debugging off again when you are done.

**Step 4: install in Cozmonaute.** Open **Settings → Information → Original
Anki resources**, choose `cozmo.apk` and `main.1204.com.anki.cozmo.obb`,
then select **Install resources**. The checks and limits are described
above.

**Good to know**

- On Windows and Linux, the OBB can also be copied by USB file transfer:
  Internal storage, then `Android/obb/com.anki.cozmo/`. On macOS and on
  recent Android versions that folder often looks empty or locked, the
  `adb pull` above always works.
- Android 11 and later stops most file-manager apps on the device from
  opening `Android/obb`. That is normal, use the computer.
- If `pm path` prints several lines (`split_config...apk` besides
  `base.apk`), pull only `base.apk`. The installer expects the plain Cozmo
  3.4.0 package and rejects anything else.
- If `adb` says `no devices` or `unauthorized`, check that the cable
  carries data, the device is unlocked, and the debugging prompt was
  accepted.

### Manual catalog

Use `--resources FOLDER` or `COZMO_RESOURCES` for an existing local catalog.
Bare `--resources` selects the project's ignored `resources/` directory.
Both the PyCozmo layout (`cozmo_resources/`) and the following layout work.

- `obb/assets/cozmo_resources/…`: the contents extracted from the OBB (animations, animation
  groups, sound banks, `SoundbanksInfo.xml` and WEM files under `sound/`). PyCozmo loads the clips
  and groups, renders the sound of the animations from the sound banks and lists the sounds of
  `SoundbanksInfo.xml` for the sound list and creations. An `audio-index.csv` from earlier
  versions is no longer read: creations keep working, since they name the same Wwise media ids;
- `cozmo_resources/config/engine/vision/markers.npz` (under `obb/assets/` in this layout): the
  marker library (charger and cube symbols) that `cozmonaute-resources prepare` and Settings
  extract from the APK. Marker detection (charger search, docking, cube sightings) and the
  cube symbols of the interface use it; without it in the catalog, the library of PyCozmo's
  resource directory is used. The former `marker-catalog-local.json` is no longer read: it
  held the same symbols. To get a library for a manual catalog, run
  `uv run cozmonaute-resources prepare` with your APK and OBB once;
- and the Wwise Vorbis codebooks that PyCozmo needs to decode most sounds:
  run `uv run cozmonaute-resources download` once.

## Development

Tests:

```bash
uv run python -m unittest discover -s tests              # all Python tests
uv run python -m unittest discover -s tests/unit -t tests   # unit tests only, in seconds
uv run pytest tests/pycozmo_ext                          # additions to PyCozmo
node tests/test_interface.js
npm run check:js
```

Python tests are split into `tests/unit` (one module in memory), `tests/integration` (a real
session with a fake robot, threads, HTTP, databases) and `tests/system` (end to end against the
simulated robot over UDP); shared fakes are in `tests/support`. See `AGENTS.md`.

To add a dependency: `uv add <package>` (updates `pyproject.toml` and `uv.lock`).

The interface uses Tailwind CSS and daisyUI, compiled into
`cozmonaute/static/style.css` (no CDN). After a change to
`frontend/styles.css` or to the classes in `cozmonaute/static/`:

```bash
npm ci --ignore-scripts
npm run build:css
```

The interface scripts are written in TypeScript in `frontend/ts/` (API types
in `frontend/ts/globals.d.ts`) and compiled into `cozmonaute/static/*.js`,
shipped with the application like the CSS: Python and the browser need
no Node tooling. Do not edit the `.js` files of `cozmonaute/static/` by hand.
After a change to `frontend/ts/`:

```bash
npm ci --ignore-scripts
npm run build:js     # checks the types, then regenerates cozmonaute/static/*.js
npm run check:js     # fails if the shipped .js no longer match the sources
```

The README screenshots are regenerated with a simulated robot, without a robot or camera:
`uv run --with playwright python scripts/screenshots.py`.
The demonstration covers the illustrated live view (drawn scene of the mock-up), the paused
eyes, the cleaning, Stop and widths from 320 px to 1440 px. The server uses
port 41000 (changeable with `COZMO_SCREENSHOT_PORT`); the memory screenshots wait for the data to be actually loaded.

The visual charter and the interface rules are in [DESIGN.md](DESIGN.md).

## Licence

Cozmonaute is released under the [MIT licence](LICENSE); see also the
[NOTICE](NOTICE) file. Third-party components keep their own licences,
including those listed in [`third_party/`](third_party). The bundled fonts use
the SIL Open Font License 1.1 ([Inter](cozmonaute/static/fonts/OFL-Inter.txt),
[Nunito](cozmonaute/static/fonts/OFL-Nunito.txt)). See the
[font provenance and checksums](cozmonaute/static/fonts/README.md).

Animations, sounds and other robot resources originating from Anki / Digital Dream Labs
are not covered by the MIT licence. Any rights in them belong to their respective rights holders,
and this project does not grant, and cannot grant, any right to
redistribute them.
