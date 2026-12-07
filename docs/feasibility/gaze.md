# Gaze

*Feasibility study. Can Cozmo's eyes follow a finger convincingly (D1), and can the head and body take over (D2)? More
broadly, how can the gaze be made to feel alive (B1, B2, B6, A1)?*

## What exists

- PyCozmo procedural face: position, scale and angle of the face, parameters for each eye; generated blinks and
  saccades; 30 frames/s (checked in the code).
- 128×64 screen of which every other line is lit at a time: 128×32 effective. A one-pixel shift is hard to see; the
  useful range of the gaze is a few dozen pixels horizontally.
- Nominal delay of about 230 ms due to the lead of the default animation stream ([`latencies.md`](latencies.md)).
- `ReactiveFace(client)` allows a short lead at rest without modifying PyCozmo: last selected gaze taken at the
  controller tick, new frames limited to 15/s, priority to clips and sound. Implemented and tested with a fake
  client; visible latency and sound continuity **to be validated on a robot**.

## What the research says

- Disney Research obtained a gaze judged very lifelike with a **layered** architecture: background behaviours
  (breathing, blinks, saccades, small head movements) and attention states (reading, glancing, engaging, greeting a
  familiar person) chosen according to a motion-based curiosity score. The key points: **mutual gaze** and background
  behaviours that are always present. No quantified study published.
- People prefer a robot that **follows their gaze** (study in natural interaction with mobile eye tracking).
- In humans, the eye follows a slow target continuously and catches up with a fast target through saccades; a saccade
  starts about 200 ms after the change (classic order of magnitude).

## Chosen design

1. **Layers**: background (blinks, saccades, micro-movements) → attention (target chosen by curiosity: motion, face,
   novelty, habituation) → expression (character states).
2. **Eyes first, then head, then body**: the eyes cover the centre of the image; beyond a threshold, the head turns;
   if the target leaves the field of view, the body pivots (shared protection).
3. **Anticipation** of the target (constant speed) to compensate for the remaining delay.
4. **Reactive face mode** through an adapter (short lead when no sound is playing): the main condition, to be
   validated.

## Verdicts

| Requirement | Verdict |
|-------------|---------|
| Lifelike background gaze, attention to a face, mutual gaze | **F** (existing + layers) |
| Eyes that follow a finger or a cube with a delay ≤ 250 ms | **C**: reactive adapter implemented, result to be measured on a robot |
| If the condition fails | tracking of **slow** movements only (≤ 20 cm/s at 30 cm), head resting |
| Head then body taking over | **F** (direct commands, shared protection for the body) |

## Wiring contract

Create a single `ReactiveFace(client)` per connection, preferably before the controller starts, then call
`set_gaze(params, now)` with a complete snapshot of the parameters of `sequences.procedural_image` (`sequences` = the
animation sequences module): for example `{'shift_x': 8, 'shift_y': -2, 'lid': 0.1}`. The positions use the units of
the procedural face, not normalised camera coordinates. Attention computes and bounds these positions upstream; the
adapter chooses neither a target nor an expression. Blinks and the other layers must be composed into these
parameters during tracking: the background face resumes when the gaze is cleared or expires.

`now` comes from `time.monotonic()` on the PC, like the internal clock. The method transmits nothing directly: it
replaces a single pending command, and the controller returns it at its next available tick. After a recent render,
the latest setting waits at most for the next available camera interval; camera results dated before the last
request are ignored. For asynchronous processing, keep the monotonic date of the observation (camera reception on the
PC), without replacing it with the date the processing finished: an old observation must remain identifiable after a
Stop. Requests during a sound are held back, without modifying the image/sound/command slots of its clip. A silent
clip also keeps priority. The active gaze and the pending command expire after `GAZE_STALE_SECONDS = 0.5` second from
the date they were given (**provisional**). Without a fresh observation, the background face resumes; a stale gaze
therefore does not come back after a long sound.

The wiring must call `clear()` when the target is lost or on Stop, and stop producing gazes during the Stop lock.
The normal cancellation of a clip also clears the gaze, to prevent it from reappearing after the Stop. The clearing
keeps a monotonic barrier: any observation dated at or before that instant is rejected, even if its processing
finishes later. A render in progress is also invalidated. Call `close()` on teardown, then recreate the adapter after
a reconnection: the original methods are restored. The adapter activates neither animations nor the procedural face
and commands no movement. The wiring must respect the same exclusions as the existing reactions (sequence, sleep,
program). See the [path details and the PyCozmo API proposal](latencies.md).

## Validation of the reactive path on a robot

A validation step for D1/REG-04, in addition to the camera path of the
[latency protocol](../specs/evaluation-protocols.md). No hardware result has been collected yet for this adapter.
`IDLE_LEAD_FRAMES = 2`, `IDLE_LEAD_SLACK = 0` and `GAZE_STALE_SECONDS = 0.5` remain **provisional** until this step.

1. Robot still, wheels disabled, camera at about 15 frames/s. Note the firmware, hardware, PyCozmo version, actual
   camera rate and Wi-Fi conditions. Install the adapter and film at 60 frames/s or more, in the same shot, the
   target, Cozmo's screen and a visual marker on the PC. Synchronise this marker with the identifiers and the
   monotonic instants of the commands; note the synchronisation uncertainty and that of the video (16.7 ms per frame
   at 60 Hz).
2. For each command, keep separately the reception date of the camera frame, the end of processing, the monotonic
   instant of the `set_gaze` call, the observation date passed in `now`, the identifier returned and the requested
   position. For a synthetic alternation, these last two dates can coincide. Regularly retrieve `adapter.samples`;
   export each new entry with `dataclasses.asdict(sample)` and deduplicate by `command_id` before the history,
   bounded to 300 entries, rolls over. Each entry contains `requested_at` (the date supplied in `now`),
   `selected_at`, `sent_at`, `frame_number` and `frames_ahead`. This distinguishes observation → send from call →
   send. `sent_at` is taken after the call to the PyCozmo connection send, **not** at UDP arrival or when the
   screen lights up. `frames_ahead` estimates the earlier frames still buffered at that instant; `None` means no
   usable feedback.
3. Perform 50 position changes without sound, with slow tracking then sudden reversals. Measure on the video the
   first visible movement of the target and that of the eyes. To isolate the adapter, also do 50 commanded
   left/right alternations, at least 0.5 s apart, changing the PC marker at each command. Distinguish the first gaze
   (initial lead that can still be 7 frames) from the settled rest after the lead is reduced; keep both series.
   Commands replaced before sending have no entry in `samples`: count these replacements, without treating them as
   instant sends.
4. Compute the median, 95th percentile and maximum for camera frame → command, command → selection, command →
   `sent_at`, then target movement → visible eyes. Estimate separately the share after `sent_at` using the PC marker
   and the video; do not equate sending with display. The REG-04 criterion is **≤ 250 ms at the 95th percentile of
   target → eyes**, without sound, with the uncertainty and measurement conditions stated. A good command → send
   delay alone does not validate this criterion.
5. Repeat gaze requests before, during and just after at least 10 known sentences/sounds: test both a clip containing
   sound and `play_audio()` alone. Note the extra start-up wait, listen to each whole sentence and check in the
   packet capture that no `EndAnimation` or cancellation comes from the adapter. The clip keeps its frames and every
   audio packet; pending gazes are replaced during the sound, then only the last one returns after the sound has
   really finished playing. Repeat with Wi-Fi jitter and a delayed `AnimationState` feedback, to check the
   conservative fallback.
6. Test target loss, Stop, sleep, explicit frame and reconnection: no old gaze must reappear after clearing,
   including if an earlier camera result arrives afterwards or if a render was in progress. Also interrupt the
   observations without calling `clear()`: check that the background resumes after 0.5 s, at the next tick then after
   the already-sent buffer. Repeat with a command that expires during a sound. Measure the cost of rendering and
   encoding on the target PC, as well as the maximum duration of a tick and the wait at sound start. If the latency
   criterion or the sound continuity fails, keep the verdict **C**, limit the targets to ≤ 20 cm/s at 30 cm and
   document the results before any change to the constants.

## Sources

- [Disney Research Makes Robotic Gaze Interaction Eerily Lifelike (IEEE
  Spectrum)](https://spectrum.ieee.org/disney-research-robotic-gaze).
- [In natural interaction with embodied robots, we prefer it when they follow our
  gaze](https://pmc.ncbi.nlm.nih.gov/articles/PMC6452241).
- [Realistic and Interactive Robot Gaze (Caltech)](https://resolver.caltech.edu/CaltechAUTHORS:20210216-102030617).
- PyCozmo: `procedural_face.py`, `anim_controller.py`; [Cozmo
  Functions](https://pycozmo.readthedocs.io/en/latest/external/functions.html) (screen).
