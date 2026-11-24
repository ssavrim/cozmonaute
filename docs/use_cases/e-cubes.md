# E. Cubes

*Cas d'utilisation, thème E. Vue d'ensemble, statut et étape de chaque cas : [`README.md`](README.md).*

## E1. Découvrir un cube

- **Situation** : un cube est vu ou connecté pour la première fois.
- **Ce qu'on voit** : Cozmo s'en approche, l'examine sous plusieurs angles, le touche du bras, s'étonne quand il
  s'allume.
- **Existe** : examen d'un cube vu (jeu « inspect »). **À faire** : réaction de première fois, mémorisée. **Étape** : 4.

## E2. Se connecter à un cube et changer sa couleur

- **Situation** : Cozmo voit un cube non connecté, ou veut jouer.
- **Ce qu'on voit** : il « réveille » le cube (connexion), l'allume d'une couleur qui dépend de son humeur, change de
  couleur quand on le touche.
- **Existe** : connexion des cubes et lumières depuis l'interface et pendant les jeux. **À faire** : connexion décidée
  par Cozmo, couleur liée à l'humeur. **Étape** : 4.

## E3. Sursauter quand on tapote ou secoue un cube

- **Situation** : quelqu'un tapote ou secoue un cube pendant que Cozmo fait autre chose.
- **Ce qu'on voit** : il sursaute, se tourne vers le cube ; s'il était en train de jouer, il s'en réjouit au contraire.
- **Selon l'état** : sursaut plus fort si le calme est bas ; habituation si on recommence souvent.
- **Existe** : réaction à un cube manipulé (tapé ou bougé). **À faire** : distinguer tapé, secoué, retourné selon le
  banc
  d'essai de l'étape 0 ; sursaut et habituation. **Étape** : 4.
- **Faisabilité** : M — tapé et retourné viennent du robot ; secoué et lâché à valider au banc ; « soulevé » seulement
  s'il se distingue de « glissé » ([`cubes.md`](../faisabilite/cubes.md)).

## E4. Le cube qu'on lui prend

- **Existe** : un cube qui bouge hors de vue déclenche une réaction et une recherche.
- **À faire** : surprise, mémoire, comportement qui change la fois suivante
  ([`boucle-continuite.md`](../specs/boucle-continuite.md)). **Étape** : 1.

## E5. Manipuler : pousser, rouler, porter

- **Existe** : jeux avec un cube vu : bondir dessus, le pousser, inviter à le tapoter, l'examiner, le porter, le faire
  rouler sur une autre face.

## E6. Apprendre à pousser

- **Ce qu'on voit** : au début, ses poussées sont maladroites ; au fil des essais, il pousse le cube à la distance
  voulue. L'interface montre les progrès (H3).
- **Étape** : 7 (critères dans [`protocoles-evaluation.md`](../specs/protocoles-evaluation.md)).

## E7. Empiler

- **Ce qu'on voit** : il pose un cube sur un autre et vérifie le résultat.
- **Étape** : 8, exploratoire.
- **Faisabilité** : C — le matériel sait prendre un cube ; tout dépend de la précision de pose sous 30 cm
  ([`cubes.md`](../faisabilite/cubes.md)).
