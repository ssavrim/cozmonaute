# Interactions

*Exigences INT. Études : [`vision.md`](../faisabilite/vision.md), [`personnage.md`](../faisabilite/personnage.md),
[`voix.md`](../faisabilite/voix.md), [`multi-robots.md`](../faisabilite/multi-robots.md).*

### INT-01 — Visage connu
Devant un visage reconnu, Cozmo doit réagir avec curiosité et enjouement (variantes pondérées par les humeurs), le
saluer par son prénom s'il sait le dire, et pouvoir proposer le dernier jeu partagé.
- Cas : B1, A2, I1 · Priorité : P1 · Vérification : T, R
- Faisabilité : M ([vision](../faisabilite/vision.md)) · Spec : [etats-personnage](../specs/etats-personnage.md#personnes)

### INT-02 — Visage inconnu
Devant un visage inconnu, Cozmo doit être méfiant ou timide (distance, regard fuyant, petit recul si le visage approche
vite), d'autant plus que sa confiance ou son calme sont bas.
- Cas : B2 · Priorité : P2 · Vérification : T, R
- Faisabilité : M ([vision](../faisabilite/vision.md)) · Spec : [etats-personnage](../specs/etats-personnage.md#personnes)

### INT-03 — Apprivoisement
Pendant la présence continue d'un même inconnu, des rencontres calmes doivent rendre Cozmo progressivement plus
confiant ; rien n'en est gardé ensuite.
- Cas : B2 · Priorité : P3 · Vérification : T
- Faisabilité : F ([vie-privee](../faisabilite/vie-privee.md)) · Spec : [etats-personnage](../specs/etats-personnage.md#personnes)

### INT-04 — Faire connaissance
Sur demande dans l'interface, Cozmo doit étudier le visage (regard attentif, petits mouvements de tête), l'enregistrer
avec le prénom donné, puis montrer qu'il l'a retenu (existe pour l'enregistrement).
- Cas : B3, A1 · Priorité : P2 · Vérification : R
- Faisabilité : F ([vision](../faisabilite/vision.md)) · Spec : [etats-personnage](../specs/etats-personnage.md#personnes)

### INT-05 — Trop près, départ
Les réactions existantes à un visage trop proche et à un départ doivent rester, pondérées par les humeurs.
- Cas : B4, B5 · Priorité : P1 · Vérification : T
- Faisabilité : F ([personnage](../faisabilite/personnage.md)) · Spec : [etats-personnage](../specs/etats-personnage.md)

### INT-06 — Plusieurs personnes
Avec plusieurs visages, Cozmo doit répartir son regard, s'attarder sur la personne la plus familière et saluer chacun
au plus une fois par présence.
- Cas : B6 · Priorité : P3 · Vérification : T, R
- Faisabilité : F ([vision](../faisabilite/vision.md)) · Spec : [etats-personnage](../specs/etats-personnage.md#personnes)

### INT-07 — Main tendue
Devant une main tendue, Cozmo doit avoir peur (recul court) ou être curieux (approche bornée, bras levé vers la main)
selon la personne, ses humeurs et son tempérament, et s'y habituer.
- Cas : C1 · Priorité : P2 · Vérification : T, R
- Faisabilité : M ([vision](../faisabilite/vision.md)) · Spec : —

### INT-08 — Taper dans la main
Devant un poing ou une main présenté à hauteur du bras, Cozmo doit lever le bras pour toucher, détecter le contact et
s'en réjouir.
- Cas : C2 · Priorité : P3 · Vérification : R
- Faisabilité : M ([cubes](../faisabilite/cubes.md)) · Spec : —

### INT-09 — Gestes stop, viens, tourne
« Stop » doit arrêter comme Arrêt (sans lever le verrou), « viens » faire approcher dans les limites, « tourne » faire
pivoter.
- Cas : C3 · Priorité : P2 · Vérification : T, R
- Faisabilité : M ([vision](../faisabilite/vision.md)) · Spec : [protection-mouvements](../specs/protection-mouvements.md)

### INT-10 — Tapes sur le robot
Une tape doit faire tourner Cozmo vers la personne, content si son calme est haut, agacé après des tapes répétées.
- Cas : C4 · Priorité : P1 · Vérification : T, R
- Faisabilité : F ([robot-capacites](../faisabilite/robot-capacites.md)) · Spec : [etats-personnage](../specs/etats-personnage.md)

### INT-11 — Cadeau
Content d'une personne, Cozmo doit pouvoir lui offrir un spectacle (lumières, son, danse sur place) ou lui apporter un
cube (après validation de la poussée), puis attendre sa réaction.
- Cas : B7 · Priorité : P3 · Vérification : T, R
- Faisabilité : C ([cubes](../faisabilite/cubes.md)) · Spec : —

### INT-12 — Répondre à son nom
Quand il entend son nom, Cozmo doit se tourner vers la personne s'il la voit, ou la chercher du regard, et répondre.
- Cas : B8 · Priorité : P3 · Vérification : T, R
- Faisabilité : C ([voix](../faisabilite/voix.md)) · Spec : —

### INT-13 — Rencontrer un autre Cozmo
Deux Cozmonaute doivent pouvoir s'annoncer sur le réseau local et échanger la position relative de leur robot ; un
repère visuel posé sur chaque robot permet de se reconnaître.
- Cas : I5 · Priorité : P3 · Vérification : R
- Faisabilité : C ([multi-robots](../faisabilite/multi-robots.md)) · Spec : —

### INT-14 — Réagir aux signes
Chaque signe appris doit déclencher sa réaction (saluer, jouer, recommencer, s'arrêter, venir, dormir, se réjouir) ;
FINI et STOP arrêtent comme Arrêt sans lever le verrou ; VIENS reste dans les limites de la protection commune.
- Cas : M1 · Priorité : P2 · Vérification : T, R
- Faisabilité : M ([langue-des-signes](../faisabilite/langue-des-signes.md)) · Spec : [protection-mouvements](../specs/protection-mouvements.md)

### INT-15 — Signe douteux
Sur un signe reconnu avec un score sous le seuil, Cozmo doit pencher la tête et l'interface demander confirmation ; il
n'agit pas sur un signe douteux, sauf un arrêt, toujours exécuté.
- Cas : M1 · Priorité : P1 · Vérification : T
- Faisabilité : F ([langue-des-signes](../faisabilite/langue-des-signes.md)) · Spec : —

### INT-16 — Signe nominal
La personne doit pouvoir enregistrer le signe nominal de Cozmo et le sien ; Cozmo se tourne vers qui signe son nom, et
salue une personne par la réaction liée à son signe nominal.
- Cas : M2, M3, B8 · Priorité : P3 · Vérification : T, R
- Faisabilité : M ([langue-des-signes](../faisabilite/langue-des-signes.md)) · Spec : —

### INT-17 — Attention à la personne qui signe
Quand une personne se met à signer face à lui, Cozmo doit interrompre une activité non prioritaire et la regarder
signer, comme pour un appel par son nom.
- Cas : M3 · Priorité : P2 · Vérification : T, R
- Faisabilité : M ([langue-des-signes](../faisabilite/langue-des-signes.md)) · Spec : —
