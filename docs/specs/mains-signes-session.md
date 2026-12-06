# Mains, gestes, signes et couleurs dans la session

État au 28 novembre 2026 : session implémentée, essais synthétiques disponibles ; précision des gestes,
contact du bras, cadrage et sécurité physique **à valider sur robot**. Les commandes sont prêtes pour leur
raccordement à l’interface. Aucun résultat synthétique ne constitue une validation de compréhension de la LSF.
Les textes, le vocabulaire et les réactions restent à relire avec des personnes sourdes signantes (ETH-11).

## Calcul et caméra

Le moteur OpenCV DNN charge les fichiers ONNX locaux à la première activité humaine. Les empreintes du
catalogue sont vérifiées ; aucun téléchargement, aucune connexion réseau et aucun enregistrement d’image.
Le moteur incompatible avec les instructions du processeur mesuré n’est jamais importé. Mesures transmises
par l’orchestrateur sur le PC du robot : environ 64 ms pour les paumes, 35 ms par main, 66 ms au total avec
suivi ; mains trouvées dans 3/3 photos couleur contre 1/3 en gris. Ce ne sont pas des mesures de session.

Un seul worker conserve au plus une image transitoire. Il abandonne les images reçues pendant son travail,
traite au plus 3 images/s, 1 image/s pendant l’enrôlement d’un visage, et ne traite rien pendant un retour,
une recherche ou une descente du chargeur. Il exige compagnon éveillé, caméra, liaison et télémétrie fraîches,
et une personne ou un mouvement récent (ou un apprentissage explicite). Les paumes sont recherchées
périodiquement ; les points précédents permettent le suivi entre ces recherches.

La détection des visages reçoit l’image en premier. Son verrou de calcul est partagé : le worker des mains
attend au plus 200 ms puis abandonne, et abandonne aussi si une image de visage est encore en attente.
La session limite OpenCV à un thread. Les calculs de points, gestes, signes et couleurs sont hors du verrou
du robot ; les résultats portent les générations connexion/compagnon/apprentissage pour rejeter un retour tardif.
Le verrou d’inférence est rendu après les modèles, avant l’interprétation des points et la publication.

La caméra passe en couleur quand le détecteur devient disponible. Les statistiques de couleur attendent 2 s de stabilisation. Visages et marqueurs utilisent toujours
une conversion en gris. `mains.camera_fps` mesure les arrivées caméra, `mains.fps` les images traitées ;
`ms_par_image` comprend inférence, interprétation et publication. Le mode caméra est centralisé, revient au gris quand les fonctions de main s’arrêtent, puis repasse en couleur à leur reprise.
Après 5 s, avec au moins 4 s de mesures continues à moins de 5 images caméra/s,
la session revient au gris et suspend honnêtement mains et couleurs. La reprise automatique du compagnon après une activité permet une
nouvelle tentative. Après Arrêt, il faut d’abord toucher « Reprendre ». Une interruption de plus de 5 s réinitialise la mesure, sans provoquer un faux repli sur une seule image.
Modèles absents ou invalides : `disponible: false`, explication française et aucune action.

## Actions et protections

- C3 : une paume ouverte **levée**, dont le centre est dans la moitié supérieure de l’image, est le Stop
  intégré seulement après quatre images consécutives sur au moins 0,9 s, presque immobile
  (points à moins de 0,025 de leur position initiale, variation de taille inférieure à 10 %, intervalle maximal 0,55 s).
  Il est inhibé pendant tout apprentissage. Une paume qui bouge dans l’espace de signe ne suffit pas. Une paume basse est une offre de main ; sa croissance doit confirmer l’approche pour C1.
  Cette séparation provisoire évite qu’une offre C1/C2 déclenche systématiquement Stop avant sa reconnaissance.
  Un geste personnel associé à `stop` gagne dans toute région, dès qu’il est reconnu avec rejet des concurrents.
- Tous les Stop utilisent `command('stop', {})` : navigation, jeux, programmes, recherche et animations annulés,
  planificateur annulé par le rappel de session enregistré au démarrage du transport (une ligne dans le point d’entrée),
  sans attendre son verrou sous celui du robot ; Stop est réappliqué après cette annulation si un plan était en cours,
  moteurs arrêtés, compagnon désactivé et reprise automatique interdite. Aucun geste, signe, confirmation ou lettre
  ne réactive le compagnon. Même en mouvement, la paume levée reste analysée pour Stop.
- `viens` : 20 mm/s pendant 0,6 s au plus, soit 12 mm ; `tourne` : roues opposées à 20 mm/s pendant 0,3 s.
  Le recul C1 est également limité à 12 mm et exige du sol déjà parcouru. Les roues doivent être autorisées,
  robot droit, télémétrie fraîche, hors chargeur, hors soulèvement/chute/bord ; `_turn_safe`, mémoire des bords,
  délais après repose et protection de bord restent actifs. Aucune continuation aveugle si la main est perdue,
  change d’association ou bouge vite ; le watchdog annule aussi à l’échéance ou si l’observation devient périmée.
  Pendant une partie active, les mouvements de main et de bras sont refusés, y compris VIENS et le tape-m’en cinq ;
  ils ne prennent pas la commande des moteurs au jeu. Stop reste disponible.
- C1 : curiosité avec personne reconnue, points fiables et confiance suffisante, sinon prudence ; le nombre
  de rencontres est un fait local de la personne. Après plusieurs rencontres, la prudence diminue. Une forte
  secousse récente bloque la curiosité. Le bras monte à 60 mm à vitesse limitée, sans animation motrice concurrente.
  À l’échéance, à la perte de main ou lors d’un abandon, il revient lentement au repos à 32 mm. Si la posture ou
  une autre activité interdit ce retour, il est différé jusqu’à une télémétrie et une posture sûres. Ce nettoyage
  reste possible sans détecteur ni caméra fonctionnels. Stop annule le retour différé et ne fait jamais redescendre le bras.
- C2 : une main basse ou un poing immobile tenu assez longtemps propose le contact. Hors partie active, les roues sont
  arrêtées, le bras monte lentement. Après stabilisation, variation de norme d’accélération **et** rotation
  détectent un contact ; succès joyeux et bras abaissé. Le choc n’est pas compté aussi comme une tape ordinaire.
  Perte de main, délai ou abandon : retour au repos à 32 mm, différé si la posture est devenue dangereuse, jamais sur Stop.
- M3 : une seule personne de face, des mains dans son espace de signe et trois intervalles de mouvement
  consécutifs sur au moins 0,6 s permettent de demander l’attention, caméra immobile. La première image,
  une main immobile et les offres C1/C2 sont exclues.
  Si les roues roulent déjà, une main candidate adressée, hors offre C1/C2, demande d’abord une pause des roues
  d’au plus 2 s. Cette première image ne confirme aucun signe et ne déplace pas la tête. Le suivi du regard est
  suspendu pendant la pause ; après stabilisation, le mouvement soutenu doit être confirmé avec la caméra immobile.
  Sans confirmation, la réservation expire ; une nouvelle pause exige le délai de 8 s entre événements.
  Après confirmation : roues arrêtées, animation annulée, tête relevée de 5° dans la borne de 35°, regard `ReactiveFace`.
  Pendant une partie active, cette interruption motrice est refusée.
  Il n’y a pas de recul automatique pour recadrer. La géométrie 2D ne prouve ni le regard ni l’identité d’une main.
- M1 : seuls les modèles de la personne reconnue sont comparés. Segmentation de signes isolés, rejet si plusieurs
  personnes, visage absent ou mains non associables. BONJOUR salue, JOUER propose, ENCORE répète la dernière
  réaction de signe disponible, FINI/STOP arrête, OUI/NON répond à une question de jeu en attente, VIENS utilise
  l’approche bornée, DORMIR appelle le cycle de sommeil existant, BRAVO félicite ; `recognize` reconnaît seulement.
  `recognize`, OUI/NON sans question et ENCORE sans réaction à répéter écrivent seulement dans le journal ;
  ils n’interrompent ni partie, ni animation, ni mouvement en cours.
  Un candidat incertain produit `Tu as signé … ?` sans action importante. La confirmation expire, et n’est plus
  valide après changement de personne, Stop ou changement de session.
- M4 : activation explicite, uniquement lettres statiques personnellement apprises ; J/Z dynamiques refusés.
  Maintien stable, une lettre par maintien, relâchement requis pour répéter. Les 60 dernières lettres restent en RAM.
- H2 : échantillon à côté de la main (carré de 20 % de l’image, du côté disponible le plus large),
  sinon tiers central de l’image couleur ; correction d’éclairage et statistiques du module couleurs.
  Une couleur réapparaissant après disparition et délai permet « Je reconnais le rouge ! ». Aucune identité d’objet
  n’est déduite : une nouvelle présentation constitue le témoin conservateur pour essayer un autre objet.

Une seule interprétation est retenue par image : signe, geste personnel, tape-m’en cinq, main tendue,
attention puis couleur. Une décision consomme tous les événements concurrents, y compris un mouvement refusé.
Pendant un mouvement de main, une réservation du bras ou un tape-m’en cinq, les autres événements de main
sont ignorés ; Stop conserve sa priorité. Les clips de main ne déplacent ni tête ni bras : leur état d’animation
n’annule pas la réservation qui les a déclenchés. Pour les signes et l’attention, l’animation courante est annulée
avant d’appliquer la réaction. La batterie critique précède toute interaction de main hors Stop.
L’apprentissage d’un geste/signe, la collecte d’une couleur, le tape-m’en cinq et les réservations de main
excluent tous les suivis moteurs du regard, le suivi de visage (tête et corps) et les coups d’œil vers les cubes.

## Contrat de commandes

Les commandes d’apprentissage nécessitent à **chaque étape** `consent: true`, un `name` (ou `label`) et
`person`/`owner`, ou la personne actuellement reconnue. Sans consentement : erreur française, aucune collecte.
Le consentement porte sur les points, localement ; il n’autorise jamais des images persistantes.

| Commande | Données et résultat |
|---|---|
| `gesture_enroll_start` | nom, personne, consentement, `action`: `stop`, `viens`, `tourne` ou `recognize` |
| `gesture_enroll_sample` | ferme le petit tampon de points collecté depuis la démonstration précédente |
| `gesture_enroll_finish` | exige 3 à 5 démonstrations ; enregistre les points normalisés et l’action |
| `gesture_delete` | nom et personne ; suppression d’un seul modèle, sans nouveau consentement |
| `sign_enroll_start/sample/finish/delete` | mêmes données ; action du vocabulaire M1 ou `recognize` |
| `sign_enroll_sample` avec `self_check: true` | nouvelle démonstration après les 3 à 5 exemples ; doit être reconnue en présence des autres signes de cette personne, avant `finish` |
| `sign_confirm` | `yes: true` ou `false` ; résout seulement la confirmation encore valide |
| `colour_learn` | nom, personne, consentement ; prépare un échantillon sur la prochaine image couleur |
| `colour_delete` | nom et personne ; supprime les statistiques de cette couleur |

Les noms de couleur sont validés et normalisés dès la commande (minuscules, espaces, accents et variantes
noire/noir, blanche/blanc, grise/gris), à l’apprentissage comme à la suppression. Chiffres et ponctuation
non autorisée produisent immédiatement une erreur française, sans désactiver le traitement des mains.

Pendant une collecte, le compagnon ne lance pas d’activité ordinaire. Les événements physiques et Stop restent
prioritaires. Délai d’enrôlement 120 s, tampon borné à 32 observations ; un signe doit respecter la durée maximale
du module pur. Une activité manuelle en cours doit être arrêtée avant le début d’un apprentissage. Le vocabulaire
est borné à 24 modèles de chaque type par personne.

## Mémoire et effacement

Schéma v4 : `modeles_mains(kind, label, owner, created_at, action, landmarks)` et
`vocabulaire_couleurs(owner, created_at, statistiques)`. Les JSON sont validés par les modules purs et réexportés
avant écriture : pas de champ image, vidéo, empreinte faciale ni charge opaque. Un modèle est lié à une personne ;
les statistiques de couleur ne conservent aucun pixel. Les mises à jour du vocabulaire préservent sa plus
ancienne date de création : l’effacement avant une date supprime conservativement tout ce vocabulaire.
Une suppression exige la mémoire ouverte et une entrée existante. Les écritures utilisent le worker de mémoire existant.
La suppression de la dernière couleur efface aussi la ligne du vocabulaire et son propriétaire ; les autres souvenirs restent conservés.
Migration v3 transactionnelle après sauvegarde SQLite `<serial>.v3.sqlite`, permissions privées ; échec atomique,
sans repartir avec une mémoire vide. Les anciennes migrations v1/v2 restent chaînées avec leur sauvegarde d’origine.
L’effacement complet, d’une personne, des personnes ou avant une date inclut ces tables, et invalide les tampons
et modèles en RAM. Déconnexion : apprentissages en RAM retirés, restauration depuis la mémoire du robot suivant.
Le serveur MCP reste en lecture seule et utilise la version exportée par `memoire.py`.

## Seuils provisoires

**Tous les nombres suivants sont provisoires**, sans validation physique, sauf les mesures citées plus haut.
Les démonstrations invalides sont rejetées avant ajout ; leur tampon est vidé pour permettre une nouvelle tentative.
Le tampon conserve les dernières images continues sur quatre secondes au maximum.

Les limites communes existantes de télémétrie, de bord et de cycle de vie s’appliquent aussi. Les constantes des
modules purs sont énumérées pour rendre l’évaluation reproductible ; les unités figurent dans le code et dans les
[protocoles d’évaluation](protocoles-evaluation.md). Aucun changement après mesure ne conserve le même protocole.

### `robot.py`

| Constante | Valeur |
|---|---|
| `PROVISIONAL_HAND_FPS` | `3.0` |
| `PROVISIONAL_HAND_ENROLL_FPS` | `1.0` |
| `PROVISIONAL_HAND_FRESH_S` | `0.8` |
| `PROVISIONAL_HAND_ACTIVITY_S` | `3.0` |
| `PROVISIONAL_HAND_CAMERA_SETTLE_S` | `0.25` |
| `PROVISIONAL_SIGN_HEAD_NUDGE_DEG` | `5.0` |
| `PROVISIONAL_SIGN_PAUSE_S` | `2.0` |
| `PROVISIONAL_HAND_MOVE_MMPS` | `20.0` |
| `PROVISIONAL_HAND_MOVE_S` | `0.6` |
| `PROVISIONAL_HAND_TURN_S` | `0.3` |
| `PROVISIONAL_HAND_LIFT_MM` | `60.0` |
| `PROVISIONAL_HAND_REST_MM` | `32.0` |
| `PROVISIONAL_HAND_LIFT_SPEED` | `0.5` |
| `PROVISIONAL_HAND_LIFT_LEASE_S` | `1.5` |
| `PROVISIONAL_COLOUR_CAMERA_SETTLE_S` | `2.0` |
| `PROVISIONAL_HAND_CONFIDENCE` | `0.8` |
| `PROVISIONAL_HAND_CURIOSITY` | `0.3` |
| `PROVISIONAL_HAND_ABORT_SPEED` | `0.9` |
| `PROVISIONAL_HAND_SHAKE_GYRO` | `0.8` |
| `PROVISIONAL_HAND_SHAKE_ACCEL` | `3000.0` |
| `PROVISIONAL_HAND_COOLDOWN_S` | `8.0` |
| `PROVISIONAL_HAND_HABITUATION` | `3` |
| `PROVISIONAL_HAND_SHAKEN_S` | `30.0` |
| `PROVISIONAL_HIGH_FIVE_TIMEOUT_S` | `4.0` |
| `PROVISIONAL_HIGH_FIVE_SETTLE_S` | `0.8` |
| `PROVISIONAL_HIGH_FIVE_ACCEL` | `500.0` |
| `PROVISIONAL_HIGH_FIVE_GYRO` | `0.06` |
| `PROVISIONAL_COLOUR_COOLDOWN_S` | `30.0` |
| `PROVISIONAL_COLOUR_SCAN_S` | `2.0` |
| `PROVISIONAL_COLOUR_MIN_CAMERA_FPS` | `5.0` |
| `PROVISIONAL_COLOUR_CAMERA_WINDOW_S` | `5.0` |
| `PROVISIONAL_COLOUR_RATE_MIN_SPAN_S` | `4.0` |
| `PROVISIONAL_CAMERA_GAP_S` | `5.0` |
| `PROVISIONAL_COLOUR_HAND_REGION` | `0.20` |
| `PROVISIONAL_HAND_FRAME_WAIT_S` | `0.2` |
| `PROVISIONAL_ENROLL_TIMEOUT_S` | `120.0` |
| `PROVISIONAL_ENROLL_MAX_FRAMES` | `32` |
| `PROVISIONAL_SIGN_CONFIRM_S` | `15.0` |

### `mains.py`

| Constante | Valeur |
|---|---|
| `PROVISIONAL_PALM_SCORE` | `0.5` |
| `PROVISIONAL_HAND_SCORE` | `0.5` |
| `PROVISIONAL_MIN_INTERVAL` | `0.5` |
| `PROVISIONAL_TRACK_MAX_GAP` | `1.5` |
| `PROVISIONAL_PALM_RECHECK_FRAMES` | `10` |

### `gestes_mains.py`

| Constante | Valeur |
|---|---|
| `PROVISIONAL_MIN_SCORE` | `0.5` |
| `PROVISIONAL_STOP_HOLD_S` | `0.9` |
| `PROVISIONAL_STOP_MIN_FRAMES` | `4` |
| `PROVISIONAL_STOP_MAX_Y` | `0.5` |
| `PROVISIONAL_STRAIGHT_ANGLE` | `150.0` |
| `PROVISIONAL_FINGER_OUTWARD` | `0.15` |
| `PROVISIONAL_V_SEPARATION` | `0.35` |
| `PROVISIONAL_UP_SLOPE` | `0.5` |
| `PROVISIONAL_WINDOW_S` | `0.65` |
| `PROVISIONAL_MIN_WINDOW_S` | `0.25` |
| `PROVISIONAL_MAX_GAP_S` | `0.55` |
| `PROVISIONAL_STILL_DISTANCE` | `0.025` |
| `PROVISIONAL_STILL_SCALE_CHANGE` | `0.1` |
| `PROVISIONAL_APPROACH_GROWTH` | `0.25` |
| `PROVISIONAL_APPROACH_STEP_TOLERANCE` | `0.03` |
| `PROVISIONAL_LEAVING_SHRINK` | `0.15` |
| `PROVISIONAL_FAST_SPEED` | `0.9` |
| `PROVISIONAL_LATERAL_SPEED` | `0.22` |
| `PROVISIONAL_EDGE_MARGIN` | `0.025` |
| `PROVISIONAL_LIFT_REGION` | `(0.25, 0.5, 0.75, 0.9)` |
| `PROVISIONAL_HIGH_FIVE_HOLD_S` | `0.45` |
| `PROVISIONAL_RELEASE_S` | `0.2` |
| `PROVISIONAL_GESTURE_HOLD_S` | `0.2` |
| `PROVISIONAL_GESTURE_RADIUS_MIN` | `0.045` |
| `PROVISIONAL_GESTURE_RADIUS_MAX` | `0.22` |
| `PROVISIONAL_MIN_MARGIN` | `0.15` |

### `signes.py`

| Constante | Valeur |
|---|---|
| `PROVISIONAL_REST_S` | `0.35` |
| `PROVISIONAL_MIN_BURST_S` | `0.25` |
| `PROVISIONAL_MAX_BURST_S` | `4.0` |
| `PROVISIONAL_MAX_FRAME_GAP_S` | `0.55` |
| `PROVISIONAL_MOTION_SPEED` | `0.18` |
| `PROVISIONAL_ATTENTION_MOTION_S` | `0.6` |
| `PROVISIONAL_ATTENTION_MOTION_FRAMES` | `3` |
| `PROVISIONAL_MIN_FRAMES` | `3` |
| `PROVISIONAL_MAX_FRAMES` | `32` |
| `PROVISIONAL_DTW_BAND` | `0.25` |
| `PROVISIONAL_SIGN_RADIUS_MIN` | `0.055` |
| `PROVISIONAL_SIGN_RADIUS_MAX` | `0.28` |
| `PROVISIONAL_UNCERTAIN_FACTOR` | `1.5` |
| `PROVISIONAL_SIGN_MARGIN` | `0.2` |
| `PROVISIONAL_LETTER_HOLD_S` | `0.5` |
| `PROVISIONAL_LETTER_STILL_SPEED` | `0.1` |
| `PROVISIONAL_FACE_HORIZONTAL_REACH` | `2.5` |
| `PROVISIONAL_TWO_HAND_HORIZONTAL_REACH` | `1.25` |
| `PROVISIONAL_FACE_VERTICAL_REACH` | `5.0` |

### `couleurs.py`

| Constante | Valeur |
|---|---|
| `PROVISIONAL_CHROMA_MIN` | `12.0` |
| `PROVISIONAL_BLACK_L` | `23.0` |
| `PROVISIONAL_WHITE_L` | `80.0` |
| `PROVISIONAL_MAX_DISTANCE` | `24.0` |
| `PROVISIONAL_NAME_SEPARATION` | `16.0` |
| `PROVISIONAL_AMBIGUITY_MARGIN` | `5.0` |
| `PROVISIONAL_MAX_DISPERSION` | `18.0` |
| `PROVISIONAL_MIN_PURITY` | `0.65` |
| `PROVISIONAL_GAIN_LIMIT` | `2.0` |
| `PROVISIONAL_ESTIMATE_AGREEMENT` | `0.18` |
| `PROVISIONAL_VALID_RGB_MIN` | `0.02` |
| `PROVISIONAL_VALID_RGB_MAX` | `0.98` |
| `PROVISIONAL_SCENE_DIVERSITY` | `0.035` |
| `PROVISIONAL_WHITE_GAIN_RATIO` | `1.8` |
| `PROVISIONAL_BRIGHT_PERCENTILE` | `80` |
| `PROVISIONAL_WHITE_PERCENTILE` | `95` |
| `PROVISIONAL_GRID_STEP` | `16` |
| `PROVISIONAL_WINDOW` | `32` |
| `PROVISIONAL_MIN_PIXELS` | `16` |
| `PROVISIONAL_MAX_SAMPLES` | `10000` |

## Vérification et limites

`tests/test_mains_session.py` injecte des `HandObservation` au point d’entrée du détecteur, sans modèles : worker
unique hors verrou, cadence, indisponibilité, Stop et retours tardifs, approche/recul/tour protégés, contact/délai,
attention, confirmation, consentement, autovérification, couleurs et repli caméra. Un scénario UDP utilise
`127.0.0.68:41068` et est ignoré lorsque le sandbox interdit les sockets. Les tests mémoire vérifient migration v3,
sauvegarde, reprise après échec, restauration, suppression et toutes les portées d’effacement.
Les régressions couvrent aussi une partie active, le retour du bras immédiat ou différé sans mouvement sur Stop,
les propriétaires exclusifs face au regard, M3 avec roues déjà en mouvement, les signes sans action et les noms de couleur.

À mesurer sur le robot : faux positifs (dont conversation entre personnes), cadence réelle en couleur, latence de
Stop, contact du bras, précision et généralisation des couleurs et gestes, distance utilisable, confort de cadrage.
Les points du corps et des lèvres ne sont pas disponibles dans cette session : seuls les points de main et une
référence géométrique transitoire du visage servent à ces signes isolés. Aucune traduction générale n’est annoncée.
