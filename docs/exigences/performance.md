# Performance et robustesse

*Exigences NF. Études : [`latences.md`](../faisabilite/latences.md), [`vision.md`](../faisabilite/vision.md).*

### NF-01 — Réaction à un signal radio
Une réaction visible à une tape sur un cube (lumière, tête ou son court) doit partir en 300 ms au plus au 95e centile.
- Cas : E3, F1, F4 · Priorité : P2 · Vérification : M
- Faisabilité : M ([latences](../faisabilite/latences.md)) · Spec : [protocoles-evaluation](../specs/protocoles-evaluation.md#latence)

### NF-02 — Réaction à une tape sur le robot
Même objectif pour une tape sur la tête ou le dos.
- Cas : C4, K3 · Priorité : P2 · Vérification : M
- Faisabilité : M ([latences](../faisabilite/latences.md)) · Spec : [protocoles-evaluation](../specs/protocoles-evaluation.md#latence)

### NF-03 — Réactions immédiates hors du flux d'animation
Une réaction qui doit être immédiate doit commencer par une commande directe (lumières, tête, son court) avant toute
animation, qui subit l'avance du flux.
- Cas : E3, C4, C1 · Priorité : P2 · Vérification : T
- Faisabilité : F ([latences](../faisabilite/latences.md)) · Spec : —

### NF-04 — Charge de la vision
Détection de visages, de mains, de marqueurs et suivi doivent tenir à 15 images/s sur un cœur de processeur d'un PC
ordinaire, en alternant les détecteurs si besoin.
- Cas : B1, C1, D1, D2 · Priorité : P2 · Vérification : M
- Faisabilité : M ([vision](../faisabilite/vision.md)) · Spec : —

### NF-05 — Non-régression du compagnon
Avec humeurs, traits et besoins neutres et une mémoire vide, les décisions du compagnon doivent rester celles d'avant.
- Cas : B4, B5, A4, G1, F1, E5 · Priorité : P1 · Vérification : T
- Faisabilité : F ([personnage](../faisabilite/personnage.md)) · Spec : [protocoles-evaluation](../specs/protocoles-evaluation.md#non-régression-du-compagnon)

### NF-06 — Reprise après déconnexion
Après une perte de liaison, Cozmonaute doit tout arrêter, puis reprendre humeurs, besoins et mémoire sans perte à la
reconnexion.
- Cas : J1, A2 · Priorité : P1 · Vérification : T
- Faisabilité : F ([robot-capacites](../faisabilite/robot-capacites.md)) · Spec : [protection-mouvements](../specs/protection-mouvements.md)

### NF-07 — Installation de MediaPipe
La vision des mains doit s'installer comme dépendance optionnelle sans conflit avec l'OpenCV de PyCozmo, sur Linux,
macOS et Windows, avec Python 3.12 et plus.
- Cas : C1, C3, M1 · Priorité : P2 · Vérification : T
- Faisabilité : C ([mediapipe](../faisabilite/mediapipe.md)) · Spec : —

### NF-08 — Charge des signes
Points des mains, du corps et des lèvres et reconnaissance des signes doivent tenir à 15 images/s sur un cœur de PC
ordinaire, en plus des visages.
- Cas : M1, M3 · Priorité : P2 · Vérification : M
- Faisabilité : M ([mediapipe](../faisabilite/mediapipe.md)) · Spec : [protocoles-evaluation](../specs/protocoles-evaluation.md#charge-de-calcul-étape-0)
