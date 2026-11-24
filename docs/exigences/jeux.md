# Jeux

*Exigences JEU. Études : [`cubes.md`](../faisabilite/cubes.md), [`monde.md`](../faisabilite/monde.md).*

### JEU-01 — Réflexes au cube
Le jeu de réflexes existant (niveaux, progression) doit rester ; les humeurs modifient seulement l'envie d'y jouer et
les réactions de victoire ou de défaite.
- Cas : F1 · Priorité : P1 · Vérification : T
- Faisabilité : F ([cubes](../faisabilite/cubes.md)) · Spec : —

### JEU-02 — Cache-cache du cube
Cozmo doit fermer les yeux à l'écran, attendre le signal de l'interface, puis chercher d'abord au dernier endroit vu,
ensuite autour ; il se réjouit de trouver, boude brièvement s'il abandonne (au plus 2 min de recherche).
- Cas : F2 · Priorité : P3 · Vérification : T, R
- Faisabilité : F ([monde](../faisabilite/monde.md)) · Spec : [modele-monde](../specs/modele-monde.md)

### JEU-03 — Réveille-moi
Cozmo doit faire semblant de dormir ; secouer un cube le réveille d'autant plus vite que la secousse est forte ; trop
de réveils rapprochés le font grogner.
- Cas : F3 · Priorité : P3 · Vérification : T, M
- Faisabilité : M ([cubes](../faisabilite/cubes.md)) · Spec : —

### JEU-04 — Suite de couleurs
Cozmo doit allumer les cubes dans un ordre qui s'allonge à chaque manche ; la personne tape les cubes dans le même
ordre ; Cozmo encourage, se réjouit ou se désole avec elle ; la progression est enregistrée.
- Cas : F4 · Priorité : P3 · Vérification : T, R
- Faisabilité : F ([cubes](../faisabilite/cubes.md)) · Spec : —
