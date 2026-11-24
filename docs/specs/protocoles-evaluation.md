# Protocoles d'évaluation

*Spécification des essais de la [feuille de route](../ROADMAP-REALISME.md). Les seuils ci-dessous sont des
propositions : ils sont relus, puis figés **avant** les essais. Un seuil changé après avoir vu les résultats fait un
nouveau protocole, avec une nouvelle série d'essais.*

## Règles communes

- Chaque essai est consigné (date, personne, éclairage, version du code, résultat) dans un rapport séparé, sous
  `docs/mesures/` ; les traces brutes restent locales.
- On distingue toujours « testé hors ligne » (traces rejouées, robot simulé) et « vérifié sur robot ».
- Un critère porte sur des essais **nouveaux** : ni ceux qui ont servi à régler, ni ceux de l'enrôlement.
- Chaque protocole dit ce qui se passe en cas d'échec : poursuite, nouveau réglage (une fois), ou abandon du chantier.

## Latence

Le délai se mesure entre deux horodatages du PC, par voie :

| Voie | Départ | Arrivée |
|------|--------|---------|
| Radio (cube) | réception de `ObjectTapped` ou `ObjectMoved` | envoi de la première commande de la réaction (lumière, animation) |
| Toucher | détection du toucher par `RobotSession` | envoi de la première commande de la réaction |
| Caméra | date de l'image où l'objet ou le visage est détecté | envoi de la première commande de la réaction |

Le délai jusqu'au mouvement visible du robot (Wi-Fi + robot) est mesuré une fois à part, par vidéo à 60 images par
seconde, pour savoir ce qu'il ajoute.

| Voie | Objectif proposé | Mesure |
|------|------------------|--------|
| Radio | ≤ 300 ms au 95e centile | 50 essais |
| Toucher | ≤ 300 ms au 95e centile | 50 essais |
| Caméra | pas d'objectif en v1 : la surveillance des cubes tourne toutes les 1,5 s ; mesurer et décider s'il faut la changer | 50 essais |

## Banc des cubes (étape 0)

**Questions** : quels messages le robot envoie (`ObjectMoved`, `ObjectStoppedMoving`, `ObjectUpAxisChanged`,
`ObjectAccel`), à quel rythme, et quelles situations ils permettent de distinguer.

**Situations** (2 personnes × 20 essais chacune) : tapé, secoué, retourné sur une autre face, glissé sur la table sans
le lever, soulevé de 5 cm puis reposé sur la même face, lâché de 2 cm, plus 10 minutes de manipulation ordinaire autour
du robot sans geste particulier.

**Mesures** : débit de chaque message ; matrice de confusion du classifieur proposé ; déclenchements intempestifs
pendant la manipulation ordinaire.

**Critère d'utilisation** d'une situation : rappel ≥ 0,9, précision ≥ 0,9, au plus 1 déclenchement intempestif par
10 minutes. « Soulevé » n'est gardé que s'il se distingue de « glissé » à ces seuils ; sinon il est abandonné (et non
remplacé par une détection approximative).

## Gestes de la main (étapes 0 et 6)

- **Enrôlement** : séance A, la personne fait chaque geste.
- **Test** : séance B, un autre jour, 3 éclairages (jour, lampe, pénombre), distances de 30 et 60 cm.
- **Contenu** : 20 essais par geste connu ; 40 gestes non enrôlés ; 10 minutes de mouvements de main ordinaires (parler,
  boire, montrer) ; 5 minutes sans main.
- **Mesures** : reconnaissance par geste, rejet des gestes inconnus, déclenchements intempestifs par minute, comparés en
  gris et en couleur.
- **Étape 0 (faisabilité)** : go si, sur au moins 5 gestes, reconnaissance ≥ 0,85, rejet des inconnus ≥ 0,9 et au plus
  1 déclenchement intempestif par 10 minutes ; sinon le chantier est mis en attente.
- **Étape 6** : mêmes seuils, avec la version intégrée et une deuxième personne.

## Modèle du monde (étape 2)

20 scénarios sur robot : cube déplacé hors de vue, cube retiré, robot soulevé et reposé ailleurs, cube revu ailleurs,
redémarrage avec et sans chargeur connu.

**Critère** : aucune réponse qui affirme comme actuelle une position non observée (0 sur 20) ; état et validité du
repère justes dans au moins 19 scénarios sur 20.

## Mémoire (étape 3)

- Chaque portée d'effacement : aucune trace restante (requête directe sur le fichier, index compris).
- Par MCP : 20 questions sur des événements connus ; l'événement attendu figure dans les 5 premiers résultats au moins
  18 fois ; chaque résultat porte source, nature, confiance et date.
- Aucune interprétation renvoyée avec la nature `observation` (0 cas).

## Piles (étape 5)

- 20 piles de 2 cubes, à différentes distances et orientations.
- 20 essais de chaque contre-exemple : cubes alignés dans l'image mais éloignés en profondeur ; cube tenu à la main
  au-dessus d'un autre ; cubes côte à côte ; cube posé sur un autre objet.
- **Critère** : au moins 18 piles détectées sur 20, au plus 1 faux positif sur les 80 contre-exemples.

## Poussée courte (étape 7)

- Le déplacement **du cube** est mesuré par la caméra, avant et après (pas déduit du déplacement du robot).
- Apprentissage : au plus 30 essais ; test : 20 essais nouveaux, à des vitesses et durées non vues.
- Référence : une règle fixe (le cube avance de la distance parcourue par le robot après le contact).
- **Critère** : l'erreur médiane du modèle appris est inférieure d'au moins 20 % à celle de la règle fixe ; sinon le
  chantier s'arrête là.

## Empilement (étape 8, exploratoire)

Chaque sous-compétence a son critère sur 20 essais nouveaux avant de passer à la suivante :

| Sous-compétence | Critère proposé |
|-----------------|-----------------|
| Approche du cube | à moins de 20 mm de la position de prise, 18 fois sur 20 |
| Alignement | écart d'angle sous 5°, 18 fois sur 20 |
| Prise | cube levé et tenu, 17 fois sur 20 |
| Pose sur un autre cube | cube posé et resté en place, 15 fois sur 20 |
| Vérification | pile confirmée par la détection de l'étape 5 |

Toute chute de cube hors de la table arrête la série.

## Boucle de continuité

Pour chaque scénario de [`boucle-continuite.md`](boucle-continuite.md), 10 répétitions sur robot avec la mémoire et
les états préparés, et 10 répétitions témoins avec mémoire et états vides.

**Critère** : la décision attendue est prise au moins 9 fois sur 10, et jamais dans les répétitions témoins.

## Non-régression du compagnon

Avec des états à zéro et une mémoire vide, les décisions du compagnon sont identiques à celles d'avant (tests et
traces existants rejoués).
