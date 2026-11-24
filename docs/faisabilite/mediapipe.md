# MediaPipe pour l'analyse des gestes

*Étude de faisabilité. MediaPipe peut-il porter la main tendue, les gestes, le doigt suivi des yeux et les signes (C1,
C2, C3, D1, K3, M1–M4), avec la caméra de Cozmo et dans Cozmonaute ? Complète [`vision.md`](vision.md) et
[`langue-des-signes.md`](langue-des-signes.md).*

## Ce que fournit MediaPipe

| Brique (API « Tasks ») | Sortie | Coût publié |
|------------------------|--------|-------------|
| **Hand Landmarker** | par main : 21 points (image et mètres), main gauche ou droite ; détecteur de paume puis points | 17 ms par image sur le processeur d'un Pixel 6 (pipeline complet) |
| **Gesture Recognizer** | les mêmes points + un geste parmi 8 : aucun, poing fermé, paume ouverte, index levé, pouce en bas, pouce en haut, V, « je t'aime » (ASL) ; classifieur personnalisable | 16,8 ms sur le même téléphone |
| **Pose Landmarker** | 33 points du corps | non relevé |
| **Holistic Landmarker** | corps (33), visage (478), mains (2 × 21) en une passe | non publié |

- **Suivi** : en mode vidéo, le détecteur de paume (lent) ne tourne qu'à la première image ou quand la main est perdue ;
  ensuite la boîte vient des points de l'image précédente. Le modèle « Full » des points (2 M de paramètres) est le
  compromis retenu par ses auteurs ; détecteur de paume : précision moyenne de 95,7 %.
- **Modes** : image, vidéo (chaque image, horodatée), flux (images ignorées si le calcul est occupé : bon pour du temps
  réel, comme la caméra de Cozmo).
- **Personnalisation** (Model Maker) : un modèle de plongement des points (128 valeurs) + un petit classifieur, avec
  une classe « fond ». Les auteurs annoncent un modèle correct dès ≈ **50 images par geste** ; avec 10 ou 20, les
  résultats sont mauvais. L'entraînement demande TensorFlow.

## Adéquation à Cozmo

| Point | Constat | Verdict |
|-------|---------|---------|
| Image 320×240 | le détecteur de paume travaille en 192×192 ; une paume à 60 cm fait ≈ 26 px dans l'image réduite | **M** (étape 0) |
| Couleur | les modèles attendent une image couleur ; la caméra de Cozmo sait passer en couleur (débit d'images à mesurer dans ce mode) ; en gris, recopier le canal trois fois est possible mais dégrade probablement la détection | **M** |
| 15 images/s | cadence suffisante pour des gestes de la main selon un retour d'expérience sur un vieux portable (moteur bridé à 15 images/s) | **F** |
| Calcul sur un PC | mains seules : de l'ordre de 10 à 20 ms par image d'après les chiffres sur téléphone ; ensemble corps-visage-mains : plus lourd, non publié | **M** (protocole « Charge de calcul ») |
| Gestes tout faits | paume ouverte, poing, pouce levé, index levé couvrent sans apprentissage « stop », « taper dans la main », « bravo », « montrer » | **F** |
| Gestes appris en 3 à 5 démonstrations | trop peu pour Model Maker (≈ 50 images par geste) ; à la place, un classifieur **à nous** sur les points normalisés (prototypes ou plus proches voisins, classe « fond », seuil de rejet), comme l'apprentissage sur une démonstration publié (90 à 94 % pour 2 à 4 gestes) ; ou 5 démonstrations × 10 images = 50 images pour Model Maker, au prix de TensorFlow | **M** |
| Signes (mouvement) | suites de points des mains, du corps et des lèvres (sous-ensemble, pas les 553 points) ; comparaison de suites (alignement temporel) ou petit modèle temporel | **M** ([`langue-des-signes.md`](langue-des-signes.md)) |
| Doigt suivi des yeux | le bout de l'index (point 8) donne la cible à chaque image | **F** côté vision, **C** côté regard ([`regard.md`](regard.md)) |

**Ambiguïté à traiter** : la **paume ouverte** sert à la fois à « stop » et à la **main tendue** (C1). On les distingue
par le mouvement : une paume **immobile, levée** est un stop ; une paume qui **avance** vers Cozmo est une main tendue.
En cas de doute, la sécurité l'emporte : Cozmo s'arrête.

## Intégration dans Cozmonaute

Vérifié dans cet environnement le 24 novembre 2026 :

- **Paquets** : `mediapipe` 1.2.3 existe pour Linux x86-64, macOS arm64 et Windows x86-64, Python 3.9 à 3.14 ;
  Cozmonaute demande Python ≥ 3.12. Licence Apache 2.0.
- **Conflit d'OpenCV** : MediaPipe dépend de `opencv-contrib-python`, alors que Cozmonaute (par PyCozmo) utilise
  `opencv-contrib-python-headless` ; les deux installent le même module `cv2`. Installé sans ses dépendances
  (`--no-deps`), avec `numpy`, `absl-py`, `flatbuffers`, `certifi` et `matplotlib`, MediaPipe 1.2.3 s'importe et expose
  `HandLandmarker`, `GestureRecognizer`, `PoseLandmarker`, `HolisticLandmarker`, `FaceLandmarker` avec l'OpenCV
  « headless » ; `sounddevice` n'est pas nécessaire. Il faut donc une dépendance optionnelle qui remplace celle
  d'OpenCV (par exemple une surcharge de dépendances dans `uv`). **C**.
- **Modèles** : ils ne sont **pas** dans le paquet (fichiers `.task` de quelques Mo, téléchargés à part). Le
  téléchargement a échoué ici (réseau restreint de l'environnement), donc **aucune mesure de vitesse n'a pu être faite**.
  Il faut une étape d'installation qui télécharge les modèles une fois, vérifie leur empreinte et les garde localement,
  jamais à l'exécution. **C**.
- **Import** : ≈ 1,7 s au premier import (mesuré ici) : à faire au démarrage de la vision, pas au premier geste.

## Vie privée

- Selon Google, les images restent sur l'appareil et ne sont pas envoyées.
- Mais la notice de confidentialité de MediaPipe Tasks indique que les API envoient à Google des **métriques de
  performance et d'utilisation**, sans préciser les plateformes ni comment les désactiver ; la bibliothèque native
  reçoit un magasin de certificats pour des connexions sécurisées. Cela contredit le principe « local » (ETH-08) tant
  que ce n'est pas vérifié : mesure du trafic réseau pendant l'usage, et blocage ou abandon si des métriques partent.
  **C**.

## Alternatives si MediaPipe ne convient pas

- Détecteurs de mains au format ONNX exécutés par OpenCV (`cv2.dnn`, déjà présent) : moins de dépendances, mais pas de
  points de la main tout faits.
- Détection par la couleur de peau et les contours (OpenCV seul) : fragile (lumière, peaux, arrière-plans) ; suffisant
  au mieux pour « une main est là ».

## Verdicts

| Exigence | Verdict |
|----------|---------|
| Points de la main et gestes tout faits à chaque image, jusqu'à ≈ 60 cm | **M** (distance et charge à mesurer) |
| Gestes et signes appris avec la personne | **M** |
| Installation sans conflit d'OpenCV, modèles téléchargés une fois et vérifiés | **C** |
| Aucun envoi réseau pendant l'usage | **C** (à vérifier ; sinon, blocage ou alternative) |

## Sources

- [MediaPipe Hand Landmarker](https://developers.google.com/edge/mediapipe/solutions/vision/hand_landmarker) ;
  [Gesture Recognizer](https://developers.google.com/edge/mediapipe/solutions/vision/gesture_recognizer) ;
  [Holistic Landmarker](https://developers.google.com/edge/mediapipe/solutions/vision/holistic_landmarker) ;
  [personnalisation du Gesture Recognizer](https://developers.google.com/edge/mediapipe/solutions/customization/gesture_recognizer).
- [MediaPipe Hands: On-device Real-time Hand Tracking](https://ar5iv.labs.arxiv.org/html/2006.10214).
- [On-device Real-time Custom Hand Gesture Recognition](https://arxiv.org/html/2309.10858v1).
- [MediaPipe Tasks Privacy Notice](https://developers.google.com/edge/mediapipe/solutions/privacy).
- [How I optimized a Python AI gesture engine to run on a 12-year-old laptop](https://dev.to/arshalaromal/how-i-optimized-a-python-ai-gesture-engine-to-run-on-a-12-year-old-laptop-4p72).
- Paquet `mediapipe` 1.2.3 sur PyPI (métadonnées et essai d'import dans cet environnement).
