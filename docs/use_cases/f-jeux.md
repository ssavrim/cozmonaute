# F. Jeux

*Cas d’utilisation, thème F. Vue d’ensemble, statut et étape de chaque cas : [`README.md`](README.md).*

Dans Jeux, toucher l’une des deux cartes lance directement `game_play` et la
préparation. Cozmonaute connecte les cubes nécessaires et les fait clignoter deux
secondes, pendant la pause du compagnon. La liste disparaît au profit de la partie :
« ‹ Jeux », cubes utilisés, grand signal, score, « Arrêter la partie » et règles courtes.
La carte d’accueil est masquée pendant la partie et sur l’écran de fin pour laisser
le signal et le score visibles sur téléphone. Arrêt reste visible et prioritaire.

En fin de partie, le score, une pastille accessible par essai et le résultat remplacent
la partie. Feu vert affiche le meilleur temps et, s’il est enregistré, le record du niveau joué ; Mémoire
compte les suites retrouvées. « Rejouer » relance
le même jeu ; « Changer de jeu » revient aux deux cartes.

Un cube absent reçoit une consigne courte qui le nomme, avec reprises pendant
20 secondes au maximum. L’échec reste attaché au jeu dans l’état serveur : recharger
la page retrouve la consigne et l’accueil reprend la même phrase. « Réessayer »
relance la préparation ; « Vérifier les cubes » ouvre Réglages → Cubes.
Stop et la déconnexion annulent aussi les reprises pendant la préparation, sans
laisser d’échec persistant. Un cube absent affiche par exemple : « Le cube 3 dort.
Secoue-le, puis touche Réessayer. »

Réglages → Jeux conserve la difficulté automatique par défaut, la progression et
l’historique. Réglages → Cubes regroupe couleurs et diagnostic. Les consignes restent près des commandes concernées.

## F1. Réflexes au cube

- **Existe** : jeu de réaction à un cube, avec niveaux et progression enregistrée.

## F2. Ancien Cache-cache

Retiré de la page Jeux et des propositions du compagnon le 3 décembre 2026.
Le module pur et les anciennes commandes restent compatibles ; ses épisodes et réflexions
restent consultables. Aucun souvenir de ce jeu ne déclenche une invitation à y rejouer.

## F3. Ancien Réveille-moi

Retiré le 4 décembre 2026 après essai. Aucun lancement, invitation ni proposition
à partir des souvenirs. Le module pur, les anciens épisodes et leurs réflexions
restent lisibles. Les réactions du compagnon aux secousses du corps restent actives.

## F4. Mémoire sur trois cubes

- **Situation** : dans Jeux, la personne touche la carte Mémoire ; les trois cubes sont
  connectés automatiquement et clignotent avant le départ. Cozmo allume un cube à la fois ; la personne les tapote dans le même ordre.
- **Ce qu’on voit** : la suite s’allonge à chaque manche ; Cozmo encourage, se réjouit, ou se désole avec la personne.
- **Mémoire, disponible après préparation automatique des trois cubes** : séquence croissante répartie entre les trois
  identités physiques, vitesse et longueur adaptées au stade, score par suite réussie ; erreur de cube ou
  délai dépassé termine la partie avec un encouragement. Les trois couleurs choisies sont restaurées à la
  fin ou à l’arrêt. Perdre ou remplacer n’importe quel cube interrompt la partie sans score enregistré.
  Le jeu exige trois connexions distinctes confirmées ; la préparation nomme le cube manquant
  et reprend automatiquement les connexions dans un délai limité. La sonde du 3 décembre confirme trois connexions simultanées
  avec `SetPropSlot` dans les emplacements `0..2`. **À valider sur robot** : le parcours complet et une partie.

Suite de couleurs est également retirée de l’interface et des propositions. Son module pur,
les commandes historiques et la lecture de ses anciennes parties restent conservés.

La page utilise `game_play` avec `name`, sans choix de cube. Le diagnostic et les couleurs
manuelles restent accessibles dans Réglages → Cubes. Les anciennes commandes
`game_start`, `game_ready`, `game_color` et `game_stop` restent compatibles ; le lancement manuel
historique de Mémoire conserve le diagnostic préalable.
À la fin d’une partie ou de sa préparation annulée, le compagnon reprend seul.
Arrêter la partie reste distinct de l’Arrêt général, qui exige « Reprendre ».
Le compagnon propose uniquement les deux jeux actuels selon le stade : Feu vert selon son
déblocage et Mémoire au stade adulte, si une personne est
présente et si son besoin de jeu est bas. Seules les nouvelles parties avec présence et au moins une entrée
comptent comme jeu partagé pour la croissance ; les autres résultats sont en `jeu_solo`. Stop et déconnexion
nettoient yeux et lumières sans nouvelle animation. Les commandes explicites restent permises à tout stade.
Voir les [commandes et limites de la session](../specs/cubes-jeux-session.md).

## F5. Jouer contre Cozmo — évolution à concevoir, non implémentée

La personne affronte Cozmo : chacun a son tour et son score. Deux niveaux sont envisagés :

1. **Sans roues** : les yeux, le bras et les sons montrent le tour et le résultat de Cozmo.
   Feu vert pourrait devenir un concours de réaction ; Mémoire pourrait alterner les tours
   de Cozmo et de la personne. Les règles et la mesure équitable des réponses restent à définir.
2. **Avec déplacement protégé** : Cozmo s’approche et tape physiquement un cube avec son bras,
   à partir du jeu au cube existant (`pounce`, `tap`). Chaque mouvement utilise la protection
   commune (`cozmonaute/protection.py`) et Stop gagne toujours. La portée du bras, l’approche,
   le contact et la reconnaissance de tape doivent être validés sur le robot.

Ces pistes ne changent pas les deux jeux actuels ; aucun adversaire ni mouvement supplémentaire
n’est implémenté dans cette livraison.

## Manipuler Cozmo pendant un jeu

Retour d’essai du 5 décembre 2026 : tenir ou déplacer Cozmo fait partie du jeu. « Feu vert » et
« Mémoire » ne commandent pas les roues : le soulever ou passer près d’un bord ne les interrompt plus,
et on peut les lancer Cozmo en main. Seuls « Arrêt », une chute qui dure (au moins 0,5 s, valeur
provisoire), la perte de la liaison, un cube déconnecté, l’endormissement ou une batterie basse
arrêtent la partie. Les animations restent soumises à la protection commune des mouvements.
