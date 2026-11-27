# Cubes

*Étude de faisabilité. Que peut-on déduire des signaux des cubes (E3, E4, F3, F4), et jusqu'où Cozmo peut-il les
manipuler (E2, E5, E6, E7, B7, L5) ?*

## Signaux

| Signal | Origine | État |
|--------|---------|------|
| Tapé, tapé filtré | calculé par le robot | utilisé par Cozmonaute (réaction « cube ») |
| Bougé, arrêté | calculé par le robot | « bougé » utilisé ; « arrêté » gardé dans le modèle du monde, sans réaction |
| Face vers le haut changée | calculé par le robot | gardée dans le modèle du monde, sans réaction |
| Accéléromètre brut | toutes les 30 ms (≈ 33 mesures/s) après `StreamObjectAccel` | enregistré par le banc pendant les essais seulement ; non validé de bout en bout |

Tous ces messages sont enregistrés par le banc de mesure (vue Cubes, mode avancé), essai par essai ; voir
[`protocoles-evaluation.md`](../specs/protocoles-evaluation.md#banc-des-cubes-étape-0).
| Identité | chaque cube (1, 2, 3) a ses symboles et son identifiant radio ; Cozmonaute relie déjà les deux | vérifié dans le code |

Ce qu'on peut en tirer, à partir des connaissances sur la reconnaissance d'activité par accéléromètre :

| Situation | Indice | Verdict |
|-----------|--------|---------|
| Tapé | événement du robot | **F** (existant) |
| Retourné | changement de face vers le haut | **F**, sous réserve du banc (événement non encore utilisé) |
| Secoué | énergie de l'accélération sur une fenêtre de 0,5 s, au-dessus d'un seuil, avec alternances de signe | **M** (débit réel à mesurer) |
| Lâché | chute libre (norme proche de 0) puis choc | **M** (33 mesures/s : une chute de 2 cm dure ≈ 64 ms, soit 2 mesures — juste) |
| Soulevé ou glissé | composante verticale vs horizontale de l'accélération, une fois la gravité retirée ; mouvements lents peu marqués | **M**, risque élevé ; abandonné s'il ne passe pas le seuil du banc |

## Manipulation

- **Existant** : bondir sur un cube, le pousser, l'examiner, le porter, le faire rouler sur une autre face
  (Cozmonaute), retour au chargeur par marqueur.
- **Prise d'un cube** : le bras de Cozmo saisit un cube par une face accessible ; un cube posé sur le côté ne se saisit
  que d'un côté. Des cours de robotique (Carnegie Mellon, 15-494) ont fait prendre et déposer des cubes à Cozmo à partir
  de la pose des marqueurs ; le matériel en est donc capable. **F** pour la prise, sous la précision de pose.
- **Poussée apprise** (E6) : un modèle de poussée appris par processus gaussien a permis un contrôle en boucle fermée
  avec une dizaine d'exemples (erreur ≈ 14 mm), et égalé le modèle analytique avec ≈ 200 exemples ; « apprendre un
  modèle pour contrôler est plus facile qu'apprendre un modèle pour simuler ». Avec 30 essais et une mesure du cube par
  la caméra, battre une règle fixe est plausible : **M** (critère de
  [`protocoles-evaluation.md`](../specs/protocoles-evaluation.md#poussée-courte-étape-7)).
- **Empiler** (E7) : poser un cube de 44 mm sur un autre demande une pose précise à quelques millimètres près au moment
  de la dépose, donc une approche lente et une vérification. **C** : précision de pose du marqueur mesurée sous 30 cm.
- **Apporter un cube à une personne** (B7) : poussée ou port vers un visage, mouvement du compagnon : **C** (protection
  commune, poussée validée).

## Jeux

- Suite de couleurs (F4) : lumières par cube et tapes par cube : **F**.
- Réveille-moi (F3) : dépend de « secoué » : **M**.

## Sources

- PyCozmo, [Cozmo Functions](https://pycozmo.readthedocs.io/en/latest/external/functions.html) (signaux et débit de
  l'accéléromètre des cubes).
- [Carnegie Mellon 15-494, Cognitive Robotics, Lab
  12](https://www.cs.cmu.edu/afs/cs/academic/class/15494-s18/labs/lab12/lab12.html)
  (prise de cubes par Cozmo).
- [A Data-Efficient Approach to Precise and Controlled Pushing](https://arxiv.org/pdf/1807.09904).
- [Let's Push Things Forward: A Survey on Robot Pushing](https://arxiv.org/pdf/1905.05138).
- [Bao et Intille, Activity Recognition from User-Annotated Acceleration
  Data](https://users.ece.cmu.edu/%7Ebfrench/ewatch_files/papers/acceleromter%20activity%20recog/BaoIntille04.pdf).
