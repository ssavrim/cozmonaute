# 4. Explore

[← Games](03-games.md) · [Contents](README.md) · [Studio →](05-studio.md)

In **Explore** you take the controls: you see through his eyes and you guide him.

![Explore on a desktop: 4:3 camera on the left, controls on the right.](img/04-explore-desktop.png)

*Explore. ① The 4:3 camera. ② The driving arrows. ③ Speed. ④ Head. ⑤ Arm. ⑥ Leave charger. ⑦ Return to charger.*

On a computer the camera stays to the left of the controls. Explore shows the **image as the robot sees it**, without effects. As in the Companion, the camera only starts when you ask (touch the label).

![Explore on a phone: the camera at the top.](img/04-explore-phone.png)

*On a phone, the camera comes first, the controls further down. ① The camera. ② The arrows.*

## Drive

![The Explore controls on a phone: arrows, speed, head, arm, charger.](img/04-explore-phone-controls.png)

*The controls. ② The arrows. ③ Speed. ④ Head. ⑤ Arm. ⑥ Leave charger. ⑦ Return to charger.*

- **Hold** an arrow (↑ forward, ↓ backward, ← turn left, → turn right): he moves as long as you press. The arrow keys of your keyboard do the same.
- As soon as you let go, he stops. He also stops by himself **600 ms** after the last command.
- **Speed**: from 10 to 80 mm/s, 40 by default. Start gently.
- **Head**: from −25° to 44°. **Arm**: from 32 to 92 mm.
- **Leave charger** and **Return to charger** do these manoeuvres for you.

## Find a face

Further down, **Find a face** has three buttons. The first turns detection on or off (his head follows faces up and down while it is on); the second starts or stops **tracking** a face; **Search for a face** makes him move too (45 seconds at most). The button names change with the current state. For the search, put him on the floor, in a clear space, away from stairs.

![Find a face: three buttons.](img/04-explore-face-search-desktop.png)

*Find a face. ① Enable or disable detection. ② Track face, or stop tracking. ③ Search for a face.*

## Safety while driving

> **Warning.** Cozmo has **no general obstacle detection**. Use him on the floor, in a clear space, **away from edges**, and keep an eye on him.

A protection applies to all your commands:

- **He stops before an edge** he knows about, and refuses to go forward or turn near an edge. In that case **only reversing is allowed** (on floor he has already travelled).
- He cuts the movement if he is **lifted**, **falls** or is **turned over**, and says why.
- **Stop** (at the top, or the red round button on a phone) cuts everything.

Read [chapter 7](07-safety.md) for the details.

[← Games](03-games.md) · [Contents](README.md) · [Studio →](05-studio.md)
