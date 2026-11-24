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

### CUB-05 — Poussée apprise
Cozmo doit apprendre, en 30 essais au plus, à pousser un cube à une distance voulue, en mesurant le déplacement du cube
par la caméra, et battre une règle fixe sur des essais nouveaux.
- Cas : E6, B7, L5 · Priorité : P3 · Vérification : M
- Faisabilité : M ([cubes](../faisabilite/cubes.md)) · Spec : [protocoles-evaluation](../specs/protocoles-evaluation.md)

### CUB-06 — Empilement par sous-compétences
Cozmo doit apprendre l'empilement par sous-compétences (approche, alignement, prise, pose, vérification), chacune
validée avant la suivante.
- Cas : E7 · Priorité : P3 · Vérification : M
- Faisabilité : C ([cubes](../faisabilite/cubes.md)) · Spec : [protocoles-evaluation](../specs/protocoles-evaluation.md)

### CUB-07 — Compétences mesurées
Chaque compétence apprise doit enregistrer essais, réussites et paramètres, et ne s'afficher comme acquise qu'au critère
du protocole.
- Cas : E6, E7, H3, L5 · Priorité : P2 · Vérification : T
- Faisabilité : F ([memoire-assistant](../faisabilite/memoire-assistant.md)) · Spec : [memoire](../specs/memoire.md)
