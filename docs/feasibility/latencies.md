# Latencies

*Feasibility study. How long is it from an event (a tap on a cube, a moving finger) to Cozmo's visible
reaction? Targets are in [`evaluation-protocols.md`](../specs/evaluation-protocols.md#latency).*

## Camera path pipeline

| Stage | Duration | Status |
|-------|----------|--------|
| Frame interval (≈ 15 frames/s) | 0 to 67 ms (waiting for the next frame) | public |
| Exposure, JPEG compression, Wi-Fi transmission in chunks | unknown; image chunks have no usable timestamp on this firmware | to be measured |
| PC processing (face detection, hand detection, tracking) | a few ms to 20 ms per frame depending on the model | to be measured ([`vision.md`](vision.md)) |
| Decision and command | < 5 ms | assumption |
| **Displaying a new face, normal path** | **≈ 230 ms** nominal lead: face images share the sound stream, which PyCozmo keeps 7 frames (at 30 frames/s) ahead of the robot; jitter and `LEAD_SLACK = 3` can increase this delay | **verified in the code** (`anim_controller.LEAD_FRAMES = 7`), visible delay to be measured |
| **Gaze via `ReactiveFace`, at rest** | Latest command selected at the next tick, new images limited to 15/s; target of a 2-frame lead, after the previous lead drains | implemented without modifying PyCozmo; **provisional, not measured on the robot** |
| Head or wheel movement | direct command, outside the animation stream | verified in the code |

**Conclusion**: a reaction **through movement** (head, body) can target 150 to 300 ms; a reaction **through the eyes**
currently incurs almost a quarter of a second more. For gaze that follows a finger (D1), this is unacceptable as it stands.

## What can reduce eye latency

1. **`ReactiveFace` adapter**: without sound or a clip, target a 2-frame lead instead of 7. Gaze is selected
   at the controller tick, without queuing old positions. Before media, fill the normal lead
   with silence, then let PyCozmo consume its queue intact. Sound start may be delayed;
   the adapter never cancels it. The 2-frame threshold remains provisional, to be measured on the robot.
2. **Anticipation**: predict the target's position 0.3 to 0.5 s ahead (constant speed). Effective for
   steady movement, wrong at every change of direction.
3. **Let the head lead**: for fast movement, the head (direct command) follows and the eyes complement it.

Verdict for D1: **C** — feasible if reactive face mode (1) delivers; otherwise, gaze that follows
slow movements only (2 and 3).

## Path implemented without modifying PyCozmo

Reading PyCozmo's client (`client_upstream.py` and the `pycozmo/client/` mixins) and `anim_controller.py`
reveals three possibilities:

- `Client.display_image()` encodes the image then calls `AnimationController.display_image()`, which adds it to
  `queue.image_queue`. This is not immediate display. During a clip, adding an image alone can also
  misalign image/sound/command slots; the adapter does not do this.
- `Client.play_anim_ppclip()` starts with `cancel_anim()`, clears all three queues and sends `EndAnimation`.
  This path suits `robot.py` sequences, but would interrupt sound for every gaze change.
- `conn.send(DisplayImage(...))` would bypass the controller's counters and scheduling. No path
  documented in this code guarantees that this packet gets ahead of frames already received by the robot. It is
  therefore not a usable immediate display path alongside the audio stream.

`cozmonaute/reactive_face.py` (reactive face) uses hooks **on the instance** of the current controller:

1. `queue.get` selects the latest gaze when PyCozmo requests its next frame. Parameters are
   rendered by `sequences.procedural_image()` (procedural face, even lines at 128 × 32), encoded by
   `ImageEncoder` and returned as `DisplayImage`. Gaze never enters the three media queues.
   Only one parameter set remains pending; a newer request replaces the old one. A snapshot of the last
   rendered gaze is repeated in the 30 Hz stream; **new** renders are limited to the camera rate (15 Hz).
   Selection happens under locks, then rendering and encoding happen outside the adapter and
   queue locks. `set_gaze()` copies its parameters under a short lock; it neither renders nor transmits an image.
   After rendering, the locks are reacquired to recheck media priority and ensure there has been no clearing,
   replacement or expiry. Media arriving during rendering retains priority; the command remains
   pending if it is still current. Rendering remains synchronous on the controller thread: its duration may delay
   that tick, including the first packet of a sound that arrived in the meantime. This cost remains to be measured on the target PC;
   releasing locks alone does not guarantee a bounded tick duration.
2. `frame_sleeps` targets `IDLE_LEAD_FRAMES = 2`, `IDLE_LEAD_SLACK = 0` only when gaze owns the screen.
   PyCozmo's normal constants do not change. An existing lead of 7 drains by waiting
   two periods between some frames: no flushing of the robot's buffer, hence no artificial sound skip.
3. As soon as media is queued, normal scheduling resumes. If the lead was reduced, `queue.get` temporarily
   returns empty frames (silence and the last image), **without removing any media slot**,
   until `LEAD_FRAMES` is reached. This filling even precedes `StartAnimation` for a clip with sound; the
   controller then keeps its normal pace throughout the clip. PyCozmo's byte budget and audio protections
   still apply. The adapter adds no `EndAnimation`, cancellation or motor command.
4. Gaze also waits for silent clips, an explicit image, disabling of the procedural face and
   playback of the final audio frames **already sent** (`AnimationState` counter). The `playing_audio` state
   alone is insufficient: it becomes false before the buffer finishes audibly playing. Without counter feedback, the adapter
   keeps the normal pace; after observing a sound, it waits for feedback confirming playback.
   Without a fresh observation for `GAZE_STALE_SECONDS = 0.5` seconds (**provisional**), active and
   pending gaze expire, and the background resumes. `clear()` and queue cancellation preserve a timestamp barrier
   that rejects earlier or simultaneous camera results, and also invalidate renders in progress. The
   integration must retain the observation's timestamp for asynchronous processing.
5. `_send_frame_packet` observes actual sending to PyCozmo's connection path and keeps at most 300 samples
   of first sends (`FaceLatencySample`). Repeats of the same image do not create samples.

At stable rest, the adapter's theoretical contribution is a selection wait of 0 to 67 ms and
about 2 to 3 buffer periods (67 to 100 ms), plus rendering, transport and the robot. This calculation **is not
a measurement of REG-04**. At the first gaze or after sound, the buffer may still contain the normal lead.
Images already sent cannot be replaced; only local commands not yet selected can be.
Filling before sound nominally adds up to 5 periods (about 167 ms) of waiting before playback,
excluding waits for buffer space and transport. Audible continuity must be verified using the
[validation protocol](gaze.md#validation-of-the-reactive-path-on-a-robot).

The code does not yet connect the adapter in `robot.py`: this integration belongs to gaze wiring.
Tests use the real `AnimationController` with a fake client without a socket; they prove
neither physical latency nor the absence of gaps attributable to Wi-Fi or firmware.

## Minimal PyCozmo API proposal

A shorter mode is therefore possible with the current code, but requires four method interceptions on
an instance and access to internal state. To make it a maintainable API, without modifying the protocol:

1. Add a `latest_face` slot to `AnimationController`, protected by the queue lock, and a
   `set_reactive_face(DisplayImage | None)` method. A new value replaces the previous one; no insertion into
   `image_queue`. `cancel_anim()` must clear this slot.
2. In `_run_frame()`, select this slot after checking for the absence of media/clips/explicit images,
   before `_get_face_image()`. Keep one audio/silence frame and one image per period, as well as existing
   counters; notify the send time with a local command identifier.
3. In `frame_sleeps()`, choose an instance-specific lead and slack: 2/0 for this idle mode, current values
   7/3 for media. Before removing the first media slot, fill with silence up to 7, **before
   `StartAnimation`**; do not rely on catching up after this packet, since `streaming_animation` then prevents
   burst sending. Keep the `BUFFER_BYTES` check and the wait for actual audio completion.
4. Make the filling decision, frame selection and media addition atomic under the queue lock;
   add equivalent tests for audio priority, replacement and resumption. Expose a disabling method
   that restores the procedural face without cancelling media.

This proposal removes the adapter's interceptions; it does not promise to replace an image already
in the robot's buffer. Even more immediate display would require a firmware command that replaces
only buffered images while preserving sound; this capability has not been established here.

## Radio path (cube)

"Tapped" and "moved" events are computed by the robot from the cube's accelerometer and arrive over
radio then Wi-Fi. No public latency measurement. The reaction (light, sound, head) uses direct commands, except
for an animation that goes through the stream (including sound): an animated reaction also incurs the 7-frame lead.

Verdict for the radio path ≤ 300 ms: **M** — to be measured (step 0), with immediate reactions through lights, head or
short sound rather than animation.

## Touch path

Taps are detected using accelerometer measurements in each robot state (detection verified on
a robot; state frequency to be measured). The same caveat about animations applies.
Verdict: **M**.

## Sources

- PyCozmo code (`anim_controller.py`, `LEAD_FRAMES`) as of 26 November 2026. On a robot that day, phrases
  lost their middle with a 14-frame lead and remained complete with 7, 4 and 2; an earlier trial produced
  choppy sound with 3 or 8.
- PyCozmo, [Cozmo Functions](https://pycozmo.readthedocs.io/en/latest/external/functions.html) (camera ≈ 15 frames/s).
