# Original sequence catalog

This folder contains Cozmonaute's choreography, independent of Anki resources.
`catalogue.json` indexes the files in presentation order and their aliases.
Each file describes a sequence or a sound signal. They ship with the Python
package and remain available without `--resources`.

The model follows the clips in Anki `.bin` files: an identifier and tracks of
timestamped keyframes, with a duration for movements. Local `.bin` files are
FlatBuffers containers already read by PyCozmo; this catalog keeps editable JSON
sources for original faces (masked eye, sparkles, etc.) and synthesized sounds.
It contains no data extracted from Anki animations.

## A sequence

```json
{
  "version": 1,
  "id": "rea:example",
  "label": "A curious look",
  "kind": "animation",
  "face_renderer": "procedural",
  "tracks": {
    "face": [
      {"at_ms": 0, "params": {}},
      {"at_ms": 300, "params": {"look": 0.7}},
      {"at_ms": 900, "params": {}}
    ],
    "head": [{"at_ms": 300, "duration_ms": 400, "angle_deg": 10}],
    "lift": [],
    "sound": [{"at_ms": 300, "tone": {"start_hz": 440, "end_hz": 660, "ms": 180}}],
    "lights": [{"at_ms": 0, "level": 2}, {"at_ms": 900, "level": 0}]
  }
}
```

- `kind: animation` exposes the sequence in the public catalog; `lifecycle`
  reserves it for the life cycle and `companion` for session reactions
  (a gift show or a response to his name), without an entry in Studio.
  The `lifecycle` field links a sequence to `wake`, `sleep`, `reunion` or
  `birth:<variant>`; birth variants are discovered from this field. The historical
  alias `rea:naissance` is declared in the index with the `birth` transition.
- `face_renderer: procedural` uses `lid`, `lower`, `droop`, `look`, `height`,
  `width`, `shift_x`, `shift_y`, the parameters of one eye in `left`/`right`,
  and `dark`, `hide_left`, `hide_right`, `offset_y`, `sparks`.
  Sparkles are `[x, y, radius]` triples on the 128 × 32 image.
  `rectangles` preserves the old simple faces (`openness`, `offset`).
- All tracks are sorted by `at_ms`. The mandatory `face` track starts at 0;
  the others may be absent. Each keyframe gives a complete face state:
  omitted parameters return to their neutral values.
- `head` gives an angle in degrees and `lift` a height in millimeters, with
  `duration_ms`. The `still` mode removes these two tracks, keeping the eyes,
  lights and sound. No wheel track is accepted.
- `tone` gives the start and end frequencies and the duration `ms`; `level`,
  `vibrato`, `noise` and `seed` are optional. The seed makes the sound reproducible.
- `lights.level` preserves the existing library's blue level, from 0 to 255,
  applied to the five backpack lights.

The reader checks the format, tracks, times (0 to 30 s), angles (-25° to 44.5°),
heights (32 to 92 mm), face parameters and sound parameters before compilation.
Procedural sequences snap to PyCozmo's frame timing (keyframes at `round(i * 1000 / 30)` ms,
the frames in which PyCozmo plays them at 30 frames/s). The two rectangular faces keep their
historical timestamps.

## A sound signal

Files named `signal_*.json`, with type `sound`, describe a sequence of frequencies,
the level, note duration, silence between notes, and attack and release durations.
Times are in samples at the robot's audio rate (22,320 Hz), preserving the historical
signals exactly. A signal and an animation may share an identifier: the two
catalogs are separate.

## Adding or editing

1. Edit the relevant JSON, or create a file and add its name to `files` in
   `catalogue.json`. No Python choreography function is needed.
2. Restart the application: the index is loaded once at startup. The catalog
   can therefore be inspected without rendering images or synthesizing sound.
3. Run the catalog, media and life cycle tests before trying it on the robot.
   Errors cite the relevant file.

`sequences.py` compiles the tracks; `sequence_render.py` draws faces and synthesizes
tones; `sequence_catalog.py` loads and validates the resources.
The `sequences-v1-wire.json` tests freeze frames produced before this migration
(revision `f86f5c1`). When choreography changes intentionally, review its reference
fingerprints alongside the corresponding rendering.

Unlike the user's creations, these sequences are rendered directly and not compiled to FlatBuffers clips:
some faces (rectangles, screen off, sparkles, masked eye, offset) have no FlatBuffers keyframe, see
[the animation spec](../../../docs/specs/animations-sounds.md#creations-as-flatbuffers-clips).
This format preserves the current keyframe playback. Curves, blending and modulation
described in `docs/specs/animations-sounds.md` remain separate developments.
