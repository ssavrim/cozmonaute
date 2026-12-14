# A. Birth and daily life

*Use cases, theme A. Overview, status and stage of each case: [`README.md`](README.md).*

## A1. First awakening

- **Situation**: the first time Cozmonaute connects to this robot (no memory for him).
- **What you see**: black screen, then the eyes open slowly, blink, close, open again; Cozmo moves his
  head as if discovering that he can, then his arm, carefully, without driving. He looks around. The first
  face he sees makes him startle, then he fixes on it with curiosity. The interface then offers to get acquainted
  (B3) and to give the robot a name. "Get acquainted" opens Teach him,
  unfolds the face registration and puts the focus on the first name, without scrolling.
  The local-storage notice comes before the voluntary registration.
- **Automatic start**: connecting and then waking him starts the companion.
  With a fresh memory, birth remains the first scripted awakening; a slow read
  of the memory does not trigger an ordinary wake-up in its place. No activation button.
- **Depending on state**: all states start from zero; birth is only played once per robot.
- **Exists** (in the code, to be validated on the robot): birth sequence without wheels, played the first time the
  companion mode runs with a robot that has no birth in memory: four stories chosen at random (the eye that
  wakes the other, the spark, the voice and the explorer), with head, arm and sounds. The choice is kept in RAM if
  it is interrupted; startle then curious gaze
  at the first face; invitation to give a name and to get acquainted
  ([`memoire.md`](../specs/memory.md#life-birth-reunion-name)). **To do**: body discovery (H1).
- **Stage**: 4 (it builds on the memory of stages 1 and 3).
- **Feasibility**: F — memory per robot by serial number (MEM-01).

## A2. Everyday waking

- **Situation**: usual connection, Cozmo on his charger or on the table.
- **What you see**: he wakes up, looks around, greets the person if he recognizes them.
- **Depending on state**: mood restored from the day before (decay applied); waking after an evening when he was
  shaken a lot is calmer.
- **Exists**: waking, greeting a face, moods and needs restored together with the elapsed time
  ([`character-states.md`](../specs/character-states.md)) (`etats-personnage` = character states).
- **Stage**: 1.

## A3. Reunion after a long absence

- **Situation**: no connection for several days.
- **What you see**: a slower waking, then marked joy on recognizing the person, and a wish to play.
- **Depending on memory**: length of the absence, last person seen, last game.
- **Exists** (in the code, to be validated on the robot): beyond 2 days without connection, slow waking, marked joy at the
  first face (stronger for a known person), then a wish to play; never a reproach. **To do**: take
  the last game into account.
- **Stage**: 3.

## A4. Tiredness and sleep

- **Situation**: low battery, or a long charge with nothing happening.
- **What you see**: he asks for his charger, goes back to it, falls asleep while charging, wakes up if touched.
- **Exists**: all of that, a need for rest after prolonged activity, calmer choices in the evening and night sleep on
  the charger. **To do**: validation of the signs of tiredness on the robot.
- **Stage**: 1.

## A5. Activities, pause and Stop

Games, Studio sequences, learning, face registration and diagnostics
pause the companion. It resumes when they end; manual driving leaves two
seconds of calm before it resumes. A disconnection followed by a reconnection resumes it
as well, except after Stop: only the Play button (Resume) on the Companion page allows it to resume.
No ordinary command or automatic reconnection lifts this lock.
Charged and rested, Cozmo leaves his charger; low battery, tiredness or night
send him back. See the [supervised validation protocol](../protocols/supervised-companion-charger.md).

## A6. Seeing how he is, at a glance

- **Situation**: finding his companion in the application, on a phone or computer.
- **What you see**: a 4:3 camera with a status label, microphone and three round
  buttons without text (Rest, Play, Care). With no image, his eyes invite you to touch to
  see through his eyes. A sentence sums up his state; His journal and Teach him follow.
  The gamepad opens Games; the drop declares cleaning and briefly shows "Cleaned",
  or "All clean" with no new declaration if the care need is satisfied.
  Rest describes his state in the sentence, without any movement. No care card,
  praise button or main button for playing.
- **Depending on state**: unusual posture, charging or low battery appear on the
  Companion page when they matter. The same server threshold serves the header and Games.
  After Stop, the Play button (Resume) remains reachable, including from the subpages.
- **Path**: His journal gathers age, stage, birth, words, milestones, episodes,
  skills and recent activity without repeated messages. Teach him keeps the
  consents for the face, gestures, signs and colors before any recording.
- **Verification**: 320 × 844 and 390 × 844 without horizontal scrolling, buttons of at least
  44 px; on a computer, a centered column and the essential content visible at 900 px.
  Automated layout tests provided; physical validation unchanged.

### Touch-ups to the validated path

- "Get acquainted" opens the first name field without delay or an empty band at the top of the card.
- The journal title receives focus for assisted reading, without a visual frame.
- Old Hide-and-seek episodes remain readable; impressions carry a single short explanation.
- The camera can be turned off even if no image has been received. After Stop, only a sentence
  and the Play button (Resume) accompany the widget. A main button appears only
  when an action is needed: connection, waking, birth, low battery or error.
- In Teach him, a sentence describes the last sign recognized; with no observation, the line disappears.
