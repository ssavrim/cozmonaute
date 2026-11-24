# Animations et sons

*Exigences ANI. Spec : [`animations-sons.md`](../specs/animations-sons.md). Étude :
[`animations-sons.md`](../faisabilite/animations-sons.md).*

### ANI-01 — Format propre et validé
Cozmonaute doit décrire ses animations dans un format propre (pistes de visage, yeux, tête, bras, corps, lumières, son,
événements), validé contre les limites du robot avant usage, avec des erreurs en français.
- Cas : N1, N7 · Priorité : P1 · Vérification : T
- Faisabilité : F ([animations-sons](../faisabilite/animations-sons.md)) · Spec : [animations-sons](../specs/animations-sons.md)

### ANI-02 — Visage par points clés et courbes
Le visage et les yeux doivent pouvoir être animés par points clés (expressions nommées, paramètres, mélanges), avec
des courbes (`linear`, `in`, `out`, `in_out`, `back_out`, `elastic_out`, `step`), rendus à chaque trame.
- Cas : N1, N5, N7 · Priorité : P1 · Vérification : T
- Faisabilité : F ([animations-sons](../faisabilite/animations-sons.md)) · Spec : [animations-sons](../specs/animations-sons.md)

### ANI-03 — Limites des moteurs
Les mouvements de tête et de bras doivent respecter les angles, hauteurs, vitesses et accélérations mesurées du robot ;
un segment trop rapide est allongé et signalé.
- Cas : N5, N7 · Priorité : P1 · Vérification : T, M
- Faisabilité : M ([animations-sons](../faisabilite/animations-sons.md)) · Spec : [protocoles-evaluation](../specs/protocoles-evaluation.md#limites-des-moteurs-étape-0)

### ANI-04 — Couches et mélanges
Cozmonaute doit combiner une couche de fond (respiration, clignements, saccades), une couche de regard et une couche de
réaction, avec 100 à 200 ms de mélange à l'entrée et à la sortie d'une réaction, sans saut du visage ni mouvement sec.
- Cas : N5, A2, D1 · Priorité : P1 · Vérification : T, R
- Faisabilité : F ([animations-sons](../faisabilite/animations-sons.md)) · Spec : [animations-sons](../specs/animations-sons.md)

### ANI-05 — Interruption
Une réaction doit pouvoir être interrompue à la trame suivante côté envoi, avec une sortie de 100 ms vers le fond
(immédiate pour Arrêt) ; le délai visible est mesuré.
- Cas : N5, J1 · Priorité : P1 · Vérification : T, M
- Faisabilité : C ([latences](../faisabilite/latences.md)) · Spec : [animations-sons](../specs/animations-sons.md)

### ANI-06 — Variation
Chaque lecture doit varier dans des bornes (tempo, amplitude, hauteur du son) et les réactions fréquentes avoir au
moins 3 variantes.
- Cas : N2 · Priorité : P2 · Vérification : T
- Faisabilité : F ([animations-sons](../faisabilite/animations-sons.md)) · Spec : [animations-sons](../specs/animations-sons.md)

### ANI-07 — Modulation par l'état
Humeurs, tempérament et stade doivent moduler tempo, amplitude et hauteur du son dans les bornes de la spec, avant
application des limites des moteurs.
- Cas : N3, L1 · Priorité : P2 · Vérification : T
- Faisabilité : F ([animations-sons](../faisabilite/animations-sons.md)) · Spec : [animations-sons](../specs/animations-sons.md)

### ANI-08 — Anticipation et réaction au résultat
Avant une action du compagnon, Cozmo doit regarder la cible et se préparer ; après son issue, réagir par une
animation de réussite ou d'échec.
- Cas : N6, E4 · Priorité : P2 · Vérification : T, R
- Faisabilité : F ([animations-sons](../faisabilite/animations-sons.md)) · Spec : —

### ANI-09 — Vocalisations par émotion
Cozmonaute doit synthétiser des vocalisations non verbales pour au moins 7 émotions (joie, curiosité, surprise,
tristesse, colère, peur, fatigue), avec des préréglages bien distincts.
- Cas : N4, L2 · Priorité : P2 · Vérification : T
- Faisabilité : F ([animations-sons](../faisabilite/animations-sons.md)) · Spec : [animations-sons](../specs/animations-sons.md)

### ANI-10 — Sons adaptés au haut-parleur
Les sons doivent être conçus dans la bande utile mesurée du haut-parleur, normalisés, sans saturation après encodage.
- Cas : N4 · Priorité : P2 · Vérification : T, M
- Faisabilité : M ([animations-sons](../faisabilite/animations-sons.md)) · Spec : [protocoles-evaluation](../specs/protocoles-evaluation.md#haut-parleur-étape-0)

### ANI-11 — Synchronisation
Le son d'une animation doit être posé sur les mêmes trames que le visage et les mouvements, à la trame près.
- Cas : N4, N5 · Priorité : P1 · Vérification : T
- Faisabilité : F ([animations-sons](../faisabilite/animations-sons.md)) · Spec : [animations-sons](../specs/animations-sons.md)

### ANI-12 — Coût négligeable
Compiler une animation de 2 s doit prendre moins de 20 ms et le rendu par trame moins de 2 ms ; aucune trame ne doit
manquer au flux pendant 10 minutes de jeu.
- Cas : N1, N5 · Priorité : P1 · Vérification : T, M
- Faisabilité : F ([animations-sons](../faisabilite/animations-sons.md)) · Spec : [protocoles-evaluation](../specs/protocoles-evaluation.md#fluidité-étape-4)

### ANI-13 — Sans les ressources de l'application
Toutes les réactions du compagnon, des jeux, du cycle de vie et des interactions doivent avoir une version propre ; les
ressources de l'application restent facultatives.
- Cas : N1 · Priorité : P1 · Vérification : T, I
- Faisabilité : F ([animations-sons](../faisabilite/animations-sons.md)) · Spec : [animations-sons](../specs/animations-sons.md)

### ANI-14 — Contenu original
Animations et sons de la bibliothèque doivent être créés pour Cozmonaute (synthèse ou enregistrements propres sous
licence compatible), jamais copiés des ressources de l'application.
- Cas : N1, N4 · Priorité : P1 · Vérification : I
- Faisabilité : F ([animations-sons](../faisabilite/animations-sons.md)) · Spec : —

### ANI-15 — Éditeur de créations
Les créations doivent accepter les pistes de visage et d'yeux, les courbes et les sons synthétisés, avec un aperçu sur
le robot simulé puis sur Cozmo ; le format actuel reste lu.
- Cas : N7 · Priorité : P2 · Vérification : T, I
- Faisabilité : F ([animations-sons](../faisabilite/animations-sons.md)) · Spec : [animations-sons](../specs/animations-sons.md)

### ANI-16 — Répartition PyCozmo et Cozmonaute
Le moteur générique (format, courbes, visage par points clés, couches, synthèse, compilation) doit aller dans PyCozmo
avec sa spec ; la bibliothèque, la modulation et l'éditeur restent dans Cozmonaute.
- Cas : N1, N7 · Priorité : P2 · Vérification : I
- Faisabilité : F ([animations-sons](../faisabilite/animations-sons.md)) · Spec : —

### ANI-17 — Lisibilité des émotions
Des personnes qui ne connaissent pas Cozmo doivent reconnaître l'émotion de ses réactions (animation et son), au seuil
du protocole.
- Cas : N3, N4, B1, B2 · Priorité : P2 · Vérification : M
- Faisabilité : M ([animations-sons](../faisabilite/animations-sons.md)) · Spec : [protocoles-evaluation](../specs/protocoles-evaluation.md#lisibilité-des-expressions-étape-4)
