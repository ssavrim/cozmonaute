# Vision

*Étude de faisabilité. Que peut-on reconnaître avec une caméra de 320×240 à 15 images/s, sur le processeur d'un PC
ordinaire ? Cas : B1, B2, B3, B6, C1, C2, C3, D1, D2, D3, E1, H2, L6.*

## Tailles dans l'image

Avec une focale d'environ 288 px (calibration de Cozmonaute), un objet de largeur `L` à la distance `d` mesure
`288 × L / d` pixels.

| Objet | 30 cm | 60 cm | 1 m | 1,5 m |
|-------|-------|-------|-----|-------|
| Visage (≈ 15 cm) | 144 px | 72 px | 43 px | 29 px |
| Paume (≈ 9 cm) | 86 px | 43 px | 26 px | 17 px |
| Doigt (≈ 1,8 cm) | 17 px | 9 px | 5 px | 3 px |
| Marqueur de cube (25 mm) | 24 px | 12 px | 7 px | 5 px |

## Visages (B1, B2, B3, B6)

- **Détection** : Cozmonaute utilise un détecteur Haar (frontal, basique selon l'audit). **YuNet** (OpenCV, licence
  MIT) détecte des visages de 10×10 à 300×300 px, plusieurs à la fois, avec une précision moyenne de 0,88 / 0,87 /
  0,75 sur WIDER Face (facile / moyen / difficile) ; c'est un modèle léger prévu pour le temps réel, sans chiffre de
  vitesse publié pour notre cas. Plusieurs visages (B6) : **F**.
- **Reconnaissance** : LBPH (existant) est sensible à la lumière et à la pose ; l'audit ne le considère pas comme une
  identité fiable. Un descripteur appris (**SFace**, OpenCV) compare des empreintes avec un seuil ; le rejet d'un
  inconnu (« ensemble ouvert ») se règle par ce seuil et doit être mesuré sur les personnes du foyer. Reconnaître un
  visage connu jusqu'à ≈ 1 m (≥ 40 px) : **M**.
- **Vie privée** : l'empreinte d'un inconnu ne doit pas être gardée ([`vie-privee.md`](vie-privee.md)).

## Mains et gestes (C1, C2, C3)

Voir aussi l'étude dédiée [`mediapipe.md`](mediapipe.md) (installation, gestes tout faits, personnalisation, vie
privée) et [`langue-des-signes.md`](langue-des-signes.md).

- **MediaPipe Hand Landmarker** : un détecteur de paume (entrée 192×192) puis 21 points par main ; 17 ms par image sur
  le processeur d'un téléphone Pixel 6 ; en mode vidéo, le détecteur de paume ne repasse que si le suivi échoue. Avec
  l'image entière ramenée à 192 px, une paume à 60 cm fait ≈ 26 px : plausible ; à 1 m (≈ 16 px), douteux.
- **Gestes personnalisés** : à partir des 21 points, un classifieur appris sur une seule démonstration atteint 90 à 94 %
  pour 2 à 4 gestes (même point de vue), 82 à 91 % d'un autre point de vue, et rejette les mouvements qui ne sont pas
  des gestes grâce à une classe « fond » ; la précision baisse quand le nombre de gestes augmente (étude de 21
  personnes, caméra classique, pas 320×240).
- **Main tendue** (C1) : paume ouverte vers la caméra (doigts écartés, normale de la paume vers le robot) et taille qui
  grandit d'une image à l'autre = approche. Calculable à partir des 21 points.
- Verdict : main tendue et 3 à 5 gestes **jusqu'à ≈ 60 cm** : **M** (étape 0, seuils de
  [`protocoles-evaluation.md`](../specs/protocoles-evaluation.md)) ; au-delà de 60 cm : **N** (hors périmètre).

## Suivre un objet ou un doigt (D1, D2, D3)

- Un doigt à 30 cm fait ≈ 17 px de large : suivable comme bout de main (les 21 points de MediaPipe donnent le bout de
  l'index), pas comme objet isolé au-delà de 40 cm.
- **Suiveurs d'OpenCV** : MOSSE (le plus rapide, localisation grossière), KCF (rapide, signale ses échecs), CSRT
  (précis, plus lent) ; tous perdent la cible en cas d'occultation et doivent être relancés par un détecteur.
- **Mouvement propre du robot** : le score de mouvement existant réagit aux mouvements de la tête et du robot ; il faut
  ignorer l'image pendant les mouvements commandés, ou compenser avec le gyroscope (fourni avec chaque image).
- Verdict : suivre un cube (marqueur) ou une main : **F** côté algorithme, **C** côté regard ([`regard.md`](regard.md))
  ;
  suivre un objet quelconque sans marqueur : **M** (suiveur relancé par détection de mouvement, robot immobile).

## Objets et couleurs (E1, H2)

- Cubes et chargeur : marqueurs reconnus avec pose (existant) ; 12 px à 60 cm limite la précision de la pose
  ([`monde.md`](monde.md)).
- Couleurs : la caméra sait envoyer la couleur ; la balance des blancs et l'exposition automatiques font varier la
  teinte selon la lumière. Reconnaître 4 à 6 couleurs franches sur un objet montré de près : **M** (mesure sous 3
  éclairages).

## Budget de calcul

Par image (≈ 67 ms à 15 images/s) : détection de visages + main + marqueurs + suivi. Avec les chiffres publiés
(MediaPipe ≈ 17 ms sur téléphone), l'ensemble tient vraisemblablement dans un cœur de PC, en alternant les détecteurs
lourds d'une image à l'autre si besoin. Verdict : **M** (mesure de charge à l'étape 0).

## Sources

- [YuNet (OpenCV Zoo)](https://huggingface.co/opencv/face_detection_yunet) ; [SFace (OpenCV
  Zoo)](https://github.com/opencv/opencv_zoo/blob/main/models/face_recognition_sface).
- [Toward Open-Set Face Recognition](https://arxiv.org/pdf/1705.01567).
- [MediaPipe Hand Landmarker](https://developers.google.com/edge/mediapipe/solutions/vision/hand_landmarker).
- [Vision-Based Hand Gesture Customization from a Single Demonstration](https://arxiv.org/html/2402.08420v2).
- [Object Tracking using OpenCV (LearnOpenCV)](https://learnopencv.com/object-tracking-using-opencv-cpp-python/).
- Audit de PyCozmo ; calibration de la caméra dans `cozmonaute/perception.py`.
