# Cubes and games: session integration

Implementation of 28 November 2026. The `jeux`, `gestes_cube` and `monde` modules are pure; `RobotSession` owns
the clocks, memory, radio subscriptions and physical commands. These module names mean games, cube gestures and world. The probe of 3 December 2026 confirms three simultaneous connections; full game validation on the robot remains to be done.

## Commands

Decision of 4 December 2026: only Green Light and Memory are offered. Wake Me
is refused by `game_play`, `game_start` and its old launch alias. Its pure
module and memories remain readable. Passages below describing its former
measurements are historical; Companion reactions to shaking remain available.
After preparation, a game or diagnostics, the Companion resumes automatically.
The old `companion` command remains accepted: `enabled:false` is ignored;
`enabled:true` may wake the robot, without ever releasing Stop.


| Command | Data | Effect |
|---|---|---|
| `cube_color` or `cube_lights` | `object_id`, `color` | Persistent choice (`red`, `green`, `blue`, `white`, `off`), brief joyful gaze |
| `cubes_diagnostic` | `{}` | Explicit request to connect all three cubes simultaneously; pauses the Companion |
| `game_play` | `name`, optional `level` for Green Light | Prepares connections, identifies cubes by blinking, then starts the game |
| `game_start` | `object_id`, `game` | `cache_cache`, `suite_couleurs`; `memoire_cubes` reserves all three cubes, without `object_id`; without `game`, existing Green Light |
| `game_stop` | `{}` | Cancellation without score, cleanup of searches and lights |
| `game_ready` | `{}` | Confirmation that the cube is hidden; also waits for the countdown to finish |
| `game_color` | `color` | Explicit choice during the Color Sequence response phase |
| `stop` | `{}` | Priority over all modes, cancellation of actions still being prepared |

The `<nom_du_jeu>_start` and `<nom_du_jeu>_stop` aliases are available (`nom_du_jeu` means game name). Only one game uses the `game` controller.
The `game.name` status gives its name and the rest of the dictionary comes from the state machine. Green Light keeps its
existing levels, progression and recording. New games retain name, score, rounds and level:
`jeu_fini` (game finished) requires a person seen or recognized during the game and at least one game input (confirmation, choice,
accepted tap, hiding movement or shake). Without presence or input, the result is `jeu_solo`, which
does not count toward growth. A sole recognized person is the subject; multiple people are counted without names.
Cancellation does not count as a finished game. Moods and needs receive the result only once.

Explicit commands are available at every stage. For spontaneous invitations, this version's conservative
choice is: Green Light according to its unlock status and Memory at the
adult stage. A person present, a low Play need and a delay between invitations are required. An invitation
naming a playable game, including a greeting proposing a replay, opens a 30-second window to
start preparation by tapping a connected cube. If preparation is refused, the journal shows the
reason and another tap can retry until the original deadline.

## Play with one gesture — feedback from 3 December 2026

The Games page shows two cards; touching a card starts preparation.
The game replaces the list: cubes used, large signal, score, short rules and
"Stop game". The end screen shows score, dots for each trial, best
time and record for Green Light, then "Play again" and "Change game".
No cube choice is requested. Difficulty and progression are in Settings → Games,
colors and diagnostics in Settings → Cubes.

`POST /api/command/game_play {"name":"memoire_cubes"}` is enough; the other two names
are `feu_vert` and `reveille_moi`. Hide-and-seek and Color Sequence are refused by `game_play`
and appear neither in the interface nor in invitations, even those based on a memory.
Modules, historical commands and old episodes and reflections remain compatible. The Companion is paused,
whether previously active or not. A one-cube game keeps an existing connection, otherwise chooses
a detected identity (preferring a registered one) and requests its connection by slot. Memory
keeps present cubes, connects missing types one by one and requires all three reports
simultaneously in `0..2`, with three distinct identities and three distinct types. No prior manual
diagnostics are necessary. Radio detection alone is never sufficient.

`game.preparation` exposes `name`, `state` and `message`. States are `searching`,
`connecting`, `blinking`, `ready`, `failed`. Search lasts at most 20 seconds;
each request waits at most four seconds, releases its pending reservation and may then
retry. New radio announcements are taken into account during this period.
The message names the missing cube: "Shake cube 2 to wake it up."
On expiry, it suggests touching Try again; no resumption follows without a new request.

Chosen cubes blink for two seconds (240 ms on / 240 ms off,
white if their color was off), before any game action. Captured colors
are restored before starting and on stopping, only if the physical identity matches.
Repeated connection reports do not interrupt blinking. Losing a cube during
blinking returns to search within the remaining budget. Link loss, telemetry loss or an
incompatible state interrupts preparation. Stop and `game_stop` immediately cancel
preparation, restore lights and release pending slots. A late report
cannot start the game; internal startup never releases the Stop latch.

Historical commands
`game_start`, aliases, `game_ready`, `game_color` and `/api/games/*` remain available.
`game_start` keeps its manual contract, including explicit prior diagnostics for Memory.

## Radio slots

Packet `0x05` is `SetPropSlot(factory_id: uint32, slot: uint8)`, despite its `ObjectConnect`
name and boolean field in PyCozmo. Cozmonaute uses a local subclass, with the factory identity
in four little-endian bytes followed by a one-byte slot. `connect_cube` sends the identity
and slot `0..2`; `free_slot` sends `factory_id = 0` in that slot.
The old false boolean connected in `0` and must never be used to disconnect.

`ObjectConnectionState.object_id` identifies the slot; `factory_id` retains the physical identity.
The allocator also reserves pending requests, keeps a preferred slot per identity and
limits connections to one cube per type by default. A slot still reported connected cannot be reassigned.
The Companion keeps his single connection, initially in `1` as before. A manual
change releases the current cube and waits for disconnection before the new request.

## Memory and three-cube diagnostics

The `cubes_multi` status contains `confirmed`, `connected_count`, `diagnostic_running`, `last_result`,
`reports` and `cubes` (three entries ordered by `number`, with `available`, `connected`, `state`,
`object_id` and `factory_id`). `available` means recently detected or connected; only `connected`
authorizes use in a game. Radio detection alone does not prove a connection.

`cubes_diagnostic` tries at most three identities, one per cube type, preferring registered
identities. Already connected cubes are retained. A request waits for its connection report or
four seconds before the next attempt; no reconnection loop follows a failure. Robot reports and
replacement of an `object_id` by another `factory_id` are retained in the
`cubes.multi` journal and bounded status reports. Companion mode never starts these diagnostics
and retains the one-cube precaution. Stop and link loss cancel remaining attempts.

Confirmation requires three slots, three distinct `factory_id` values and all three cube types simultaneously.
Loss or replacement revokes confirmation, even after a game; `game_play`
rebuilds it automatically on the next request. Confirmation is not retained after robot reconnection. An old `game_start` request for Memory
without all three connections refuses in French, naming missing cubes; without confirmation, it
invites the user to run diagnostics. The `game_play` path prepares these connections itself.

`game.name = memoire_cubes` exposes `sequence` (physical identities), `sequence_length`, `current_step`
(zero-based index), `input_index`, `input_deadline`, `max_length`, `total_rounds` and `cubes`
(identity, slot, number, connection, color, `showing`, `waiting` or `idle` state). The sequence starts with one
cube and grows to 3, 5 or 8 elements depending on stage. Light durations are respectively
1.2 s, 0.9 s and 0.65 s, separated by lights off; a delayed loop skips no visible command.
Each correct tap allows 16, 18 or 20 seconds for the next. An error or timeout
ends the game after encouragement, retaining points from previous rounds.
Tap retransmissions are filtered by the radio counter; two distinct taps on the same cube
may answer two consecutive elements. All three slots are reserved and each input is
associated with the physical identity captured at startup. Loss or replacement interrupts the game;
colors of cubes still present are restored, without applying an old color to a new cube.

These behaviors are available on the robot after automatic preparation or confirmed diagnostics and in the simulator
with three slots by default. They are covered by `test_cube_slots`,
`test_jeu_memoire_cubes`, `test_cubes_session`, `test_jeux_session` and `test_simulateur_cubes3`.
Memory UDP scenarios use `127.0.0.78:41002` and are skipped if sockets are forbidden.
The probe of 3 December confirmed three connections without replacement in `0`, `1`, `2` and release
using a zero identity. Previous replacements under `object_id=1` came from the boolean sent by PyCozmo.
Full validation of this integration and a game on the robot remains to be performed.

## Discovery and color

`premier_cube` (first cube), subject `cube1` to `cube3`, distinguishes types rather than temporary connection identifiers.
Robot memory is loaded before the first-discovery decision. Curiosity may be followed by
inspection of the visible cube, with existing motion protection. Without wheel permission, gaze is sufficient.
The joyful gaze associated with choosing a color waits until Cozmo is awake;
a choice made during sleep is retained without animation. Temporary game lights change neither
the remembered choice nor the slot color; ending and cancellation restore that color.

The `couleur` fact (color) on the same subject, of nature `observation`, source `personne` (person), retains an explicit choice per robot.
Temporary game lights never replace this fact. On connection the choice takes precedence over the slot color;
without an explicit choice, historical slot behavior remains active.

## Gestures and measurements

When recognition is needed, the connected cube supplies its `ObjectAccel` stream, along with tap, movement,
stop and face-change messages. Messages from another connection are ignored; changing cubes in a slot clears
that slot's inertial history. The Companion
requests the stream again after it stops if needed. The stream is active only for an awake Companion or the cube
in the current game. The loop reassesses the need for recognition after every activity.

By default, only `tape` (tap) and `secoue` (shake) are active. `secoue` uses the **provisional** constants
`PROVISIONAL_SHAKE_ENERGY_FACTOR = 1.25` and `PROVISIONAL_SHAKE_EXTRA_ALTERNATIONS = 1`: dynamic RMS
above 0.625 g and at least five alternations beyond ±0.2 g in a 0.5 s window,
over at least 0.18 s of active points. Alternations are centered on the median to exclude the stationary
tail after an impact; the window mean removes gravity to recognize a shake even if the stream
starts with the cube in hand. Other inertial gestures retain their confirmed initial rest requirement; this is not a
measured capability. `ObjectMoved` alone is not enough to wake Cozmo. The strength passed to the game is 1: no physical intensity is claimed as measured.

For other gestures, set `COZMONAUTE_CUBE_THRESHOLDS=/chemin/rapport.json` before startup. The file is the
external threshold validation report, with `parametres` (parameters) and `classifieurs` (classifiers); only `retenu` (accepted) verdicts from the relevant
classifier enable the corresponding gesture. A missing, unreadable, bare-parameters or malformed file produces an event in French and falls back to
default values; it does not block startup. Mark `retenu` only after the measurement protocol.

Inputs from a game's cube go only to methods supported by that game: no concurrent startle or handling
reaction. A tap during Hide-and-seek is ignored. A processing exception cancels the game
with a reason in French without interrupting the packet handler.
Startle outside a game uses the existing `cube_manipule` mood event (cube handled: slightly reduced calm, increased
desire to play), never `touche` (touched): no false memory of contact on the robot. Movement reactions wait
`CUBE_SHAKE_GRACE_S = 0.8 s`, **provisional**, to allow alternations in the raw stream to arrive; a shake
cancels this wait and may interrupt an ordinary cube search. Out-of-view movement remains handled
by E4 (`cube`, `cube_again`, search), without a concurrent `notice` for the same movement. Other gestures
remain subject to the validated report, including
a turnover reaction; raw rest and face facts remain visible independently.

## Safety and limits

Hide-and-seek uses the camera to win, never radio to claim a find. Baby stage, charger or disabled
wheels: gaze only. At other stages, search toward the last valid location, then in-place turns
with `_turn_safe`, pickup checks, fresh telemetry and a motor lease. No linear search
movement. If turning becomes impossible near an edge, Hide-and-seek searches with gaze and says so.
Cube loss, link loss, low battery, an edge detected by sensors or Stop cancels the game.

Game reactions use the existing reaction path, with face and sound only; sleep is acted out,
without changing the robot's power cycle. A reaction in preparation checks the game's generation and phase
again before playing. Result signals replace former sleep or search commands.
Stop, disconnection and
cycle transition apply cleanup only: stopped motors, restored light, one silent image
to reopen eyes if necessary; no new reaction thread or reset clip.

Tests: `test_cubes_session`, `test_jeux_session`, `test_brain` and UDP scenarios in `test_jeux_session` (a start and
an end per game, a shake causing a startle). UDP scenarios use `127.0.0.76:41001`; they are skipped
if the sandbox forbids sockets. The Hide-and-seek scenario requires radio movement and stop to affect its
state, then a synthetic camera success
through the session. Color Sequence requires a radio tap to increase the score. The UDP shake includes
`ObjectMoved` notifications to cover the real signal order, without requiring a local camera library.

The `premier_cube` milestone is unique per robot, without a subject; the cube appears in its text. The `decouvert` fact (discovered)
separately retains discovery of each type. Memory closed: discovery waits for it to open before
being remembered and played. A shake preserves the timestamp of a real recent tap.

### Historical: shaking Cozmo in Wake Me (removed game)

The pure `ReveilleMoiGame.robot_shaken(now)` input wakes him just like `gesture(..., 'secoue', now)`.
The session passes only a body IMU detection, never the simple "picked up" flag or a tap.
Carrying remains allowed for this already started game, even if cliff sensors see the floor far below;
falling, an edge when Cozmo is set down, disconnection and Stop remain reasons to stop.
Waking through body shaking uses a prepared clip with eyes, vocalization, head and lift, without wheels, under
the [bounded shared protection exception](motion-protection.md#bounded-exception-for-shaking-4-december-2026). The result delay
is `WAKE_DELAY_SECONDS = 0.25 s` with the neutral strength used by the session. Waking through a cube
retains eyes and vocalization, without a motor track.

The pure `cozmonaute/secousses.py` detector follows gravity during calm and computes a vector RMS
(acceleration minus gravity) and a peak gyro magnitude over 0.5 s. **Provisional** thresholds are 5,000 mm/s²
and 2 rad/s, exceeded for three consecutive samples. The refractory period is 1.5 s; the latch
releases after a 0.5 s calm window (RMS < 1,900 mm/s² and gyro peak < 0.72 rad/s), or at the confirmed end
of the episode even if calm remains imperfect. A gap longer
than 0.25 s, an invalid sample or self-motion clears the window. Being held alone does not inhibit it.
These exclusions preserve the refractory period and latch. An episode remains active until 1.5 s of observed
calm; shorter pauses do not create new onsets. Without new strong energy for
2.5 s, tracking also ends, even if noise prevents calm recognition.
Self-motion means commands accepted by shared protection, including animations with
head, lift or body, with 0.25 s of settling after movement (provisional). A one-off
head or lift command reserves at most 1.5 s before this settling (provisional).
Bounded shaking clips and interruptible head/lift expressions without wheels are an
exception to self-motion exclusion: the IMU remains observed to avoid hiding real continuous shaking. Continuation requires RMS > 6,000 mm/s²
and gyro peak > 2 rad/s (**provisional**, above the tested synthetic self-noise). Renewal additionally requires a sample less than 0.25 s old with relative acceleration
above 6,000 mm/s² and gyro magnitude above 2 rad/s. Calm and the age of this evidence remain observed
during these clips; an episode still protected does not mean the person is still shaking. Raw wheel speeds and motor flags
are not enough to exclude samples.

The pure brain decides a shaking story shared between hand and surface:

1. Startle at onset, then dizziness and annoyance no more often than every 1.5 s,
   with at most six renewals. Only recent strong IMU evidence permits these restarts.
2. After 0.45 s without this evidence, a brief dazed look replaces escalation, only once in the hand.
   A pause followed by resumption retains escalation within the same episode.
3. Set-down requires 0.35 s without the "picked up" flag and the IMU end of the episode: an intermittent
   flag during a violent gesture is insufficient. Within 6 s after the pause, it produces
   a single aftereffect. A set-down begun within this window remains eligible if stability
   or the IMU end is confirmed only after expiry; the story keeps priority while waiting.
   Without set-down within this window, Cozmo regains his senses in the hand.
4. Brief, light gesture: silent blink and relief. Otherwise: swaying head, mismatched eyes,
   small wordless grunt, then a gesture to pull himself together. Dizziness lasts 1.5 s or 3 s;
   the strong case keeps grumpy eyes. Each clip's motor targets finish before 1 s,
   in accordance with existing protection. The controller holds the clip's last image
   throughout the window, then the recovery image until priority ends.
   Procedural and reactive eyes, gaze and face tracking (head and wheels) yield throughout
   this priority. Stop, an explicit command and real falling release the hold; a new
   shake immediately replaces the previous image and clip.
5. A new shake immediately interrupts the aftereffect and restarts at startle. The previous ending
   is discarded; no set-down or tap replays escalation. Without shaking, the usual "set down"
   reaction is retained.

**Provisional** intensity accumulates time with recent evidence weighted by RMS divided by 5,000,
with a step capped at 0.1 s to avoid integrating stream gaps. Load < 0.6 and peak < 1.8: light;
load ≥ 10, or load ≥ 6 with peak ≥ 4.5: strong; otherwise medium. A brief peak is therefore no longer enough to
classify the gesture as strong. These limits are adjusted to the distribution of the three recordings:
for example load 4.10 / peak 2.17 and load 5.53 / peak 4.80 produce a medium aftereffect;
the long shake in the live recording around 88 s (load 6.61 / peak capped at 5) remains strong.
The RMS strength and peak used are capped at 5. The medium aftereffect adds −0.1 to calm, the strong one −0.3,
in addition to the initial event (−0.2). Ordinary calm decay applies: hold for 60 s,
return toward neutral at 600 s. Onset thresholds for gentle shakes remain unchanged.

During the story and the 2 s after recovery, set-down, boredom, an overly close hand, taps,
turnovers, pickups, tiredness and rest intentions yield. Taps do not count and
do not affect mood. A slow reaction begun before onset is invalidated immediately.
Falling retains immediate motor stop on the raw flag. Only its **expression** is filtered
during the story: below 0.35 s without low-gravity evidence, the brief set-down signal stays within
the story; low gravity (< 4,000 mm/s², now or within the previous 0.5 s) or a lasting flag
makes the falling expression take priority. Stop and link loss remain priorities.
Shared protection, its limits and its bounded exception remain unchanged; no tracks.

The detector excludes the falling signal and the following 0.35 s of settling. Onset requires
a current sample still moving (gyro magnitude ≥ 0.72 rad/s or acceleration magnitude change
≥ 1,900 mm/s²); during a reaction, gyro > 2 rad/s must be no more than 0.12 s old. This removes
onsets caused by the window tail after set-down, without lowering onset RMS/gyro thresholds.
These filters are **provisional**, based on the instrumented recording of 4 December.
See the [protocol of 3 December](evaluation-protocols.md#cozmos-body-shaking--3-december-2026).

Seven silent clips with their motor tracks are prepared when the session is created: startle,
dizziness, annoyance, recovery, dazed look, groggy and very groggy. No rendering is needed
at first detection, even if vocalizations are not ready. The dazed look and recovery remain silent.
The connection worker waits for waking to finish, then prepares startle, dizziness
and annoyance vocalizations for the current stage only. Two wordless grunt variants for medium and strong
aftereffects are derived from this preparation: five sound clips in addition to the seven silent clips,
without retaining PCM. A stage change prepares the new clip set outside the lock, replacing
the old ones. Disconnection and `close()` cancel the work and join the worker.
Detection reuses these clips; it synthesizes neither voice nor images. During preparation, the corresponding silent clip,
already encoded with its movements, remains available. The first image packet is sent immediately after
protection accepts the clip; the `robot.latence` journal, EVENT level, measures detection → first
packet on the host. This duration excludes Wi-Fi transport and physical display. Slow reactions already
prepared in another worker are invalidated by the brain generation. The no-vocalizations setting
and nighttime quiet select the silent clip, without rebuilding the reaction.
