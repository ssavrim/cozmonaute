# Own animations and sounds

*Specification and status as of 30 November 2026: wave 7 implemented in the session and the interface on `develop`;
first technical run on the robot successful, trial level of 30% judged clean by the person.
Full acoustic and physical qualification still open; the extensions of the expression engine remain partial.
Cases N1–N7 ([`../use-cases/n-expression.md`](../use-cases/n-expression.md)); study
[`../feasibility/animations-sons.md`](../feasibility/animations-sounds.md). The generic engine will go into PyCozmo (with
its spec when it is implemented); the library, the modulation and the editor stay in
Cozmonaute.*

The [embedded catalogue](../../cozmonaute/resources/sequences/README.md) is implemented: the own sequences,
the four births and the signals are JSON files, indexed in `catalogue.json` and compiled by a shared
reader. Their model of timestamped tracks is inspired by the FlatBuffers clips of the Anki `.bin` files, with editable
sources for our faces and our synthesised sounds. This extraction keeps the existing frames, including
the gift show and the response to the name that are specific to the companion. The v2 timelines have curves;
the variation and modulation of the reactions are wired to the session. Layers, blends between clips
and the modulation described in an editor document remain later extensions.

## Goal

Have each Cozmo reaction come with its **own** animation and sound, smooth, varied, modulated by his state, within
the robot's limits, at negligible cost, without depending on the application's resources.

## Animation format

Implemented v2 format, validated before use (user-facing errors):

```json
{
  "version": 2, "kind": "animation", "name": "content_petit", "label": "Happy (small)",
  "duration_ms": 1400, "motion": false,
  "tracks": {
    "face": [{"at_ms": 0, "params": {}},
             {"at_ms": 300, "params": {"lid": 0.2, "look": 0.3}, "ease": "élan"},
             {"at_ms": 1200, "params": {}, "ease": "doux"}],
    "head": [{"at_ms": 0, "angle_deg": 10}, {"at_ms": 350, "angle_deg": 25},
             {"at_ms": 1200, "angle_deg": 10}],
    "lift": [{"at_ms": 300, "height_mm": 45}, {"at_ms": 600, "height_mm": 32}],
    "lights": [{"at_ms": 0, "color": [0, 40, 80]}],
    "sound": [{"at_ms": 280, "voice": {"emotion": "joie", "syllables": 2}, "volume": 0.6}]
  }
}
```

| Track | Keyframes | Limits applied |
|-------|-----------|----------------|
| `face` | `params` (gaze included), or `parameters` vector of 43 numbers | bounded parameters |
| `head` | angle in degrees | −25° to 44°; provisional speed 60°/s |
| `lift` | height in mm | 32 to 92 mm; provisional speed 60 mm/s |
| `lights` | RGB colour of the back lights | 0 to 255; final switch-off |
| `sound` | `voice` vocalisation, or `sound` reference to the store/catalogue | volume 0 to 0.8 and bounded mix peak |

The wheel tracks, events, blends of named expressions and modulation written into
an editor document remain later goals. The v1 recipes stay compatible.

**Curves** (`ease`): `linear`, `in`, `out`, `doux` (soft), `élan` (surge), `rebond` (bounce), `step`.
Accepted aliases: `in_out`, `back_out`, `elastic_out`, `elan`. Default: `doux`.

## Compilation to the robot stream

A creation compiles to a FlatBuffers clip (see [Creations as FlatBuffers clips](#creations-as-flatbuffers-clips))
that PyCozmo plays like an original clip:

1. **30 frames/s grid**: each track is sampled at every frame with its curve, on PyCozmo's frame timing
   (`round(i * 1000 / 30)` ms).
2. **Face**: a procedural face keyframe per frame where the face changes; PyCozmo renders it (≈ 0.2 ms) and sends
   it as the face image.
3. **Head and arm**: the sampled curve is cut into segments of at least 66 ms, sent as head and arm
   keyframes with a duration; at playback, a segment that exceeds the provisional speed from where the previous
   one ended (from the measured pose for the first) has its amplitude reduced, without lengthening the timeline.
   The gap is reported; the acceleration remains to be measured.
4. **Sound**: synthesis at 22,320 Hz, stored with the creation; PyCozmo's sound renderer mixes the clip's sounds,
   which the console then cuts at the timeline's end and limits in peak level, in 744-sample µ-law frames laid on
   the same frames as the face.
5. **Compiled once**: the clip is compiled on save (or on first use) and stored; each playback limits the motors
   from its initial pose. No bound on compilation time on the robot has been validated yet.

## Layers and blends

Later goal for the layer engine; the v2 timeline does not perform these blends.

| Layer | Content | Priority |
|-------|---------|----------|
| Background | head breathing (± 1°), blinks, saccades, small movements, depending on mood | lowest |
| Gaze | offset of the eyes and head toward the attention target ([`../requirements/regard.md`](../requirements/gaze.md)) | added to the background |
| Reaction | animation played | replaces the background on the tracks it uses, keeps the others |
| Stop | neutral face, motors stopped | absolute |

- **Entry and exit**: 100 to 200 ms of blending between the background layer and the start or end of the reaction.
- **Interruption**: the reaction in progress is stopped at the next frame on the sending side; the exit is done by a blend
  of 100 ms toward the background (except Stop: immediate). The visible delay depends on the stream's lead (REG-05).

## Variation and modulation

- **Variation**: at each playback, tempo, movement amplitude and sound pitch are drawn within the document's
  bounds (by default ±10%, ±15%, ±10%); frequent reactions have at least 3 variants.
- **Modulation** by state ([`character-states.md`](character-states.md)):

| Source | Tempo | Amplitude | Sound pitch |
|--------|-------|-----------|-------------|
| Joy, urge to play | ×1.0 to ×1.2 | ×1.0 to ×1.2 | +0 to +2 semitones |
| Fatigue, need for rest | ×0.7 to ×1.0 | ×0.7 to ×1.0 | −2 to 0 semitones |
| Caution, wariness | ×0.9 | ×0.8 | 0 |
| Baby stage | ×0.8 | ×0.9, more variation | +3 semitones |

All values are bounded, then the motor limits apply after modulation.

## Voice without words

A vocalisation is a sequence of 1 to 6 syllables:

| Parameter | Role |
|-----------|------|
| duration | 60 to 400 ms per syllable |
| pitch contour | 2 to 4 points (rising, falling, bell-shaped, trill) |
| timbre | harmonic proportions, formant (approximate vowel), noise share |
| envelope | attack and decay |
| vibrato | depth and speed |

Presets per emotion, chosen to be **clearly distinct** (listeners classify by category):

| Emotion | Contour | Tempo | Register |
|---------|---------|-------|----------|
| Joy | fast rises, trills | fast | high |
| Curiosity | final rise (question) | medium | medium |
| Surprise | upward jump, short | very short | high |
| Sadness | slow descent, vibrato | slow | low |
| Anger | short jerks, noise | fast | medium-low |
| Fear | tight trills, trembling | fast | high |
| Fatigue | long descent, breath | very slow | low |

The baby-stage babbling ([`../requirements/cycle-de-vie.md`](../requirements/life-cycle.md)) uses the sound
gestures of the vocalisation synthesiser, with no text and no speech engine; the contours above can be used at any age.

## Cozmonaute library

An own reaction for each reaction of the companion, of the games, of the life cycle and of interactions (greeting, curiosity,
joy, sadness, surprise, fear, annoyance, hesitation, sleep, waking, birth, victory, defeat, birthday,
gift, fatigue, whim, praise…), each with its variants; the application's resources, if they are
prepared, can be added to them, but never required.

## Editor (creations)

The Studio's graphical editor exposes the face (eyes included), head, arm, lights and sound tracks of the v2 timelines.
It lets you add, move and delete keyframes, choose a curve and generate a vocalisation by
emotion, intensity and pitch. The arrow keys move the selected point by 100 ms (Shift: 10 ms); Delete removes it.
The form controls remain usable on a phone.

The generator can be listened to in the browser; the visual preview without a robot is silent and shows the rendered faces,
the head/arm gauges, the lights and the limits applied. It does not simulate the speaker's response or
the physical movement of the motors. Saving, reopening, downloading, protected playback and Stop are wired.
The v1 recipes stay readable and downloadable; their editing goes through the API.

In Companion, "His voice, his words" exposes the vocalisation setting, the speech tier, the dated vocabulary
and the last expression. The validation protocol distinguishes the software evidence
from the [physical validation procedure](evaluation-protocols.md#wave-7-validation--voice-speech-and-editor).

## Tests without the robot

Validation (bounds, durations, tracks); curves (values at the ends, monotonicity of `in_out`, bounded overshoot of
`back_out`); compilation (one image per frame, sound aligned to the frames, head and arm segments within the limits);
variation reproducible with a fixed seed; bounded modulation; interruption (no frame of the reaction after the stop on the
sending side); cost (compiling a 2 s animation in under 20 ms, per-frame rendering in under 2 ms); no
dependence on the application's resources for the library's reactions.


## Session wiring — wave 7

`vocalizations.py` (`vocalises` = vocalisations) synthesises seven emotions, with a maximum duration of 2.7 s, bounded level,
and start/peak/end metadata. The babble consonants only shape sound
gestures; they are not a phonetic engine. Useful band, pitch limits,
compression and gain are provisional constants, to be measured on the speaker.
The personality (pitch and timbre) is derived from the robot's number and then stored.
The current hardware volume stays applicable to all sounds; no reaction raises it.

The session replaces a reaction's audio when a speech or a vocalisation is available.
Disabling vocalisations keeps the clip's own sound and only removes the companion's vocalisation
packets already waiting, without interrupting a speech or a creation.
The maximum of the vocal envelope is aligned, to within one frame, with a real change
of the displayed face at a keyframe written in the clip (excluding interpolation images),
or with the start of a head or arm command close to this peak.
This guarantees neither the physical position reached by the motors, nor a syllable-by-syllable match.
The audio may wait for a later accent; the visual tracks may be shifted together
by at most 100 ms, with no shift for urgent reactions. If a clip that is too short offers
no reachable accent, its last accent is kept and the peak may arrive after it.
All the tracks share the 30 Hz grid and the animation controller. The perceived
synchronisation and the accents of the original animations remain to be validated by listening.
Stop cancels the whole clip and invalidates work still being prepared. Night stays silent.

The first-name facts only contain counters and dates: the first name and identifier are
rebuilt from the person subject, masked by the memory server when name sharing
is disabled. Corrupted voice rows can be replaced without blocking the following
writes; an unknown version of the voice identity is kept.
Before playing a creation, a second measurement refuses pose changes exceeding
3° of head or 3 mm of arm (provisional telemetry tolerances).

Automatic speech uses the pure planner `speech_development.py` (`parole` = speech): effective age, life stage
and visits/games/skills determine the tier. The only words available come from
factual exposures; a first name also requires an identity that is still enrolled.
The sentences are short templates with no claim of understanding. Without Piper installed,
a planned speech becomes emotional babble. Manual synthesis keeps its voice choice.
The usage is recorded after the planned end and the queue drain; a known interruption
cancels this recording. The versioned vocabulary is stored as atomic facts; the
first names follow the erasure of their person. A new exposure keeps the word's acquisition date;
the "before" erase removes the old words while keeping the identity and the voice setting. After a full
erase, no voice save takes place before the next connection. A setting chosen
offline stays pending until it is actually saved.

### Available commands

| Command | Data | Result |
|---|---|---|
| `voice_settings` | `vocalisations: bool` | voice state, available without a connection |
| `companion_settings` | `vocalisations: bool` (optional) | same setting during the session |
| `creation_preview` | v2 `document` | face/pose/light frames, sounds, messages; without a robot |
| `creation_save` | `document` | validation, saving in the existing store with its compiled clip, canonical document |
| `creation_load` | `name`, `kind` (animation by default) | validated document |
| `creation_play` | v2 `document` or saved `name` | playback through MotionGate, origin `interface` |

The `voix` (voice) status contains `vocalisations`, `stade` (stage), `vocabulaire` (pronounceable words)
and `derniere_parole` (last speech: `type`, `texte` (text), `emotion`). The text stays empty in case of a sound fallback.
Preview and saving work offline; playing requires an awake session, recent
telemetry and the absence of a game, program or navigation.

### Media of the v2 timelines

The media recognises `Timeline` and compiles it with a provider of the catalogue sounds: the console's signals
(stored as PCM), sound creations and media of the original catalogue (resolved at playback) and original sound
events (kept as WWise ids). The duration, the sound and the announced movements of the catalogue come from the
compiled clip's sidecar; an invalid document is ignored by the catalogue.
At the playback boundary, the player receives the measured head and arm positions,
then limits the movements by segments of 66/67 ms. The preview uses the neutral pose.
Playback is prepared outside the session lock; before playback, the session checks
again the connection, Stop, the current activity, the telemetry and the measured pose.
The wheels are never commanded by a v2 timeline.

Two limits apply together: at most 2,000 keyframes and 256 KiB of JSON.
A large track of faces expanded into 43 parameters can reach the byte limit
before the point-count limit. Identical consecutive face poses are merged,
keeping the last hold point before a change to preserve the trajectory.
The preview options must be named; an unknown option is a creation error.
The preview still renders the timeline's parameters directly (at most 121 frames): it is not compiled.

The WAV export contains the mix with its initial silences. The `.bin` export is the stored FlatBuffers clip and
the `.zip` export adds the creation's own sounds (see below).

## Creations as FlatBuffers clips

*Implemented on `feat/creations-flatbuffers` (stacked on the PyCozmo stack, fork PR #43); robot trial pending.*

The JSON stays the editing format (editor, preview, undo). `creation_clips.py` compiles a creation, v1 recipe or v2
timeline, into one `pycozmo.anim_encoder.AnimClip` inside `AnimClips`, the format of the original `.bin` files.
Playback reads the stored bytes back with PyCozmo, builds the `PreprocessedClip` with
`PreprocessedClip.from_anim_clip` and mixes the sound with PyCozmo's `AnimAudioRenderer`, as for original clips,
then goes through `MotionGate` (Stop priority, supervised playback and the 600 ms wheel timeout unchanged).

| Creation track | Keyframe | Notes |
|---|---|---|
| face (`params`, 43 `parameters`) | `AnimProceduralFace` | centre x/y, scale x/y, angle, 19 values per eye; 32-bit floats |
| head (`angle_deg`) | `AnimHeadAngle` | `durationTime_ms` = time to reach the angle; one per two frames |
| lift (`height_mm`) | `AnimLiftHeight` | same |
| lights (`color`) | `AnimBackpackLights` | the colour on the five lights, lit until the next change (PyCozmo switches them off at `trigger + duration`) |
| v1 `wheels` | `AnimBodyMotion`, `AnimRecordHeading`, `AnimTurnToRecordedHeading` | copied from the source clip |
| v1 `events` | `AnimEvent` | copied from the source clip |
| sound | `AnimRobotAudio` | WWise id of an original event; else an id from 2^40 |

**Curves.** The format has no curves, and PyCozmo shows a procedural face only at its keyframe's time. A timeline is
therefore sampled at every frame and baked: a face keyframe at each change, a lights keyframe at each change of
colour, a head or lift keyframe every two frames holding the curve's value at the end of the segment. The motor
speed limit depends on the robot's pose at playback, so it is applied then (`retarget_motion`), with the
first authored keyframe of each track kept in the sidecar: before it, the curve starts from the measured pose, as
the editor has always done.

**Sound ids.** A sound that is not a WWise event takes the id `2^40 + the first 40 bits of SHA-256(key)`, where
the key says what the sound is (`voice:{…}`, `signal:<name>`, `sound:<creation>`, `media:<id>`), so the same sound
keeps its id across saves and creations. PyCozmo never looks these ids up in the sound banks. At playback the
console registers each one on the renderer (`register_sound`) for the time of one mix; a sound creation draws its
variant then, so every keyframe still draws its own.

**Storage.** Next to `animations/<name>.json`: `<name>.bin`, `<name>.bin.json` (format, compiler version,
SHA-256 of the recipe and of the `.bin`, duration, catalogue flags, sound ids, motor limits and first keyframes,
sound end and peak limit, sound cues) and `<name>.<id>.wav` (mono 16-bit, 22,320 Hz) per voice or signal, at most
60 s per animation. Sound creations and media are resolved at playback: the resources are never copied. Each file
is replaced atomically, the sidecar last; a reader checks the sidecar first. A clip that is missing, damaged,
compiled from another JSON or by another compiler version is compiled again on first use and stored when the JSON
is the stored one; an unsaved document from the editor compiles in memory. Deleting a creation removes its files.

**Export.** `<name>.bin` is the stored clip (`pycozmo_anim info` reads it). `<name>.zip` holds the clip, a WAV of
each of its own sounds (a variant of each sound creation, media decoded), `sounds.json` (id → file) and a README;
PyCozmo's `Client.play_anim` plays it after `register_anim_sound` for each sound. Speed limiting, the cut at the
timeline's end and the peak limit are the console's: PyCozmo alone plays the clip as stored. Importing a `.bin`
(an original clip, say) as a starting point for the editor is not implemented.

**Equivalence** (`tests/unit/test_creation_clips.py`, against a copy of the former compiler): for every curve,
every track and several starting poses, the same head and lift packets, the same light colour at every frame and
the same sound within 1 LSB. Deliberate differences:

- faces go through 32-bit floats: now and then an edge moves by a pixel (one image in the tests, 10 pixels);
- lights are sent when they change, not at every frame, and the final switch-off is `0` rather than the alpha flag
  alone;
- PyCozmo starts a sound at `round(t × 22.32)` samples: a sound on a frame that is not a multiple of 100 ms starts
  7 samples (0.3 ms) away from the frame boundary;
- the clip ends 20 frames after its last sound frame, as original clips (one frame earlier than before), and
  sends no silent sound frames before the first sound or after the last;
- the peak limit applies after PyCozmo's soft saturation (above 80 % of full scale);
- an original sound event plays inside the clip's mix with its leading silence, and a sound creation made of an
  event plays that event in the mix, instead of a trimmed rendering of the event alone.

A v1 recipe gives byte-identical packets before and after the FlatBuffers round trip.

**Built-in choreographies** (`resources/sequences/*.json`) are not compiled to FlatBuffers. Six of the nineteen
draw faces that `AnimProceduralFace` cannot express (the rectangle faces, the screen off, sparkles, a masked eye,
a vertical offset), so they would keep another path anyway. For the others the result would not be the same: lights
would gain the alpha bit, the tones would move by 7 samples on two frames out of three, and their frozen wire
fingerprints and the companion's hot path would change before any robot trial.

## Reaction selection trial (15 December 2026)

Physical and game situations declare local triggers. Handling uses fixed
prepared tracks under the [motion contract](motion-protection.md).
When the freeplay flag is on, the mean of confidence, playfulness and calm
selects Happy above 0.35 and Sad below −0.35. A return threshold of ±0.25
limits oscillation. Head-angle matches take precedence, then the preferred
mood, then Default. Selection avoids the last clip and uses a 60-second
fallback cooldown when alternatives exist. The session tracks selection
time, so a refused clip can also cool down. See the
[trial scope](alive-behavior.md#implementation-status).
