# E. Cubes

*Cas d’utilisation, thème E. Vue d’ensemble, statut et étape de chaque cas : [`README.md`](README.md).*

## E1. Découvrir un cube

- **Situation** : un cube est vu ou connecté pour la première fois.
- **Ce qu’on voit** : Cozmo s’en approche, l’examine sous plusieurs angles, le touche du bras, s’étonne quand il
  s’allume.
- **Existe** : découverte curieuse une fois par type de cube et par robot, jalon `premier_cube` sur `cube1` à `cube3`.
  Un cube vu peut ensuite être examiné par le jeu « inspect », sous les protections des roues. **Étape** : 4.

## E2. Se connecter à un cube et changer sa couleur

- **Situation** : Cozmo voit un cube non connecté, ou veut jouer.
- **Ce qu’on voit** : il « réveille » le cube (connexion), l’allume d’une couleur qui dépend de son humeur, change de
  couleur quand on le touche.
- **Existe** : connexion explicite, décidée par le compagnon ou préparée automatiquement par `game_play` ; choix de couleur par commande de session,
  conservé par type de cube dans la mémoire du robot et réappliqué à la connexion, avec un bref regard joyeux.
  Sans choix, la couleur suit le slot radio comme auparavant. Les jeux restaurent cette couleur ;
  le choix pendant le sommeil ne lance pas de regard joyeux.
  Mémoire réserve les trois identités physiques et restaure chacune des trois couleurs.
  Avant le jeu, les cubes utilisés clignotent deux secondes puis retrouvent leur couleur. Un cube
  endormi est nommé dans la consigne de réveil ; les connexions reprennent pendant 20 secondes
  au maximum. Stop libère aussi les demandes en attente. Les couleurs manuelles et le diagnostic
  sont repliés dans « Réglages des cubes ».
  Le diagnostic explicite `cubes_diagnostic` expose les trois disponibilités et conserve au journal les
  identifiants radio, identités physiques et remplacements observés. La sonde du 3 décembre 2026 a
  confirmé les connexions simultanées dans les emplacements `0`, `1`, `2` avec `SetPropSlot`. Mémoire
  est disponible après confirmation automatique des trois connexions au lancement ; la validation complète d’une partie
  reste à effectuer. Le compagnon garde par défaut sa connexion à un seul cube.
  **À faire** : couleur liée à l’humeur. **Étape** : 4.

## E3. Sursauter quand on tapote ou secoue un cube

- **Situation** : quelqu’un tapote ou secoue un cube pendant que Cozmo fait autre chose.
- **Ce qu’on voit** : il sursaute, se tourne vers le cube ; s’il était en train de jouer, il s’en réjouit au contraire.
- **Selon l’état** : sursaut plus fort si le calme est bas ; habituation si on recommence souvent.
- **Existe** : réaction aux tapes et mouvements, reconnaissance radio continue, sursaut à une secousse, avec délai
  entre réactions et effet sur le calme, sans mémoire de contact sur le robot. La courte attente provisoire
  après un mouvement laisse la secousse prendre la priorité sur la recherche ordinaire du cube. Un jeu consomme les entrées de son cube sans sursaut concurrent.
  **Provisoire** : les seuils de secousse restent à mesurer. Les autres gestes restent désactivés sans rapport de seuils validés
  validé (`COZMONAUTE_CUBE_THRESHOLDS`, voir [câblage](../specs/cubes-jeux-session.md)). **Étape** : 4.
- **Faisabilité** : M — tapé et retourné viennent du robot ; secoué et lâché à valider physiquement ; « soulevé » seulement
  s’il se distingue de « glissé » ([`cubes.md`](../faisabilite/cubes.md)).

## E4. Le cube qu’on lui prend

- **Existe** : un cube qui bouge hors de vue déclenche une réaction et une recherche.
- **À faire** : surprise, mémoire, comportement qui change la fois suivante
  ([`boucle-continuite.md`](../specs/boucle-continuite.md)). **Étape** : 1.

## E5. Manipuler : pousser, rouler, porter

- **Existe** : jeux avec un cube vu : bondir dessus, le pousser, inviter à le tapoter, l’examiner, le porter, le faire
  rouler sur une autre face.
