# 5. Studio

[← Explore](04-explore.md) · [Contents](README.md) · [Settings and memory →](06-settings-and-memory.md)

**Studio** has three tabs: **Ask**, **Expressions** and **Creations**. Describe a short sequence in plain words, play an expression, or find an idea you saved. Nothing goes to Cozmo before you touch **Run** or **Play**.

## Ask

![Ask on a phone: a request field and the Suggest steps button.](img/05-studio-phone.png)

*① Your request. ② Suggest steps. You can also touch an example (such as "A little hello") to fill in the request.*

1. Write what Cozmo should do, for example: *"Play a hello, raise your head and say 'Hi there!'"* (2,000 characters at most), or touch an example.
2. Touch **Suggest steps**. The assistant prepares and checks the steps without running anything. This also works when no robot is connected.
3. Read the steps and their limits: short and slow moves, distance and angle not guaranteed, waits limited in time; a face that is not found interrupts what follows.
4. Touch **Run** to execute them on a connected, awake Cozmo, or **Save to my creations** to keep them without running.
5. **Change my request** takes you back to the text. Editing the request cancels the previous suggestion.

![Request and suggestion side by side on a desktop.](img/05-studio-desktop.png)

*① Your request. ② Suggest steps. ③ Run. ④ Save to my creations.*

![The suggestion on a phone, with its three actions.](img/05-studio-suggestion-phone.png)

*① Run. ② Save to my creations. ③ Change my request.*

![The suggestion in the dark theme.](img/05-studio-phone-dark.png)

*The suggestion in the dark theme.*

**Stop**, always visible, cancels the sequence, the preparation of the cubes and the analysis in progress. A late answer never starts anything. The Companion pauses during a sequence and resumes by itself afterwards; after Stop, touch **Play** (the Stop button, which turns into Play) to let him move again.

Only known steps are executed: wheels, head, arm, speech, face search, waits, lights, expressions and sounds. Limits: **128 steps and 60 seconds**. Speech uses [the voice chosen in Settings](06-settings-and-memory.md#voice).

> **Warning.** Play a sequence **on the floor, in a clear space and under supervision**. The motion protection applies, as for driving. A face search turns the camera on; the images stay on this computer.

### The cubes prepare themselves

Describe the cubes in your request, for example: *"Light cube 2 in blue, wait until I tap it, then light cube 3 in green."* The assistant picks the cube numbers in the steps; with no number, a connected cube is used. When you run it, the app connects the cubes it needs and makes them blink for two seconds so that you can recognise them. No selector is needed.

If a cube is missing, a message says which one to wake. Shake it, then touch **Run** or **Play** again. The search is limited in time and Stop cancels it too. These rules also apply to imported creations.

### If the assistant is unavailable

A sentence says so in Ask. **Expressions** and **Creations** stay available: no assistant is needed to play what is already there. The Settings icon in the navigation opens **Settings → LLM engine**:

- **Automatic**: uses an installed and signed-in command, then the configured API, depending on availability.
- **Claude** or **Codex**: the command must be installed on the computer that runs Cozmonaute and already signed in from a terminal.
- **LLM API**: OpenAI-compatible or Anthropic protocol, base URL, model and a key if needed (optional for a local server).

![Settings for the assistant.](img/05-settings-llm-desktop.png)

*① The engine. ② Save settings.*

> **Warning.** Installed on your computer does not mean "works offline": **your request is sent to the engine you chose**, which may use the Internet. **No camera image** is sent to it. The API key is kept on your computer and never sent back to the browser. Cozmonaute provides no key and no model.

## Expressions

![The Expressions library on a desktop.](img/05-studio-expressions-desktop.png)

*① Search. ② See all, to browse the whole catalog.*

Choose **Animations** or **Sounds**, then **touch a card to play it**. The short **Favorites** grid offers entries present in your catalog. **See all** opens the full library; search also finds entries beyond the favorites. Without the original resources, the included expressions and sounds stay available.

![Expressions on a phone.](img/05-studio-expressions-phone.png)

*Expressions on a phone.*

The wheels only move if you tick **Allow wheels**, on the floor and under supervision. Playing needs a connected Cozmo and waits for any other activity to end. To make him say a sentence, ask for it in a sequence in the Ask tab. The **speaker volume** is in **Settings → Voice**; it shows the last value sent, because the current volume cannot be read back.

## Creations

![The assistant creations on a desktop.](img/05-studio-creations-desktop.png)

*① Play. ② Export. ③ Import a .json file.*

The list only holds the assistant sequences you saved or imported. Each card gives the **name**, the **number of steps** and the **date**.

- **Play** prepares the cubes, then runs the steps on a connected, awake Cozmo, with the same motion protection and Stop.
- **Export** downloads a **.json** file that you can keep or share.
- **Delete** asks for a confirmation in the card: **Delete** erases the creation; **Cancel** keeps it.
- **Import a .json file** opens the file chooser. The app checks it with exactly the same rules as a suggestion, then adds it to the list **without running anything**. An invalid file is refused with a message.

![The creations on a phone.](img/05-studio-creations-phone.png)

*Creations on a phone.*

![Delete confirmation in the card.](img/05-studio-delete-phone.png)

*Deleting asks for a confirmation.*

Studio keeps **100 creations at most**, each file being **64 KiB at most**. A name already used gets a suffix; an import never replaces an existing creation. The files stay in the local data folder `~/.local/share/cozmo-console/creations/studio/` (or under `XDG_DATA_HOME` or `COZMO_CREATIONS` if you customised them).

Old hand-composed animations stay on disk in their historical folders. They no longer appear in this list. Studio has no editor and no spoken-text panel any more.

[← Explore](04-explore.md) · [Contents](README.md) · [Settings and memory →](06-settings-and-memory.md)
