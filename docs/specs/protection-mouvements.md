# Protection commune des mouvements

*Spécification, non implémentée. À faire avant l'apprentissage moteur (étape 7) ; utile dès qu'un nouveau chemin fait
bouger le robot. Voir la [feuille de route](../ROADMAP-REALISME.md).*

## Problème

Aujourd'hui (code au 24 novembre 2026), les commandes de mouvement sont dispersées : environ 90 appels dans
`robot.py` (pilotage, recherche de personne, exploration, jeu de cube, recul, recherche de cube, retour et descente du
chargeur, navigation, séquences, jeux) et un dans `firmware_dock.py`. Chaque chemin a son propre état
(`charger_exit`, `docking`, `charger_search`, `navigation`, `program`, `game`, `cube_play`, …) et ses propres
vérifications. Arrêt les annule un par un. Les règles du projet (Arrêt toujours opérant, roues coupées après 600 ms
sans commande, mouvements courts et lents, gestion de la déconnexion, de la batterie faible, du soulèvement, du
retournement et du vide) sont respectées chemin par chemin, pas par construction.

L'apprentissage moteur ajoutera des essais décidés par Cozmo lui-même : ils ne doivent pas être un chemin de plus avec
ses propres contrôles.

## Règle

**Toute commande qui bouge les roues, la tête ou le bras passe par un seul contrôleur, `MotionGate`.** Aucun autre code
n'appelle directement `drive_wheels`, `set_head_angle`, `set_lift_height`, les commandes d'accostage ou une animation
avec mouvement de roues.

## Demande de mouvement

`gate.request(origine, mouvement, limites=None)` renvoie un **bail** (accepté) ou un **refus** avec sa raison en
français. Le bail est renouvelé par `gate.renew(bail)` au plus tard toutes les 0,6 s ; sans renouvellement, la gate
arrête les moteurs (le bail de 0,6 s des commandes de roues reste en plus côté commande).

| Origine | Priorité | Exemples |
|---------|----------|----------|
| `arret` | 0 (absolue) | bouton Arrêt, déconnexion |
| `securite` | 1 | réflexe de recul au bord, arrêt sur vide ou soulèvement |
| `interface` | 2 | pilotage manuel, navigation demandée |
| `sequence` | 3 | séquence LLM, programme, jeu |
| `compagnon` | 4 | recherche, exploration, jeu de cube, retour au chargeur |
| `animation` | 4 | animation jouée avec ses mouvements de roues (aujourd'hui aucune : `motion=False`) |
| `apprentissage` | 5 | essais d'apprentissage moteur |

Un seul mouvement est actif. Une demande de priorité plus forte interrompt le mouvement en cours (qui reçoit la raison) ;
une demande de priorité égale ou plus faible est refusée tant qu'il dure.

## Contrôles

À l'acceptation, puis à chaque renouvellement et à chaque nouvel état du robot pendant le mouvement, dans cet ordre :

1. **Arrêt** : verrou d'arrêt levé ? (voir plus bas)
2. **Liaison** : robot connecté ; dernier état reçu il y a moins de 0,6 s.
3. **Corps** : ni soulevé, ni en chute, ni retourné.
4. **Vide** : pas de vide détecté (sauf recul de l'origine `securite`).
5. **Bords connus** : avancer, tourner ou reculer reste compatible avec la mémoire des bords (`edges`).
6. **Batterie** : sous le seuil critique, seuls `arret`, `securite`, `interface` et le retour au chargeur sont acceptés.
7. **Limites de l'origine** (tableau ci-dessous).
8. **Fraîcheur** : un mouvement guidé par la perception (aller vers un cube, suivre un visage) s'arrête si l'observation
   qui le guide a plus de 1,5 s.
9. **Budget** (apprentissage) : nombre d'essais et durée totale de la séance.

Un contrôle qui échoue pendant le mouvement arrête les moteurs immédiatement et termine le bail avec sa raison
(`stopped_by`), consignée dans le journal.

## Limites par origine (valeurs initiales)

| Origine | Vitesse roues | Distance / angle par bail | Durée par bail | Exigence en plus |
|---------|---------------|---------------------------|----------------|------------------|
| `interface` | 220 mm/s | — | renouvelée par l'utilisateur | — |
| `sequence` | celles de la séquence (128 étapes, 60 s) | 200 mm, 180° par étape | 60 s au total | — |
| `compagnon` | 100 mm/s | celles du comportement | 30 s | — |
| `animation` | celle de l'animation | non bornée d'avance | 20 s | arrêt sur vide et soulèvement |
| `apprentissage` | 40 mm/s | 100 mm, 90° | 3 s | sol déjà parcouru (`edges`), espace libre de 150 mm, au plus 20 essais et 10 min par séance |

## Arrêt prioritaire

- Arrêt (bouton, raccourci clavier, commande) lève le **verrou d'arrêt** : la gate arrête roues, tête et bras, annule
  l'animation en cours, termine tous les baux, et annule aussi une analyse LLM en cours (règle existante).
- Pendant le verrou, toute demande est refusée sauf `securite`.
- Le verrou est levé par la prochaine commande explicite de l'utilisateur, ou par la reprise du compagnon par
  l'utilisateur ; jamais par le compagnon, une séquence ou l'apprentissage.
- Un Arrêt est traité même si un autre mouvement tient le verrou interne de la gate (il ne l'attend pas).

## Ce que la gate ne fait pas

- Elle ne choisit pas les mouvements (ce sont les comportements).
- Elle ne remplace pas le serveur MCP de PyCozmo, qui a ses propres limites et tourne dans un autre processus ;
  Cozmonaute et ce serveur ne pilotent pas le robot en même temps.

## Migration

1. Introduire la gate, avec des origines et limites qui reproduisent le comportement actuel.
2. Passer les chemins un par un, en gardant leurs tests ; test qui échoue si un module appelle une commande de
   mouvement sans passer par la gate.
3. Ensuite seulement, ajouter `apprentissage`.

## Tests hors robot

Avec un client simulé et une horloge injectée : priorité et préemption ; refus pendant le verrou d'arrêt ; arrêt sans
renouvellement à 0,6 s ; chaque contrôle qui échoue pendant un mouvement (soulevé, vide, retourné, bord, état périmé,
observation périmée, batterie) arrête dans la période de surveillance ; Arrêt traité pendant un mouvement ; budget
d'apprentissage épuisé ; aucun appel direct aux commandes de mouvement hors de la gate.
