# Companion camera effects

Decision of 5 December 2026, audit section 20. The mock-up of the twelve effects
replaces the initial limitation to blur. Everything is drawn in the browser,
in CSS and DOM; the received image, the detectors and their consents remain
unchanged. Explore and the other views receive no effect.

| Effect | Real source | Duration or end |
| --- | --- | --- |
| Blur and smudges | `besoins.entretien.valeur` (needs, care, value) | < 0.7: 1.5 px; < 0.3: 3.5 px; otherwise sharp |
| Tired eyelids | `besoins.repos.valeur` (needs, rest, value) | < 0.7; slow, rare blink (every 16 s) |
| Almost closed eyelids and z | `besoins.repos.valeur` | < 0.3; centre visible |
| Muted colours | `besoins.jeu.valeur` (needs, play, value) | < 0.7; almost grey below 0.3 |
| Confetti | `camera_effects.reward`, type `win` | 4 s from the winning verdict |
| Hearts | `camera_effects.reward`, type `hearts` | 4 s from the confirmed isolated stroke |
| Dizziness | `camera_effects.shaken` | Shake or body reaction still active |
| Frame and first name | `vision.boxes` | 2 s at most from the recognised capture |
| Call for help (the image stays as the robot sees it) | `companion.orientation` | `on_back` or `upside_down` |
| Dark edges and battery | voltage and `companion.low_battery_voltage` | Same threshold as the header |
| Warm tint | `vie.phase` (life, phase) | `soiree` (evening) or `nuit` (night) |
| Frozen grey image and pause | `companion.stopped` | Until Play (Resume) |

The blur keeps the scene recognisable at 390 px, even combined with the amber colours and
eyelids. The centre of the image stays visible in the exhausted state.
Cleaning uses `/api/memory/maintenance`: on success, a 700 ms wipe, then a
sharp image and "Cleaned"; on failure, the smudges are kept with the cause displayed.
The existing automatic praise confirms a gentle stroke after three
seconds of isolation; its hearts may reappear during the delay between
praises, without new reinforcement. The inertial sensors do not locate the head and back.
Green Light wins from four successes; the other games keep their
existing verdict. An interrupted game creates no reward.

Priority: Stop > back > shake > battery > needs > evening. The first four
states suppress the lower effects, rewards and frames; Stop suppresses
all the other effects. Pause, help and battery appear even without an image. The
filters, smudges, eyelids and rewards wait for the stream. The eyes, the label,
the microphone and the needs stay sharp. All layers ignore touch.
The reduced-motion preference gives static versions, with no wipe.

## Ephemeral status

`camera_effects` provides `shaken` and, optionally, `reward`: `kind`, an incremental
identifier and `remaining_s`. The browser expires the reward even without a new
status. The events and boxes stay in memory, with no saving.

`vision.boxes` reuses the detections already computed and the names already recognised:
`name`, `x`, `y`, `width`, `height` are normalised and clamped to the image;
`remaining_s` expires two seconds after the capture. With no name, no camera or
no fresh detection: empty list. A slow recognition does not extend
the freshness. No new detection computation is launched for the widget.

## Return to rest from the moon

`POST /api/command/return_to_charger`, body `{"purpose":"rest"}`, uses
`_go_home(..., keep_companion=True, purpose='rest')`. The companion keeps control
after arrival and resumes its rest and wake cycle. No new wheel
path is added; every command remains subject to `protection.py`.

The server refuses when offline, under Stop, during a game, preparation, sequence,
driving or another activity that owns the motors, as well as in an
incompatible posture, with stale telemetry, an unacknowledged edge protection or
a charger that cannot be found safely. The search keeps its markers,
its camera and its rotation control; a deliberate camera deactivation
is respected. Already on the charger: response with no movement.
`companion.rest_return` exposes `active` (announcement included) and the possible error
of a deferred start or of the trip. The error clears after six seconds or as soon as
the robot is on its charger. A second touch never replaces the active
controller. Stop also cancels the deferred announcement; the moon never lifts
its lock.

## Verification

Tests without the robot: `test_camera_effects.py`, `test_caress_praise.py`,
`test_companion_always.py` and `test_interface.js`. The interface tests evaluate
the simulated DOM, the style fields, freshness, refusals and priorities; they
do not replace an inspection in the browser. `scripts/screenshots.py`
prepares one capture per effect, the two levels of dirtiness, the return, the combination,
the placeholders and reduced motion, on local port 41000.
The captures and the physical run remain to be validated by the orchestrator.
