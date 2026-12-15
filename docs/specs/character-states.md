# Character states

*Implemented on the companion side: moods, needs, temperament, local rhythm and expression (28 November 2026).
Display of the needs and the care/holiday commands still to be wired to the interface; physical validation to be done.
Steps 1 and 4 of the [roadmap](../ROADMAP-REALISM.md). Linked to
[`memoire.md`](memory.md) (persistence) and [`continuity-loop.md`](continuity-loop.md) (first demonstration).*

## Goal

Make the companion's reactions depend on its recent history, in an explainable way:

- after several failures, Cozmo **hesitates**;
- after a success, he **gladly starts again**;
- after too much handling, he **calms down** (he refuses, he moves away less, he gets annoyed);
- after a long absence of faces, he **seeks contact**.

With all states at zero, the companion behaves exactly as it does today.

The brain only receives data in `Observation`: the levels and availability of the needs, the weights of the traits,
the preferences after praise, whim candidates, the availability of the budget and propensity, the stage's activity,
unlocked games and the phase of the day.
The default values keep the previous decisions and draws. A poorly satisfied urge to play increases
the invitations; lack of rest favours the charger. Evening spaces out the explorations and reduces play. Night
allows a single return for rest to a known charger, then keeps Cozmo calm in place. Sleep
respects the delay after waking; at night, he also sleeps on a charger with a full battery, even after a
long presence. The end of charging does not wake him during the night.
Contacts, cubes and being picked up keep their wake-up triggers. A deliberate refusal explains its cause in
`brain.reason`; safety, battery and Stop always come first.

`RobotSession` applies the observed events (charging/rest, games, cube, prolonged activity), offers `praise(activity)`
and `declare_maintenance(action)` and exposes `status()['besoins']` (`besoins` = needs: value and cause per need, availability, traits).
The complete needs, their histories and whim budgets are saved with the moods in the same
transaction. Holidays freeze their evolution and that of the moods, including after reconnection.

The brain only consumes a whim by actually choosing the refusal or the wish for attention; its action
`consume_whim` has the session record that choice. Unused candidates spend nothing.
Fatigue counts 20 minutes of cumulative activity in a sliding window of 60 minutes, pauses included.
A return for rest uses `rest_on_charger`, with at most three attempts spaced 90 then 150 seconds apart,
without declaring a low battery. Without wheels or a known charger, Cozmo rests in place and still responds to
touches, cubes and faces. Night limits this budget to one return. Stop, disabling the wheels and disconnection
also cancel the deferred intentions; the movement conditions are rechecked before their departure.

Finished cube games feed the need to play, won or lost, once per game.
Progression only counts shared games (presence seen or recognised during the game, or Green Light with
the interface); solo games are recorded under `jeu_solo` (solo game). A low need to play increases the invitations
without blocking exploration or imposing rest; only the need for rest limits activity.
A game abandoned before it starts or interrupted by the person or by safety does not count.
The care need (`entretien`) does not reduce availability and motivates no refusal in the companion: it only prompts
a gentle request, at most once an hour. `declare_maintenance` stays available for the future
"I cleaned him" button. Without an open memory, care and praise raise an explicit user-facing error.
The stage excludes the autonomous games not yet unlocked for the baby and the child; the adult has the full catalogue.
Explicit commands remain available whatever the stage.
The adult keeps all the games, including push, carry and roll. Until skills are
actually acquired, the session computes the stages with `require_skills=False`: age, visits
and finished games are enough. The pure model keeps the option of requiring skills for future wiring.
The arm modulation applies an offset to the rest position of 32 mm, limited between 32 and 48 mm; an end of
sequence at rest stays at 32 mm. Only real docking failures penalise the return-to-charger mood.

## Model

PyCozmo's emotion model (`pycozmo.emotions`: `EmotionType`, `EmotionEvent`, `Mood`; PyCozmo's specification
`docs/specs/mood.md`) is reused as is: value in [-1, 1], decay following a graph from the
last reinforcement, repetition penalty per event. Cozmonaute defines its own types and events in
its code; it does not need the prepared resources (`Mood` is built from dictionaries).

Four states, each carried by a PyCozmo emotion:

| State | Emotion | What it expresses |
|-------|---------|-------------------|
| Confidence | `Confident` | his actions succeed or fail |
| Urge to play | `WantToPlay` | drive toward the cube games |
| Sociability | `Social` | need for contact with a person |
| Calm | `Calm` | inverse of over-handling |

The other PyCozmo emotions are not used in v1.

### Decay (initial values, to be tuned by measurement)

Graph `g` of each state (nodes `{x: age in s, y}`); the value follows `g` from its last reinforcement:

| State | Graph | Effect |
|-------|-------|--------|
| Confidence | (0, 1), (600, 1), (3600, 0) | stable for 10 min, back to 0 in 1 h |
| Urge to play | (0, 1), (300, 1), (1800, 0) | stable for 5 min, back to 0 in 30 min |
| Sociability | (0, 1), (900, 1), (5400, 0) | stable for 15 min, back to 0 in 1 h 30 |
| Calm | (0, 1), (60, 1), (600, 0) | stable for 1 min, back to 0 in 10 min |

## Events

Each event adds to one or more states. The sources marked *(to be added)* do not yet exist as an
explicit event: `RobotSession` must produce them.

| Event | Source | Effect | Repetition penalty |
|-------|--------|--------|--------------------|
| `cube_retrouve` (cube found) | end of a cube search, cube seen again *(to be added)* | Confidence +0.2 | default (0 → 1 in 30 s) |
| `cube_perdu` (cube lost) | end of a cube search, cube not seen again *(to be added)* | Confidence −0.15 | none (constant 1) |
| `recherche_visage_vaine` (fruitless face search) | end of a search for a person with no face *(to be added)* | Confidence −0.05, Sociability +0.1 | none |
| `retour_chargeur_reussi` / `rate` (charger return succeeded / failed) | end of the return to the charger *(to be added)* | Confidence +0.15 / −0.2 | none |
| `jeu_gagne` / `jeu_perdu` (game won / lost) | end of a cube game | Urge to play +0.3 / −0.1, Confidence +0.1 / −0.05 | default |
| `jeu_long` (long game) | cube game of more than 5 min | Urge to play −0.2 | default |
| `touche` (touched) | `poked` | Calm −0.08 | none |
| `souleve` (lifted) | start of `picked_up` | Calm −0.15 | none |
| `retourne` (turned over) | non-upright orientation | Calm −0.2 | none |
| `cube_manipule` (cube handled) | `cube_tapped` | Calm −0.03, Urge to play +0.05 | default |
| `visage_vu` (face seen) | face after more than 10 min without a face | Sociability +0.2 | default |
| `interaction_longue` (long interaction) | face present for more than 3 min in a row | Sociability −0.2 | default |
| `repos` (rest) | sleep on the charger | Calm +0.3 | default |
| `retrouvailles` (reunion) | first face after more than 2 days without a connection ([`memoire.md`](memory.md#life-birth-reunion-name)) | Urge to play +0.5, Sociability +0.3 | default |

Over-handling must **accumulate**: the events that measure it (`touche`, `souleve`, `retourne`) therefore have
no repetition penalty. Those that reward or encourage have one, so that the same success repeated
back to back does not make the state explode.

## Influence on decisions

`brain.py` remains a pure supervisor: it receives the state values in `Observation` (`mood: dict`) and does not
modify them itself. The events are applied by `RobotSession`.

1. **The physical priorities do not change.** Fall, lifting, orientation, battery and Stop come before everything and
   depend on no state. A state can never block a stop or a safety reaction.
2. **Variant weights.** In the existing weighted choices, the weight of each variant is multiplied by
   `1 + 0.5 × state`, then clamped to [0.1 × weight, 2 × weight]:
   - in front of a face: `play` by the urge to play, `greet` by sociability, `track` unchanged;
   - face too close: `annoyed` by `−calm`, `scared` unchanged, `wary` by `−confidence`.
3. **Delays.** `CUBE_PLAY_COOLDOWN` (45 s) is multiplied by `1 − 0.5 × urge to play`, clamped to [25, 90] s; the rest
   between two explorations (15 to 40 s) is multiplied by `1 − 0.3 × confidence`, clamped to [0.7, 1.5] times its value.
4. **Hesitation.** When confidence is below −0.3, a wheeled activity decided by the companion
   (`look_for_cube`, `play_cube`, `explore`) is preceded by a hesitation reaction; below −0.6, it is replaced
   by
   that reaction and postponed by 60 s.
4a. **Tiredness.** Once the filtered voltage has stayed under the low threshold for 10 s, Cozmo keeps heavy-lidded eyes with
   drooping outer corners (a stronger version under the critical threshold), says that he is tired, and stops playing,
   roaming, searching for people, dancing and inviting games. Touch, faces and the way back to the charger are unchanged.
5. **Calm.** When calm is below −0.5: no more exploration or search for a person, the touch reactions
   take the annoyed variants, until calm rises back above −0.2.
6. **Contact.** When sociability exceeds 0.5: `MAX_ATTENTION` goes from 3 to 5 (in practice 4 calls, the 35 s interval
   leaving no more room in the 150 s window) and the search for a person comes back sooner
   (`FACE_LOST_DELAY` ×0.7).

All these values are constants of `brain.py`, adjustable, and tested at the bounds.

## Explanation and interface

- `brain.reason` cites the cause when a state has weighed in: "I'm hesitating (3 failed searches)", "I'm resting, I
  was shaken a lot".
- The Companion page shows the four states (bars from −1 to 1, labels in the interface language), following `DESIGN.md` (keyboard,
  mobile, themes).
- Each applied event is logged in the journal with its effect.

## People

Cases B1, B2, B3 and B6; requirements INT-01 to INT-04, INT-06, ETH-05. Implemented in `brain.py` (decisions) and
the session: memory reads in [`session/life.py`](../../cozmonaute/session/life.py), face captures in
[`session/faces.py`](../../cozmonaute/session/faces.py), the observation in [`session/brain_loop.py`](../../cozmonaute/session/brain_loop.py);
to be validated on the robot. `RobotSession` passes in
`Observation` the number of faces in view (`faces`), the number of enrolled people (`known_people`) and the
recognised people in view (`people`: first name, past visits, last game played together), best known first.
All recognition stays local (OpenCV LBPH); every face in the field is compared, and the comparison of an unknown
face is discarded immediately.

- **Visit**: it starts at the first face and ends after 60 s without a face (`VISIT_GAP`, like the memory's visit). What the
  companion knows of it (people greeted, trust granted to a stranger) lives in RAM and is
  forgotten with it, or when companion mode stops.
- **Known face**: each recognised person is greeted once per visit, by turning toward them, best known
  first. Variants `greet` ("Hi Léa!") and `play` ("Léa! Shall we play?", or "Shall we play Green Light again, Léa?"
  when a game has been played with them), with equal weights, `play` multiplied by the urge to play as elsewhere and by
  1.5 beyond 5 visits (`FAMILIAR_VISITS`), `greet` by sociability. Calm below −0.3: quiet greeting without an
  invitation. An invitation that follows a reunion keeps priority. Afterwards, the usual variants, `play`
  multiplied by 1.3. Reunions, the first face and learning a face count as a greeting.
- **Unknown face** (only when at least one person is enrolled): 1.5 s to recognise it, then a shy
  glance every 15 s, without turning, without approaching, without a cube game or exploration. Each glance counts
  as a calm encounter; after `TAME_AFTER` = **3** calm encounters (one more if confidence is below −0.3,
  one more if calm is below −0.3), the next encounter greets them and he treats them as a friend until the end of the
  visit. Too close: the existing reaction, `scared` ×1.5 and `annoyed` ×0.5, and one fewer calm encounter. No
  call after an untamed stranger leaves. A known person recognised within the last 30 seconds
  (`KNOWN_HOLD`) makes an unrecognised face be taken for them.
- **Get acquainted**: in companion mode, an attentive gaze during three face captures spaced 0.6 s apart, the head
  moving ±3° around its angle between two captures (not near an edge, nor lifted), then joy and the first name. Outside companion
  mode, the three captures with no staging.
- **Several people**: the head and body follow the face of the best-known recognised person; when the
  companion chooses to look, he says so ("I'm mostly looking at Léa"). Looking at one then the other remains to be done.
- **Neutral**: with no enrolled or recognised person, all these rules are inactive and the decisions are those
  of before (test).

## Temperament

Moods last minutes; **temperament** lasts weeks. It reflects the way Cozmo is looked after
(case K4) and never punishes.

| Trait | Fed by | Effect (weight multiplied by `1 + 0.25 × trait`) |
|-------|--------|--------------------------------------------------|
| Affectionate | taps and praise, often-seen known faces | `greet`, staying near the person, gifts |
| Playful | games played and won, accepted invitations | `play`, play whims, play delay |
| Curious | novelties seen (objects, faces, places), discoveries | exploration, examining a cube, attention to motion |
| Cautious | lifts, shakes, flips, startles | wary variants, backing away from a hand, hesitation |

- Each trait is a **14-day sliding average** of the events that feed it, normalised to [0, 1] and
  related to the average of the four (a trait is only strong relative to the others).
- The traits change by at most 0.05 per day: a change in the way of doing things shows within one to two weeks.
- Effect half as strong as the moods; with equal traits, no effect.
- The interface shows the traits and what fed them; no negative label.
- The traits do not decay during an absence or during holiday mode.

## Persistence

The value and age of each mood, the value of each trait and the level of each need are saved in the robot's memory
(table `etats`, see [`memoire.md`](memory.md)) when the companion stops, on closing and every 60 s. At
startup, they are restored and the time elapsed offline (wall clock) is added to the age of the moods, so the
decay applies. After more than 24 h of absence, the moods restart from zero and the needs from a medium level;
the temperament does not change. In holiday mode, everything is frozen until the return.

## Tests without the robot

- States at zero: same decisions as the current companion on the existing traces and tests.
- Three `cube_perdu` in a row → hesitation before the next search; `jeu_gagne` → shortened play delay.
- Eight `touche`/`souleve` in 2 min → no more exploration, annoyed variants; back to normal after decay.
- Bounds: no zero weight, no delay out of bounds, whatever the values.
- Persistence: restoration with decay; reset after 24 h; missing or invalid file → states at zero.

## Open points

- All the numerical values are initial and will be tuned by trial.
- Show a simple mood (happy, sad) derived from the states?
- Needs: perceptible rates and signs of the `besoins.py` model to be measured on the robot (PERS-04).
- Temperament: perceived effect to be evaluated with the person after a few weeks (study
  [`personnage.md`](../feasibility/character.md)).

## Optional freeplay (15 December 2026)

With `COZMONAUTE_ALIVE_FREEPLAY=1`, session-only boredom increases over
180 seconds. Interaction and successful activities lower it. At 0.3, 0.6
and 0.85, the in-place chooser can add bored looks, attention requests and
a protest respectively. A protest reduces boredom and has a ten-minute
cooldown. Two and four recent failures or confidence below −0.3 and −0.6
select frustration levels after a failed activity. Praise and success remove
one failure. No additional personal observations are stored.
See [implementation status](alive-behavior.md#implementation-status).
