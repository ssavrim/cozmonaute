# Éthique et vie privée

*Exigences ETH : les principes des cas d'utilisation rendus vérifiables. Études :
[`personnage.md`](../faisabilite/personnage.md), [`vie-privee.md`](../faisabilite/vie-privee.md).*

### ETH-01 — Pas de mort, de maladie ni de perte
Aucun état, besoin ni durée d'absence ne doit conduire à la mort, la maladie, la fuite ou la perte d'une compétence.
- Cas : K1, K5 · Priorité : P1 · Vérification : T, I
- Faisabilité : F ([personnage](../faisabilite/personnage.md)) · Spec : —

### ETH-02 — Pas de culpabilité ni de sollicitation
Cozmonaute ne doit envoyer aucune notification pour faire revenir la personne, ni afficher de compteur de jours
manqués ; Cozmo n'exprime pas de reproche durable.
- Cas : K5, A3 · Priorité : P1 · Vérification : I
- Faisabilité : F ([personnage](../faisabilite/personnage.md)) · Spec : —

### ETH-03 — Réversibilité
Tempérament, caprices et préférences doivent pouvoir évoluer dans les deux sens ; aucun tempérament n'est présenté comme
raté.
- Cas : K2, K4 · Priorité : P1 · Vérification : T, I
- Faisabilité : F ([personnage](../faisabilite/personnage.md)) · Spec : —

### ETH-04 — Honnêteté
Cozmo ne doit pas prétendre comprendre ce qu'il ne comprend pas ; l'interface explique ses choix et rappelle qu'il
s'agit d'un robot.
- Cas : L2, B8, I2 · Priorité : P1 · Vérification : I
- Faisabilité : F ([personnage](../faisabilite/personnage.md)) · Spec : —

### ETH-05 — Empreintes de visage
Seules les personnes enregistrées avec leur accord ont une empreinte stockée, localement ; l'empreinte d'un visage
inconnu n'est jamais écrite sur disque et est jetée après comparaison.
- Cas : B1, B2, B3 · Priorité : P1 · Vérification : T, I
- Faisabilité : F ([vie-privee](../faisabilite/vie-privee.md)) · Spec : [etats-personnage](../specs/etats-personnage.md#personnes)

### ETH-06 — Audio local
L'écoute du nom doit être activée explicitement, signalée tant qu'elle dure, et traitée sur la machine ; aucun audio
n'est envoyé à un service distant ni enregistré.
- Cas : B8 · Priorité : P1 · Vérification : T, I
- Faisabilité : C ([voix](../faisabilite/voix.md)) · Spec : —

### ETH-07 — Photos
Une photo n'entre au journal de vie qu'avec l'accord explicite de la personne au moment de la prise, et reste locale.
- Cas : L6 · Priorité : P1 · Vérification : T, I
- Faisabilité : F ([vie-privee](../faisabilite/vie-privee.md)) · Spec : —

### ETH-08 — Fonctionnement local et durable
Toutes les fonctions, sauf l'assistant LLM optionnel, doivent fonctionner sans connexion à un service distant.
- Cas : A1, I2, B8 · Priorité : P1 · Vérification : T, I
- Faisabilité : F ([memoire-assistant](../faisabilite/memoire-assistant.md)) · Spec : —

### ETH-09 — Jamais présenté comme traducteur
Cozmonaute ne doit jamais présenter Cozmo comme comprenant ou traduisant la LSF : on parle de « signes appris », jamais
pour une communication importante, et l'interface le rappelle à l'apprentissage du premier signe.
- Cas : M1, M4 · Priorité : P1 · Vérification : I
- Faisabilité : F ([langue-des-signes](../faisabilite/langue-des-signes.md)) · Spec : —

### ETH-10 — Données des signes
Seuls les points des mains, du corps et des lèvres sont gardés pour les signes appris, jamais la vidéo, localement, avec
l'accord de la personne qui signe ; ils sont effaçables avec la personne.
- Cas : M2 · Priorité : P1 · Vérification : T, I
- Faisabilité : F ([langue-des-signes](../faisabilite/langue-des-signes.md)) · Spec : [memoire](../specs/memoire.md)

### ETH-11 — Co-conception avec des personnes sourdes
Le vocabulaire de départ, la mise en scène des réactions et les textes de l'interface liés aux signes doivent être
choisis et relus avec des personnes sourdes signantes avant d'être figés.
- Cas : M1, M2, M3 · Priorité : P1 · Vérification : I
- Faisabilité : C ([langue-des-signes](../faisabilite/langue-des-signes.md)) · Spec : —

### ETH-12 — Pas d'envoi réseau par la vision
Les bibliothèques de vision (dont MediaPipe) ne doivent émettre aucune connexion réseau pendant l'usage ; les modèles
sont téléchargés une fois à l'installation et vérifiés.
- Cas : C1, C3, M1, D1 · Priorité : P1 · Vérification : M
- Faisabilité : C ([mediapipe](../faisabilite/mediapipe.md)) · Spec : —
