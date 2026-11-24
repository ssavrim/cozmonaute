# Modèle du monde

*Exigences MON. Spec : [`modele-monde.md`](../specs/modele-monde.md). Étude : [`monde.md`](../faisabilite/monde.md).*

### MON-01 — Quatre états par objet
Cozmonaute doit tenir pour chaque cube et le chargeur l'état observé, connu, déplacé ou inconnu, avec les transitions de
la spec.
- Cas : D4, E4, F2, G3 · Priorité : P1 · Vérification : T
- Faisabilité : F ([monde](../faisabilite/monde.md)) · Spec : [modele-monde](../specs/modele-monde.md)

### MON-02 — Réponses honnêtes
Aucune réponse ni phrase ne doit affirmer comme actuelle une position non observée.
- Cas : E4, F2 · Priorité : P1 · Vérification : T, M
- Faisabilité : F ([monde](../faisabilite/monde.md)) · Spec : [modele-monde](../specs/modele-monde.md)

### MON-03 — Repère perdu et retrouvé
Quand le robot est soulevé, retourné ou que son repère change, les positions doivent devenir inutilisables pour se
déplacer, puis être revalidées par le chargeur revu.
- Cas : G3, C5 · Priorité : P1 · Vérification : T, R
- Faisabilité : F ([monde](../faisabilite/monde.md)) · Spec : [modele-monde](../specs/modele-monde.md)

### MON-04 — Surprise
Le passage d'un objet de connu à déplacé hors de vue, ou l'apparition d'un objet nouveau, doit produire un événement de
surprise (temps d'arrêt, regard vers l'endroit).
- Cas : D4, E4 · Priorité : P2 · Vérification : T
- Faisabilité : F ([monde](../faisabilite/monde.md)) · Spec : [boucle-continuite](../specs/boucle-continuite.md)

### MON-05 — Chercher d'abord au dernier endroit vu
Une recherche doit commencer par le dernier endroit vu quand le repère est valide.
- Cas : E4, F2, G2 · Priorité : P2 · Vérification : T, R
- Faisabilité : F ([monde](../faisabilite/monde.md)) · Spec : [modele-monde](../specs/modele-monde.md)

### MON-06 — Relation « sur »
Cozmonaute doit détecter qu'un cube est posé sur un autre à partir de leurs positions 3D, et rejeter les contre-exemples
du protocole.
- Cas : E7 · Priorité : P3 · Vérification : M
- Faisabilité : C ([monde](../faisabilite/monde.md)) · Spec : [modele-monde](../specs/modele-monde.md)

### MON-07 — Incertitude chiffrée
Chaque position doit porter une incertitude en millimètres (mesure et dérive), avec des coefficients mesurés.
- Cas : E7, F2 · Priorité : P3 · Vérification : M
- Faisabilité : M ([monde](../faisabilite/monde.md)) · Spec : [modele-monde](../specs/modele-monde.md)

### MON-08 — Retour au chargeur
Le retour au chargeur doit rester disponible et utiliser la position connue du chargeur dans le modèle du monde (existe
sous une autre forme).
- Cas : G2, A4, J3 · Priorité : P1 · Vérification : T, R
- Faisabilité : F ([monde](../faisabilite/monde.md)) · Spec : [modele-monde](../specs/modele-monde.md)
