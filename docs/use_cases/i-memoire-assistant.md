# I. Mémoire et assistant

*Cas d'utilisation, thème I. Vue d'ensemble, statut et étape de chaque cas : [`README.md`](README.md).*

## I1. Se souvenir de ce qu'on a fait ensemble

- **Ce qu'on voit** : en revoyant une personne, Cozmo propose le jeu qu'ils ont fait la dernière fois, ou évite celui
  qu'il a perdu.
- **Étape** : 3 ([`memoire.md`](../specs/memoire.md)).

## I2. Interroger la mémoire de Cozmo avec un assistant

- **Situation** : la personne demande à un assistant LLM « qu'a fait Cozmo cette semaine ? ».
- **Ce qu'on voit** : une réponse tirée de la mémoire, qui distingue ce que Cozmo a observé de ce qu'il en déduit.
- **Vie privée** : les noms ne sont partagés que si la personne l'a autorisé.
- **Étape** : 3.

## I3. Faire oublier, faire renaître

- **Situation** : effacer une personne, une période, ou tout.
- **Ce qu'on voit** : après un effacement complet, la prochaine connexion rejoue le premier éveil (A1).
- **Existe** (dans le code, à valider sur le robot) : Réglages › Mémoire efface une personne, ce qui précède une date ou
  tout ; après « Tout effacer », la connexion suivante rejoue la naissance.
- **Étape** : 3.

## I4. Demander une séquence à l'assistant

- **Existe** : une séquence décrite en langage naturel est transformée en étapes JSON reconnues, puis exécutée dans les
  limites (128 étapes, 60 s), sans image de la caméra envoyée au LLM.

## I5. Rencontrer un autre Cozmo

- **Situation** : deux robots, chacun avec son Cozmonaute, sur la même table (exploratoire).
- **Ce qu'on voit** : ils se remarquent, s'observent, se « saluent » ; avec le temps, ils deviennent familiers.
- **Contrainte** : un Cozmo ne se reconnaît pas comme les marqueurs des cubes ; il faut soit un repère visuel posé
  sur l'autre robot, soit un échange entre les deux Cozmonaute sur le réseau local.
- **À faire** : tout. **Étape** : exploratoire, après l'étape 9.
- **Faisabilité** : C — chaque Cozmo est son propre point d'accès à la même adresse : deux PC, ou deux interfaces Wi-Fi
  isolées ([`multi-robots.md`](../faisabilite/multi-robots.md)).
