# B. People

*Use cases, theme B. Overview, status and stage of each case: [`README.md`](README.md).*

## B1. A known face: curious and playful

- **Situation**: a registered face enters the field of view.
- **What you see**: his eyes widen, he turns toward the person, greets them (by name if the voice is
  available), invites them to play.
- **Depending on state and memory**: more playful if the wish to play is high; recalls the last game played together
  (I1); more reserved if calm is low.
- **Exists** (in the code, to be validated on the robot): a recognized person is greeted by first name once per
  visit, with eyes that widen then squint with joy (`rea:ravi`), turning toward them: "Hi
  Léa!" or an invitation, "Léa! Shall we play?". The last game played together is offered again ("Shall we play
  Green Light again, Léa?"); a person seen at least 5 times is invited more often, as is the wish to play; low calm:
  a simple "Hello Léa.", without an invitation. Then, in the same visit, the usual variants, the invitation a
  little more likely. The interface explains: "I know Léa: shall we play?", "I know Léa well: shall we play Green
  Light again?". The reunion (A3) and the first face (A1) take the place of the greeting.
- **Memory**: number of visits (the person's `visage_vu`, "face seen") and last game played with them, read once per
  visit. A finished game of Green Light keeps as its subject the person recognized during the visit when they were
  alone, and the number of people recognized, never a first name in the data
  ([`memoire.md`](../specs/memory.md#use-by-the-companion)).
- **Gap**: only Green Light counts as a shared game; the companion's cube games are played without the person.
- **Stage**: 4.
- **Feasibility**: M — reliable recognition up to 1 m to be measured ("Faces" protocol); current LBPH to be compared with
  a learned descriptor ([`vision.md`](../feasibility/vision.md)).

## B2. An unknown face: wary and shy, then tamed

- **Situation**: an unregistered face.
- **What you see**: Cozmo keeps his distance, looks from below, looks away then comes back, backs off a little
  if the person approaches quickly. After a few calm encounters in the same session, he grows bolder.
- **Depending on state**: warier if trust or calm is low.
- **Privacy**: an unknown face is not registered; the memory only keeps "an unknown person, at such and such
  time", with no image or face signature.
- **Exists** (in the code, to be validated on the robot): once at least one face is registered, a face not recognized
  after 1.5 s makes Cozmo shy: he stays where he is (no greeting, no approach, no cube game, no
  exploration) and, every 15 s, looks from below, looks away then comes back (`rea:timide`, "shy", eyes
  only). After **3 calm looks** (`TAME_AFTER`, one more if trust is low, one more if calm is
  low) he grows bolder: he turns toward the person and greets them, then treats them as a friendly face. A face that
  comes too close or too fast triggers the existing reaction (fear with a small step back through the common protection
  if the wheels are allowed, or wariness; rarely annoyed with a stranger) and removes one calm look. After it
  leaves, he does not call it. The interface explains: "I don't know you yet…", "I'm getting used to you…",
  "I'm starting to trust you".
- **Privacy** (code): trust only exists in live memory in the companion and is forgotten after a minute without a
  face or when the companion mode stops; the memory only receives the visit (`visage_vu` with no subject).
- **Gaps**: as long as no face is registered, Cozmo has no one to recognize and welcomes any face as
  before. If a known person was recognized in the last 30 seconds, an unrecognized face is taken for them
  (recognition wavers): a newcomer with someone he knows does not intimidate him.
- **Stage**: 4.
- **Feasibility**: M for recognition, F for privacy: the unknown person's fingerprint is discarded at once,
  and taming only holds while they are present ([`privacy.md`](../feasibility/privacy.md)).

## B3. Getting acquainted

- **Situation**: the person asks, in the interface, for Cozmo to learn their face.
- **What you see**: Cozmo looks at them attentively, makes a few small head movements, then shows that he has
  remembered (joy, name spoken).
- **Exists** (in the code, to be validated on the robot): local registration of a face with a name, on request,
  offered after birth (A1). In companion mode: attentive gaze (`rea:etude`, "study"), small 3° head movements
  around his gaze between three captures of the face (never near an edge or held in the air), then joy and first name
  ("Delighted, Léa!"); this greeting counts for the visit. The interface says "Look straight at Cozmo: he is studying your
  face…". The registered face keeps these three images.
- **Gap**: outside companion mode, Cozmo learns the face (three captures) without staging.
- **Stage**: 4.

## B4. Someone too close

- **Exists**: a very close face or one arriving fast makes Cozmo frightened (he backs away), wary or annoyed.
- **To do**: choice weighted by states (annoyed if calm is low). **Stage**: 1.

## B5. Someone leaving

- **Exists**: after a departure, Cozmo calls the person a few times, then looks around for them.
- **To do**: more calls if sociability is high. **Stage**: 1.

## B6. Several people

- **Situation**: two or more faces in the field of view.
- **What you see**: he looks at one then the other, lingers on the person he knows best, greets each one
  once.
- **Exists** (in the code, to be validated on the robot): each face in the field of view is compared with the registered faces;
  each recognized person is greeted once per visit, the best known (most visits) first. The gaze
  alternates between the people, with a longer time for the best known; anonymous identities are tracked
  in live memory by proximity. The order of the greetings remains independent. **Stage**: 4.

## B7. Giving a gift

- **Situation**: Cozmo is pleased with a person (often seen, praised, shared game).
- **What you see**: he pushes a cube up to them, or offers them a small show (lights on the cubes and the back,
  sound, dance on the spot), then waits for their reaction.
- **Safety**: pushing a cube toward a person is a companion movement, under the common protection.
- **Exists, to be validated on the robot**: own show with lights on the cubes and the back, a small sound and a head and
  arm dance without treads; then waiting for a reaction. After the greetings, with a recognized person, high sociability
  and calm, praise or a recent shared game; never at night. The show played is remembered and the cube colors
  are restored. Provisional thresholds in the
  [session contract](../specs/gaze-people-session.md).
- **To do**: bringing the cube, stage 7 (learned push). **Stage**: 4 for the show.

## B8. Calling him by name

- **Situation**: the person says Cozmo's name, or a short known phrase ("come", "shall we play?").
- **What you see**: he turns toward the person if he sees them, or looks around for them, and responds.
- **Constraint**: Cozmo has no usable microphone; listening goes through the PC's or the browser's microphone, explicitly
  activated by the person, and stops on request.
- **Exists on the session side, to be validated on the robot**: `called_by_name` command, gaze and head toward a visible
  face, otherwise a short gaze search without wheels; spoken reply if available, otherwise a sound of his own. The reason does not claim to
  recognize the person calling. **To be wired on the browser side**: sending the command after local
  detection of the name and consent to the microphone; this wiring belongs to the interface task. **Stage**: 4.
- **Feasibility**: C — local listening (Vosk or on-device browser recognition), never through a
  remote service; false detections to be measured ([`voice.md`](../feasibility/voice.md)).
