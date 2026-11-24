# A. Naissance et vie quotidienne

*Cas d'utilisation, thème A. Vue d'ensemble, statut et étape de chaque cas : [`README.md`](README.md).*

## A1. Premier éveil

- **Situation** : la première fois que Cozmonaute se connecte à ce robot (aucune mémoire pour lui).
- **Ce qu'on voit** : écran noir, puis les yeux s'ouvrent lentement, clignent, se ferment, se rouvrent ; Cozmo bouge la
  tête comme s'il découvrait qu'il le peut, puis le bras, prudemment, sans rouler. Il regarde autour de lui. Le premier
  visage qu'il voit le fait sursauter, puis il le fixe avec curiosité. L'interface propose alors de faire connaissance
  (B3) et de donner un nom à Cozmo.
- **Selon l'état** : tous les états partent de zéro ; la naissance ne se joue qu'une fois par robot.
- **Existe** : réveil à la connexion (animation de réveil), visage procédural. **À faire** : séquence de naissance (sans
  roues tant que les bords ne sont pas connus), marqueur « déjà né » en mémoire, découverte du corps (H1).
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
- **À faire** : lecture de la mémoire au réveil, réaction de retrouvailles.
- **Étape** : 3.

## A4. Fatigue et sommeil

- **Situation** : batterie basse, ou longue charge sans rien qui se passe.
- **Ce qu'on voit** : il demande son chargeur, y retourne, s'endort pendant la charge, se réveille si on le touche.
- **Existe** : tout cela. **À faire** : bâiller ou ralentir quand le calme est bas et la séance longue.
- **Étape** : 1.
