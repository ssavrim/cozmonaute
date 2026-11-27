# Interface

*Exigences IHM. Toutes respectent `DESIGN.md` (quatre espaces, accessibilité clavier, mobile, thèmes clair et sombre,
pas de CDN). Étude : [`personnage.md`](../faisabilite/personnage.md).*

### IHM-01 — États visibles
L'espace Compagnon doit afficher les humeurs, les besoins et le tempérament, avec des libellés en français.
- Cas : K1, K4, A2 · Priorité : P2 · Vérification : T, I
- Faisabilité : F ([personnage](../faisabilite/personnage.md)) · Spec : [etats-personnage](../specs/etats-personnage.md)

### IHM-02 — Raison du choix
L'interface doit montrer la raison du dernier choix du compagnon, en citant l'humeur, le trait ou le souvenir qui a
pesé.
- Cas : K4, E4, B2 · Priorité : P2 · Vérification : T
- Faisabilité : F ([personnage](../faisabilite/personnage.md)) · Spec : [etats-personnage](../specs/etats-personnage.md)

### IHM-03 — Naissance et nom
Au premier visage de la naissance, l'interface doit proposer de faire connaissance et de donner un nom à Cozmo ; le nom
est gardé dans la mémoire du robot.
- Cas : A1, B3 · Priorité : P2 · Vérification : T
- Faisabilité : F ([memoire-assistant](../faisabilite/memoire-assistant.md)) · Spec : [memoire](../specs/memoire.md#vie--naissance-retrouvailles-nom)

### IHM-04 — Bouton « Bravo »
L'interface doit offrir un bouton « Bravo » qui félicite la dernière action.
- Cas : K3 · Priorité : P2 · Vérification : T
- Faisabilité : F ([personnage](../faisabilite/personnage.md)) · Spec : —

### IHM-05 — Journal de vie et progrès
Une page doit montrer le journal de vie, l'âge, le stade, les compétences acquises et depuis quand.
- Cas : L6, H3, L1 · Priorité : P3 · Vérification : T, I
- Faisabilité : F ([memoire-assistant](../faisabilite/memoire-assistant.md)) · Spec : —

### IHM-06 — Réglages de vie
Les Réglages doivent offrir l'heure de coucher, le mode vacances, l'écoute du nom (désactivée par défaut), le partage
des noms avec l'assistant (désactivé par défaut) et l'effacement de la mémoire.
- Cas : L3, K6, B8, I2, I3 · Priorité : P2 · Vérification : T
- Faisabilité : F ([vie-privee](../faisabilite/vie-privee.md)) · Spec : [memoire](../specs/memoire.md)

### IHM-07 — Cache-cache et jeux
L'interface doit lancer les jeux débloqués et donner le signal « c'est bon » du cache-cache.
- Cas : F2, L5 · Priorité : P3 · Vérification : T
- Faisabilité : F ([cubes](../faisabilite/cubes.md)) · Spec : —

### IHM-08 — Enregistrer des gestes
L'interface doit guider l'enregistrement des gestes (démonstrations, essai, suppression).
- Cas : C3 · Priorité : P2 · Vérification : T, I
- Faisabilité : M ([vision](../faisabilite/vision.md)) · Spec : —

### IHM-09 — Apprendre et voir les signes
L'interface doit guider l'apprentissage d'un signe (ce qu'il déclenche, 3 à 5 démonstrations, essai), lister les signes
appris, permettre de les supprimer, et afficher le signe reconnu ou la question de confirmation.
- Cas : M1, M2 · Priorité : P2 · Vérification : T, I
- Faisabilité : F ([langue-des-signes](../faisabilite/langue-des-signes.md)) · Spec : —

### IHM-10 — Lettres épelées
L'interface doit afficher les lettres reconnues au fur et à mesure et permettre de corriger le mot.
- Cas : M4 · Priorité : P3 · Vérification : T
- Faisabilité : F ([langue-des-signes](../faisabilite/langue-des-signes.md)) · Spec : —
