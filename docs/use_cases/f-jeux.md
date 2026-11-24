# F. Jeux

*Cas d'utilisation, thème F. Vue d'ensemble, statut et étape de chaque cas : [`README.md`](README.md).*

## F1. Réflexes au cube

- **Existe** : jeu de réaction à un cube, avec niveaux et progression enregistrée.

## F2. Cache-cache du cube

- **Situation** : la personne cache le cube pendant que Cozmo ferme les yeux (il le montre à l'écran), puis dit « c'est
  bon » dans l'interface.
- **Ce qu'on voit** : Cozmo cherche, d'abord là où il l'a vu, puis autour ; il se réjouit de le trouver, boude s'il
  abandonne.
- **À faire** : modèle du monde, recherche existante. **Étape** : 2.

## F3. Réveille-moi : secouer le cube

- **Situation** : Cozmo fait semblant de dormir ; il faut secouer le cube pour le réveiller.
- **Ce qu'on voit** : plus on secoue fort, plus il se réveille vite ; s'il a été réveillé trop souvent, il grogne.
- **À faire** : détection de « secoué » validée à l'étape 0. **Étape** : 4.

## F4. Suite de couleurs

- **Situation** : Cozmo allume les cubes dans un ordre ; la personne doit les tapoter dans le même ordre.
- **Ce qu'on voit** : la suite s'allonge à chaque manche ; Cozmo encourage, se réjouit, ou se désole avec la personne.
- **À faire** : jeu original de Cozmonaute, avec ses propres règles et sa progression. **Étape** : 4.
