# 2. The Companion

[← Getting started](01-getting-started.md) · [Contents](README.md) · [Games →](03-games.md)

The Companion is the home page. Cozmo lives his own life there (he rests, looks at you, wanders near his charger) and you watch through his eyes.

![The Companion page on a desktop: navigation, camera, three need icons, mood sentence, His journal and Teach him links.](img/02-companion-desktop.png)

*The Companion on a computer. ① The four pages (Companion, Explore, Games, Studio). ② Settings. ③ Stop. ④ Camera label. ⑤ Microphone. ⑥ Rest. ⑦ Play. ⑧ Care. ⑨ The sentence of the moment. ⑩ His journal. ⑪ Teach him.*

On a phone the page keeps a single column: the round red button at the bottom right is **Stop**, and the four pages are in the bar at the bottom.

![The Companion on a phone, light theme.](img/02-companion-phone.png)

*The Companion on a phone. ① Camera label. ② Microphone. ③ Rest. ④ Play. ⑤ Care. ⑥ The sentence of the moment.*

The dark theme is available too (Settings → Information → Theme):

![The Companion on a phone, dark theme.](img/02-companion-phone-dark.png)

*The same page in the dark theme.*

> **Note.** The screenshots come from a simulated robot named Pixel. On your side he carries the name you gave him, and the page depends on the real state of Cozmo: we say so each time it matters.

## The camera widget

The camera is shown in **4:3**, as in Explore. Three things sit on top of the image:

- **The label at the top left** (④) tells the state: "Live", "Paused", "Offline", "He sees Léa"… Touching the label **turns the camera on or off**.
- **The microphone** at the top right (⑤) opens the listening options (see below).
- **The three need icons** at the bottom (⑥ ⑦ ⑧).

Showing the widget does not turn the camera on. Without an image you see his eyes and the text "Touch to see through his eyes": touch them to start the camera. The camera choice is remembered, so turning it off stays valid even when no image arrives.

![No image: his eyes and the invitation to touch to see through his eyes.](img/02-no-image-phone.png)

*No image. ① Touching here turns the camera on.*

## His three needs

The three icons have no visible text; each has an accessible name (hover or read the tooltip) that says the state and the action.

| Icon | Need | What it does |
| --- | --- | --- |
| Sun / moon / moon with Zzz | **Rest** | Sun: he is rested, this is information only. Moon: he is tired. Moon with Zzz: he is exhausted. Touching the moon **sends him to rest** on his charger. |
| Game controller | **Play** | Opens the [Games](03-games.md) page. |
| Sparkles / drop | **Care** | Sparkles: he is clean. Drop: he needs cleaning; touching it **declares the cleaning** done. |

### What do the colours mean?

| Colour | Meaning |
| --- | --- |
| **Teal** | The need is satisfied. |
| **Amber**, with a dot | In between: it starts to matter. |
| **Coral**, with "!" | Low: he really needs it. |

The thresholds are 0.7 (below it, amber) and 0.3 (below it, coral). The needs change with time and with what he lives: rest goes up when he sleeps on his charger, play when you play together, care when you declare the cleaning.

![The three icons when all is well: teal.](img/02-needs-good.png)

*All is well. ① Rest (sun, information only). ② Play. ③ Care (sparkles).*

![The three icons in the in-between state: amber with a dot.](img/02-needs-mid.png)

*Middle needs (the image is also a little blurred, see the effects below). ① Rest: the moon can be touched. ② Play. ③ Care: the drop.*

![The three icons when low: coral with an exclamation mark.](img/02-needs-low.png)

*Low needs. ① Rest (moon with Zzz). ② Play. ③ Care.*

### Touch the moon: send him to his charger

The moon tells him to go and rest. He uses the usual **protected return to the charger**, without asking you to confirm, and keeps his rest and wake cycle afterwards. The label says "He's going home to rest". It can fail, and that is normal:

- offline: "He is offline. Connect him before sending him home.";
- under **Stop**: "He is stopped. Touch Play before sending him home.";
- during a game, a sequence or driving, or when his posture, position or telemetry do not allow it safely, the app refuses and says why.

If he is already on his charger, he does not move. **Stop** always cancels this return.

### Touch the drop: clean

Touching the drop declares that he is clean: the image becomes sharp again after a wipe, the label says **Cleaned** and a sentence thanks you. If he was already clean you only read "All clean".

![After the gesture: sharp image, Cleaned message.](img/02-care-cleaned.png)

*After the gesture. ① The drop was touched. ② The "Cleaned" message on the label.*

## The sentence and the main button

Under the camera, **one sentence** sums up the moment: his mood ("Confident and playful.", "Quiet, at his own pace."), the person he recognised, or the state that needs your attention ("… is in your arms", "… is charging", "… is tired").

A **main button** only appears when an action is useful: Connect, Try again, Wake him, Give him a name, Get acquainted, Return to charger (low battery, when he knows his charger). There is deliberately no "play" button here: to play, touch the game controller.

## Camera effects

The camera image also shows what he feels. The effects are drawn by your browser on top of the image. They exist only on the Companion page (Explore shows the image as it is) and change neither the image sent by the robot nor what detection sees. If your system asks to **reduce motion**, the effects become still.

| Effect | When | Capture |
| --- | --- | --- |
| **Blur and smudges** | He needs cleaning (light below 0.7, clearly blurred below 0.3). Cleaning removes them. | ![Blurred image: he needs cleaning.](img/02-effect-blur.png) |
| **Tired eyelids** | He starts to get tired: slow, rare blinking. | ![Half-closed eyelids.](img/02-effect-tired.png) |
| **Almost closed eyelids and "z"** | He is exhausted; the centre of the image stays visible. | ![Almost closed eyelids and z letters.](img/02-effect-eyelids.png) |
| **Fading colours** | He is bored (almost grey below 0.3). | ![Almost grey image.](img/02-effect-colours.png) |
| **Confetti** | He has just won (four seconds). | ![Confetti over the image.](img/02-effect-confetti.png) |
| **Hearts** | A gentle, isolated and confirmed stroke (four seconds). | ![Hearts over the image.](img/02-effect-hearts.png) |
| **Frame and first name** | He has just recognised a face (two seconds at most). | ![Frame around a face, with a first name.](img/02-effect-face.png) |
| **Dizzy** | He has just been shaken. | ![Dizzy image.](img/02-effect-dizzy.png) |
| **"Turn me over!"** | He is on his back or upside down. The image stays as he sees it. | ![Call for help: turn me over.](img/02-effect-back.png) |
| **Dark edges and battery** | Low battery (same threshold as the header). | ![Dark edges and a low battery.](img/02-effect-battery.png) |
| **Warm tint** | It is evening or night for him. | ![Image with a warm tint.](img/02-effect-evening.png) |
| **Frozen grey image and pause** | **Stop** is active, until Play. | ![Frozen grey image with a pause symbol.](img/02-effect-stop.png) |
| **Return to charger** | He is going to rest after you touched the moon. | ![Return to charger.](img/02-effect-return-to-charger.png) |

Several needs can add up. When several situations coincide, the most important one wins: **Stop** comes first, then being on his back, the shake, the battery, the needs, the evening. The first four hide the lower-ranking effects. Effects never get in the way of touches: the icons, the microphone and the label stay sharp and usable.

> **Tip.** The captures in this chapter are simulated states. On your robot an effect only appears when the matching real state is true, and only while the image arrives.

![The Companion when Stop is active: the Stop button turned into Play.](img/02-stop-phone.png)

*Stop is active. ① The Stop button is now a Play button (accessible name "Resume"): the robot stays still until you touch it.*

## Other states you will see

- **In your arms**: he is lifted; the page says so.
- **On the charger**: "is charging", with the battery level.
- **Posture**: "On his back", "Upside down", "On his side"… shown under the sentence.

![He is lifted in your arms.](img/02-held-phone.png)

*"… is in your arms".*

![He is charging on his charger.](img/02-charger-phone.png)

*On his charger.*

## The microphone

The microphone (⑤ on the desktop capture) opens a small panel. Listening is used **only after you turn it on** with "Enable microphone".

![The microphone panel open: help text, listening state, Enable microphone button.](img/06-microphone-phone.png)

*The microphone panel. ① The icon that opens it. ② Enable microphone.*

- Say his name, "come" or "shall we play?" to call him; he also understands "hello", "search", "companion" or "stop".
- Listening stops after one sentence, or with "Stop listening".
- For "search", put him on the floor in a clear space, away from stairs: the search lasts 45 seconds at most.
- **Privacy:** depending on your browser, the transcript of your voice may be sent to an external service. The microphone used is the one of your computer or phone, not Cozmo's.

## His journal

*Companion → His journal* tells his life. Everything stays on your computer.

![His journal on a desktop: age, stage, birth, life journal, episodes, words, skills and recent activity.](img/02-journal-desktop.png)

*His journal.*

- **His story**: age, stage (a life stage he reaches with time, visits and games), birth, time of day, and his life journal: birth, meetings, stage changes, birthdays.
- **What we've done together**: episodes deduced from his memories, and **What he thinks about it**, reflections marked as interpretations.
- **All memories**: the raw list, folded.
- **His voice, his words**: turn his emotional vocalizations on or off; see his speech level and the words he can say. His vocabulary does not prove that he understands language.
- **What he can do** and **Recent activity**.

On a phone the journal is one long column:

![His journal on a phone.](img/06-journal-phone.png)

*His journal on a phone.*

## Teach him

*Companion → Teach him* is for getting acquainted and teaching him things. Everything is optional.

![Teach him on a phone: Get acquainted opened, then gestures, signs and colors.](img/02-teach-phone.png)

*Teach him.*

- **Get acquainted**: type your first name, look straight at him and choose **Save face**. A few images of the face and your first name are kept on your computer; an unknown face is never recorded. **Delete faces** removes them (and everything he knows about those people). Recognition is experimental and can be wrong. Face detection must be on: turn it back on in [Explore](04-explore.md#find-a-face).
- **A gesture, a sign, a color**: a few **personal** gestures or signs (not a translation of any sign language), recorded in three to five demonstrations after a three-second countdown. Only **the points of your hands** are kept, after your explicit consent, with no image or video. Colors are local statistics linked to your first name, with no image. Every learned model can be deleted. This detector needs its models installed on the computer; otherwise the page says "Detector not loaded yet".

[← Getting started](01-getting-started.md) · [Contents](README.md) · [Games →](03-games.md)
