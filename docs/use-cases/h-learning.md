# H. Learning and progress

*Use cases, theme H. Overview, status and stage of each case: [`README.md`](README.md).*

## H1. Discovering his body

- **Situation**: the first days, in calm moments.
- **What you see**: small head and arm movements, without wheels when autonomous.
- **Safety**: each attempt goes through the common protection, with a budget of 20 attempts and 10 min, a spacing of at least 8 s and Stop taking priority. A posture outside the bounds is prepared in small, protected, counted steps, with no calibration score.
- **Exists in the session, to be validated on the robot**: the brain proposes the discovery, telemetry lets the local body model be adjusted per robot. An exhausted or expired budget suppresses the proposals. See the [session contract](../specs/body-session.md).

## H2. Learning a color that is shown

- **Situation**: the person shows an object of a color and names it in the interface.
- **What you see**: he then finds it again on other objects, and is delighted; he is sometimes wrong at first.
- **Exists in the session, to be validated on the robot**: consented learning of color statistics, recognition
  near the hand (otherwise at the center), after a new presentation and a reaction with a delay; [commands and limits](../specs/hands-signs-session.md).
  Interface to be wired. **Stage**: 6.
- **Feasibility**: M — white balance and lighting make hues vary; vocabulary reduced to the colors that
  pass the protocol.

## H3. Reading his achievements in His journal

His journal presents bodily achievements in plain words, with their date when known. It also keeps the words and the life milestones. It announces no pushing or stacking skill. Colors and people are managed in "Teach him".
