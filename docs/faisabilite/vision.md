# Vision

*Étude de faisabilité. Que peut-on reconnaître avec une caméra de 320×240 à 15 images/s, sur le processeur d’un PC
ordinaire ? Cas : B1, B2, B3, B6, C1, C2, C3, D1, D2, D3, E1, H2, L6.*

## Tailles dans l’image

Avec une focale d’environ 288 px (calibration de Cozmonaute), un objet de largeur `L` à la distance `d` mesure
`288 × L / d` pixels.

| Objet | 30 cm | 60 cm | 1 m | 1,5 m |
|-------|-------|-------|-----|-------|
| Visage (≈ 15 cm) | 144 px | 72 px | 43 px | 29 px |
| Paume (≈ 9 cm) | 86 px | 43 px | 26 px | 17 px |
| Doigt (≈ 1,8 cm) | 17 px | 9 px | 5 px | 3 px |
| Marqueur de cube (25 mm) | 24 px | 12 px | 7 px | 5 px |

## Visages (B1, B2, B3, B6)

- **Détection** : Cozmonaute utilise un détecteur Haar (frontal, basique selon l’audit). **YuNet** (OpenCV, licence
  MIT) détecte des visages de 10×10 à 300×300 px, plusieurs à la fois, avec une précision moyenne de 0,88 / 0,87 /
  0,75 sur WIDER Face (facile / moyen / difficile) ; c’est un modèle léger prévu pour le temps réel, sans chiffre de
  vitesse publié pour notre cas. Plusieurs visages (B6) : **F**.
- **Reconnaissance** : LBPH (existant) est sensible à la lumière et à la pose ; l’audit ne le considère pas comme une
  identité fiable. Un descripteur appris (**SFace**, OpenCV) compare des empreintes avec un seuil ; le rejet d’un
  inconnu (« ensemble ouvert ») se règle par ce seuil et doit être mesuré sur les personnes du foyer. Reconnaître un
  visage connu jusqu’à ≈ 1 m (≥ 40 px) : **M**.
- **Vie privée** : l’empreinte d’un inconnu ne doit pas être gardée ([`vie-privee.md`](vie-privee.md)).

## Mains et gestes (C1, C2, C3)

Voir aussi l’étude dédiée [`mediapipe.md`](mediapipe.md) (constat matériel, catalogue vérifié, traitement ONNX,
suivi et vie privée) et [`langue-des-signes.md`](langue-des-signes.md).

- **Constat du 28 novembre 2026** : Intel Celeron G1840T, sans AES-NI ni AVX, un seul cœur disponible. Le paquet
  MediaPipe s’arrête par SIGILL (« compiled with aes enabled ») : il n’est pas utilisable. L’échec observé porte sur
  AES ; il ne démontre pas une dépendance à AVX.
- **Choix ONNX/OpenCV dnn** : détection des paumes en 192×192, puis 21 points par main sur un recadrage orienté en
  224×224. Les deux fichiers OpenCV Zoo sont `palm_detection_mediapipe_2023feb.onnx` (3 905 734 octets) et
  `handpose_estimation_mediapipe_2023feb.onnx` (4 099 621 octets), tous deux sous Apache 2.0. Le
  [catalogue détaillé](mediapipe.md#catalogue-figé-et-installation) donne URL, empreintes SHA-256 et notices de licence.
  Installation par `scripts/modeles_mains.py` dans `$COZMONAUTE_MODELES/mains`, sinon
  `~/.local/share/cozmo-console/modeles/mains` ; jamais de téléchargement à l’exécution. Modèles absents ou corrompus :
  état `unavailable` avec raison française.
- **Suivi** : les points précédents servent au recadrage suivant ; la recherche de paumes reprend après perte du
  suivi et, si moins de deux mains sont suivies, toutes les trois images traitées depuis la dernière recherche
  (`PROVISIONAL_PALM_RECHECK_FRAMES`, provisoire). Cela permet l’arrivée d’une deuxième main sans recherche à chaque
  image. Les doublons de suivi sont éliminés. Deux mains au maximum, points normalisés à l’image et points 3D
  relatifs à la main ; ces derniers ne donnent pas une distance au robot. Avec l’image entière ramenée à 192 px,
  une paume à 60 cm fait ≈ 26 px : plausible ; à
  1 m (≈ 16 px), douteux. La distance réelle de détection reste à mesurer.
- **Gris/couleur** : les modèles attendent RGB ; l’API reçoit BGR ou gris et répète le gris sur trois canaux. Cela
  perd les indices de couleur. Le banc de l’orchestrateur du 28 novembre 2026 trouve une main dans 3/3 photos en
  couleur, 1/3 en gris (contexte et commande ci-dessous). Comparer rappel et cadence de caméra dans les deux modes
  avant de retenir une configuration.
- **Vie privée** : aucune télémétrie MediaPipe puisque ce paquet n’est pas utilisé ; OpenCV dnn exécute localement,
  sans connexion réseau dans le détecteur. Aucune image ni vidéo n’est conservée. Un apprentissage ne garde que les
  points nécessaires, localement, avec accord explicite et effacement possible. Contrôle du trafic de la session
  complète encore requis par le protocole.
- **Gestes personnalisés** : à partir des 21 points, un classifieur appris sur une seule démonstration atteint 90 à 94 %
  pour 2 à 4 gestes (même point de vue), 82 à 91 % d’un autre point de vue, et rejette les mouvements qui ne sont pas
  des gestes grâce à une classe « fond » ; la précision baisse quand le nombre de gestes augmente (étude de 21
  personnes, caméra classique, pas 320×240).
- **Main tendue** (C1) : paume ouverte vers la caméra (doigts écartés, normale de la paume vers le robot) et taille qui
  grandit d’une image à l’autre = approche. Calculable à partir des 21 points.
- Verdict : main tendue et 3 à 5 gestes **jusqu’à ≈ 60 cm** : **M** (étape 0, seuils de
  [`protocoles-evaluation.md`](../specs/protocoles-evaluation.md)) ; au-delà de 60 cm : **N** (hors périmètre).

## Suivre un objet ou un doigt (D1, D2, D3)

- Un doigt à 30 cm fait ≈ 17 px de large : suivable comme bout de main (les 21 points obtenus par ONNX donnent le bout de
  l’index), pas comme objet isolé au-delà de 40 cm.
- **Suiveurs d’OpenCV** : MOSSE (le plus rapide, localisation grossière), KCF (rapide, signale ses échecs), CSRT
  (précis, plus lent) ; tous perdent la cible en cas d’occultation et doivent être relancés par un détecteur.
- **Mouvement propre du robot** : le score de mouvement existant réagit aux mouvements de la tête et du robot ; il faut
  ignorer l’image pendant les mouvements commandés, ou compenser avec le gyroscope (fourni avec chaque image).
- Verdict : suivre un cube (marqueur) ou une main : **F** côté algorithme, **C** côté regard ([`regard.md`](regard.md))
  ;
  suivre un objet quelconque sans marqueur : **M** (suiveur relancé par détection de mouvement, robot immobile).

## Objets et couleurs (E1, H2)

- Cubes et chargeur : marqueurs reconnus avec pose (existant) ; 12 px à 60 cm limite la précision de la pose
  ([`monde.md`](monde.md)).
- Couleurs : la caméra sait envoyer la couleur ; la balance des blancs et l’exposition automatiques font varier la
  teinte selon la lumière. Reconnaître 4 à 6 couleurs franches sur un objet montré de près : **M** (mesure sous 3
  éclairages).

## Budget de calcul

Par image (≈ 67 ms à 15 images/s) : visages + marqueurs + suivi. On ne peut pas extrapoler les 17 ms publiées sur un
téléphone au Celeron disponible. Les mains doivent passer dans un travailleur de vision, hors du verrou du robot,
après les visages, avec saut d’images. Le détecteur refuse les appels concurrents et impose par défaut **0,5 s de repos
après chaque traitement** (constante provisoire), sans modifier `cv2.setNumThreads`. L’intégration doit mesurer que
les visages gardent leur priorité ; la limitation seule ne garantit pas cette cadence.

Le banc `python -m cozmonaute.mains --bench DOSSIER_IMAGES` mesure les médianes par étape à 320×240, avec un fil
OpenCV, en gris et en couleur, recherche complète puis suivi. **Mesure de l’orchestrateur le 28 novembre 2026**,
sur le Celeron G1840T réel avec un fil OpenCV, par cette commande : médiane d’inférence des paumes ≈ 64 ms,
des points ≈ 35 ms par main, total en suivi ≈ 66 ms ; au moins une main trouvée dans 3/3 photos en couleur et
1/3 en gris. Série antérieure à la recherche périodique de la deuxième main ; son surcoût reste à mesurer.
Voir le [compte rendu et les tests séparés](mediapipe.md#calcul--priorité-aux-visages). Les photos ne valident ni
les distances, ni le flux robot : mesurer sur le PC les temps par image (médiane et 95e centile), la charge avec
visages et marqueurs, les images sautées et la récupération après perte. Comparer gris/couleur à 20, 30, 40 et 60 cm sous trois éclairages ;
les seuils de [`protocoles-evaluation.md`](../specs/protocoles-evaluation.md) restent à vérifier. Verdict : **M**.

## Sources

- [YuNet (OpenCV Zoo)](https://huggingface.co/opencv/face_detection_yunet) ; [SFace (OpenCV
  Zoo)](https://github.com/opencv/opencv_zoo/blob/main/models/face_recognition_sface).
- [Toward Open-Set Face Recognition](https://arxiv.org/pdf/1705.01567).
- [MediaPipe Hand Landmarker](https://developers.google.com/edge/mediapipe/solutions/vision/hand_landmarker).
- [Vision-Based Hand Gesture Customization from a Single Demonstration](https://arxiv.org/html/2402.08420v2).
- [Object Tracking using OpenCV (LearnOpenCV)](https://learnopencv.com/object-tracking-using-opencv-cpp-python/).
- Audit de PyCozmo ; calibration de la caméra dans `cozmonaute/perception.py`.
