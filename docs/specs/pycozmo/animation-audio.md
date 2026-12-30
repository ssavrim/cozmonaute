# Sound of animations

Specification of the playback of `RobotAudio` keyframes. Implemented by `pycozmo_ext.wwise_audio` (fork);
sound banks are read as described in `wwise-banks.md`.

## RobotAudio keyframe

Fields: `audioEventId` (list of 64-bit integers: Wwise event identifiers, or registered sounds,
below), `probability` (list, optional), `volume`, `hasAlts`. A negative identifier is a 32-bit
Wwise identifier stored as a signed integer and is read modulo 2^32; identifiers from 2^32 are never
looked up in the sound banks.

- Without `probability`, each event has probability 1/N.
- With `probability`, its length must equal the number of events and its sum must not exceed 1;
  otherwise the keyframe is invalid and skipped (logged).
- Each time the clip is rendered, draw `r` uniformly in `[0, 1)`; play the first event whose
  cumulative probability exceeds `r`; if none, the keyframe is silent. A keyframe plays at most
  one event.
- `hasAlts` has no effect.
- `volume` multiplies the linear gain of everything the event plays.

## Event resolution

An event is a list of actions, each with an optional delay (DelayTime property, ms, plus its
randomizer range). Times are relative to the keyframe.

| Action | Effect |
| --- | --- |
| Play | Voices for the target object (below), starting after the delay plus the target's InitialDelay (s) |
| Stop | At its time, the voices it addresses fade out over TransitionTime (ms, default 30 ms) |
| Seek | Starts the voices of its target at a position (relative: fraction of the duration, `value + uniform(min, max)` limited to [0, 1]) |
| others | Ignored, logged |

Stop scopes: element (the voices of the target), all, all except the listed objects.
A voice is addressed by an object if the object is on its resolution path or is an ancestor of
an object on it.

Resolution of a target (depth at most 8, cycles refused):

| Object | Voices |
| --- | --- |
| Sound | One voice playing its media, `Loop` times (absent: once; 0: until stopped) |
| Random/sequence container, no loop | The voices of one child chosen as below |
| Random/sequence container, looping | One voice: a new child chosen for each iteration, `loop count` times (0: until stopped) |
| Switch container | The voices of the nodes of its default switch, or of its first child |
| Layer container | The voices of all children, simultaneously |
| Other (music, missing) | None, logged |

Choice of a child (state kept per container until `reset()`):

- **Sequence**: the next item of the playlist, starting over after the last.
- **Random, standard**: weighted draw among playlist items, excluding the last
  `min(avoid repeat count, n − 1)` choices.
- **Random, shuffle**: as standard, but each item is chosen once before any is chosen again.
- Items of weight ≤ 0 are not drawn unless all are; then the draw is uniform.

Media parameters, from the sound and its ancestors (parent chain): volume and make-up gain (dB)
add up; pitch (cents) adds up; LPF and HPF add up, limited to 100. Randomizer ranges add a
uniform draw in `[min, max]` to the property of the object that has them.

Effects of a sound: the effect slots of the nearest of the sound and its ancestors that overrides
its parent's effects, or else of its top ancestor; bypassed slots are left out. Output bus of a
voice: the first bus that its object or one of the object's ancestors sets.

## Registered sounds

`AnimAudioRenderer.register_sound(event_id, samples, sample_rate, volume=1.0)` (a
`SoundRegistry`) gives a sound to an event identifier; use identifiers from 2^40, which no Wwise
event can take. Samples are int16, or floats in [−1, 1]; stereo is mixed down; they are resampled
to 22,320 Hz as below. A registered sound replaces the event of the sound banks that has its
identifier. For an identifier that is neither registered nor in the banks, the renderer calls its
`custom_sound(event_id)`, if any, which returns `(samples, sample_rate)` or None.

A registered sound plays as one voice from the keyframe's time, with the keyframe's probability
draw and `volume` times the registered volume, without effects or bus; a Stop of scope "all"
stops it.

## Rendering

- Media: `<audio dir>/**/<source id>.wem`, else media embedded in a bank. Decoded to mono PCM by
  `audio.decode_wem()` (`pycozmo.audiokinetic`; WWise Vorbis needs the codebooks of
  `cozmonaute-resources download`), at most 60 s. Media that cannot be decoded are logged and not played.
- A media played more than once that has a loop region (the first loop of its `smpl` chunk) plays,
  as in WWise, from its start to the end of the region, then repeats the region, and plays on to
  its end after the last repeat; a media that loops until stopped never plays its tail.
- Each media is resampled to **22,320 Hz** and pitched in one step: a pitch of *c* cents
  resamples it from `rate × 2^(c/1200)`. The resampler is band-limited: Kaiser-windowed sinc
  (β 6.5, 12 zero crossings each side), cut-off at 45 % of the lower of the two rates, so that
  nothing above 22,320 / 2 Hz folds back (a 15 kHz tone of a 48 kHz media is −92 dB).
- It is then filtered by one-pole (6 dB per octave) low-pass and high-pass filters. A value *v*
  (0–100) maps to a cut-off with Audiokinetic's table ("Associating low-pass and high-pass filter
  values with their corresponding cut-off frequencies", Wwise Help): LPF falls in a line from
  20 kHz at 0 to 7 kHz at 30, then by a constant ratio per step to 17 Hz at 100; HPF *h* cuts where
  LPF 100 − *h* does (HPF 20: 95 Hz). A low-pass cut-off above 95 % of 11,160 Hz is not applied.
- The passes of the media (loops) then go through its effects as one signal, and only then is the
  volume applied, as Wwise applies the volume of a voice when it mixes it into its bus.
- Effects: the **Wwise Compressor** (plugin `0x006C0003`) is rendered. Parameters: threshold (dB),
  ratio, attack (s), release (s), output gain (dB). RMS level detector (time constant 23.2 ms); the
  gain reduction, in dB, moves towards `(level − threshold) × (1 − 1/ratio)` with the attack time
  when it grows and the release time when it shrinks (coefficient `exp(−2.2 / (time × rate))`);
  the output gain follows. Each voice starts with a compressor at rest. The other effects
  (Harmonizer, Expander, Parametric EQ, Peak Limiter, plugins of other companies) are not
  rendered; this is logged at debug level.
- A voice ends when its media ends, at a Stop that addresses it (fade), or, if it loops until
  stopped and nothing stops it, at the end of the clip with a 30 ms fade. The end of the clip is
  the latest `trigger + duration` of its keyframes.
- A Seek applies to voices that start at most one frame before it.
- Voices are summed by output bus. Each bus, from the deepest up, goes through its effects (as
  above), then into its parent bus; buses without a known parent are summed. Above 80 % of full
  scale, the result is softly saturated.
- The mix is cut into frames of 744 samples; frame *i* is sent as `OutputAudio` (µ-law) at
  `round(i × 1000 / 30)` ms of the clip; silent frames are not sent.
- Source plugins (generated sounds without media) are not rendered; this is logged.

## Picks

`AnimAudioRenderer.mix_with_picks(clip, seed=None)` returns an `AudioMix`: the samples of `mix()`,
the log, and one `AudioPick` per RobotAudio keyframe in time order: time, chosen event (None if
none), status, media played, whether a registered sound played, and a detail. `render()` returns
the picks too (`AudioTrack.picks`).

| Status | Meaning |
| --- | --- |
| `PLAYED` | At least one sound played |
| `SILENCE` | The probability draw chose no event |
| `INVALID` | Invalid keyframe |
| `NOT_FOUND` | The event is in no bank and no sound is registered for it |
| `NO_SOUND` | Only stops or seeks, empty containers, objects or source plugins that are not rendered |
| `MEDIA_MISSING` | A media is neither a `.wem` file nor embedded in a bank |
| `DECODE_FAILED` | A media could not be decoded |
| `NO_CODEBOOKS` | The Vorbis codebooks of `cozmonaute-resources download` are missing |
| `READ_FAILED` | A media could not be read |

## Resources

The banks and media are searched for in the audio directory and all its subdirectories: the original
resources have banks in `cozmo_resources/sound/AudioAssets` and `AudioAssets/English(US)`. An event
that is in no bank is reported once with a warning.

## Integration

`Client.play_anim()` and `play_anim_group()` play clips with their sound, unless `allowed_types`
excludes `AnimRobotAudio`. `Client.load_anims()` creates an `AnimAudioRenderer` for them. Sounds that
it cannot read, e.g. without the codebooks, are left out with a warning. If it cannot load the sound
banks, or finds no event in them, upstream's `anim_audio.AnimAudioMixer` replaces it: it picks among the sounds of an event at random and ignores the weights, sequences, volumes,
pitch, filters, loops, stops and seeks above. Both have the same `mix()`, so
`cli.anim_audio_mixer` accepts either; `None` plays clips without sound.

`Client.register_anim_sound(event_id, samples, sample_rate, volume=1.0)` registers a sound in
`Client.anim_sounds`, which the renderers that the client creates share. Without a mixer (no
sound resources), it creates a renderer without banks, which plays registered sounds only.
Upstream's `AnimAudioMixer` does not play them.

`Client.play_anim_ppclip()` puts a keyframe in the frame of 1000/30 ms closest to its time. If an
`OutputAudio` packet of the clip falls in a frame that already has one, it goes in the next frame
without one, and a warning is logged, instead of replacing the first packet (keyframes on a 33 ms
grid fall twice in the same frame about every 100 frames).

`PreprocessedClip.from_anim_clip(clip, audio=renderer)` adds the `OutputAudio` packets to the
clip, unless `allowed_types` excludes `AnimRobotAudio`. `AnimationLibrary.enable_audio()` creates
a renderer for the library's sound banks.

## Limitations

Music objects, source plugins, RTPC, states, HDR, ducking and effects other than the Compressor
are not played; switches use their default. The Compressor follows the parameters of the banks
with an RMS detector, a model of Wwise's rather than a copy. The sound banks do not route the
robot's buses (`Cozmo_Robot`) to the buses that carry Anki's output plugin (`Robot_Bus_1` to `4`,
which also hold two Parametric EQs and a Peak Limiter): these are not applied.
