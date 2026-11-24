# Regard

*Exigences REG. Études : [`regard.md`](../faisabilite/regard.md), [`latences.md`](../faisabilite/latences.md).*

### REG-01 — Regard de fond toujours vivant
Hors animation, les yeux doivent cligner, faire des saccades et de petits mouvements, à un rythme qui dépend de l'humeur
(plus lents quand Cozmo est calme ou somnolent).
- Cas : A1, A2, L3, D1 · Priorité : P2 · Vérification : R
- Faisabilité : F ([regard](../faisabilite/regard.md)) · Spec : —

### REG-02 — Attention en couches
Cozmonaute doit choisir à tout moment une cible d'attention (visage, mouvement, nouveauté, cube) par un score de
curiosité qui diminue avec l'habituation, et la regarder.
- Cas : B6, D1, D4, E1 · Priorité : P2 · Vérification : T, R
- Faisabilité : F ([regard](../faisabilite/regard.md)) · Spec : —

### REG-03 — Les yeux suivent la cible
Les yeux doivent suivre la cible dans l'image (position du regard proportionnelle à sa position), avec anticipation de
son mouvement.
- Cas : D1 · Priorité : P2 · Vérification : R
- Faisabilité : F ([regard](../faisabilite/regard.md)) · Spec : —

### REG-04 — Retard du regard
Le retard entre le mouvement de la cible et celui des yeux doit être d'au plus 250 ms au 95e centile quand aucun son ne
joue ; sinon, le suivi des yeux est réservé aux cibles lentes (≤ 20 cm/s à 30 cm).
- Cas : D1 · Priorité : P2 · Vérification : M
- Faisabilité : C ([latences](../faisabilite/latences.md)) · Spec : —

### REG-05 — Mode visage réactif dans PyCozmo
PyCozmo doit offrir un mode où, sans son en cours, le visage est envoyé avec une avance de 2 à 3 images, l'avance
remontant avant un son sans le hacher.
- Cas : D1 · Priorité : P2 · Vérification : R
- Faisabilité : C ([latences](../faisabilite/latences.md)) · Spec : —

### REG-06 — La tête puis le corps prennent le relais
Quand la cible s'éloigne du centre au-delà d'un seuil, la tête doit la suivre ; quand elle sort du champ sur le côté, le
corps doit pivoter (protection commune).
- Cas : D2, B6 · Priorité : P2 · Vérification : T, R
- Faisabilité : F ([regard](../faisabilite/regard.md)) · Spec : [protection-mouvements](../specs/protection-mouvements.md)

### REG-07 — Suivre en roulant
Cozmo doit pouvoir suivre une cible lente en roulant, à distance (≥ 15 cm), à 50 mm/s au plus, et s'arrêter quand il la
perd ou approche d'un bord.
- Cas : D3 · Priorité : P3 · Vérification : T, R
- Faisabilité : C ([vision](../faisabilite/vision.md)) · Spec : [protection-mouvements](../specs/protection-mouvements.md)

### REG-08 — Regard selon l'état et la personne
Le regard doit exprimer l'état : regard mutuel soutenu avec une personne connue, regard fuyant et retours furtifs avec
un inconnu quand Cozmo est méfiant, yeux mi-clos quand il est fatigué.
- Cas : B1, B2, A4, K1 · Priorité : P2 · Vérification : R
- Faisabilité : F ([regard](../faisabilite/regard.md)) · Spec : —
