# Cubes

*Exigences CUB. Étude : [`cubes.md`](../faisabilite/cubes.md).*

### CUB-01 — Découverte d'un cube
La première fois qu'un cube est vu ou connecté, Cozmo doit l'examiner (approche, plusieurs angles, toucher du bras) et
s'étonner de ses lumières ; l'événement est mémorisé.
- Cas : E1 · Priorité : P3 · Vérification : T, R
- Faisabilité : F ([cubes](../faisabilite/cubes.md)) · Spec : —

### CUB-02 — Connexion et couleur décidées par Cozmo
Cozmo doit pouvoir connecter lui-même un cube qu'il voit et qu'il veut utiliser, et choisir sa couleur selon son
humeur ; la couleur change quand on tape le cube.
- Cas : E2 · Priorité : P3 · Vérification : T, R
- Faisabilité : F ([cubes](../faisabilite/cubes.md)) · Spec : —

### CUB-03 — Sursaut et réaction
Un cube tapé ou secoué pendant que Cozmo fait autre chose doit le faire sursauter et se tourner vers le cube (joie s'il
jouait), avec une intensité qui dépend du calme et de l'habituation, par une réaction immédiate (lumières, tête, son
court).
- Cas : E3 · Priorité : P2 · Vérification : T, M
- Faisabilité : M ([cubes](../faisabilite/cubes.md)) · Spec : —

### CUB-04 — Manipulations existantes
Bondir, pousser, examiner, porter et faire rouler un cube doivent rester disponibles, sous la protection commune.
- Cas : E5 · Priorité : P1 · Vérification : T
- Faisabilité : F ([cubes](../faisabilite/cubes.md)) · Spec : [protection-mouvements](../specs/protection-mouvements.md)

### CUB-07 — Compétences mesurées
Les acquis corporels affichés dans Son journal doivent provenir des observations du modèle autonome,
sans inventer de date ni annoncer une précision physique non vérifiée.
- Cas : H1, H3, L5 · Priorité : P2 · Vérification : T
- Faisabilité : F ([memoire-assistant](../faisabilite/memoire-assistant.md)) · Spec : [memoire](../specs/memoire.md)
