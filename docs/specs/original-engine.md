# Original Companion engine

Set `COZMONAUTE_MOTEUR=original` before starting Cozmonaute. The selector is
read once per RobotSession. An unset variable or any other value uses the
existing Companion policy. Both modes share the session, telemetry, Stop and
Resume, and the transport. The original policy works with procedural expressions
and can read locally installed animation groups when available.

## Decisions and execution

The session polls the original policy in place of the existing Companion brain
step. Transport observations, cube gesture recognition, manual controls, game
controllers, edge protection and lifecycle playback are shared. Game controller
cues are part of their existing explicit sequences. The lamp-cube input gate
for Feu vert keeps its existing ownership and tap rules.

The policy owns queue identity, rank, timing, cooldowns and activity state.
It uses PyCozmo's ReactionTriggerManager for the objective probability draws
for fist bumps and hiccups. Session observations and controller state determine
eligibility for the other triggers. The policy ledger retains each occurrence
and commits cooldowns when playback is admitted. Legacy controller cues that
enter the deferred reaction queue keep their existing retry, expiry and
journal handling in original mode.

PyCozmo's FreeplayActivity holds the four face/cube routes. BehaviorChooser
provides scoring, repetition penalties, running bonuses and strict priority
for critical needs. Session rules apply family eligibility, minimum and maximum
duration, randomized cooldown and the 60-second ceiling at clip boundaries.
The seven families use social glances, amusement, object inspection, the
existing exploration controller, calm maintenance, game expressions and
physical cube play.
A procedural expression becomes eligible after 20 seconds of silence with a
face or 30 seconds alone. Safety, explicit activities and active clips can
delay execution. After a fallback is refused, the policy waits five seconds
before trying another fallback. This delay leaves the last expression time and
reaction cooldowns untouched.

Animation selection uses PyCozmo's strict select_member with the current mood,
Default fallback, measured head angle and weighted selection. It excludes the
previous clip when another eligible clip exists. A local clip
cooldown takes precedence over the 60-second default. The catalog adapter
normalizes metadata from the existing local layout and uses the existing media
loader to prepare playback. Fork AnimationLibrary's filesystem loader assumes
a fixed layout and mandatory cooldown metadata. Catalog files stay local.

Mood.simple_mood supplies Happy above Happy 0.33 and Sad below Happy −0.33
or Confidence −0.29, with Sad taking precedence and Default otherwise.
The adapter takes its inputs from the existing playfulness and confidence
observations. NeedsModel tracks Energy, Play and Repair with synthetic,
repository-owned rates and Full, Normal, Warning and Critical brackets.
Disconnected drift is limited to two hours per outage. Completed games,
including cube play, use the model's feed action to fill Play and Energy.
Face presence, sustained interaction and praise restore some Play. Connected
charging restores Energy in one-minute steps, and declared maintenance fills
Repair. These needs affect activity selection and are independent of the
physical battery level. Repair has no broken-part thresholds, and there is no
illness state.

Two failures in five minutes produce a minor protest. Four produce a stronger
protest and clear the count. With vocalizations enabled, the existing voice
synthesizer adds a short sigh before the whole protest. After the protest the
policy changes family. Game outcomes and bounded exploration supply outcomes.

## Scheduled activities

After 30 seconds without interaction, an admitted bored expression starts
the boredom progression. After 60 seconds, the policy can try cube play or
exploration if Energy and the activity gates allow it. After 120 seconds, it
can show a stronger protest even if the activity was unavailable. Face
arrival, taps, pokes and qualified cube movement reset the progression.
The usual silence fallback still applies between opportunities.

Peekaboo first becomes eligible after 12 seconds and can recur after 90
seconds. It requires a visible face when reserved and when played. The
packaged song first becomes eligible after 45 seconds and can recur after
10 minutes. It uses procedural eyes and synthesized tones. Both wait for a
freeplay opportunity and may be delayed by other reactions and controllers.

Energy requests distinguish Warning from Critical. A low Play request needs
a face, and low Repair can cue maintenance. Each request is offered once
per bracket visit with a five-minute minimum between offers for the same
need and bracket. Recovery or a bracket change invalidates the previous
request. Low Energy or Play with a connected cube can also offer feeding
at two-minute intervals. Admission temporarily lights one connected cube
blue and opens a 20-second window. A qualified shake of that cube during the
window fills the two virtual needs. Completion, timeout, interruption or
Stop closes the window and restores the prior light if the same cube
connection is still displaying blue. Radio loss ends the window.

Autonomous carry and roll reuse the shared cube controller, choosing roll
after carry and carry otherwise. Eligibility requires a sighting no older
than eight seconds, available Companion wheels, sufficient battery and a
safe body state off the charger. The controller approaches the cube and uses
the existing firmware docking and put-down paths. The policy admits the
activity when the motion gate accepts navigation wheels, direct wheels or a
docking lease. Stop and urgent reactions cancel controller ownership. The
controller reports completed attempts to the policy and keeps its own
success and failure cues.

## Reaction table

| Event | Rank | Scheduling |
| --- | ---: | --- |
| Fall | 100 | Onset of falling or free fall |
| Pickup | 95 | Pickup onset |
| Cliff | 90 | Cliff onset outside the charger and handling |
| Shake | 85 | Graded by the IMU and repetition, 1.5 s cooldown |
| Landing | 70 | Put-down or stable charger contact, may merge into ground grogginess |
| Cube moved | 45 | Qualified movement, 8 s per cube |
| Face | 40 | Current presence, 45 s after admission before resubmission |
| Fist bump | 30 | Probabilistic after a successful outcome |
| Hiccup | 20 | Probabilistic during idle opportunities |

A sustained strong shake can repeat twice. After three shake signals in 20
seconds, more shakes merge into grogginess. A landing
that becomes grogginess records the replacement event ID. Ground recovery waits
for stable flags and reserves a 1.5–3 second window or the whole clip if longer.
Admitted ground recovery applies the existing mild or strong groggy mood.
Landing reactions wait for the raw playback safety flags to clear. A transient
playback block waits half a second before retrying within the original deadline.
The fist-bump reaction is an expression. Its locally installed variant can
show the invitation animation. A queued face greeting or fist bump requires a face at
reservation and playback. The face reaction uses the first-face or reunion
expression when that milestone is pending. Admission records the milestone.
Physical and cube observations continue to apply their existing mood events.

The first body sample after startup, Stop, a link interruption or a Companion
pause seeds edge detection. Charger contact changes require 300 ms of stable
telemetry, and landing events are spaced at least two seconds apart.

## Queue and safety

Events progress through received, pending, reserved, admitted and done.
The `robot.moteur` journal records the ID, situation, transition and reason.
Expiry, overflow, merge, cooldown, probability rejection, wheel refusal and
gate refusal have explicit terminal entries. Pending events wait within a
bounded window. Higher-ranked arrivals can displace lower-ranked work when the
queue fills. A reservation spends neither the trigger nor the animation
cooldown. Admission happens after the gate accepts playback or the activity
controller first has motion accepted.

Stop is synchronous and precedes the policy. Explicit Resume remains required.
A reaction needs rank 65 or higher and priority over the active reaction to
interrupt it. An urgent reaction cancels the current original expression or
ends its exploration before requesting playback, so the handling lease or media
queue can release ownership. A subsequent gate refusal can therefore leave
silence after an interruption. Freeplay duration limits apply between clips.
Search, bump escape, cube activity, game preparation and other active
controllers retain their motion or media ownership while the policy waits.
Starting face search ends exploration before search takes motion ownership.
Manual drive, navigation, docking, game preparation and start, and programmed
sequences already stop exploration through the shared search cleanup before
establishing their own motion. These handoffs do not count as failed exploration.
Explicit controls,
transport failure and shared safety revocations retain their authority over
motion. Wheel-disabled sessions refuse exploration with a journal entry.
Head, lift, eyes and audio remain available under the existing checks. The
600 ms wheel-command timeout remains enforced by MotionGate. The edge reflex
still stops motion and cancels other animations on a cliff. It leaves an
already-admitted cliff expression alone because that clip is built still,
with eyes and audio only. Cliff retreat retains priority and the shared
motor checks still apply. Cliff requests within six seconds of an admitted
cliff expression merge into its journal entry, including a request from
retreat completion.

## Deferred and hardware retest

Cube stacking has a pure decision controller and an explicit eligibility
gate. It requires two distinct cube identities separated by at least 65 mm
with current-frame visual positions no older than three seconds. It
reacquires each intended cube before docking and requires a fresh visual
confirmation after placement. Pickup, placement or verification failure
requests put-down if the lift may be loaded. Cliff detection takes priority
and requests a stop.

The session refuses stack requests even with an eligible pair. The shared
firmware docking worker can reacquire a different cube and clears carry
state at startup. High placement needs identity-locked tracking, a
carry-preserving setup and supervised validation of lift clearances and
placement results before it can be enabled. Neither explicit commands nor
freeplay can send a high-placement packet.

Touch-idle behavior and help expressions for lying on the side or face are
deferred. The policy has no persisted native needs or scheduling state or
hardware timing calibration. Autonomous charger scheduling stays with the default policy
in this increment. Manual charger operations still use the shared controllers. It uses no language model. No original assets or extracted
configuration ship with the implementation.

Use the [supervised protocol](../protocols/supervised-companion-charger.md)
and the [shared motion contract](motion-protection.md). Start on a clear,
bounded surface with Companion wheels disabled, a supervisor within reach,
and the console Stop control ready. Verify whole playback, pickup and ground
recovery, Stop during playback, silence after Stop and explicit Resume.
Compare two cubes and two face appearances against the journal. Verify that
only the lamp cube supplies the allowed Feu vert taps. Then repeat with wheels
enabled, checking exploration and cube play admission, carry and roll
outcomes, loss of telemetry, edge retreat and the wheel watchdog. Check
peekaboo on face loss, the song, and feeding with both the selected and a
different cube. Keep a hand ready to catch the robot during fall or cliff
checks. Record the hardware, resource availability and journal traces with the
trial results.
