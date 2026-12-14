# 6. Settings and memory

[← Studio](05-studio.md) · [Contents](README.md) · [Safety →](07-safety.md)

**Settings** open with the wrench in the header (or at the address `/settings`). The tabs can be walked through with the keyboard.

![Settings with the Information tab open: the eight tabs, robot information, language and theme.](img/06-settings-desktop.png)

*Settings. ① Connection. ② Voice. ③ LLM engine. ④ Memory. ⑤ Meeting. ⑥ Information. ⑦ Games. ⑧ Cubes. ⑨ Theme.*

| Tab | What it holds |
| --- | --- |
| **Connection** | Robot address, Wi-Fi network, password, joining the Wi-Fi (see [chapter 1](01-getting-started.md#join-the-robots-wi-fi-from-the-app)). |
| **Voice** | Speech engine and voice, speaker volume. |
| **LLM engine** | The engine behind [Studio](05-studio.md#if-the-assistant-is-unavailable). |
| **Memory** | His name, holidays, sharing names with the assistant, erasing. |
| **Meeting** | Voluntary pairing of two computers and a greeting between two Cozmos, off by default. |
| **Information** | Battery, position, wheels, the robot's firmware version, exportable diagnostics, language and theme. |
| **Games**, **Cubes** | See [chapter 3](03-games.md). |

## Information: language and theme

**Information** shows the battery voltage, the position, the wheel speeds and the version announced by the robot. **Export diagnostics** produces a report of the versions and of the console's technical state.

At the bottom, **Language** switches the whole interface and the messages of the app between **English** and **Français**. English is the default. Your choice is saved on this computer and applies at once, with no reload.

![Settings → Information, Language section, in English.](img/06-language-selector-desktop.png)

*Language in English. ① The language selector. ② The theme button.*

![The same section after choosing Français: the labels are in French.](img/06-language-selector-fr-desktop.png)

*The same section in French. ① Le sélecteur de langue. ② Le bouton de thème.*

![The Companion on a phone, in French.](img/06-language-companion-fr-phone.png)

*The Companion on a phone, in French. ①②③ Repos, Jeu, Soins (Rest, Play, Care).*

The **theme** (light or dark) is chosen in **Display options**. It is saved in your browser.

## Meeting

**Meeting** needs two computers on the same local network, each connected to its own robot. Choose the interface and the peer, compare the codes and confirm on both sides. No first name, face, image or personal memory is exchanged. Stop or a disconnection closes the meeting and requires a new pairing. Trials with two robots are still to be done.

## Voice

Two engines to choose from. **eSpeak NG** is light. **Piper** sounds more natural: voices are downloaded once (60 to 80 MB each, from the public Piper repository) and then work offline. Piper is optional: install it with `uv sync --extra piper` (the `piper-tts` package is GPL-3.0-or-later; repeat `--extra piper` on each `uv sync`, since a plain `uv sync` removes it). Without it, Cozmo speaks with eSpeak NG, and a saved Piper choice is kept and used again once Piper is reinstalled. Check the licence of a voice before any use other than your own.

![Settings → Voice.](img/06-settings-voice-desktop.png)

*Settings → Voice. ① The engine. ② Listen on Cozmo.*

Your choice is remembered. **Listen on Cozmo** makes him speak so you can test it. The **speaker volume** is on the same tab.

## Memory

Cozmo remembers what he lives: touches, lifts, turn-overs, returns to the charger, visits, games and cubes moved out of his sight. There is **one file per robot**, on your computer.

![Settings → Memory.](img/06-memory-desktop.png)

*Settings → Memory. ① His name. ② Holidays. ③ Share names with the assistant. ④ Forget this person. ⑤ Delete everything.*

- **His name**: editable at any time.
- **Holidays**: during holidays, time does not count; his age and needs stay on pause. When you come back, he gently resumes, without reproach.
- **Share names with the assistant**: off by default. Without it, an assistant only sees "person 1", "person 2"…
- **Delete**: one person, everything before a date, or **everything** (he is then born again at the next connection). Deleting the saved faces also deletes what he knows about those people.

![Settings → Memory in the dark theme on a phone.](img/06-memory-phone-dark.png)

*The same tab on a phone, dark theme.*

## What is stored, and where

| Data | Where | Details |
| --- | --- | --- |
| Memories, name, life | One SQLite file per robot in `~/.local/share/cozmonaute/memoire/` (`memoire` = memory) | Readable by your account only. |
| Faces, game progress | `~/.local/share/cozmonaute/` | A few images of the face and a first name, only on your computer. |
| Learned hands and colors | In the local memory | Only the points of the hands, never video or images. Color statistics linked to a first name you consented to. |
| Connection | `~/.config/cozmonaute/connection.json` | The password is not sent back to the browser. |
| LLM engine | `~/.config/cozmonaute/llm.json` | The API key is not sent back to the browser. |
| Language | `~/.config/cozmonaute/language.json` | Your language choice. |
| Piper voices | `~/.local/share/cozmonaute/voices` | Downloaded once. |
| Creations | `~/.local/share/cozmonaute/creations` | An `animations/` folder and a `sounds/` folder, plus `studio/` for Studio. |

(These folders follow `XDG_DATA_HOME` and `XDG_CONFIG_HOME` if you set them.)

**Upgrading from an older version.** Data used to live under `cozmo-console`
instead of `cozmonaute`. Each legacy item (memory, faces, game
progress, creations, hand models, and the carried-home file in the cache folder)
is moved on its own to the matching `cozmonaute` location, the first time that
item is used, not all at once at startup. Do not delete the old `cozmo-console`
folder until you have used the features you care about (or checked that their
data now sits under `cozmonaute`). Both the `XDG_DATA_HOME` and the historical
`~/.local/share` / `~/.cache` locations are looked at. If both the old and the
new location already exist, nothing is moved or merged: the old one is left
untouched, a warning is written to the log, and you can merge the two by hand.
If a move fails, the old location keeps being used. Folders set through
environment variables (such as `COZMO_MEMORY_DIR`) are never moved.

## Your consents

Nothing is recorded behind your back:

- **Faces**: you record them yourself ("Save face"); an unknown face is never kept.
- **Gestures, signs, colors**: an explicit consent box before each lesson; you can delete everything.
- **Microphone**: turned on only by you, for one sentence.
- **Sharing with an assistant**: off by default, and names stay hidden until you allow them.

## Privacy in short

- Everything stays **on your computer**: memory, faces, hands, settings.
- Two features can send data out of your computer, **only if you use them**: **Studio** (your request goes to the engine you chose) and the **microphone** (depending on your browser, the transcript may go through an external service).
- An MCP-compatible assistant can **read** the memory (never write it), if you connected one yourself; it only sees names if you allow it.
- The console has **no authentication**. Only open it to the network (`--host 0.0.0.0`) on a network you trust.

[← Studio](05-studio.md) · [Contents](README.md) · [Safety →](07-safety.md)
