# Sécurité

*Exigences SEC. Spec : [`protection-mouvements.md`](../specs/protection-mouvements.md). Études :
[`robot-capacites.md`](../faisabilite/robot-capacites.md), [`cubes.md`](../faisabilite/cubes.md).*

### SEC-01 — Un seul contrôle pour tout mouvement
Cozmonaute doit faire passer toute commande de roues, de tête, de bras, d'accostage ou d'animation avec mouvement de
roues par la protection commune (`MotionGate`) ; aucun autre code ne les envoie.
- Cas : D2, D3, B7, C1, C2, C3, E5, E6, E7, H1, G1, G2, I4 · Priorité : P1 · Vérification : T, I
- Faisabilité : F ([robot-capacites](../faisabilite/robot-capacites.md)) · Spec : [protection-mouvements](../specs/protection-mouvements.md)

### SEC-02 — Arrêt prioritaire et verrou
Cozmonaute doit arrêter roues, tête, bras, animation, séquence et analyse en cours dans la période de surveillance
suivant un Arrêt, même pendant un autre mouvement, et refuser tout mouvement non demandé par l'utilisateur tant que le
verrou d'arrêt n'est pas levé par une commande explicite de l'utilisateur.
- Cas : J1, C3 · Priorité : P1 · Vérification : T, R
- Faisabilité : F ([robot-capacites](../faisabilite/robot-capacites.md)) · Spec : [protection-mouvements](../specs/protection-mouvements.md)

### SEC-03 — Bail de 0,6 s
Cozmonaute doit couper les roues si un mouvement n'est pas renouvelé dans les 0,6 s.
- Cas : J1, D3 · Priorité : P1 · Vérification : T
- Faisabilité : F ([robot-capacites](../faisabilite/robot-capacites.md)) · Spec : [protection-mouvements](../specs/protection-mouvements.md)

### SEC-04 — Contrôles pendant le mouvement
Cozmonaute doit arrêter un mouvement en cours sur soulèvement, chute, retournement, vide détecté, état du robot de plus
de 0,6 s, ou observation guidante de plus de 1,5 s, et donner la raison.
- Cas : D3, B7, C1, E6, E7, J2 · Priorité : P1 · Vérification : T, R
- Faisabilité : F ([robot-capacites](../faisabilite/robot-capacites.md)) · Spec : [protection-mouvements](../specs/protection-mouvements.md)

### SEC-05 — Bords connus
Cozmonaute doit refuser d'avancer vers un bord connu, de tourner près d'un bord, et de reculer ou tourner ailleurs que
sur le sol déjà parcouru, puisque seul l'avant est surveillé.
- Cas : G1, J2, D3, H1, B7 · Priorité : P1 · Vérification : T, R
- Faisabilité : F ([robot-capacites](../faisabilite/robot-capacites.md)) · Spec : [protection-mouvements](../specs/protection-mouvements.md)

### SEC-06 — Prudence visible au bord
Quand il refuse un mouvement à cause d'un bord, Cozmo doit le montrer (regard vers le bas, hésitation, recul court)
plutôt que de s'immobiliser sans signe.
- Cas : J2 · Priorité : P2 · Vérification : R
- Faisabilité : F ([regard](../faisabilite/regard.md)) · Spec : —

### SEC-07 — Batterie
Sous le seuil critique, Cozmonaute doit refuser les mouvements autres qu'arrêt, sécurité, pilotage et retour au
chargeur, et proposer ou lancer le retour au chargeur (existe).
- Cas : J3, A4, G2, K1 · Priorité : P1 · Vérification : T
- Faisabilité : F ([robot-capacites](../faisabilite/robot-capacites.md)) · Spec : [protection-mouvements](../specs/protection-mouvements.md)

### SEC-08 — Limites par origine
Cozmonaute doit appliquer les limites de vitesse, de distance et de durée de chaque origine (interface, séquence,
compagnon, animation, apprentissage), les plus strictes pour l'apprentissage (40 mm/s, 100 mm, 3 s, sol connu, 20 essais
et 10 min par séance).
- Cas : H1, E6, E7, D3, I4 · Priorité : P1 · Vérification : T
- Faisabilité : F ([cubes](../faisabilite/cubes.md)) · Spec : [protection-mouvements](../specs/protection-mouvements.md)

### SEC-09 — Approche d'une personne
Un mouvement vers une main ou une personne (main tendue, cadeau, « viens ») doit s'arrêter à au moins 5 cm de la main
ou du point visé, avancer d'au plus 10 cm par geste, à 30 mm/s au plus, et s'arrêter si la main disparaît ou bouge
brusquement.
- Cas : C1, C2, C3, B7 · Priorité : P1 · Vérification : T, R
- Faisabilité : C ([vision](../faisabilite/vision.md)) · Spec : —

### SEC-10 — Bras près d'une main
Le bras ne doit se lever vers une main qu'à vitesse réduite, et redescendre dès qu'il rencontre une résistance ou que la
main disparaît. Si la détection du contact échoue à son protocole, le bras ne se lève jamais vers une main (C2 abandonné,
C1 sans toucher).
- Cas : C1, C2 · Priorité : P1 · Vérification : R
- Faisabilité : M ([cubes](../faisabilite/cubes.md)) · Spec : —
