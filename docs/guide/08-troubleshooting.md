# 8. Troubleshooting

[← Safety](07-safety.md) · [Contents](README.md) · [Glossary →](09-glossary.md)

Start by looking at **what the screen says**: the message and the camera label often give the cause. Remember that Stop is always visible and has priority.

## I cannot connect

![Could not connect: the Try again button.](img/08-connection-error-phone.png)

*"Could not connect". ① Try again.*

1. Is Cozmo **on**? Does his `Cozmo_…` network appear in your computer's Wi-Fi list?
2. Is your computer **on that network**? (Settings → Connection → Connect to Wi-Fi, or from the system settings.)
3. The **password** is the one shown on Cozmo's screen.
4. Is the robot address right (172.31.1.1 by default)?
5. On Linux the **MTU** of the robot's Wi-Fi connection must be 1500, otherwise the link freezes.
6. Touch **Try again**.

### Cozmo's Wi-Fi has vanished

When he stays **idle or asleep** for a while, he can stop broadcasting his Wi-Fi: his network disappears from the list and the console switches to "Connection lost". He then needs a **physical wake**: put him on his charger, or touch or lift him, wait until his screen lights up and the network comes back, then connect again. With the `--auto-connect` option the console reconnects as soon as he answers.

> This depends on the robot's state (battery, standby). The app cannot wake him remotely once his Wi-Fi is no longer broadcasting.

## The console is unreachable

"Console unreachable" means the page can no longer reach the console on your computer:

- check that `uv run cozmonaute` is still running in the terminal, then **reload the page**. If a new launch says another console is already running, use the address it shows or stop that one first;
- the address is `http://127.0.0.1:8766` (or the port you chose with `--port`);
- from a phone, the console must have been started with `--host 0.0.0.0` and the address is that of your computer. Careful: this opens it without a password to the whole network;
- if the computer joins the robot's Wi-Fi, your phone may lose access to the console.

## There is no image

![No image: the camera is off.](img/08-no-image-desktop.png)

*No image. ① Touching turns the camera on.*

- Simply browsing does not turn the camera on: touch the label or "Touch to see through his eyes".
- "Paused" means the camera is off; "Offline" means no connection.
- He may be asleep: wake him.
- Under **Stop** the image is frozen in grey: touch **Play**.
- If the link is unstable, check the MTU and the Wi-Fi.

## He does not move

- Is **Stop** active? Touch **Play**.
- Is he **in your arms**, **on his back**, **on the charger** or **asleep**? The page says so.
- Is a **game, a sequence** or a game preparation running? He then refuses other movements.
- He may have refused for **your safety**: a known edge, a low battery, old telemetry. The message gives the reason.
- Animations with wheels need **Allow wheels** ticked in Studio.

## The sequence is refused on the charger

Studio sequences that move the wheels are refused while he sits on his charger, or when his posture or telemetry do not allow a safe move. Read the message, then use **Leave charger** in [Explore](04-explore.md) to put him on the floor and run the sequence again. Whether it is accepted depends on the robot's state at that moment.

A sequence without wheel movements can run on the charger. It still stops if Cozmo is picked up, falls, detects an edge or loses fresh telemetry. The reason remains visible in Studio until another sequence is attempted, and the journal keeps the last 40 events.

After a sequence finishes or is interrupted, the companion resumes and his eyes return. **Stop** and controls you explicitly turned off still take priority: touch **Play** after Stop, and turn those controls back on if needed. If recovery is blocked, the `companion.resume_blockers` field in `/api/status` reports the reason, including an activity still running or an unavailable connection. A failed cleanup is also listed in `program.cleanup_errors`; reconnect Cozmo if the connection cannot complete it.

## The moon or the drop do nothing

The moon is refused when he is offline, under Stop, busy with an activity, or when the return is not safe: read the message. The drop needs him to be connected.

## The games do not start

Check that he is connected and that Stop is not active, then open *Settings → Cubes* (cubes awake, shake a sleeping cube) and run **Diagnose all three cubes**. See [chapter 3](03-games.md).

## He does not speak

In *Settings → Voice*, choose an engine: eSpeak NG (install `espeak-ng`, then reload the page) or Piper (optional: install it with `uv sync --extra piper`, then download a voice; a plain `uv sync` removes it, so repeat `--extra piper`). Also check the speaker volume on the same tab. The robot's current volume cannot be read back: only the last value sent is shown.

## Studio shows no request field

No engine is available: configure one in *Settings → LLM engine*. For Claude or Codex, the command must be installed and signed in from a terminal.

## He does not recognise my face

Recognition is experimental. Turn detection on (Explore), stand facing him in a well-lit place and do **Save face** again.

## The interface is in the wrong language

Open *Settings → Information* and pick the language in **Language**.

## Something else

*Settings → Information → Export diagnostics* produces a report of the versions and of the technical state, useful to describe a problem.

[← Safety](07-safety.md) · [Contents](README.md) · [Glossary →](09-glossary.md)
