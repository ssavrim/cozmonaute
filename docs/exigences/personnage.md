# Personnage

*Exigences PERS. Spec : [`etats-personnage.md`](../specs/etats-personnage.md). Étude :
[`personnage.md`](../faisabilite/personnage.md).*

### PERS-01 — Quatre humeurs
Cozmonaute doit tenir quatre humeurs (confiance, envie de jouer, sociabilité, calme) avec leurs événements, leur
décroissance et les bornes de la spec.
- Cas : B4, B5, C4, C5, E3, E4, A2 · Priorité : P1 · Vérification : T
- Faisabilité : F ([personnage](../faisabilite/personnage.md)) · Spec : [etats-personnage](../specs/etats-personnage.md)

### PERS-02 — Les humeurs modulent les choix
Les humeurs doivent modifier les poids des variantes, les délais, l'hésitation et le calme comme dans la spec, sans
jamais bloquer une réaction de sécurité.
- Cas : B1, B4, B5, C4, E3, A4 · Priorité : P1 · Vérification : T
- Faisabilité : F ([personnage](../faisabilite/personnage.md)) · Spec : [etats-personnage](../specs/etats-personnage.md)

### PERS-03 — Tempérament
Cozmonaute doit tenir quatre traits lents (affectueux, joueur, curieux, prudent), dérivés des événements vécus sur des
semaines, bornés, réversibles, qui modulent les choix comme les humeurs mais plus faiblement.
- Cas : K4, B2, C1 · Priorité : P2 · Vérification : T
- Faisabilité : F ([personnage](../faisabilite/personnage.md)) · Spec : [etats-personnage](../specs/etats-personnage.md#tempérament)

### PERS-04 — Besoins reliés aux faits
Cozmonaute doit tenir trois besoins (repos, jeu, entretien) alimentés par des faits réels (batterie et temps éveillé,
temps sans jeu, étalonnage nécessaire), avec `pycozmo.needs`.
- Cas : K1, A4 · Priorité : P2 · Vérification : T
- Faisabilité : F ([personnage](../faisabilite/personnage.md)) · Spec : —

### PERS-05 — Signes des besoins
Chaque besoin bas doit se voir par des signes progressifs (bâillements et lenteur, invitation à jouer, grincements et
secousses de tête) ; un besoin négligé rend Cozmo moins disponible, jamais malade ni en danger.
- Cas : K1, A4 · Priorité : P2 · Vérification : R
- Faisabilité : F ([personnage](../faisabilite/personnage.md)) · Spec : —

### PERS-06 — Caprices
Cozmonaute doit produire de rares appels d'attention sans besoin réel, seulement en présence d'une personne, au plus 3
par heure de présence, dont la fréquence s'adapte lentement aux réponses (moins si on ne cède pas, plus si on cède
toujours), sans escalade ni conséquence durable.
- Cas : K2 · Priorité : P3 · Vérification : T
- Faisabilité : F ([personnage](../faisabilite/personnage.md)) · Spec : —

### PERS-07 — Félicitations
Une félicitation (tape sur la tête dans les 5 s après une action, geste enregistré, bouton « Bravo ») doit réjouir
Cozmo et augmenter, de façon bornée et temporaire, la préférence pour l'action félicitée.
- Cas : K3, K4 · Priorité : P2 · Vérification : T, R
- Faisabilité : F ([personnage](../faisabilite/personnage.md)) · Spec : —

### PERS-08 — Habituation
La réaction à un stimulus répété (tape sur un cube, mouvement, visage) doit diminuer à chaque répétition rapprochée et
se rétablir avec le temps.
- Cas : E3, B2, D4, F3 · Priorité : P2 · Vérification : T
- Faisabilité : F ([personnage](../faisabilite/personnage.md)) · Spec : —

### PERS-09 — Pas de réprimande
Aucun événement, geste ni bouton ne doit avoir d'effet de punition ; un arrêt n'abaisse aucune humeur.
- Cas : K3 · Priorité : P1 · Vérification : T, I
- Faisabilité : F ([personnage](../faisabilite/personnage.md)) · Spec : —

### PERS-10 — Réactions au corps
Soulevé, porté, retourné, reposé, chute : les réactions existantes doivent rester, et ces événements doivent faire
baisser le calme.
- Cas : C5 · Priorité : P1 · Vérification : T
- Faisabilité : F ([personnage](../faisabilite/personnage.md)) · Spec : [etats-personnage](../specs/etats-personnage.md)
