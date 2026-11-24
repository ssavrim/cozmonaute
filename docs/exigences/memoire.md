# Mémoire

*Exigences MEM. Spec : [`memoire.md`](../specs/memoire.md). Étude :
[`memoire-assistant.md`](../faisabilite/memoire-assistant.md).*

### MEM-01 — Une mémoire par robot
La mémoire doit être rangée par robot (numéro de série) ; changer de robot change de mémoire.
- Cas : A1, I3 · Priorité : P1 · Vérification : T
- Faisabilité : F ([memoire-assistant](../faisabilite/memoire-assistant.md)) · Spec : [memoire](../specs/memoire.md)

### MEM-02 — Événements et faits avec provenance
Chaque fait doit garder sa source, sa date, sa confiance et sa nature (observation, déduction, interprétation) ; une
interprétation n'est jamais relue comme une observation.
- Cas : I1, I2, E4 · Priorité : P1 · Vérification : T
- Faisabilité : F ([memoire-assistant](../faisabilite/memoire-assistant.md)) · Spec : [memoire](../specs/memoire.md)

### MEM-03 — Souvenirs par personne
Cozmonaute doit retenir, pour chaque personne enregistrée, les dernières rencontres et les jeux partagés avec leur
issue.
- Cas : I1, B1, A3 · Priorité : P2 · Vérification : T
- Faisabilité : F ([memoire-assistant](../faisabilite/memoire-assistant.md)) · Spec : [memoire](../specs/memoire.md)

### MEM-04 — Un souvenir change une décision
Après un redémarrage, au moins une décision du compagnon doit dépendre de la mémoire (scénarios de la boucle de
continuité).
- Cas : E4, I1, A3 · Priorité : P1 · Vérification : T, M
- Faisabilité : F ([memoire-assistant](../faisabilite/memoire-assistant.md)) · Spec : [boucle-continuite](../specs/boucle-continuite.md)

### MEM-05 — Journal de vie
Cozmonaute doit tenir un journal des jalons (naissance, premier visage, premier cube, anniversaires, stades,
compétences, personnes connues), sans photo par défaut.
- Cas : L6, L4, H3 · Priorité : P3 · Vérification : T
- Faisabilité : F ([memoire-assistant](../faisabilite/memoire-assistant.md)) · Spec : [memoire](../specs/memoire.md)

### MEM-06 — Lecture par un assistant
Un serveur MCP séparé doit donner une lecture seule de la mémoire, avec source, nature, confiance et date, noms masqués
par défaut.
- Cas : I2 · Priorité : P2 · Vérification : T
- Faisabilité : F ([memoire-assistant](../faisabilite/memoire-assistant.md)) · Spec : [memoire](../specs/memoire.md)

### MEM-07 — Effacement
La personne doit pouvoir effacer tout, une personne, ou avant une date ; un effacement complet entraîne une nouvelle
naissance.
- Cas : I3, A1 · Priorité : P1 · Vérification : T
- Faisabilité : F ([memoire-assistant](../faisabilite/memoire-assistant.md)) · Spec : [memoire](../specs/memoire.md)

### MEM-08 — Persistance des humeurs, besoins, tempérament et âge
Humeurs, besoins, tempérament, âge et mode vacances doivent être enregistrés et restaurés selon les règles d'absence
(VIE-09 à VIE-12).
- Cas : A2, A3, K5, K6, K4 · Priorité : P1 · Vérification : T
- Faisabilité : F ([memoire-assistant](../faisabilite/memoire-assistant.md)) · Spec : [memoire](../specs/memoire.md)

### MEM-09 — Séquences de l'assistant
Les séquences générées par l'assistant doivent rester limitées aux étapes JSON reconnues (128 étapes, 60 s), sans image
de la caméra envoyée (existe).
- Cas : I4 · Priorité : P1 · Vérification : T
- Faisabilité : F ([memoire-assistant](../faisabilite/memoire-assistant.md)) · Spec : —
