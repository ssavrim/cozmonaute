# A. Naissance et vie quotidienne

*Cas d'utilisation, thème A. Vue d'ensemble, statut et étape de chaque cas : [`README.md`](README.md).*

## A1. Premier éveil

- **Situation** : la première fois que Cozmonaute se connecte à ce robot (aucune mémoire pour lui).
- **Ce qu'on voit** : écran noir, puis les yeux s'ouvrent lentement, clignent, se ferment, se rouvrent ; Cozmo bouge la
  tête comme s'il découvrait qu'il le peut, puis le bras, prudemment, sans rouler. Il regarde autour de lui. Le premier
  visage qu'il voit le fait sursauter, puis il le fixe avec curiosité. L'interface propose alors de faire connaissance
  (B3) et de donner un nom à Cozmo.
- **Selon l'état** : tous les états partent de zéro ; la naissance ne se joue qu'une fois par robot.
- **Existe** (dans le code, à valider sur le robot) : séquence de naissance sans roues, jouée la première fois que le
  mode compagnon tourne avec un robot sans naissance en mémoire : quatre histoires choisies au hasard (l'œil qui
  réveille l'autre, l'étincelle, la voix et l'explorateur), avec tête, bras et sons. Le choix est conservé en RAM si
  elle est interrompue ; sursaut puis regard
  curieux au premier visage ; invitation à donner un nom et à faire connaissance
  ([`memoire.md`](../specs/memoire.md#vie--naissance-retrouvailles-nom)). **À faire** : découverte du corps (H1).
- **Étape** : 4 (elle s'appuie sur la mémoire des étapes 1 et 3).
- **Faisabilité** : F — mémoire par robot par son numéro de série (MEM-01).

## A2. Réveil de tous les jours

- **Situation** : connexion habituelle, Cozmo sur son chargeur ou sur la table.
- **Ce qu'on voit** : il se réveille, cherche du regard, salue la personne s'il la reconnaît.
- **Selon l'état** : humeur restaurée de la veille (décroissance appliquée) ; un réveil après une soirée où on l'a
  beaucoup secoué est plus calme.
- **Existe** : réveil, salut d'un visage. **À faire** : états restaurés
  ([`etats-personnage.md`](../specs/etats-personnage.md)).
- **Étape** : 1.

## A3. Retrouvailles après une longue absence

- **Situation** : pas de connexion depuis plusieurs jours.
- **Ce qu'on voit** : un réveil plus lent, puis une joie marquée en reconnaissant la personne, et une envie de jouer.
- **Selon la mémoire** : durée de l'absence, dernière personne vue, dernier jeu.
- **Existe** (dans le code, à valider sur le robot) : au-delà de 2 jours sans connexion, réveil lent, joie marquée au
  premier visage (plus forte pour une personne connue), puis envie de jouer ; jamais de reproche. **À faire** : tenir
  compte du dernier jeu.
- **Étape** : 3.

## A4. Fatigue et sommeil

- **Situation** : batterie basse, ou longue charge sans rien qui se passe.
- **Ce qu'on voit** : il demande son chargeur, y retourne, s'endort pendant la charge, se réveille si on le touche.
- **Existe** : tout cela. **À faire** : bâiller ou ralentir quand le calme est bas et la séance longue.
- **Étape** : 1.
