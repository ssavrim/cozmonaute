# MediaPipe pour l’analyse des gestes et solution ONNX locale

*Étude de faisabilité. MediaPipe peut-il porter la main tendue, les gestes, le doigt suivi des yeux et les signes (C1,
C2, C3, D1, K3, M1–M4), avec la caméra de Cozmo et dans Cozmonaute ? Complète [`vision.md`](vision.md) et
[`langue-des-signes.md`](langue-des-signes.md).*

## Étude initiale de MediaPipe (24 novembre 2026)

Les sections ci-dessous conservent l’étude de MediaPipe, ses API, les éléments de personnalisation et sa notice
de confidentialité. Les constats d’import concernaient l’environnement de développement ; ils ne validaient ni
l’inférence ni la compatibilité du PC réel. Les estimations initiales de charge et verdicts d’intégration sont
**historiques**, remplacés pour le PC réel par les nouvelles sections « Constat matériel et choix » et suivantes,
datées du 28 novembre 2026. Aucun coût publié sur Pixel 6 ne prédit celui du Celeron.

## Ce que fournit MediaPipe

| Brique (API « Tasks ») | Sortie | Coût publié |
|------------------------|--------|-------------|
| **Hand Landmarker** | par main : 21 points (image et mètres), main gauche ou droite ; détecteur de paume puis points | 17 ms par image sur le processeur d’un Pixel 6 (pipeline complet) |
| **Gesture Recognizer** | les mêmes points + un geste parmi 8 : aucun, poing fermé, paume ouverte, index levé, pouce en bas, pouce en haut, V, « je t’aime » (ASL) ; classifieur personnalisable | 16,8 ms sur le même téléphone |
| **Pose Landmarker** | 33 points du corps | non relevé |
| **Holistic Landmarker** | corps (33), visage (478), mains (2 × 21) en une passe | non publié |

- **Suivi** : en mode vidéo, les boîtes viennent des points de l’image précédente ; le détecteur de paume (lent)
  reprend au démarrage, à la perte du suivi ou si le nombre de mains suivies est inférieur au maximum demandé.
  Le modèle « Full » des points (2 M de paramètres) est le
  compromis retenu par ses auteurs ; détecteur de paume : précision moyenne de 95,7 %.
- **Modes** : image, vidéo (chaque image, horodatée), flux (images ignorées si le calcul est occupé : bon pour du temps
  réel, comme la caméra de Cozmo).
- **Personnalisation** (Model Maker) : un modèle de plongement des points (128 valeurs) + un petit classifieur, avec
  une classe « fond ». Les auteurs annoncent un modèle correct dès ≈ **50 images par geste** ; avec 10 ou 20, les
  résultats sont mauvais. L’entraînement demande TensorFlow.

## Adéquation à Cozmo

| Point | Constat | Verdict |
|-------|---------|---------|
| Image 320×240 | le détecteur de paume travaille en 192×192 ; une paume à 60 cm fait ≈ 26 px dans l’image réduite | **M** (étape 0) |
| Couleur | les modèles attendent une image couleur ; la caméra de Cozmo sait passer en couleur (débit d’images à mesurer dans ce mode) ; en gris, recopier le canal trois fois est possible mais dégrade probablement la détection | **M** |
| 15 images/s | cadence suffisante pour des gestes de la main selon un retour d’expérience sur un vieux portable (moteur bridé à 15 images/s) | **F** |
| Calcul sur un PC | mains seules : de l’ordre de 10 à 20 ms par image d’après les chiffres sur téléphone ; ensemble corps-visage-mains : plus lourd, non publié | **M** (protocole « Charge de calcul ») |
| Gestes tout faits | paume ouverte, poing, pouce levé, index levé couvrent sans apprentissage « stop », « taper dans la main », « bravo », « montrer » | **F** |
| Gestes appris en 3 à 5 démonstrations | trop peu pour Model Maker (≈ 50 images par geste) ; à la place, un classifieur **à nous** sur les points normalisés (prototypes ou plus proches voisins, classe « fond », seuil de rejet), comme l’apprentissage sur une démonstration publié (90 à 94 % pour 2 à 4 gestes) ; ou 5 démonstrations × 10 images = 50 images pour Model Maker, au prix de TensorFlow | **M** |
| Signes (mouvement) | suites de points des mains, du corps et des lèvres (sous-ensemble, pas les 553 points) ; comparaison de suites (alignement temporel) ou petit modèle temporel | **M** ([`langue-des-signes.md`](langue-des-signes.md)) |
| Doigt suivi des yeux | le bout de l’index (point 8) donne la cible à chaque image | **F** côté vision, **C** côté regard ([`regard.md`](regard.md)) |

**Ambiguïté à traiter** : la **paume ouverte** sert à la fois à « stop » et à la **main tendue** (C1). On les distingue
par le mouvement : une paume **immobile, levée** est un stop ; une paume qui **avance** vers Cozmo est une main tendue.
En cas de doute, la sécurité l’emporte : Cozmo s’arrête.

## Intégration dans Cozmonaute

Vérifié dans cet environnement le 24 novembre 2026 :

- **Paquets** : `mediapipe` 1.2.3 existe pour Linux x86-64, macOS arm64 et Windows x86-64, Python 3.9 à 3.14 ;
  Cozmonaute demande Python ≥ 3.12. Licence Apache 2.0.
- **Conflit d’OpenCV** : MediaPipe dépend de `opencv-contrib-python`, alors que Cozmonaute (par PyCozmo) utilise
  `opencv-contrib-python-headless` ; les deux installent le même module `cv2`. Installé sans ses dépendances
  (`--no-deps`), avec `numpy`, `absl-py`, `flatbuffers`, `certifi` et `matplotlib`, MediaPipe 1.2.3 s’importe et expose
  `HandLandmarker`, `GestureRecognizer`, `PoseLandmarker`, `HolisticLandmarker`, `FaceLandmarker` avec l’OpenCV
  « headless » ; `sounddevice` n’est pas nécessaire. Il faut donc une dépendance optionnelle qui remplace celle
  d’OpenCV (par exemple une surcharge de dépendances dans `uv`). **C**.
- **Modèles** : ils ne sont **pas** dans le paquet (fichiers `.task` de quelques Mo, téléchargés à part). Le
  téléchargement a échoué ici (réseau restreint de l’environnement), donc **aucune mesure de vitesse n’a pu être faite**.
  Il faut une étape d’installation qui télécharge les modèles une fois, vérifie leur empreinte et les garde localement,
  jamais à l’exécution. **C**.
- **Import** : ≈ 1,7 s au premier import (mesuré ici) : à faire au démarrage de la vision, pas au premier geste.

## Vie privée

- Selon Google, les images restent sur l’appareil et ne sont pas envoyées.
- Mais la notice de confidentialité de MediaPipe Tasks indique que les API envoient à Google des **métriques de
  performance et d’utilisation**, sans préciser les plateformes ni comment les désactiver ; la bibliothèque native
  reçoit un magasin de certificats pour des connexions sécurisées. Cela contredit le principe « local » (ETH-08) tant
  que ce n’est pas vérifié : mesure du trafic réseau pendant l’usage, et blocage ou abandon si des métriques partent.
  **C**.

## Alternatives si MediaPipe ne convient pas

- Détecteurs de mains au format ONNX exécutés par OpenCV (`cv2.dnn`, déjà présent) : moins de dépendances ;
  prétraitement, décodage des points et suivi à implémenter (solution retenue ci-dessous le 28 novembre).
- Détection par la couleur de peau et les contours (OpenCV seul) : fragile (lumière, peaux, arrière-plans) ; suffisant
  au mieux pour « une main est là ».

## Verdicts

| Exigence | Verdict |
|----------|---------|
| Points de la main et gestes tout faits à chaque image, jusqu’à ≈ 60 cm | **M** (distance et charge à mesurer) |
| Gestes et signes appris avec la personne | **M** |
| Installation sans conflit d’OpenCV, modèles téléchargés une fois et vérifiés | **C** |
| Aucun envoi réseau pendant l’usage | **C** (à vérifier ; sinon, blocage ou alternative) |

## Sources

- [MediaPipe Hand Landmarker](https://developers.google.com/edge/mediapipe/solutions/vision/hand_landmarker) ;
  [Gesture Recognizer](https://developers.google.com/edge/mediapipe/solutions/vision/gesture_recognizer) ;
  [Holistic Landmarker](https://developers.google.com/edge/mediapipe/solutions/vision/holistic_landmarker) ;
  [personnalisation du Gesture Recognizer](https://developers.google.com/edge/mediapipe/solutions/customization/gesture_recognizer).
- [MediaPipe Hands: On-device Real-time Hand Tracking](https://ar5iv.labs.arxiv.org/html/2006.10214).
- [On-device Real-time Custom Hand Gesture Recognition](https://arxiv.org/html/2309.10858v1).
- [MediaPipe Tasks Privacy Notice](https://developers.google.com/edge/mediapipe/solutions/privacy).
- [How I optimized a Python AI gesture engine to run on a 12-year-old laptop](https://dev.to/arshalaromal/how-i-optimized-a-python-ai-gesture-engine-to-run-on-a-12-year-old-laptop-4p72).
- Paquet `mediapipe` 1.2.3 sur PyPI (métadonnées et essai d’import dans cet environnement).

## Constat matériel et choix

Le PC est un **Intel Celeron G1840T**, sans AES-NI ni AVX, avec **un seul cœur disponible**. Le paquet MediaPipe
essayé s’arrête par **SIGILL**, avec le message « compiled with aes enabled ». L’absence d’AES-NI est le blocage
constaté ; l’absence d’AVX est une autre contrainte du matériel, sans être la cause établie de ce message.
L’essai d’import du 24 novembre ne suffisait donc pas à valider son exécution. **MediaPipe n’est pas utilisable sur
ce PC** ; aucune API Tasks, Holistic ou Gesture Recognizer n’est appelée par le détecteur des mains.

Le chemin retenu utilise les **deux modèles de mains convertis en ONNX d’OpenCV Zoo**, avec `cv2.dnn` et la dépendance
`opencv-contrib-python-headless` déjà fournie par PyCozmo. Il ne demande ni le paquet MediaPipe, ni TensorFlow, ni un
deuxième paquet OpenCV. Le prétraitement et le post-traitement sont écrits dans
[`cozmonaute/mains.py`](../../cozmonaute/mains.py) à partir des descriptions publiées ; aucun code Python tiers
n’est embarqué. Les sorties sont des points, pas des gestes ou des signes déjà reconnus.

## Catalogue figé et installation

Les fichiers ne sont pas distribués dans le dépôt. Catalogue de `MODEL_CATALOGUE` :

| Usage et fichier | Taille exacte | SHA-256 | Licence |
|-----------------|---------------|---------|---------|
| Paumes : `palm_detection_mediapipe_2023feb.onnx` | 3 905 734 octets | `78ff51c38496b7fc8b8ebdb6cc8c1abb02fa6c38427c6848254cdaba57fcce7c` | Apache 2.0 |
| Points : `handpose_estimation_mediapipe_2023feb.onnx` | 4 099 621 octets | `db0898ae717b76b075d9bf563af315b29562e11f8df5027a1ef07b02bef6d81c` | Apache 2.0 |

Sources binaires : [paumes](https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/palm_detection_mediapipe/palm_detection_mediapipe_2023feb.onnx)
et [points](https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/handpose_estimation_mediapipe/handpose_estimation_mediapipe_2023feb.onnx).
Notices : [licence des paumes](https://github.com/opencv/opencv_zoo/blob/main/models/palm_detection_mediapipe/LICENSE)
et [licence des points](https://github.com/opencv/opencv_zoo/blob/main/models/handpose_estimation_mediapipe/LICENSE).
**Vérification par l’orchestrateur le 28 novembre 2026** : téléchargement réel des deux fichiers, contrôle de leur
taille en octets et calcul avec `sha256sum`. Les tailles et empreintes ci-dessus concordent avec les fichiers
téléchargés ; elles sont conservées telles quelles. Une modification à la source est refusée tant que le catalogue
n’a pas été révisé explicitement.

Installation explicite, une fois, depuis la racine du dépôt :

```sh
.venv/bin/python scripts/modeles_mains.py
```

Le dossier est `$COZMONAUTE_MODELES/mains`, ou, sans cette variable,
`~/.local/share/cozmo-console/modeles/mains`. `--directory CHEMIN` désigne directement le dossier `mains` pour
l’installation. Le téléchargement écrit un fichier temporaire dans le même dossier, vérifie taille et SHA-256,
puis le publie par remplacement atomique. Un fichier déjà présent est revérifié ; une mauvaise empreinte provoque
un refus, sans écrasement silencieux. L’application revérifie les modèles au chargement et **ne télécharge jamais**.
En cas d’absence, de corruption ou d’échec OpenCV au chargement, le détecteur indique `unavailable`, avec une raison
française. Une erreur OpenCV ou une sortie mal formée pendant l’inférence ignore seulement l’image, efface le suivi
et conserve le détecteur disponible pour la prochaine image admissible. La raison française est effacée après une
réussite. Les entrées invalides (horodatage non fini, image vide, type autre que `uint8`, nombre de canaux autre que
1 ou 3) lèvent `ValueError` ; l’appelant doit respecter ce contrat.

## Chaîne de traitement et conventions

- Entrée : tableau `uint8`, **BGR** ou gris, généralement 320×240. Une image PIL/RGB doit être convertie en BGR par
  l’appelant. Le gris est recopié sur trois canaux ; il ne recrée pas les informations de couleur attendues par les
  modèles et peut diminuer fortement le rappel.
- Paumes : réduction avec conservation des proportions et bordure noire à **192×192**, tenseur RGB NHWC dans
  `[0, 1]`. Génération de **2 016 ancres** : grille 24×24, deux ancres par cellule ; grille 12×12, six par cellule.
  Les centres suivent l’ordre des lignes, avec un décalage d’une demi-cellule et une taille d’ancre fixe.
- Sorties paumes : régression du centre, largeur, hauteur et sept points ; scores décodés par sigmoïde ; suppression
  des doublons par intersection sur union (seuil 0,3), avec moyenne pondérée des coordonnées. Deux mains au maximum.
- Recadrage : orientation poignet → base du majeur, carré agrandi ×2,6 et décalé vers les doigts d’une demi-hauteur
  de paume ; rotation et remplissage noir hors champ, puis **224×224**, RGB NHWC dans `[0, 1]`.
- Sorties points : 21 triplets, présence de main, latéralité, 21 triplets 3D en mètres. La transformation inverse
  restitue `x/largeur`, `y/hauteur`, `z/largeur`, profondeur relative au poignet. Les coordonnées hors champ restent
  possibles et ne sont pas écrêtées. `box` est `(xmin, ymin, xmax, ymax)`, normalisée à l’image.
- Les points 3D métriques sont relatifs à la main, tournés dans les axes de l’image ; **ce ne sont pas une position
  ni une distance mesurées dans le repère du robot**. La latéralité suit la convention miroir du modèle ; il faut
  inverser gauche/droite pour nommer la main anatomique d’une personne vue par une caméra non miroir.
- Mode suivi : les points précédents déterminent un carré orienté, agrandi ×2 pour couvrir le mouvement suivant.
  Le détecteur de paumes repasse immédiatement après perte, changement de dimensions, interruption prolongée ou
  remise à zéro du suivi. Si moins de deux mains restent suivies, il recherche aussi une deuxième main toutes les
  **trois images traitées depuis la dernière recherche** (`PROVISIONAL_PALM_RECHECK_FRAMES`, provisoire). Les images
  sautées ne comptent pas ; avec deux mains suivies, cette recherche périodique cesse. Les doublons par intersection
  sur union sont éliminés dans le suivi comme dans la recherche. `tracking=False` recherche à chaque image.
- `HandObservation` est immuable et conserve l’heure de capture fournie. Une image sautée ne renvoie pas les points
  précédents sous une nouvelle date. Les images anciennes sont ignorées.

Le seuil de présence et le seuil des paumes, tous deux **0,5**, ainsi que le délai maximal de suivi, **1,5 s**,
sont des constantes nommées **provisoires**. Leur validation demande la caméra réelle, surtout en gris.

## Calcul : priorité aux visages

Le détecteur est synchrone : son appel doit se faire dans le travailleur de vision, **hors du verrou du robot**,
après les visages. Un appel concurrent est abandonné, sans file d’attente. Par défaut, il laisse **0,5 s de repos
après chaque traitement** : moins de deux traitements de mains par seconde, intervalle provisoire à mesurer.
Cette borne évite d’enchaîner les inférences lorsque le PC est déjà lent ; l’intégration doit en plus sauter les
images et préserver le traitement des visages. `cv2.setNumThreads` reste sous le contrôle de l’appelant.

Le coût de 17 ms publié pour MediaPipe sur un téléphone ne constitue **aucune prévision sur ce Celeron**. Le banc
local compare gris/couleur, détection complète/suivi, avec un fil OpenCV, hors lecture et redimensionnement des
photos. Il chauffe les réseaux puis affiche la médiane par étape et le nombre de mesures ; les étapes des points
additionnent le coût des mains d’une image. Les étapes de paumes n’apparaissent que lorsqu’elles ont été exécutées.

```sh
COZMONAUTE_MODELES=/chemin/modeles .venv/bin/python -m cozmonaute.mains \
  --bench /chemin/images --repeat 20
```

**Mesures de l’orchestrateur, 28 novembre 2026**, sur le PC réel Intel Celeron G1840T, un cœur disponible,
un fil OpenCV, commande `python -m cozmonaute.mains --bench DOSSIER_IMAGES` :

| Mesure rapportée | Résultat |
|------------------|----------|
| Inférence des paumes, médiane | ≈ 64 ms |
| Inférence des points, médiane par main | ≈ 35 ms |
| Traitement total en suivi, médiane | ≈ 66 ms |
| Photos statiques avec au moins une main trouvée, couleur | 3/3 |
| Photos statiques avec au moins une main trouvée, gris | 1/3 |

Ce sont les résultats communiqués par l’orchestrateur, avant l’ajout de la recherche périodique d’une deuxième
main ; son surcoût reste à mesurer. Le chemin local du dossier et le nombre de répétitions de cette série ne sont
pas consignés. Le suivi d’une photo immobile donne une estimation optimiste du coût et de la stabilité. Ces trois
photos signalent une perte de rappel en gris ; elles ne mesurent ni la précision ni les distances sur robot.

**Vérification de l’agent, 28 novembre 2026**, dans le worktree de développement (sans mesure de performances du
Celeron), commande exécutée :

```sh
COZMONAUTE_MODELES=<chantier>/modeles \
  .venv/bin/python -m unittest discover -s tests -p 'test_mains.py' -v
```

Résultat : **29 tests, OK, aucun ignoré**, dont les deux modèles réels sur `woman_hands.jpg` et `thumbs_up.jpg`
ramenées à 320×240 en couleur, leur suivi et l’orientation du pouce sur la référence verticale. Les tests
synthétiques couvrent notamment l’arrivée d’une deuxième main, les doublons de suivi et la reprise après erreur.
Les photos sont cherchées en priorité dans `$COZMONAUTE_MODELES/../images`, puis dans l’ancien emplacement
`$COZMONAUTE_MODELES/images`. Sans les modèles ou les photos, le test réel est ignoré explicitement.

Restent à mesurer sur le PC, avec le flux réel :

1. Médiane et 95e centile des étapes, première recherche et suivi, une puis deux mains ; charge d’un cœur sur cinq
   minutes, visages et marqueurs actifs ; retard et cadence des visages, images sautées, récupération après perte.
2. Distance maximale de détection et stabilité des points à 20, 30, 40 et 60 cm, puis 1 m seulement à titre
   exploratoire ; mains de plusieurs personnes et trois éclairages. Les 60 cm sont un objectif à vérifier.
3. Gris contre couleur, y compris cadence et débit réels de la caméra en couleur. Un échec en gris peut imposer
   le mode couleur ; aucune réussite à 320×240 en couleur ne valide le gris.
4. Reconnaissance des gestes sur les points, rejet des gestes inconnus, signes adressés au robot et cadrage, selon
   [`protocoles-evaluation.md`](../specs/protocoles-evaluation.md). Corps et lèvres restent à étudier séparément.

Une paume immobile et levée peut valoir « stop », une paume qui avance une main tendue. Cette distinction appartient
au classifieur en aval ; dans le doute, Stop gagne. Aucun point ni signe ne lève le verrou d’Arrêt.

## Vie privée du chemin ONNX

**Aucune télémétrie MediaPipe dans ce chemin : le paquet n’est pas utilisé.** OpenCV dnn exécute les fichiers ONNX
localement ; le détecteur n’ouvre aucune connexion réseau. Seul le script d’installation explicite accède aux URL
des modèles. Il reste à contrôler le trafic de la session complète selon ETH-12, sans confondre cette validation
avec l’ancienne réserve sur la télémétrie des API Tasks, qui ne s’applique plus à ce choix.

Les images et recadrages servent uniquement au calcul en mémoire et ne sont ni conservés par le détecteur, ni
enregistrés, ni envoyés. Le suivi ne garde que les points précédents. Pour un apprentissage, seuls les points des
mains et du corps nécessaires peuvent être gardés **localement, avec l’accord explicite de la personne, et
effaçables** ; jamais de vidéo ni de photos. Le détecteur seul ne réalise aucun enregistrement d’apprentissage.

## Verdicts du chemin ONNX

| Exigence | Verdict |
|----------|---------|
| Exécuter le paquet MediaPipe sur ce PC | **N**, SIGILL constaté |
| Obtenir 21 points via les modèles ONNX et OpenCV dnn | **F** sur les photos locales de test en couleur ; **M** sur caméra réelle |
| Détecter jusqu’à 60 cm et reconnaître les gestes ou signes appris | **M**, protocole à réaliser |
| Modèles téléchargés explicitement, vérifiés et absents du dépôt | **F**, installation atomique et tests locaux |
| Préserver la cadence des visages sur un cœur | **M**, limite de cadence présente, intégration et charge à mesurer |
| Inférence locale sans télémétrie MediaPipe | **F** pour ce chemin ; contrôle réseau de la session complète à réaliser |

## Sources techniques

- [Description OpenCV Zoo des paumes](https://github.com/opencv/opencv_zoo/tree/main/models/palm_detection_mediapipe)
  et [des points](https://github.com/opencv/opencv_zoo/tree/main/models/handpose_estimation_mediapipe).
- [Graphe des paumes : tenseur, ancres, décodage, suppression](https://github.com/google-ai-edge/mediapipe/blob/master/mediapipe/modules/palm_detection/palm_detection_cpu.pbtxt).
- [Graphe des points et sorties](https://github.com/google-ai-edge/mediapipe/blob/master/mediapipe/modules/hand_landmark/hand_landmark_cpu.pbtxt).
- [Recadrage à partir des paumes](https://github.com/google-ai-edge/mediapipe/blob/master/mediapipe/modules/hand_landmark/palm_detection_detection_to_roi.pbtxt)
  et [recadrage de suivi](https://github.com/google-ai-edge/mediapipe/blob/master/mediapipe/modules/hand_landmark/hand_landmark_landmarks_to_roi.pbtxt).
- [MediaPipe Hands : principe du suivi](https://arxiv.org/abs/2006.10214).
- [Gestes personnalisés sur une démonstration](https://arxiv.org/html/2402.08420v2).
- Constat matériel et SIGILL du 28 novembre 2026 ; tests locaux `tests/test_mains.py`. Ils ne remplacent pas le
  protocole caméra, distance, éclairage et charge sur le PC.
