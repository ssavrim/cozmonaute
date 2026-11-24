# Voix

*Étude de faisabilité. Babiller, apprendre à parler, dire un prénom (L2, B1, A1), entendre son nom (B8), sans micro sur
le robot.*

## Parler

- **Existant** : synthèse eSpeak NG (voix de substitution) convertie pour le haut-parleur du robot ; fluide avec 14
  images d'avance (vérifié à l'écoute sur un robot).
- eSpeak NG accepte des **phonèmes** directement (notation `[[ ]]`), une hauteur (`-p`, 0 à 99), une vitesse (`-s`), des
  pauses (`-g`) et du SSML (`-m`) : on peut produire un **babillage** (syllabes tirées d'un inventaire de phonèmes
  simples, intonation variée), puis des mots, puis des phrases. **F**.
- Vocabulaire qui grandit : liste de mots débloqués par les jalons (L1), prénoms des personnes enregistrées. **F**.
- Une voix plus aiguë et plus lente au stade bébé : réglages de hauteur et de vitesse. **F**. La qualité perçue de la
  voix de substitution reste à juger par la personne (**M**, subjectif).

## Entendre son nom

- Le robot n'a **pas de micro utilisable** : l'écoute passe par le micro du PC ou du navigateur.
- **Reconnaissance du navigateur** (Web Speech API) : utilisée par l'interface de Cozmonaute. Dans Chrome, la
  reconnaissance classique passe par un service distant ; une reconnaissance **sur l'appareil** (paquets de langue
  d'environ 60 Mo, téléchargés avec l'accord de la personne) a été approuvée pour les ordinateurs en juin 2025. Une
  écoute continue du nom ne doit pas envoyer l'audio de la maison à un service distant : **C** (mode sur l'appareil
  obligatoire pour l'écoute du nom).
- **Vosk** (hors ligne, Apache-2.0) : modèles d'environ 50 Mo, français disponible, vocabulaire reconfigurable,
  interface Python, réponse en continu. Une petite grammaire (le nom de Cozmo, 5 à 10 phrases) est son cas le plus
  favorable. **F**, taux de fausses détections à mesurer (**M**).
- Détecteurs de mot d'éveil entraînables (openWakeWord) : possibles pour le seul nom ; demandent un entraînement par
  nom choisi. Option si Vosk déclenche trop souvent.

## Verdicts

| Exigence | Verdict |
|----------|---------|
| Babillage, mots, phrases, prénoms | **F** |
| Écoute du nom locale, activée explicitement, arrêtable | **C** (Vosk ou reconnaissance sur l'appareil ; jamais le service distant pour l'écoute continue) |
| Fausses détections ≤ 1 par heure de conversation ordinaire | **M** |

## Sources

- [eSpeak NG (manuel)](https://man.archlinux.org/man/espeak-ng.1.en.txt).
- [Intent to Ship: On-device Web Speech API
  (Chromium)](https://groups.google.com/a/chromium.org/g/blink-dev/c/VNOok2dbmHM) ;
  [Using the Web Speech API (MDN)](https://developer.mozilla.org/docs/Web/API/Web_Speech_API/Using_the_Web_Speech_API).
- [Vosk](https://github.com/alphacep/vosk-api) ;
  [openWakeWord](https://huggingface.co/davidscripka/openwakeword/raw/main/README.md).
- [Robot speech: how variability matters for child-robot
  interactions](https://heibib.ub.uni-heidelberg.de/search/Record/1971798703).
