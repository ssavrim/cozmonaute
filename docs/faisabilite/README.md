# Études de faisabilité

*Une étude par risque technique. Chaque exigence de [`../exigences/`](../exigences/README.md) renvoie à l'étude qui
fonde son verdict ; quand une étude conclut qu'un cas ne tient pas tel quel, le cas et ses exigences sont reformulés
(voir la [traçabilité](../exigences/tracabilite.md)). Catalogue mis à jour le 2 décembre 2026.*

## Verdicts

| Verdict | Sens |
|---------|------|
| **F** — faisable | techniques connues, ou déjà présentes dans Cozmonaute ou PyCozmo ; le risque est l'effort, pas la possibilité |
| **C** — sous condition | faisable si une condition nommée est remplie (changement dans PyCozmo, réglage, matériel) |
| **M** — à mesurer | dépend d'un chiffre inconnu ; décidé par l'étape 0 ou une mesure nommée, avec un seuil de poursuite |
| **N** — non faisable tel quel | le cas ou l'exigence a été reformulé ; l'étude dit pourquoi |

Chaque étude distingue ce qui est **vérifié** (dans le code, l'audit de PyCozmo ou sur robot), ce qui vient de
**sources publiques**, et ce qui est **hypothèse**.

## Études

| Étude | Question |
|-------|----------|
| [`robot-capacites.md`](robot-capacites.md) | Que sait réellement percevoir et faire le robot ? |
| [`latences.md`](latences.md) | Combien de temps entre un événement et une réaction visible ? |
| [`vision.md`](vision.md) | Visages, mains, gestes, objets, couleurs : que peut-on reconnaître avec cette caméra ? |
| [`mediapipe.md`](mediapipe.md) | MediaPipe peut-il porter la main tendue, les gestes et les signes, dans Cozmonaute ? |
| [`langue-des-signes.md`](langue-des-signes.md) | Quelques signes de LSF : que peut-on reconnaître, et comment le faire avec les personnes sourdes ? |
| [`regard.md`](regard.md) | Les yeux peuvent-ils suivre un doigt de façon convaincante ? |
| [`animations-sons.md`](animations-sons.md) | Créer ses propres animations et sons, fluides et réalistes, sans les ressources de l'application ? |
| [`cubes.md`](cubes.md) | Que peut-on déduire des signaux des cubes, et les manipuler jusqu'à les empiler ? |
| [`monde.md`](monde.md) | Comment savoir où sont les objets sans les voir, et avec quelle confiance ? |
| [`personnage.md`](personnage.md) | Humeurs, tempérament, besoins, caprices, croissance : quels modèles, quels pièges ? |
| [`voix.md`](voix.md) | Babiller, apprendre à parler, entendre son nom, sans micro sur le robot ? |
| [`memoire-assistant.md`](memoire-assistant.md) | Une mémoire locale, consultable par un assistant, sans fuite ? |
| [`voyager.md`](voyager.md) | Comment adapter Voyager pour apprendre, qualifier et réutiliser des compétences dans le Studio et le compagnon ? |
| [`vie-privee.md`](vie-privee.md) | Visages, voix, photos : que peut-on garder, et à quelles conditions ? |
| [`multi-robots.md`](multi-robots.md) | Deux Cozmo peuvent-ils se rencontrer ? |
