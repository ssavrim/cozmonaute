# Voice

*Feasibility study. Babbling, learning to speak, saying a first name (L2, B1, A1), hearing his name (B8), with no
microphone on the robot.*

## Speaking

- **Existing**: eSpeak NG synthesis (stand-in voice) converted for the robot's speaker; smooth with 14 frames of lead
  (checked by ear on a robot).
- eSpeak NG accepts **phonemes** directly (`[[ ]]` notation), a pitch (`-p`, 0 to 99), a speed (`-s`), pauses (`-g`)
  and SSML (`-m`): it can produce **babbling** (syllables drawn from an inventory of simple phonemes, varied
  intonation), then words, then sentences. **F**.
- A growing vocabulary: list of words unlocked by milestones (L1), first names of registered people. **F**.
- A higher, slower voice at the baby stage: pitch and speed settings. **F**. The perceived quality of the stand-in
  voice remains for the person to judge (**M**, subjective).

## Hearing his name

- The robot has **no usable microphone**: listening goes through the PC's or the browser's microphone.
- **Browser recognition** (Web Speech API): used by the Cozmonaute interface. In Chrome, standard recognition goes
  through a remote service; **on-device** recognition (language packs of about 60 MB, downloaded with the person's
  consent) was approved for desktop computers in June 2025. Continuous listening for the name must not send the
  household's audio to a remote service: **C** (on-device mode mandatory for listening for the name).
- **Vosk** (offline, Apache-2.0): models of about 50 MB, French available, reconfigurable vocabulary, Python
  interface, streaming response. A small grammar (Cozmo's name, 5 to 10 phrases) is its most favourable case. **F**,
  false-detection rate to be measured (**M**).
- Trainable wake-word detectors (openWakeWord): possible for the name alone; they require training for each chosen
  name. An option if Vosk triggers too often.

## Verdicts

| Requirement | Verdict |
|-------------|---------|
| Babbling, words, sentences, first names | **F** |
| Local listening for the name, explicitly enabled, can be stopped | **C** (Vosk or on-device recognition; never the remote service for continuous listening) |
| False detections ≤ 1 per hour of ordinary conversation | **M** |

## Sources

- [eSpeak NG (manual)](https://man.archlinux.org/man/espeak-ng.1.en.txt).
- [Intent to Ship: On-device Web Speech API
  (Chromium)](https://groups.google.com/a/chromium.org/g/blink-dev/c/VNOok2dbmHM);
  [Using the Web Speech API (MDN)](https://developer.mozilla.org/docs/Web/API/Web_Speech_API/Using_the_Web_Speech_API).
- [Vosk](https://github.com/alphacep/vosk-api);
  [openWakeWord](https://huggingface.co/davidscripka/openwakeword/raw/main/README.md).
- [Robot speech: how variability matters for child-robot
  interactions](https://heibib.ub.uni-heidelberg.de/search/Record/1971798703).
