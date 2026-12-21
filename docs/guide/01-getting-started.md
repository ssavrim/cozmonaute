# 1. Getting started

[← Contents](README.md) · [Next chapter: the Companion →](02-companion.md)

This chapter takes you from a box on the shelf to a Cozmo that is awake, has a name and is ready to play.

## What you need

- A **Cozmo**, charged, with his charger.
- A **computer** that can join the robot's Wi-Fi. The automatic Wi-Fi button relies on NetworkManager (Linux); on other systems you join the network yourself from the system settings.
- **uv**, the tool that installs Python and the dependencies ([how to install uv](https://docs.astral.sh/uv/getting-started/installation/)).
- A recent web browser.
- To hear him speak: **eSpeak NG** (`sudo apt install espeak-ng` on Debian and Ubuntu), or optionally a **Piper** voice (`uv sync --extra piper`, GPL-3.0-or-later package; voice downloaded once, 60 to 80 MB).
- Optional: his **three cubes**, for the games.

> **Tip.** For the first session, put Cozmo on a clear table, away from the edges and close to his charger.

## Install

```bash
git clone --recursive https://github.com/ssavrim/cozmonaute.git
cd cozmonaute
uv sync
```

`uv sync` builds the environment with the versions tested with the robot. Run it again after you update the repository.

## Start the console

1. **Turn Cozmo on** and wait until he shows his Wi-Fi network.
2. **Join his Wi-Fi** from your computer. The network is called `Cozmo_` followed by six characters, and its password is shown on the robot's screen.
3. Start the console:

   ```bash
   uv run cozmonaute
   ```

4. Open <http://127.0.0.1:8766> in your browser.

> **Warning.** On Linux, set the MTU of the robot's Wi-Fi connection to 1500, otherwise the link freezes after a few seconds: `nmcli con mod <connection> 802-11-wireless.mtu 1500`. The profile created by Cozmonaute already does it.

Useful options (add them after `uv run cozmonaute`):

| Option | Effect |
| --- | --- |
| `--auto-connect` | Connects as soon as the robot answers, and again after a lost link. |
| `--no-companion-wheels` | Keeps Companion active but disables autonomous driving and exploration across reconnects. Manual driving remains available. Equivalent to `COZMONAUTE_NO_COMPANION_WHEELS=1`. |
| `--port`, `--robot-ip` | Port of the console (8766) and address of the robot (172.31.1.1). |
| `--host 0.0.0.0` | Opens the console to your local network. **There is no authentication**: anyone on the network could drive the robot. Never expose it to the Internet. |

Only one console runs at a time: a second launch, even on another port, is refused and shows where the running one is.

## Join the robot's Wi-Fi from the app

You can let the app do it. Open **Settings** (the wrench in the header, or the address `/settings`) and choose the **Connection** tab.

![Settings, Connection tab: robot address, Wi-Fi network, password, and the Save connection and Connect to Wi-Fi buttons.](img/01-getting-started-settings-connection-desktop.png)

*Settings → Connection. ① Robot address (172.31.1.1 by default). ② Robot Wi-Fi network: the `Cozmo_…` networks known to your system are offered. ③ Wi-Fi password, shown on the robot's screen. ④ Save connection. ⑤ Connect to Wi-Fi.*

1. Pick or type the network ②, then type the password ③. Leave it empty to keep the one already saved.
2. Choose **Save connection** ④. This does not change your network.
3. Choose **Connect to Wi-Fi** ⑤. Your computer joins Cozmo's Wi-Fi.

> **Warning.** If you use the console from a phone, changing the network of the computer can cut your access to the console. Do it from the computer itself.

The password is never sent back to the browser. The settings are kept in a file only your user account can read.

## Connect to Cozmo

When you open the console before connecting, the Companion page says so.

![The Companion page offline on a phone: the Connect button and the Settings wrench.](img/01-getting-started-offline-phone.png)

*The Companion, offline. ① Connect Cozmo (his name appears in the button once you have given him one). ② Settings.*

Touch ①. Connecting takes a few seconds. If it fails, the button becomes **Try again**; if the link drops later, the page says "Connection lost". Check the robot's Wi-Fi (see [Troubleshooting](08-troubleshooting.md)).

Connecting initialises the robot and may recalibrate his head and arm: do not hold him.

## First wake

The very first time you connect to a robot, Cozmo is **born**: the page says he is being born, he opens his eyes and discovers his head, then his arm, without driving. **Stop** interrupts it; he will live his birth again later.

When he is asleep, the page offers **Wake him**.

![The Companion page when the robot is asleep: the Wake him button.](img/01-getting-started-wake-phone.png)

*He is asleep. ① Wake him. He also wakes up if you pick him up or, on his charger, when his battery is full.*

## Give him a name

After his birth the app invites you to name him and to get acquainted. The main button then reads **Give him a name** and takes you to **Teach him**.

![The invitation: name field, Give him this name button, Get acquainted button.](img/01-getting-started-naming-phone.png)

*"Cozmo has just been born". ① His name (24 characters at most). ② Give him this name. ③ Get acquainted: he records your face, see [chapter 2](02-companion.md#teach-him).*

His name is kept in his memory, on your computer, and replaces "Cozmo" everywhere in the app. You can change it later in [Settings → Memory](06-settings-and-memory.md#memory).

[← Contents](README.md) · [Next chapter: the Companion →](02-companion.md)
