# D. Regard et attention

*Cas d'utilisation, thème D. Vue d'ensemble, statut et étape de chaque cas : [`README.md`](README.md).*

## D1. Les yeux suivent un objet ou un doigt

- **Situation** : un doigt, un cube ou un objet bouge dans le champ de la caméra.
- **Ce qu'on voit** : **les yeux de Cozmo suivent le mouvement à l'écran**, sans que la tête bouge tant que l'objet
  reste dans le champ. La personne doit voir le regard se déplacer avec son doigt.
- **Selon l'état** : suivi attentif si curieux ; regard fuyant si méfiant.
- **Existe, à valider sur robot** : détection du mouvement sur les images caméra, au plus 15/s, hors du verrou de
  session ; choix entre visages, mouvement et cube, lissage et visage procédural via `ReactiveFace`. Les clips et
  le son gardent la priorité. Le statut `regard` donne la cible, le point et une estimation de latence.
- **À mesurer** : retard visible et continuité sonore selon le
  [protocole](../specs/protocoles-evaluation.md#regard-étape-4). Le mouvement n’identifie ni doigt ni objet.
- **Étape** : 4 (après les mesures de latence de l'étape 0).
- **Faisabilité** : C — les images du visage partent aujourd'hui avec environ 0,23 s d'avance (flux partagé avec le son)
  ; il faut un mode « visage réactif » dans PyCozmo, sinon les yeux ne suivent que les mouvements lents
  ([`regard.md`](../faisabilite/regard.md), [`latences.md`](../faisabilite/latences.md)).

## D2. La tête et le corps suivent ce qui sort du champ

- **Situation** : l'objet suivi s'approche du bord de l'image.
- **Ce qu'on voit** : la tête suit ; s'il sort sur le côté, Cozmo pivote.
- **Existe, à valider sur robot** : relais borné des yeux à la tête en hauteur, puis pivot sur place pour une cible
  latérale persistante ou perdue au bord du champ. Roues autorisées, télémétrie récente, robot posé, absence de bord
  et `_turn_safe` obligatoires ; priorité aux autres activités et à l’Arrêt. Aucun suivi en translation.
  [Contrat de session](../specs/regard-personnes-session.md). **Étape** : 4.

## D3. Suivre un objet en se déplaçant

- **Situation** : on déplace lentement un cube ou sa main devant lui.
- **Ce qu'on voit** : Cozmo roule pour le suivre, à distance, et s'arrête au bord de la table ou quand il le perd.
- **Sécurité** : nouveau chemin qui fait rouler le robot : il passe par la protection commune (vitesse faible,
  observation récente obligatoire, bords).
- **Existe en session, à valider sur robot** : cible visage ou cube qui s’éloigne, direction confiée au relais du
  regard, éloignement cohérent mesuré sur une référence de 1 à 3 s, impulsions strictes de 25 mm/s pendant 0,35 s, au plus 100 mm par identité de cible
  jusqu’à sa perte effective ; changer de face du cube ou alterner les cibles ne renouvelle pas ce plafond. Observation de moins de 1,5 s,
  bords connus, télémétrie et Arrêt contrôlés par la gate. Les attentes de cadeau, de prénom, le focus,
  le suivi de visage et la stabilisation après mouvement suspendent les impulsions. La taille du visage donne seulement un indice relatif
  d’éloignement ; aucun suivi de main générique n’est déduit du mouvement de l’image.
  [Contrat de session](../specs/corps-session.md).
- **Faisabilité** : C — protection commune d'abord ; le vide n'est surveillé qu'à l'avant.

## D4. Remarquer un changement

- **Situation** : un objet a été ajouté, retiré ou déplacé pendant qu'il regardait ailleurs.
- **Ce qu'on voit** : il marque un temps d'arrêt, regarde l'endroit, montre sa surprise.
- **Existe** : changements du modèle du monde transmis au cerveau ; réaction `notice` avec la phrase factuelle comme
  raison, sans inventer de nouvelle position. Le mouvement radio d’un cube emporté reste traité par E4,
  sans avis concurrent qui masquerait sa réaction ou sa recherche. Temporisation par cube ; les entrées du cube d’un jeu restent réservées
  à ce jeu. **À valider sur robot** : marges d’absence et dérive. **Étape** : 2.
