# Regard

*Étude de faisabilité. Les yeux de Cozmo peuvent-ils suivre un doigt de façon convaincante (D1), et la tête et le corps
prendre le relais (D2) ? Plus largement, comment rendre le regard vivant (B1, B2, B6, A1).*

## Ce qui existe

- Visage procédural de PyCozmo : position, échelle et angle du visage, paramètres de chaque œil ; clignements et
  saccades générés ; 30 images/s (vérifié dans le code).
- Écran 128×64 dont une ligne sur deux est allumée à la fois : 128×32 effectifs. Un déplacement d'un pixel se voit mal ;
  la plage utile du regard est de quelques dizaines de pixels horizontalement.
- Retard d'affichage d'environ 230 ms dû à l'avance du flux d'animation ([`latences.md`](latences.md)).

## Ce que dit la recherche

- Disney Research a obtenu un regard jugé très vivant avec une architecture **en couches** : comportements de fond
  (respiration, clignements, saccades, petits mouvements de tête) et états d'attention (lire, jeter un coup d'œil,
  s'engager, saluer une personne familière) choisis selon un score de curiosité basé sur le mouvement. L'essentiel :
  le **regard mutuel** et des comportements de fond toujours présents. Pas d'étude chiffrée publiée.
- Les gens préfèrent un robot qui **suit leur regard** (étude en interaction naturelle avec oculométrie mobile).
- Chez l'humain, l'œil suit une cible lente de façon continue et rattrape une cible rapide par saccades ; une
  saccade part environ 200 ms après le changement (ordre de grandeur classique).

## Conception retenue

1. **Couches** : fond (clignements, saccades, micro-mouvements) → attention (cible choisie par la curiosité : mouvement,
   visage, nouveauté, habituation) → expression (états du personnage).
2. **Yeux d'abord, tête ensuite, corps enfin** : les yeux couvrent le centre de l'image ; au-delà d'un seuil, la tête
   tourne ; si la cible sort du champ, le corps pivote (protection commune).
3. **Anticipation** de la cible (vitesse constante) pour compenser le retard restant.
4. **Mode visage réactif** dans PyCozmo (avance courte quand aucun son ne joue) : condition principale.

## Verdicts

| Exigence | Verdict |
|----------|---------|
| Regard vivant de fond, attention à un visage, regard mutuel | **F** (existant + couches) |
| Yeux qui suivent un doigt ou un cube avec un retard ≤ 250 ms | **C** : mode visage réactif dans PyCozmo, mesuré sur robot |
| Si la condition échoue | suivi des mouvements **lents** seulement (≤ 20 cm/s à 30 cm), tête en appui |
| Tête puis corps qui prennent le relais | **F** (commandes directes, protection commune pour le corps) |

## Sources

- [Disney Research Makes Robotic Gaze Interaction Eerily Lifelike (IEEE
  Spectrum)](https://spectrum.ieee.org/disney-research-robotic-gaze).
- [In natural interaction with embodied robots, we prefer it when they follow our
  gaze](https://pmc.ncbi.nlm.nih.gov/articles/PMC6452241).
- [Realistic and Interactive Robot Gaze (Caltech)](https://resolver.caltech.edu/CaltechAUTHORS:20210216-102030617).
- PyCozmo : `procedural_face.py`, `anim_controller.py` ; [Cozmo
  Functions](https://pycozmo.readthedocs.io/en/latest/external/functions.html) (écran).
