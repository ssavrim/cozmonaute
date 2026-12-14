# Cozmonaute interface

Mode: Operate. The console is used to interact with the robot from a local
browser. The user feedback of 10 November 2026 asks for a simpler interface,
after the addition of analysis and programming functions.

- Feedback of 4 December 2026: one continuous story links startle, dizziness, annoyance,
  a dazed look in the hand, then a groggy aftermath when put down, proportional to the gesture. Head, lift,
  eyes and voice only. A new shake interrupts the recovery; without a shake,
  the usual "rested" stays discreet. Competing expressions yield for up to 2 s after
  the recovery. The brief fall flag on put-down is filtered for the expression only;
  motor protections and Stop remain a priority and unchanged. See the
  [reactions contract](docs/specs/cubes-games-session.md).

## Mock-up adjustments requested on 30 November 2026

Adjustments delivered in the console: Studio on demand with suggestion then launch, a Games space and a Memory flow. The probe of 3 December 2026 confirms three simultaneous connections with `SetPropSlot` in slots `0..2`. Launching automatically prepares the cubes needed; full validation on the robot is still to be run.

- Delivered and preserved: keep the layout and the controls of Explore: camera on the left, driving on the right,
  then stacked on mobile. Fix the keyboard focus without changing this layout.
- Studio decisions of 4 and 5 December 2026: three tabs Ask, Expressions,
  Creations. The editor and the "Make him speak" panel are removed from the interface.
  The old recipes and their modules stay on disk, outside the list of creations.
- Delivered: rename the Cubes space to Games, with the choice of game first.
- Audit validated on 4 December 2026, batch 1: Games presents two complete cards,
  each clickable in one gesture: Green Light and Memory. A card launches `game_play`.
  Preparation and the game replace the list: "‹ Games" back link, cubes in use
  (blinking during preparation), large signal, score, "Stop the game",
  short rules. The end screen shows the score, an accessible badge per attempt,
  best time and record of the level played for Green Light; sequences found for
  Memory. "Play again" restarts the same game,
  "Change game" shows the list again. In Games, the home card is hidden during the game and on the end screen.
  It is also hidden in the list when Cozmo is connected.
  The list title is hidden during the game and on the end screen.
  The signal and the score must fit in 390 × 844 above the navigation,
  with the controls centred and outside the 60 px Stop circle.
  A preparation failure follows the name of the game in the server state and survives
  a browser reload. The instruction that names the cube also appears on the
  home card; "Try again" and "Check the cubes" (Settings → Cubes) allow
  resuming. Automatic retries remain limited to 20 seconds; Stop
  cancels them. The connections and the two-second blinking remain automatic.
  Settings → Games keeps automatic difficulty, progress and history;
  Settings → Cubes hosts colours and diagnostics; Meeting keeps its
  tab and its explicit consents.
  Hide and seek, Wake me and Color Sequence remain removed from the page and from the invitations;
  their past episodes stay readable.
- The mock-up comments remain a review point of the mock-up; they are not a commenting tool of the console.
- Decision of 4 December 2026: the companion is always active after connection and wake-up.
  No activation card or command, no move or explore checkbox.
  The home card carries a short status line. Games, sequences, driving,
  learning, recording and diagnostics pause it; it resumes on its own
  at their end, after two seconds of calm for driving. After Stop, only
  the Play action lifts the lock: the Stop button, icon-only, becomes a green Play
  button (accessible name and title "Resume") and posts the same resume request.
  Automatic reconnection keeps this lock.
  The explicit commands that turn off camera, detection, tracking or search
  also suspend automatic resumption until they are re-enabled or until a
  new explicit connection. The status line states this pause. Under Stop,
  disabling, erasing, lights and speech remain available without
  lifting the motor lock. A companion error spaces the new
  attempts from 2 to 60 seconds; 30 seconds without an error restore this delay.
- The connection stays in preparation until the cliff protection is
  acknowledged and a later telemetry is received. This wait is bounded
  and leaves Stop available; the companion and driving wait for it to succeed.
- Charged and rested, Cozmo leaves his charger on his own; low battery, fatigue or night
  send him back. All wheel movements go through the shared protection. The exit
  keeps its hardware platform exception, strictly bounded (90 mm, 6 s),
  with the protection restored. Before exit or return: cliff-protection
  command acknowledged, recent later telemetry, robot flat,
  neither held nor falling. An unsuccessful search is announced then abandoned
  within the existing limits. The camera follows wakefulness, off during sleep,
  unless explicitly disabled. A charger contact during an activity does not force
  sleep: the companion resumes then decides to rest.
  See the [supervised protocol](docs/protocols/supervised-companion-charger.md).

## Companion: decision of 5 December 2026

The decision of 5 December, section 19, replaces the old home cards.
Companion presents a single 4:3 camera (native 320 × 240 image), a sentence, then
the "His journal" and "Teach him" links. On desktop, the same centred column
measures at most 800 px and adapts to the height to keep the links
and the Stop/Play button within a 1440 × 900 window. On phone, the camera comes
first. Explore keeps its camera/controls layout, with a 4:3 camera.
The same widget moves from one space to the other without recreating its stream.

On the image: a small status label, the microphone options and three round
icons with no visible text, including the informative sun. Rest uses sun, moon then moon with Zzz; Play,
a game controller; Care, sparkles then a drop. Need satisfied: turquoise
with no badge; intermediate: amber ring and dot; low: coral ring and "!".
Red stays reserved for Stop (icon-only square; Play is green with a triangle). The accessible names and titles state the need,
its state and the action; the targets measure at least 44 px.

The controller opens Games. The drop immediately declares the cleaning through the
existing flow: "Cleaned" on the image for 3.5 seconds and "Thank you! Pixel
is all clean." under the image, with the real name of the robot. When already clean, it says
only "All clean", with no new declaration. No confirmation: this
decision replaces the previous proposal. The Rest sun stays informative; the moon becomes a command to return
to the charger to rest (section 20 decision below). The "Praise", "I cleaned
him" and "Play with him" buttons, as well as the "How he is" card, disappear.
A primary action appears only to connect, wake him, resume after
Stop, name him, get acquainted, return to the charger or handle an error.
Birth opens the form in Teach him. Errors can be
dismissed; Stop and Play (resume) remain a priority over care feedback.

Without an image, the eyes and "Touch to see through his eyes" fill the widget.
Touching activates the camera; the label allows turning it off according to the
remembered state, even without a received image. The microphone keeps its voluntary activation,
the privacy information and the search instruction before listening.
The mood sentence composes "Confident and playful, a bit restless.".

A light, isolated contact while stopped may call the existing praise flow,
after three seconds without another contact. The provisional delay between
praises is 180 seconds (`PROVISIONAL_CARESS_PRAISE_INTERVAL_S`). Shakes,
repeated taps, games, programs, carrying and Stop cancel this
reinforcement; repeated taps keep their usual effects. The inertial
sensors do not locate the head relative to the back: physical validation of the
gesture is still needed, with no new movement command.

- **His journal** (`/#journal`): age, stage, birth, rhythm, milestones, episodes,
  reflections identified as interpretations by a short line, words and skills
  in simple words. The episodes stay readable without a "Deduction" mention.
  Detailed observations are collapsed; the last eight distinct messages
  form the recent activity. Settings → Memory keeps the name,
  holidays, sharing and erasures, with a link to the journal.
- **Teach him** (`/#teach`): face, personal gesture or sign, and colour.
  The local-storage information, consents, demonstrations,
  self-check and erasures are kept. Navigating records nothing.
  Face detection, tracking and search are accessible in Explore, with
  the instruction to be on the floor, away from stairs, and the 45-second limit.

The name given to the robot replaces the generic name in the home card, the controls,
the journal and the references to the companion. Brand mentions stay in
the footer. It presents a short "Unofficial project" line,
the full notices in a readable collapsed section, and the installation when it is
offered. The items are left-aligned on phone, on one line when
the width allows. All these controls have a target of at least 44 px.

## Expressive camera and moon: decision of 5 December 2026, section 20

In Companion, an amber ("tired") or coral ("exhausted") moon is a button
that sends the robot home to rest, with no confirmation. The sun is an informative
element, with no interaction. The accessible name and the title state the state and
"Go home to rest"; the target keeps its 52 px (60 px on desktop).
The action reuses `return_to_charger` with `purpose: rest`, then `_go_home` and
the announcement "I'm going home to rest.". The companion stays active. The shared
protections, the visual search, the charger contact and the rotation checks
stay those of the existing return. The label says "He is going to rest" during
the announcement, the search and the trip; double touches are ignored.
Offline, Stop, a game, a sequence, driving, posture and the impossibility of searching
each receive an explanation. Already on the charger: "He is already resting.", with no
movement. Only Play (resume) lifts Stop. Deferred failures also appear on the
label for six seconds at most and disappear as soon as he reaches the
charger. See the [effects contract](docs/specs/camera-effects.md).

The twelve effects of the mock-up apply only to the Companion widget,
in CSS and DOM, with no processing of the server image and no change to the vision:

- Care amber: 1.5 px blur and soft smudges; coral: 3.5 px and more
  present smudges; sparkles: sharp image. A successful cleaning starts a 700 ms
  wipe and the "Cleaned" feedback. A failure keeps the blur and shows its cause.
- Rest amber: reduced brightness and eyelids with a slow blink; coral:
  eyelids almost closed, centre visible, rising "z"s. Play amber: muted
  colours; coral: almost grey. The three needs can combine.
- Game won: confetti and "You won!" for four seconds, according to the real verdict
  of the game. Confirmed isolated gentle caress: hearts for four seconds,
  with the isolation signal of the existing praise, without its rate limit
  for this visual feedback alone. The sensors still do not allow
  telling the head from the back.
- Shake and its reaction: tilt, doubling, stars and "Dizzy".
  On his back or upside down: the image stays as the robot sees it (upside down) with "Turn me over!" (thumbnail "On his back"). Low battery:
  dark edges and a battery, at the same threshold as the header. Evening and night: warm tint.
  Stop: last image frozen in grey, paused, until Play.
- A recognised face receives a soft frame and its name. The normalised boxes
  come from the existing detections, in memory only and for two
  seconds at most since capture. No anonymous face is named.

The priority is Stop > back > shake > battery > needs > evening. The first four
states hide the rewards, the frames and the lower effects;
Stop hides all the other effects. Pause, help request and battery stay visible
on the eyes without a stream. The filters, smudges, eyelids and rewards affect
only the live image. Label, needs, microphone and eyes stay sharp; the visual
layers let all touches through. Explore receives no effect,
including the freeze under Stop. With reduced motion: fixed states and no animated
wipe. The demonstration screenshots are declared in
`scripts/screenshots.py`; their visual inspection and the robot test are still to be done.

## Flows to preserve

- The four spaces remain Companion, Explore, Games and Studio. The header's
  wrench opens a Settings page at `/settings`, also accessible offline.
  It notably offers the tabs: Connection (address, Wi-Fi and password),
  Voice (eSpeak NG or Piper engine, voices to download, pitch and timbre), LLM engine
  and Information (telemetry, firmware and exportable diagnostics).
- English is the source language. Settings → Information → Language switches the
  interface and server messages between English and French and saves the choice.
  Studio requests include the interface language so generated titles and explanations
  follow it. Robot vocabulary and stored identifiers keep their original spelling.
- The header gathers the logo, the four spaces on desktop, the link,
  the battery, Settings and Stop. The activities stay at the bottom on phone.
  The theme is set in Settings → Information → Display
  options. Tooltips and accessible names accompany the icons.
  The settings tabs stay keyboard accessible, and the addresses
  `#llm`, `#robot` and `#connection` stay usable. The Wi-Fi connection keeps
  its two steps, save then join the network, with its warning that
  the connection may be interrupted from the phone.
- The common actions appear first: connect, drive, play,
  run an expression or a sound. Speech is requested in a Studio sequence;
  the speaker volume is set in Settings → Voice.
- Studio starts with a request in natural language. "Suggest steps" analyses
  and validates with no robot command, even offline. The readable steps and their limits
  come before "Run". Changing the request invalidates the suggestion.
  Stopping also cancels an analysis in progress. Images stay local.
- Touching a card in Games prepares the cubes and starts the game.
  Memory confirms three distinct identities in the three slots; a detection alone is not
  enough. Difficulties, progress, manual diagnostics and radio details stay secondary.
- In Companion and Explore, the camera appears without being collapsed, even offline.
  In Companion, it opens the centred column, with a 4:3 stream. In Explore, it stays to the left of the
  controls on desktop, above on phone. A single widget moves
  between the two spaces to keep its stream. It appears neither in Games,
  nor in Studio, nor in Settings. Showing the widget activates no camera. Without a received image, the widget offers
  its eyes and a touch activation; the label allows stopping the stream even without an image.

## Studio: decisions of 4 and 5 December 2026

Three tabs with keyboard navigation and 44 px targets: **Ask**, **Expressions**,
**Creations**. On desktop, the request on the left and the suggestion on the right; on phone,
the suggestion replaces the input and "Change my request" brings back to it. The examples are
clickable. "Suggest steps" sends no command to the robot. "Run" and
"Save to my creations" are two distinct actions. With no assistant available,
a single sentence says so; the navigation icon opens the settings.

Expressions contains only the Animations / Sounds library, its search, a short
selection of favourites present in the catalog and "See all". The included resources
provide the fallback without the original catalog. Touching a card plays the entry; the wheels
remain subject to the "Allow wheels" consent, on the floor and under supervision.
The spoken text panel and the editor no longer appear in the interface.

Creations lists only the assistant's programs: name, number of expanded steps,
date; Play, Export as .json, Delete with confirmation in the card; Import a
.json file. The title is displayed as text and is never used as a path. Local
writes are atomic, the names unique, the number limited to 100 and each file to 64 KiB.
Suggestions and imports go through exactly the same strict v1 program parser
(128 steps, 60 s budget). No import or save launches the sequence.

No cube selector: the assistant may set `cube: 1`, `2` or `3` in `cube` and
`wait_tap`; the absence of a number uses a connected cube. At launch, the slots
automatically connect the cubes needed, then each chosen cube blinks
for two seconds. An absent cube receives a short instruction to wake it and
run again. The sequence uses the existing `program_start` flow, with the shared
protection for all movements. Stop also cancels preparation and analysis;
no late reply restarts the robot. The companion resumes on its own after the sequence.

## Home and offline

- The home card, above the four spaces, first shows the robot: his eyes,
  his state in one sentence and a single primary action that follows the situation
  (connect, wake him, resume after Stop, return to charger if the
  battery is low, see the current game or sequence, with no extra button when all is well).
  Disconnect stays in Settings → Connection; the address is edited in the same place.
- With no robot connected, Companion, Explore and Games replace their inactive
  controls with a card that says what the space will allow; Studio stays
  usable (browse, prepare a request) with an explanatory banner.
  An element marked `data-needs-robot` is hidden offline,
  `data-offline-only` is shown only offline.
- Telemetry and diagnostics stay accessible in Settings → Information.
  The safety instructions stay visible near the controls concerned.
- The console installs as an app (manifest, icons, full screen). The
  "Install the app" button appears when the browser offers it, in
  practice on the PC (local address); from a phone over HTTP on the
  local network, use the browser's "Add to Home Screen".

## Visual cues and behaviour

Charter of 14 November 2026, which replaces the colours taken from the original
application: two daisyUI themes, light (default) and dark
(followed automatically from the system or chosen in the display
options of Settings). The eye cyan (`#0bb5a8` / `#2ee6d6`) is for actions, amber
for energy and charging, coral for joyful moments; red is reserved for
Stop. Headings in Nunito, text in Inter, two free fonts (OFL) served
from `static/fonts` without a CDN.

The logo represents the robot's eyes. On the home card, they follow his state: awake (blinking), happy (face seen or
reaction), asleep, charging (amber gauge) and offline.

The app is called Cozmonaute (choice of 14 November 2026), subtitle
"companion for Cozmo". The name comes from the `application-name` and
`app-tagline` tags of `index.html`, which `brand.js` copies into the title and
the header, and which the server reuses in the install manifest. The footer
and the README state that the project is unofficial.

Tailwind CSS 4.3.5 and daisyUI 5.7.50 provide the components, with the tokens
defined in `frontend/styles.css`. Buttons, fields, alerts, badges and collapsible
panels use this common base. White panels (or slate in dark mode)
sit on the paper background; avoid nested cards. Native HTML
controls, short labels and a stable hierarchy serve the tasks. On
mobile, the navigation stays at the bottom of the screen and stop becomes a round
red button, always visible in the same place above the navigation.
The compiled CSS ships with the application, with no CDN or network dependency.
Likewise, the scripts are written in TypeScript (`frontend/ts/`) and shipped compiled
in `static/`, with no module or library loaded from the network.

Program errors stay near the creation concerned. A missing optional
capability receives an explanation; its commands stay disabled.
Advanced fields are revealed when their value is edited.

The arrow keys drive from Explore, taking into account the control
that has the focus. Fields, panels and navigation buttons keep
their usual keyboard interaction. The server's validations, physical limits and
stop interventions continue to apply to all flows.

Any new function fits into this hierarchy.

## Envisaged evolution: playing against Cozmo (not implemented)

The feedback of 3 December 2026 proposes making Cozmo an opponent, with his own
turn and score, rather than a mere host. Two levels are to be explored:

1. Without wheels: Cozmo announces and plays his turn with his eyes, his lift and his sounds.
   Green Light becomes a reaction contest; Memory alternates the turns of the person
   and the robot, with two readable scores. The rules, fairness and feedback remain to be designed.
2. With movement: Cozmo reaches a cube and physically taps it with his lift,
   building on the existing cube game (`pounce`, `tap`). Every movement goes through
   the shared protection (`cozmonaute/protection.py`); Stop stays a priority.
   Approach, lift reach, contact, stability and tap detection require validation
   on the robot before any release.

These two levels are only documented; no opponent behaviour is added.
