# J. Visible safety

*Use cases, theme J. Overview, status and stage of each case: [`README.md`](README.md).*

## J1. Stopping Cozmo at any time

- **Exists**: the Stop button interrupts everything, including an analysis in progress.

## J2. The edge of the table

- **Exists**: stop at a drop, backing away, memory of edges; near a known edge, reactions use the eyes and
  sound only. **To do**: show caution (look down, hesitate) when he refuses to advance.

## J3. Low battery

- **Exists**: warning, return to the charger, search for the charger.
  Decisions are based on a filtered voltage (median over 15 s) that stayed 10 s below the threshold; during the 2 minutes
  after leaving the charger, only a threshold lowered by 0.1 V makes him come back (the voltage drops under the load
  of the wheels). "No longer charging" does not mean "full": he leaves on his own once he has charged then stopped
  charging and spent at least 15 min on the charger, or after 30 min regardless. If he came back for a low battery less than 10 min after leaving, he charges longer
  the next time (45 min, 90 min at most) and says so when called: "My battery is still low:
  I'm recharging". Provisional values, to be measured: the log records the duration of each charge and the filtered voltage 10 s
  and 60 s after leaving, and the memory's `retour_chargeur` ("return to charger") event keeps the charge and the departure that
  preceded it.

## J4. On his back

- **Implemented, supervised validation to be completed**: with the companion active, on his
  back and perfectly still for 3 s, Pixel announces his intention with his
  eyes and a sound, then tries the original turn-over clip with treads.
  Three states confirming he is the right way up immediately cut the clip
  and the motors. At most two attempts; after that he asks for help and waits
  until he has been put back the right way up. Without the original resources, he asks
  for help directly. Companion wheels disabled: help with no attempt,
  or cancellation of the lease already active. Stop, a fall, a lost link, states that are too
  old and a critical battery refuse or interrupt the attempt. The gyro
  forbids starting in case of handling; during the clip, his own rotation
  is not a reason to cancel.
  The help is seen and heard on Pixel: eyes and a short sound, with no motor at all,
  including without the original resources or with wheels allowed. The brain stays
  active during the wait and may repeat its call for help. After being put
  back the right way up, a failed preparation may be retried at the next episode.
- **Accepted risk**: upside down, the sensor does not detect a table edge
  usable to protect this movement. Trials on the floor and under supervision.
  The thresholds and limits are detailed in the
  [common protection](../specs/motion-protection.md).

## J5. Crossing the charger platform

- **Implemented, provisional threshold**: brief dips of the raw reading near the charger
  trigger neither a backing away nor an edge memory, even if the contacts
  flicker while Pixel is still. A raw value below 100 for
  150 ms stops the exit or the return, even with irregular readings
  consecutive at zero. The exit restores the suspended protection; on return,
  the firmware protection always stays enabled. Outside this
  bounded zone, the edge flag remains immediately protective.
  During the grace period after leaving, a real drop also stops the companion's activities
  and any backing away in progress, with a single alert in the log.
- After an exit or a return requested by hand, successful or failed, the
  companion resumes on its own once the protection is confirmed. After Stop,
  it always waits for "Resume".
