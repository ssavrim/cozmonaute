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
- **Étape** : 3.

## I4. Demander une séquence à l'assistant

- **Existe** : une séquence décrite en langage naturel est transformée en étapes JSON reconnues, puis exécutée dans les
  limites (128 étapes, 60 s), sans image de la caméra envoyée au LLM.
