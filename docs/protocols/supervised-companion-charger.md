# Automatic companion: supervised charger validation

Protocol to run on the robot before any unsupervised autonomous use.
This delivery attests no new physical trial. Have someone ready to hold
Cozmo, a large clear surface, the charger kept away from the edge and
permanent access to Stop. The battery thresholds remain provisional.

1. **Connection and posture.** Connect Cozmo on his charger, charged and
   rested. Check the wake-up and the start without activation, then the camera
   being on. Delay or cut the telemetry and the cliff-protection
   acknowledgement: no exit or search must start. Repeat held in the hand,
   lying down and with a simulated fall, without dropping the robot: no wheel
   movement. Record telemetry, posture, acknowledgement and the movement log.
2. **Leaving the charger.** Observe the spontaneous departure after charging
   and rest, then the restoration of the cliff protection. The existing
   platform exception stays bounded: 30 mm/s, 90 mm and 6 seconds at most.
   Stop at the start, in the middle and at the end must immobilise him and
   interrupt the exit. Wait, touch a cube, send an ordinary command, then
   reconnect automatically: no resumption before the Play button (Resume). Then check a normal
   resumption. A failed restoration forbids a new trip. Repeat the manual
   "Get off the charger" command, once succeeding and once failing: after the
   restoration is acknowledged and a new state arrives, the companion resumes
   on its own. Interrupt a clip before the exit: its old delay must not block
   this resumption.
   Record the raw front sensor at each state, the flag, the contacts, the pose
   and the commands: a platform dip (about 150–180 for 100–150 ms) produces
   neither a reverse nor an edge memory. Make the contacts flicker with the
   robot stationary: no reverse. Under restraint, test a real raw void < 100
   for at least 150 ms during the exit: stop as soon as it is confirmed,
   reason in the log and protection restored. Also test a missing raw value
   and states spaced 110 ms apart with a persistent zero: the stop is kept.
   Repeat the void during the 2 s / 100 mm after the contacts are lost, with
   the exit finished and the companion resumed: all activities and any reverse
   already under way stop, a single alert appears, no edge is memorised.
3. **Table edge.** After the restoration is confirmed, have him approach an
   edge slowly, under manual restraint ready to intervene. The sensor and the
   floor memory must stop him or allow only the existing protected reverse.
   Repeat Stop before detection, during the reverse and during the U-turn: no
   later movement without the Play button (Resume). Repeat lifted then put back down; the
   charger marker must not wrongly survive being carried.
4. **Return.** Check in the protocol log that `EnableStopOnCliff(False)` is
   never sent, including during reverse, push, stabilisation, loss of contacts
   and a new attempt. Under restraint, the raw value at zero for 150 ms also
   stops the return; the firmware protection stays enabled.
   Test low battery, fatigue and bedtime separately, without discharging the
   battery dangerously. Check the announcement, the approach, the alignment,
   the reversing, the charging contact and sleep, with the camera off.
   Press Stop during the visual search, the approach and the reversing:
   immobilisation and a persistent lock. Hide the charger or remove its
   marker: bounded search, announcement of the failure, then that search
   stops, with no blind progress. Also test loss of the link, stale
   telemetry, lifting and the robot lying down in each phase.
   Repeat the platform dip and the real void while reversing near the ramp,
   in a return by odometry and then by vision. Observe the filtering in the
   application and the firmware protection being kept, also on failure,
   removal from the platform, Stop and a new attempt. Outside the 40 mm zone
   and the post-contact grace limited to 2 s and 100 mm, the cliff flag stays
   immediately protective.
   After a manual return, successful or failed, check the automatic
   resumption; after Stop, no resumption before the Play button (Resume).
5. **Other activities.** Start and finish Green Light, Memory, a sequence, a
   learning session, a consented recording and a cube diagnostic. The
   companion resumes on its own at each end. Drive then release: the wheels
   stop immediately, resumption after two seconds of calm. Stop in each
   activity requires the Play button (Resume). An automatic reconnection keeps this lock.
   Repeat reaching the charger while driving, finishing a manual visual
   return and putting Cozmo on the charger during an activity: resumption,
   sleep while charging, wake-up then exit must remain possible.
6. **Preferences and erasure.** Disable camera, detection, tracking and search
   separately; wait and finish an activity: no automatic re-enabling.
   Re-enable each control or reconnect explicitly to get the automatic
   behaviour back. After Stop, disable the camera, erase faces, gestures,
   signs and colours, change a cube's lights and request speech: the lock
   stays on, with no movement. Also check that the Play button (Resume) keeps the preferences
   that are still disabled.
7. **Rolling over onto his back.** Do this trial on the floor, on a clear
   surface, with the companion active and the battery sufficiently charged.
   The risk of the sensor being unable to protect the edge when upside down is
   accepted; do not try this near a table edge. Record acceleration, pitch,
   gyro and each command. Place him on his back and wait for 3 s of complete
   calm: eyes and a short sound, then only the original clip
   `anim_reacttocliff_turtleroll_04` with the treads. Check the cut-off from
   the third consecutive state where z > 7 000, and measure the real wheel
   immobilisation delay (observed reference: ≤ 0.4 s). Clean rotation, even
   violent, must not cancel the clip: no gyro threshold during the attempt.
   The other protections and the 6 s lease stay active. On the bench, force
   `companion_wheels=False`: help request without departure; toggling this
   field during the clip revokes the lease. This internal check does not
   reintroduce any wheel setting in the interface. Held in the hand before
   departure, with gyro noise or varying acceleration: never a departure.
   Test Stop during the wait, the announcement and the clip, as well as loss of
   the link, a gap in the states, a simulated fall and critical battery.
   Simulate two attempts without being righted: help request, no third
   attempt even after waiting; put him upright again to re-arm. Without the
   original resources: only the help request, no treads. Slow down the catalog
   loading: the states and Stop are still handled, the announcement is not
   repeated and the motors wait for it to finish. For the two failures, the
   absence of originals and the disabled wheels, check on Pixel the eyes and
   the short help-request sound, with no head, arm or tread movement; the log
   alone is not enough. Check the reminder after 8 s and its absence under
   Stop. Put him upright again after a preparation failure, make the resources
   available and place him on his back again: a new loading is possible. Stop
   during loading forbids any late departure. The 6 s ceiling must never be
   extended by a received state or by monitoring.

For each trial, record the date, code version, firmware, surface, voltage,
posture, phase, observed stop delay, distance travelled and exported log.
Classify each step as passed, failed or not tested; keep the anomalies and
interrupt the protocol at the first failing protection.

## Moon and voluntary return to rest (section 20)

With the robot tired, touch the moon once in Companion. Check
"He is going to rest", the announcement, then the protected trip, the rest on
the charger and the autonomous resumption. Repeat in visual search with no
known charger, then with two quick touches. During the announcement and then
the trip, Stop must win; the moon must never lift its lock.

Check the explanations when offline, under Stop, already on the charger,
during play, a sequence and driving, in the hand or on his side, near an edge
and with no safe way to recognise the charger. None of these checks justifies
bypassing a protection. The sun must stay informative.
