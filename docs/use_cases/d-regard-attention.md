# D. Regard et attention

*Cas d'utilisation, thème D. Vue d'ensemble, statut et étape de chaque cas : [`README.md`](README.md).*

## D1. Les yeux suivent un objet ou un doigt

- **Situation** : un doigt, un cube ou un objet bouge dans le champ de la caméra.
- **Ce qu'on voit** : **les yeux de Cozmo suivent le mouvement à l'écran**, sans que la tête bouge tant que l'objet
  reste dans le champ. La personne doit voir le regard se déplacer avec son doigt.
- **Selon l'état** : suivi attentif si curieux ; regard fuyant si méfiant.
- **Existe** : le visage procédural de PyCozmo a des paramètres de position du visage et des yeux. **À faire** :
  détection du mouvement à chaque image (environ 15 par seconde) et non toutes les 1,5 s, position du regard calculée à
  partir de la position dans l'image, lissage ; latence mesurée (voie caméra,
  [`protocoles-evaluation.md`](../specs/protocoles-evaluation.md)).
- **Étape** : 4 (après les mesures de latence de l'étape 0).
- **Faisabilité** : C — les images du visage partent aujourd'hui avec environ 0,23 s d'avance (flux partagé avec le son)
  ; il faut un mode « visage réactif » dans PyCozmo, sinon les yeux ne suivent que les mouvements lents
  ([`regard.md`](../faisabilite/regard.md), [`latences.md`](../faisabilite/latences.md)).

## D2. La tête et le corps suivent ce qui sort du champ

- **Situation** : l'objet suivi s'approche du bord de l'image.
- **Ce qu'on voit** : la tête suit ; s'il sort sur le côté, Cozmo pivote.
- **Existe** : le corps se tourne vers un visage et le suit quelques secondes. **À faire** : même chose pour un objet
  ou un doigt, enchaîné avec D1. **Étape** : 4.

## D3. Suivre un objet en se déplaçant

- **Situation** : on déplace lentement un cube ou sa main devant lui.
- **Ce qu'on voit** : Cozmo roule pour le suivre, à distance, et s'arrête au bord de la table ou quand il le perd.
- **Sécurité** : nouveau chemin qui fait rouler le robot : il passe par la protection commune (vitesse faible,
  observation récente obligatoire, bords).
- **À faire** : tout, après la protection commune. **Étape** : 4.
- **Faisabilité** : C — protection commune d'abord ; le vide n'est surveillé qu'à l'avant.

## D4. Remarquer un changement

- **Situation** : un objet a été ajouté, retiré ou déplacé pendant qu'il regardait ailleurs.
- **Ce qu'on voit** : il marque un temps d'arrêt, regarde l'endroit, montre sa surprise.
- **À faire** : modèle du monde ([`modele-monde.md`](../specs/modele-monde.md)). **Étape** : 2.
