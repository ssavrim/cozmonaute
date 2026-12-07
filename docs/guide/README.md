# Cozmonaute user guide

Welcome! This guide walks you through connecting Cozmo, waking him, living with him, playing, driving him and keeping control of everything he does.

Cozmonaute is a local app: it runs on your computer, opens in your browser and talks to Cozmo over his Wi-Fi. Nothing is installed on the robot. The interface is in English by default and can be switched to French in Settings → Information.

> **Unofficial project.** Cozmonaute is not affiliated with Anki or Digital Dream Labs. "Cozmo" is a trademark of its owner.

## Contents

| Chapter | What it is for |
| --- | --- |
| [1. Getting started](01-getting-started.md) | What you need, install, start, join the robot's Wi-Fi, wake him and give him a name. |
| [2. The Companion](02-companion.md) | The main page: his camera, his three needs, camera effects, His journal, Teach him. |
| [3. Games](03-games.md) | Green Light and Memory, difficulty, cubes. |
| [4. Explore](04-explore.md) | Drive him yourself, set the speed, move his head and arm. |
| [5. Studio](05-studio.md) | Ask for a short sequence in plain words, play expressions and find your creations. |
| [6. Settings and memory](06-settings-and-memory.md) | Connection, voice, LLM engine, memory, meeting, language and theme, privacy. |
| [7. Safety](07-safety.md) | Stop, edges, charger, lifting, self-righting, battery. |
| [8. Troubleshooting](08-troubleshooting.md) | Common problems and their remedies. |
| [9. Glossary](09-glossary.md) | The words of the app in a few lines. |

## How to read this guide

- **First time?** Read chapters 1 and 2, then 7: that is all you need to start with confidence.
- **A precise question?** Go straight to chapter 8 or to the glossary.
- **Numbered badges** on the screenshots (a teal circle with a number) match the numbers in the caption and in the text around the image.
- **Boxes**: "Tip" gives advice, "Warning" flags what can make the robot fall or get stuck.
- **Screenshots** come from a simulated robot named Pixel. On your side he carries the name you give him, and the screen depends on the real state of Cozmo; the text says so whenever it matters.

## The screenshots are reproducible

Every image in `img/` is produced by a script, with no robot and no camera:

```bash
CHROME=/path/to/chrome uv run --frozen --with playwright \
    python scripts/guide_screenshots.py
```

The robot name, date and time are fixed and animations are frozen, so running the script again gives the same images. Set `COZMONAUTE_LANG=fr` (or pass `--lang fr`) to produce the whole set in French; the three language-selector captures keep their own language (English, then French).

## What this guide does and does not cover

It describes the pages that exist: Companion, Teach him, Games, Explore, Studio and Settings. Trials on the robot are kept apart from the demonstration captures.
