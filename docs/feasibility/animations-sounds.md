# Original animations and sounds

*Feasibility study. Can Cozmonaute (or PyCozmo) create its own realistic, smooth animations and sounds,
suited to the robot, without a performance penalty or dependency on the Cozmo app's assets? Cases: N1–N7, and all
cases that play a reaction.*

## What exists (verified in the code as of 24 November 2026)

- **Cozmonaute**: 4 original animations (drawn rectangular eyes, lights) and 3 original sounds (two pure tones with
  envelopes); **creations** that combine animation segments from the prepared assets, head,
  lift and light keyframes (without faces or curves) and sounds with variants; everything else comes from
  the app's assets, prepared by the person.
- **PyCozmo**:
  - animation format with tracks for the head, lift, body (speed and radius), procedural face, face
    images, lights, sound and events; head and lift tracks have a duration and **variability**;
  - procedural face: face position, scale and angle, parameters for each eye and eyelid, 25 ready-made
    expressions (neutral, anger, sadness, happiness, surprise, disgust, fear, pleading…), blinking and saccades,
    **linear interpolation** only;
  - direct head and lift commands with maximum speed **and acceleration**;
  - sound: frames of 744 samples, 8-bit µ-law, 30 frames/s (≈ 22.3 kHz), sent in the same stream as the face
    (frame-accurate synchronisation), with a 14-frame lead;
  - limits: head from −25° to 44.5°, lift from 32 to 92 mm, wheels up to 200 mm/s, track width of 45 mm.

## Measurements made here

On this environment's machine (2 Xeon cores at 2.1 GHz):

| Operation | Cost |
|-----------|------|
| Rendering a procedural face (128×64) | 0.2 ms |
| Encoding a sound frame for the robot (744 samples) | 0.18 ms (budget: 33 ms per frame) |
| Synthesising one second of vocalisation (variable pitch, 3 harmonics, envelope, numpy) | 1.1 ms |

**Conclusion**: generating the face and sound for every frame costs less than 1% of the available time; performance is
not an obstacle. **F**.

## Anki's technique, according to public sources

- Animators trained in animated films, working in Maya with a robot model that respects real
  physics ("no cheating"); animation and sound data streamed to the robot; programmatic adjustments
  when reality required them (GDC 2017 presentation).
- **Non-linear** animations: reactions selected by decision trees based on perceptions, and the 12
  principles of animation (squash and stretch, exaggeration…).
- Sound: Cozmo's voice is a sound designer's voice, sampled and pitch-shifted; **15 variants**
  for simple lines, because repetition "breaks the magic"; a mood manager with 9 emotions drives
  behaviour and sounds; mechanical noises tied to motor speed; Wwise audio middleware.

What we take from this: **physical constraints in the tool**, **many variations**, **mood-based modulation**,
**sound synchronised with animation**; not the data or sounds themselves.

## Research findings

- **Animation principles for robots**: anticipation makes a robot more appealing and its intentions easier to read
  (+0.5 points out of 7); reacting to the outcome makes him seem more intelligent (+0.9 points) (Takayama, Dooley, Ju,
  2011, 273 people, PR2 videos). A review of 27 studies highlights the effect of secondary actions (small
  eye movements, idle motion) on emotion identification in particular.
- **Physical movement**: robot motion must have continuous acceleration (C2), and continuous jerk
  (C3) in space; stepwise commands make motors vibrate; a filter with two "character" parameters
  (flexibility, responsiveness) produces different personalities within the same limits; layers and partial blends per
  joint; playing the same animation faster or slower changes the perceived energy; breathing and
  blinking at rest prevent a frozen appearance (Nutty, 2019).
- **Non-verbal sounds**: children classify robot sounds into clear categories (happy, sad, angry,
  scared, surprised, tired) and rarely grasp nuances: categories must be **clearly distinct** (Read and
  Belpaeme).

## Cozmo-specific constraints

| Constraint | Consequence | Verdict |
|------------|-------------|---------|
| Effective 128×32 screen | expressions through eye and eyelid shape, large movements; no fine detail | **F** |
| Face and sound sent with a 14-frame lead | an animation must be planned ahead; an interruption only becomes visible after the buffered lead, except in reactive face mode | **C** ([`latencies.md`](latencies.md)) |
| Head and lift motors: actual maximum speed and acceleration unknown | limits to be measured, then enforced by the format | **M** |
| Tiny speaker, 8-bit | usable band and volume to be measured; sounds designed within this band, without clipping | **M** |
| Wheels in an animation | same protection as other movements (SEC-01) | **F** |
| Optional app assets | original library for all reactions; significant creation effort | **F** (effort) |

## Proposed division of responsibilities

- **PyCozmo** (generic capability, English spec in `docs/specs/` during implementation): original animation
  format and its validation against robot limits, interpolation curves, keyframed procedural faces,
  layers and blends, sound synthesis (vocalisations, signals), compilation to the existing stream.
- **Cozmonaute** (product): the reaction and sound library, modulation by mood, temperament and
  stage, the creations editor and its preview.

## Verdicts

| Requirement | Verdict |
|-------------|---------|
| Original format, curves, keyframed face, layers, variation, modulation | **F** |
| Negligible generation cost | **F** (measured) |
| Motor limits respected | **M** (to be measured) |
| Sounds suited to the speaker | **M** (band and volume to be measured) |
| Emotions recognised without explanation (animation and sound) | **M** (readability protocol) |
| Interruption quickly becomes visible | **C** (reactive face mode) |
| Original library covering all reactions | **F** (effort) |

## Sources

- [At GDC 2017, get engineering insights from folks who used animation to bring a toy robot to life](https://gamedeveloper.com/programming/at-gdc-2017-get-engineering-insights-from-folks-who-used-animation-to-bring-a-toy-robot-to-life).
- [Animating the Future: Meet the Cartoonists Giving Life to Anki's Adorable Robot, Vector](https://medium.com/kickstarter/animating-the-future-meet-the-cartoonists-giving-life-to-ankis-adorable-robot-vector-1def073de502).
- [Sound for Robots: an interview with Sr. Sound Designer Ben Gabaldon](https://designingsound.org/2016/11/15/sound-for-robots-an-interview-with-sr-sound-designer-ben-gabaldon/).
- [The Little Robot That Could: Wwise Interactive Audio Brings Cozmo to Life](https://blog.audiokinetic.com/en/interactive-audio-brings-cozmo-to-life).
- [Takayama, Dooley, Ju, Expressing thought: improving robot readability with animation principles](https://www.wendyju.com/publications/151r-takayama.pdf).
- [Animation Techniques in Human-Robot Interaction User Studies: a Systematic Literature Review](https://ar5iv.arxiv.org/html/1812.06784).
- [Nutty-based Robot Animation — Principles and Practices](https://arxiv.org/pdf/1904.02898).
- [Beep Boop: Teaching robots to communicate like R2-D2 (IEEE Spectrum)](https://spectrum.ieee.org/beep-boop-teaching-robots-to-communicate-like-r2d2);
  [People Interpret Robotic Non-linguistic Utterances Categorically](https://researchportal.plymouth.ac.uk/en/publications/people-interpret-robotic-non-linguistic-utterances-categorically/).
- PyCozmo code (`anim_encoder.py`, `procedural_face.py`, `audio.py`, `robot.py`, `protocol_encoder.py`) and
  Cozmonaute code (`sequences.py`, `creations.py`, `media.py`).
