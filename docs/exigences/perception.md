# Perception

*Exigences PER. Études : [`vision.md`](../faisabilite/vision.md), [`cubes.md`](../faisabilite/cubes.md),
[`voix.md`](../faisabilite/voix.md), [`robot-capacites.md`](../faisabilite/robot-capacites.md).*

### PER-01 — Détection de visages à chaque image
Cozmonaute doit détecter les visages, plusieurs à la fois, dans chaque image traitée, jusqu'à 1,5 m au moins.
- Cas : B1, B2, B6, A1, D2 · Priorité : P1 · Vérification : M
- Faisabilité : F ([vision](../faisabilite/vision.md)) · Spec : —

### PER-02 — Reconnaissance des visages enregistrés
Cozmonaute doit reconnaître un visage enregistré jusqu'à 1 m, et classer « inconnu » un visage non enregistré avec un
taux d'erreur fixé avant l'essai.
- Cas : B1, B2, A2, A3, I1, L2 · Priorité : P1 · Vérification : M
- Faisabilité : M ([vision](../faisabilite/vision.md)) · Spec : —

### PER-03 — Suivi d'un visage sans identité
Cozmonaute doit suivre un même visage d'une image à l'autre pendant sa présence continue, sans l'identifier, pour
qu'un inconnu puisse être « apprivoisé » dans la séance.
- Cas : B2, B6 · Priorité : P2 · Vérification : T, R
- Faisabilité : F ([vision](../faisabilite/vision.md)) · Spec : —

### PER-04 — Main tendue
Cozmonaute doit détecter une main ouverte tendue vers lui, et son approche, jusqu'à 60 cm.
- Cas : C1, C2 · Priorité : P2 · Vérification : M
- Faisabilité : M ([vision](../faisabilite/vision.md)) · Spec : —

### PER-05 — Gestes enregistrés
Cozmonaute doit reconnaître 3 à 5 gestes statiques enregistrés par la personne (dont « stop », « viens », « tourne »)
jusqu'à 60 cm, et rejeter les autres mouvements de main, aux seuils du protocole.
- Cas : C3, K3 · Priorité : P2 · Vérification : M
- Faisabilité : M ([vision](../faisabilite/vision.md)) · Spec : [protocoles-evaluation](../specs/protocoles-evaluation.md)

### PER-06 — Cible à suivre dans l'image
Cozmonaute doit fournir à chaque image la position d'une cible suivie (bout du doigt, main, cube, visage) et sa vitesse
dans l'image, et signaler sa perte.
- Cas : D1, D2, D3 · Priorité : P2 · Vérification : T, M
- Faisabilité : F ([vision](../faisabilite/vision.md)) · Spec : —

### PER-07 — Ignorer son propre mouvement
Le suivi et la détection de mouvement doivent ignorer ou compenser les images prises pendant un mouvement commandé de
la tête ou du corps.
- Cas : D1, D2, D3, D4 · Priorité : P2 · Vérification : T, R
- Faisabilité : F ([vision](../faisabilite/vision.md)) · Spec : —

### PER-08 — Objet quelconque en mouvement
Robot immobile, Cozmonaute doit détecter un objet quelconque qui bouge dans le champ et le suivre au moins 2 s.
- Cas : D1, D4 · Priorité : P3 · Vérification : M
- Faisabilité : M ([vision](../faisabilite/vision.md)) · Spec : —

### PER-09 — Hauteur des marqueurs
Cozmonaute doit garder la hauteur et l'incertitude de la pose de chaque marqueur vu, et pas seulement sa position au
sol.
- Cas : E7, F2 · Priorité : P2 · Vérification : T, M
- Faisabilité : C ([monde](../faisabilite/monde.md)) · Spec : [modele-monde](../specs/modele-monde.md)

### PER-10 — Couleurs
Cozmonaute doit reconnaître 4 à 6 couleurs franches sur un objet montré à moins de 40 cm, sous 3 éclairages, et
apprendre le nom d'une couleur montrée.
- Cas : H2, E2 · Priorité : P3 · Vérification : M
- Faisabilité : M ([vision](../faisabilite/vision.md)) · Spec : —

### PER-11 — Signaux des cubes
Cozmonaute doit distinguer, pour chaque cube, tapé, retourné, secoué et lâché, et « soulevé » seulement s'il passe le
seuil du banc d'essai.
- Cas : E3, F3, F4, E4 · Priorité : P2 · Vérification : M
- Faisabilité : M ([cubes](../faisabilite/cubes.md)) · Spec : [protocoles-evaluation](../specs/protocoles-evaluation.md)

### PER-12 — Tapes sur le robot
Cozmonaute doit détecter une tape sur la tête ou le dos, robot immobile, et l'appui sur le bouton du dos (existe pour
la tape).
- Cas : C4, K2, K3 · Priorité : P1 · Vérification : R
- Faisabilité : F ([robot-capacites](../faisabilite/robot-capacites.md)) · Spec : —

### PER-13 — Écoute du nom
Cozmonaute doit pouvoir écouter, sur demande explicite, le nom de Cozmo et 5 à 10 phrases courtes par le micro du PC,
avec une reconnaissance locale, et cesser d'écouter sur demande.
- Cas : B8, C3 · Priorité : P3 · Vérification : T, M
- Faisabilité : C ([voix](../faisabilite/voix.md)) · Spec : —

### PER-14 — Contact du bras
Cozmonaute doit détecter que le bras rencontre une main ou un objet (position du bras qui ne suit pas la commande, ou
choc vu par l'accéléromètre).
- Cas : C2 · Priorité : P3 · Vérification : M
- Faisabilité : M ([cubes](../faisabilite/cubes.md)) · Spec : —

### PER-15 — Signes isolés appris
Cozmonaute doit reconnaître 10 à 20 signes isolés de LSF, appris avec la personne qui signe (3 à 5 démonstrations
chacun), jusqu'à environ 1 m, et rejeter les autres mouvements, aux seuils du protocole.
- Cas : M1, M2 · Priorité : P2 · Vérification : M
- Faisabilité : M ([langue-des-signes](../faisabilite/langue-des-signes.md)) · Spec : [protocoles-evaluation](../specs/protocoles-evaluation.md#signes-étape-6)

### PER-16 — Signes adressés à Cozmo
Cozmonaute ne doit tenir compte d'un signe que si la personne est tournée vers lui (orientation du visage et du corps),
pour ignorer les personnes qui signent entre elles.
- Cas : M1, M3 · Priorité : P2 · Vérification : M
- Faisabilité : M ([langue-des-signes](../faisabilite/langue-des-signes.md)) · Spec : [protocoles-evaluation](../specs/protocoles-evaluation.md#signes-étape-6)

### PER-17 — Cadrage de la personne qui signe
Quand quelqu'un signe face à lui, Cozmo doit cadrer le visage et l'espace des mains (tête relevée, petit recul dans
les limites) et signaler dans l'interface quand les mains sortent du champ.
- Cas : M3, M1 · Priorité : P2 · Vérification : R, M
- Faisabilité : M ([langue-des-signes](../faisabilite/langue-des-signes.md)) · Spec : [protection-mouvements](../specs/protection-mouvements.md)

### PER-18 — Lettres de l'alphabet
Cozmonaute doit reconnaître les lettres statiques de l'alphabet de la LSF, une main à moins de 40 cm, et les afficher
une à une.
- Cas : M4 · Priorité : P3 · Vérification : M
- Faisabilité : M ([langue-des-signes](../faisabilite/langue-des-signes.md)) · Spec : [protocoles-evaluation](../specs/protocoles-evaluation.md#lettres-de-lalphabet-exploratoire)

### PER-19 — Points des mains et gestes tout faits
Cozmonaute doit obtenir à chaque image les points des mains (et, pour les signes, du corps et des lèvres) et les
gestes tout faits (paume ouverte, poing, pouce levé, index levé), avec MediaPipe ou une alternative équivalente.
- Cas : C1, C2, C3, D1, K3, M1 · Priorité : P2 · Vérification : T, M
- Faisabilité : M ([mediapipe](../faisabilite/mediapipe.md)) · Spec : —

### PER-20 — Stop ou main tendue
Une paume ouverte immobile et levée doit valoir « stop » ; une paume qui avance vers Cozmo, une main tendue ; dans le
doute, Cozmo s'arrête.
- Cas : C1, C3 · Priorité : P1 · Vérification : T, M
- Faisabilité : M ([mediapipe](../faisabilite/mediapipe.md)) · Spec : —
