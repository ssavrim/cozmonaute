# M. Sign language

*Use cases, theme M. Overview, status and stage of each case: [`README.md`](README.md). Cozmo learns
a few signs of French Sign Language (LSF) with the person who signs; he does not translate LSF and never
replaces an interpreter. Study: [`sign-language.md`](../feasibility/sign-language.md).*

## M1. Understanding a few signs

- **Situation**: a signing member of the household addresses Cozmo in LSF, facing him, with one of the signs he has
  learned (for example HELLO, THANK YOU, PLAY, AGAIN, FINISHED, YES, NO, COME, SLEEP, WELL DONE).
- **What you see**: Cozmo watches them sign, then reacts to the sign (he greets, suggests a game, starts over, stops, comes
  within the limits of the table, goes to sleep, rejoices). The interface displays the recognized sign. If he hesitates, he tilts his
  head and the interface asks "Did you sign PLAY?"; he does nothing important on a doubtful sign.
- **Depending on state and memory**: he responds faster and more eagerly to a person he knows well; his
  reactions follow his moods as with voice or gestures.
- **Not to be confused**: two people signing to each other are not addressing Cozmo; he only reacts to signs
  addressed to him (person turned toward him, gaze toward him).
- **Safety**: FINISHED or STOP stops like the Stop button, without lifting the lock; COME stays within the limits of the
  common protection.
- **Exists in the session, to be validated with deaf signers**:
  [personal recognition, commands and limits](../specs/hands-signs-session.md). Interface to be wired. **Stage**: 6.
- **Feasibility**: M — 10 to 20 signs learned with the person, up to about 1 m, to be measured; understanding LSF in
  general: out of scope.

## M2. Teaching him a sign

- **Situation**: the person wants Cozmo to know a new sign, or their own sign.
- **What you see**: in the interface, they choose what the sign should trigger (or "just recognize it"), then
  sign it 3 to 5 times in front of Cozmo, who observes it attentively; Cozmo has it "recognized" once more to check,
  then rejoices at having learned it. A sign can be deleted or relearned.
- **Name sign**: in Deaf culture, a name sign is given by a deaf person; the person can
  give Cozmo their name sign, and record their own so that he greets them (M1).
- **Data**: only the points of the hands and body are kept, not the video, locally, with the person's
  agreement; erasable.
- **Exists in the session, to be validated with deaf signers**:
  [personal recognition, commands and limits](../specs/hands-signs-session.md). Interface to be wired. **Stage**: 6.
- **Feasibility**: M — learning from a few demonstrations, based on published results for personalized
  gestures.

## M3. He notices he is being signed to

- **Situation**: someone starts signing facing Cozmo while he is doing something else.
- **What you see**: he stops, raises his head toward the person to frame their hands and face, and watches them
  sign (attentive eyes); if the hands leave the field of view, he backs up a little or lifts his head, and the interface says so.
- **Accessibility**: this is the equivalent of "calling him by name" (B8) for a person who does not speak.
- **Exists in the session, to be validated with deaf signers**: sustained, addressed movement,
  still camera, hand offers excluded; if the wheels are already rolling, an addressed candidate hand causes
  first a bounded pause to confirm the still-camera movement. Without confirmation, the pause expires.
  This motor interruption is refused during an active game;
  [personal recognition, commands and limits](../specs/hands-signs-session.md). Interface to be wired. **Stage**: 6.
- **Feasibility**: M — framing by a camera set on the table looking upward.
