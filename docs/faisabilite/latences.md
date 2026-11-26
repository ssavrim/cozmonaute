# Latences

*Étude de faisabilité. Combien de temps entre un événement (une tape sur un cube, un doigt qui bouge) et la réaction
visible de Cozmo ? Les objectifs sont dans [`protocoles-evaluation.md`](../specs/protocoles-evaluation.md#latence).*

## Chaîne de la voie caméra

| Maillon | Durée | Statut |
|---------|-------|--------|
| Intervalle entre images (≈ 15 images/s) | 0 à 67 ms (attente de l'image suivante) | public |
| Exposition, compression JPEG, envoi Wi-Fi par morceaux | inconnu ; les morceaux d'image n'ont pas d'horodatage utilisable sur ce firmware | à mesurer |
| Traitement sur le PC (détection de visage, de main, suivi) | quelques ms à 20 ms par image selon le modèle | à mesurer ([`vision.md`](vision.md)) |
| Décision et commande | < 5 ms | hypothèse |
| **Affichage d'un nouveau visage** | **≈ 230 ms** : les images du visage partent dans le même flux que le son, que PyCozmo garde 7 images (à 30 images/s) en avance sur le robot | **vérifié dans le code** (`anim_controller.LEAD_FRAMES = 7`) |
| Mouvement de tête ou de roues | commande directe, hors du flux d'animation | vérifié dans le code |

**Conclusion** : une réaction **par le mouvement** (tête, corps) peut viser 150 à 300 ms ; une réaction **par les yeux**
subit aujourd'hui près d'un quart de seconde de plus. Pour le regard qui suit un doigt (D1), c'est rédhibitoire tel quel.

## Ce qui peut réduire le retard des yeux

1. **Mode « visage réactif » dans PyCozmo** : quand aucun son ne joue, garder une avance de 2 à 3 images au lieu de 7
   (l'avance existe pour éviter les trous dans le son). Risque : un son qui commence après un passage en avance courte
   peut hacher ; il faut remonter l'avance avant le son (latence ajoutée au son, pas au regard). À mesurer sur robot.
2. **Anticipation** : prédire la position de la cible 0,3 à 0,5 s plus loin (vitesse constante). Efficace pour un
   mouvement régulier, faux à chaque changement de direction.
3. **Laisser la tête mener** : pour un mouvement rapide, la tête (commande directe) suit et les yeux complètent.

Verdict pour D1 : **C** — faisable si le mode visage réactif (1) tient ses promesses ; sinon, regard qui suit les
mouvements lents seulement (2 et 3).

## Voie radio (cube)

Les événements « tapé » et « bougé » sont calculés par le robot à partir de l'accéléromètre du cube et arrivent par
radio puis Wi-Fi. Pas de mesure publique de leur délai. La réaction (lumière, son, tête) part en commande directe, sauf
une animation qui passe par le flux (son compris) : une réaction par animation subit aussi l'avance de 7 images.

Verdict pour la voie radio ≤ 300 ms : **M** — à mesurer (étape 0), et réactions immédiates par lumières, tête ou son
court plutôt que par animation.

## Voie toucher

La tape est détectée sur les mesures de l'accéléromètre contenues dans chaque état du robot (détection vérifiée sur
un robot ; fréquence des états à mesurer). Même remarque sur les animations.
Verdict : **M**.

## Sources

- Code de PyCozmo (`anim_controller.py`, `LEAD_FRAMES`) au 26 novembre 2026. Sur un robot, ce jour-là, des phrases
  perdaient leur milieu avec 14 images d'avance et restaient entières avec 7, 4 et 2 ; un essai antérieur entendait
  un son haché avec 3 ou 8.
- PyCozmo, [Cozmo Functions](https://pycozmo.readthedocs.io/en/latest/external/functions.html) (caméra ≈ 15 images/s).
