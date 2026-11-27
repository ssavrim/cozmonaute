# Cycle de vie

*Exigences VIE. Études : [`personnage.md`](../faisabilite/personnage.md), [`voix.md`](../faisabilite/voix.md),
[`memoire-assistant.md`](../faisabilite/memoire-assistant.md).*

### VIE-01 — Naissance une fois par robot
À la première connexion d'un robot sans mémoire, Cozmonaute doit jouer la naissance, et ne plus la jouer ensuite pour
ce robot, sauf après un effacement complet.
- Cas : A1, I3 · Priorité : P2 · Vérification : T
- Faisabilité : F ([memoire-assistant](../faisabilite/memoire-assistant.md)) · Spec : [memoire](../specs/memoire.md#vie--naissance-retrouvailles-nom)

### VIE-02 — Déroulé de la naissance
La naissance doit enchaîner : écran éteint, ouverture lente des yeux, clignements, découverte de la tête puis du bras,
regard autour, sursaut puis curiosité au premier visage ; sans roues.
- Cas : A1, H1 · Priorité : P2 · Vérification : R
- Faisabilité : F ([regard](../faisabilite/regard.md)) · Spec : [memoire](../specs/memoire.md#vie--naissance-retrouvailles-nom)

### VIE-03 — Âge et stades
Cozmonaute doit tenir l'âge depuis la naissance et trois stades (bébé, enfant, adulte) dont le passage exige une durée
**et** des jalons vécus (personnes rencontrées, jeux, compétences).
- Cas : L1, L4, L5 · Priorité : P2 · Vérification : T
- Faisabilité : F ([personnage](../faisabilite/personnage.md)) · Spec : —

### VIE-04 — Comportement selon le stade
Le stade doit modifier vitesse et assurance des mouvements, parole et jeux disponibles (bébé plus lent et hésitant).
- Cas : L1, L2, L5 · Priorité : P2 · Vérification : T, R
- Faisabilité : F ([personnage](../faisabilite/personnage.md)) · Spec : —

### VIE-05 — Parole qui grandit
Cozmo doit babiller au stade bébé, puis dire des mots débloqués par les jalons, puis le prénom des personnes connues,
puis de courtes phrases, sans jamais prétendre comprendre ce qu'il ne comprend pas.
- Cas : L2, B1, A1 · Priorité : P2 · Vérification : T, R
- Faisabilité : F ([voix](../faisabilite/voix.md)) · Spec : —

### VIE-06 — Rythme de la journée
L'heure locale et une heure de coucher réglable doivent moduler l'énergie : plus vif le matin, somnolent le soir,
coucher sur le chargeur à l'heure réglée.
- Cas : L3, A4 · Priorité : P3 · Vérification : T
- Faisabilité : F ([personnage](../faisabilite/personnage.md)) · Spec : —

### VIE-07 — Anniversaires et jalons
Cozmo doit fêter une semaine, un mois, un an et chaque passage de stade (lumières, son, danse sur place), et
l'inscrire au journal de vie.
- Cas : L4, L6 · Priorité : P3 · Vérification : T
- Faisabilité : F ([personnage](../faisabilite/personnage.md)) · Spec : —

### VIE-08 — Déblocage de jeux et de tours
Chaque jeu et tour doit déclarer le stade et les compétences qu'il demande ; Cozmonaute le propose dès qu'ils sont
atteints et l'annonce.
- Cas : L5, F1, F2, F3, F4 · Priorité : P3 · Vérification : T
- Faisabilité : F ([personnage](../faisabilite/personnage.md)) · Spec : —

### VIE-09 — Réveil
À la connexion, Cozmo doit se réveiller, restaurer humeurs, besoins et tempérament, puis saluer une personne connue s'il
la voit.
- Cas : A2, A3 · Priorité : P1 · Vérification : T, R
- Faisabilité : F ([memoire-assistant](../faisabilite/memoire-assistant.md)) · Spec : [etats-personnage](../specs/etats-personnage.md)

### VIE-10 — Retrouvailles
Après plus de 2 jours sans connexion, le réveil doit être plus lent puis suivi d'une joie marquée en reconnaissant une
personne, sans reproche.
- Cas : A3, K5 · Priorité : P2 · Vérification : T
- Faisabilité : F ([memoire-assistant](../faisabilite/memoire-assistant.md)) · Spec : [memoire](../specs/memoire.md#vie--naissance-retrouvailles-nom)

### VIE-11 — Absence sans dégradation
Pendant une absence, rien ne doit se dégrader au-delà des valeurs neutres : humeurs revenues à zéro, besoins remis à un
niveau moyen, tempérament inchangé.
- Cas : K5 · Priorité : P1 · Vérification : T
- Faisabilité : F ([memoire-assistant](../faisabilite/memoire-assistant.md)) · Spec : —

### VIE-12 — Mode vacances
La personne doit pouvoir déclarer une absence ; Cozmo dit au revoir et s'endort ; humeurs, besoins et âge affiché sont
figés jusqu'au retour.
- Cas : K6 · Priorité : P3 · Vérification : T
- Faisabilité : F ([memoire-assistant](../faisabilite/memoire-assistant.md)) · Spec : —

### VIE-13 — Découvrir son corps
Dans des moments calmes des premiers jours, Cozmo doit essayer de petits mouvements de tête et de bras et en observer
l'effet (caméra, accéléromètre) ; les essais de roues n'arrivent qu'avec l'apprentissage moteur (étape 7).
- Cas : H1 · Priorité : P3 · Vérification : T, R
- Faisabilité : F ([cubes](../faisabilite/cubes.md)) · Spec : [protection-mouvements](../specs/protection-mouvements.md)
