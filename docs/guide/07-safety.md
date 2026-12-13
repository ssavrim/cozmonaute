# 7. Safety

[← Settings and memory](06-settings-and-memory.md) · [Contents](README.md) · [Troubleshooting →](08-troubleshooting.md)

Cozmo is small, but he drives, he sits on a table and he has no general obstacle detection. This chapter explains how Cozmonaute protects him, and what stays your responsibility.

> **Warning.** Use him **on the floor or on a clear table, away from edges and stairs, and under supervision**, especially in companion mode and during a return to the charger.

## Stop always wins

The **Stop** button is always visible: red at the top right on a computer, a round red button at the bottom right on a phone.

![Stop active on a desktop: the Stop button turned into the Play button.](img/07-stop-desktop.png)

*Stop active. ① The same button, now showing Play: touch it to resume.*

- It **stops every motor**: wheels, head, arm, animation, and the sequence or analysis of Studio in progress.
- It **locks**: until you touch **Play** (the Stop button, which becomes Play while Stop is active), Cozmo refuses any movement you did not ask for yourself. The Companion image freezes in grey with a pause symbol.
- Nothing lifts this lock for you: not a game, not the moon, not a lesson.
- The wheels also stop **by themselves** 600 ms after the last command.

## Edges

Cozmo only looks forward and only knows an edge if he has seen it or driven past it. For that reason:

- he **refuses to go forward towards a known edge** and to **turn near an edge**;
- he only **reverses** and turns **on floor he has already travelled**, since nothing watches behind him.

While driving, this means: he stops before the edge, and only reversing remains allowed. The edge protection must be ready: if it is not, some movements are refused.

> **Tip.** At the slightest doubt, put him back in the middle of a clear area.

## The charger

- **Leave charger** and **Return to charger** (in Explore) do the manoeuvre for you. To return, he must know where his charger is.
- If the charger cannot be found, the app says so: "I couldn't find my charger. Put me on it."
- The moon on the Companion sends him to rest (see [chapter 2](02-companion.md#touch-the-moon-send-him-to-his-charger)).
- Asleep on his charger, he wakes up when his battery is full or if you pick him up.
- Before any charger manoeuvre the edge protection must be acknowledged and recent telemetry must confirm his posture. When that is not the case the app refuses and says so; this depends on the robot's state at that moment.

![He is on his charger: the charge state is shown.](img/07-charger-phone.png)

*On his charger, the Companion says that he is charging.*

## Lifting, falls, shakes

If you **lift** him, he knows ("… is in your arms") and cuts the movement in progress. A fall, a turn-over or a detected drop also stop a movement, and the app gives the reason. If he is **shaken**, the Companion image shows "Dizzy".

## If he is on his back

On his back or upside down, he asks for help: "Turn me over!" appears on the image, without changing the image he sees.

He may **try to get back on his wheels himself**, but only if everything is safe: the companion is on, he is awake and off the charger, telemetry is fresh, the edge protection is ready, **Stop** is not active, no game or sequence is running and his battery is sufficient. He must stay **still for a moment** (about three seconds) before trying, and he only makes **two attempts**. If an attempt is interrupted, he may try again once he is still again.

The result depends on the robot and the surface: if it does not work, put him back on his wheels yourself.

![Call for help: "Turn me over!" on the image.](img/02-effect-back.png)

*On his back.*

## The battery

The battery shows at the top (the battery icon, estimated from the voltage). When it is low:

- the image gets dark edges and a small battery (label "Low battery");
- the app refuses movements other than stop, safety, driving and the return to the charger;
- the **Return to charger** button appears, and he goes back if he knows where his charger is.

![Low battery: dark edges and a small battery.](img/02-effect-battery.png)

*Low battery.*

## Your checklist

1. A flat, clear surface, away from edges.
2. You stay within reach of **Stop**.
3. Cubes and objects out of his path.
4. Enough battery, or the charger within reach.
5. No very young children or pets near the robot while he drives.

[← Settings and memory](06-settings-and-memory.md) · [Contents](README.md) · [Troubleshooting →](08-troubleshooting.md)
