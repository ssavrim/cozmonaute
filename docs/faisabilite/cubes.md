# Cubes

Décision du 4 décembre 2026 : Réveille-moi est retiré des lancements et propositions.
Feu vert et Mémoire restent disponibles ; les anciennes études ci-dessous sont historiques.


*Étude de faisabilité. Que peut-on déduire des signaux des cubes (E3, E4, F3, F4), et jusqu’où Cozmo peut-il les
manipuler (E2, E5, E6, E7, B7, L5) ?*

## Signaux

| Signal | Origine | État |
|--------|---------|------|
| Tapé, tapé filtré | calculé par le robot | utilisé par Cozmonaute (réaction « cube ») |
| Bougé, arrêté | calculé par le robot | « bougé » utilisé ; « arrêté » gardé dans le modèle du monde, sans réaction |
| Face vers le haut changée | calculé par le robot | gardée dans le modèle du monde, sans réaction |
| Accéléromètre brut | toutes les 30 ms (≈ 33 mesures/s) après `StreamObjectAccel` | traité en continu lorsque la reconnaissance est nécessaire ; seuils provisoires |

Ces messages sont traités sans collecte de séance. Les limites des réactions sont dans les
[protocoles de validation physique](../specs/protocoles-evaluation.md#gestes-sur-les-cubes).
| Identité | chaque cube (1, 2, 3) a ses symboles et son identifiant radio ; Cozmonaute relie déjà les deux | vérifié dans le code |

Ce qu’on peut en tirer, à partir des connaissances sur la reconnaissance d’activité par accéléromètre :

| Situation | Indice | Verdict |
|-----------|--------|---------|
| Tapé | événement du robot | **F** (existant) |
| Retourné | changement de face vers le haut | **F**, sous réserve de validation physique (événement non encore utilisé) |
| Secoué | énergie de l’accélération sur une fenêtre de 0,5 s, au-dessus d’un seuil, avec alternances de signe | **M** (débit réel à mesurer) |
| Lâché | chute libre (norme proche de 0) puis choc | **M** (33 mesures/s : une chute de 2 cm dure ≈ 64 ms, soit 2 mesures — juste) |
| Soulevé ou glissé | composante verticale vs horizontale de l’accélération, une fois la gravité retirée ; mouvements lents peu marqués | **M**, risque élevé ; abandonné s’il ne passe pas le seuil de validation physique |

## Manipulation

- **Existant** : bondir sur un cube, le pousser, l’examiner, le porter, le faire rouler sur une autre face
  (Cozmonaute), retour au chargeur par marqueur.
- **Prise d’un cube** : le bras de Cozmo saisit un cube par une face accessible ; un cube posé sur le côté ne se saisit
  que d’un côté. Des cours de robotique (Carnegie Mellon, 15-494) ont fait prendre et déposer des cubes à Cozmo à partir
  de la pose des marqueurs ; le matériel en est donc capable. **F** pour la prise, sous la précision de pose.
- **Apporter un cube à une personne** (B7) : poussée ou port vers un visage, mouvement du compagnon : **C** (protection
  commune, poussée validée).

## Jeux

- Suite de couleurs (F4) : lumières par cube et tapes par cube : **F**.
- Réveille-moi (F3) : dépend de « secoué » : **M**.

### Sonde du 3 décembre 2026 : trois emplacements réels

La sonde sur le robot a confirmé la connexion simultanée des trois cubes. Le paquet `0x05`,
nommé `ObjectConnect(factory_id: uint32, connect: bool)` dans PyCozmo, correspond à
`SetPropSlot(factory_id: uint32, slot: uint8)` dans le protocole original. Le cinquième octet
utile est donc un emplacement, pas un booléen. Voir la ligne `0x05` des
[écarts de protocole](../../third_party/pycozmo/docs/specs/protocol-gaps.md).

- Les identités d’usine envoyées dans les emplacements `0`, `1`, `2` ont donné trois rapports
  `ObjectConnectionState` connectés simultanément, avec `object_id = slot`, sans remplacement.
- `factory_id = 0` libère seulement l’emplacement demandé ; le cube qui l’occupait est signalé déconnecté.
- L’ancien `connect=True` envoyait toujours `1` : les cubes se remplaçaient dans l’emplacement `1`.
  L’ancien `connect=False` envoyait `0` et demandait une connexion dans l’emplacement `0`, sans déconnecter.
  Les remplacements observés le 30 novembre venaient de cette interprétation du protocole.

Cozmonaute adapte ce paquet dans `cube_slots.py`, sans modifier le sous-module PyCozmo.
L’allocateur réserve les emplacements `0..2`, garde la préférence par identité d’usine, limite par défaut
à un cube par type et ne réutilise jamais un emplacement encore signalé connecté. Une déconnexion
explicite envoie une identité nulle ; un changement manuel de cube attend le rapport de libération.

Le compagnon conserve par défaut un seul cube. La commande explicite `cubes_diagnostic` le met en pause
et tente au plus une identité par type, une demande à la fois, avec quatre secondes pour chaque réponse.
Les cubes déjà connectés sont conservés. Le journal garde identités, emplacements, connexions,
déconnexions et remplacements ; `cubes_multi` expose les trois disponibilités et le résultat en français.

Mémoire est disponible sur le robot après confirmation du diagnostic : trois emplacements, trois identités
physiques distinctes et les trois types simultanément connectés. La séquence lumineuse croît, les tapes
répondent dans le même ordre et les couleurs choisies sont restaurées. Perdre ou remplacer un cube
interrompt la partie et révoque la confirmation ; il faut refaire le diagnostic.

La connexion simultanée est donc prouvée par la sonde du 3 décembre. La validation complète de
l’adaptateur Cozmonaute et d’une partie de Mémoire sur le robot reste à effectuer. Les tests de session,
de trames et du simulateur ne remplacent pas cette validation physique.

## Sources

- PyCozmo, [Cozmo Functions](https://pycozmo.readthedocs.io/en/latest/external/functions.html) (signaux et débit de
  l’accéléromètre des cubes).
- [Carnegie Mellon 15-494, Cognitive Robotics, Lab
  12](https://www.cs.cmu.edu/afs/cs/academic/class/15494-s18/labs/lab12/lab12.html)
  (prise de cubes par Cozmo).
- [A Data-Efficient Approach to Precise and Controlled Pushing](https://arxiv.org/pdf/1807.09904).
- [Let’s Push Things Forward: A Survey on Robot Pushing](https://arxiv.org/pdf/1905.05138).
- [Bao et Intille, Activity Recognition from User-Annotated Acceleration
  Data](https://users.ece.cmu.edu/%7Ebfrench/ewatch_files/papers/acceleromter%20activity%20recog/BaoIntille04.pdf).
