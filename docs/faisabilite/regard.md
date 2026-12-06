# Regard

*Étude de faisabilité. Les yeux de Cozmo peuvent-ils suivre un doigt de façon convaincante (D1), et la tête et le corps
prendre le relais (D2) ? Plus largement, comment rendre le regard vivant (B1, B2, B6, A1).*

## Ce qui existe

- Visage procédural de PyCozmo : position, échelle et angle du visage, paramètres de chaque œil ; clignements et
  saccades générés ; 30 images/s (vérifié dans le code).
- Écran 128×64 dont une ligne sur deux est allumée à la fois : 128×32 effectifs. Un déplacement d'un pixel se voit mal ;
  la plage utile du regard est de quelques dizaines de pixels horizontalement.
- Retard nominal d’environ 230 ms dû à l’avance du flux d’animation par défaut ([`latences.md`](latences.md)).
- `ReactiveFace(client)` permet une avance courte au repos sans modifier PyCozmo : dernier regard sélectionné au
  tick du contrôleur, nouvelles images limitées à 15/s, priorité aux clips et au son. Implémenté et testé avec
  un faux client ; latence visible et continuité sonore **à valider sur robot**.

## Ce que dit la recherche

- Disney Research a obtenu un regard jugé très vivant avec une architecture **en couches** : comportements de fond
  (respiration, clignements, saccades, petits mouvements de tête) et états d'attention (lire, jeter un coup d'œil,
  s'engager, saluer une personne familière) choisis selon un score de curiosité basé sur le mouvement. L'essentiel :
  le **regard mutuel** et des comportements de fond toujours présents. Pas d'étude chiffrée publiée.
- Les gens préfèrent un robot qui **suit leur regard** (étude en interaction naturelle avec oculométrie mobile).
- Chez l'humain, l'œil suit une cible lente de façon continue et rattrape une cible rapide par saccades ; une
  saccade part environ 200 ms après le changement (ordre de grandeur classique).

## Conception retenue

1. **Couches** : fond (clignements, saccades, micro-mouvements) → attention (cible choisie par la curiosité : mouvement,
   visage, nouveauté, habituation) → expression (états du personnage).
2. **Yeux d'abord, tête ensuite, corps enfin** : les yeux couvrent le centre de l'image ; au-delà d'un seuil, la tête
   tourne ; si la cible sort du champ, le corps pivote (protection commune).
3. **Anticipation** de la cible (vitesse constante) pour compenser le retard restant.
4. **Mode visage réactif** par adaptateur (avance courte quand aucun son ne joue) : condition principale, à valider.

## Verdicts

| Exigence | Verdict |
|----------|---------|
| Regard vivant de fond, attention à un visage, regard mutuel | **F** (existant + couches) |
| Yeux qui suivent un doigt ou un cube avec un retard ≤ 250 ms | **C** : adaptateur réactif implémenté, résultat à mesurer sur robot |
| Si la condition échoue | suivi des mouvements **lents** seulement (≤ 20 cm/s à 30 cm), tête en appui |
| Tête puis corps qui prennent le relais | **F** (commandes directes, protection commune pour le corps) |

## Contrat de raccordement

Créer un seul `ReactiveFace(client)` par connexion, de préférence avant le démarrage du contrôleur, puis appeler
`set_gaze(params, now)` avec un instantané complet des paramètres de `sequences.procedural_image` : par exemple
`{'shift_x': 8, 'shift_y': -2, 'lid': 0.1}`. Les positions utilisent les unités du visage procédural, pas des
coordonnées normalisées de caméra. L’attention calcule et borne ces positions en amont ; l’adaptateur ne choisit
ni cible ni expression. Les clignements et autres couches doivent être composés dans ces paramètres pendant le
suivi : le visage de fond reprend quand le regard est effacé ou expire.

`now` provient de `time.monotonic()` sur le PC, comme l’horloge interne. La méthode ne transmet rien directement :
elle remplace une seule commande en attente, et le contrôleur la rend à son prochain tick disponible. Après un
rendu récent, le dernier paramétrage attend au plus le prochain intervalle caméra disponible ; les résultats de
caméra datés avant la dernière requête sont ignorés. Pour un traitement asynchrone, conserver la date monotone
de l’observation (réception caméra sur le PC), sans la remplacer par la date de fin du traitement : une ancienne
observation doit rester identifiable après un Arrêt. Les requêtes pendant un son sont retenues, sans modifier les
emplacements image/son/commandes de son clip. Un clip silencieux garde aussi la priorité. Le regard actif et la
commande en attente expirent après `GAZE_STALE_SECONDS = 0.5` seconde depuis leur date fournie (**provisoire**).
Sans observation fraîche, le visage de fond reprend ; un regard périmé ne revient donc pas après un long son.

Le raccordement doit appeler `clear()` à la perte de cible ou à l’Arrêt et arrêter la production de regards pendant
le verrou d’Arrêt. L’annulation normale d’un clip efface aussi le regard, pour éviter qu’il réapparaisse après
l’Arrêt. L’effacement conserve une barrière monotone : toute observation datée au plus tard à cet instant est
rejetée, même si son traitement finit ensuite. Un rendu en cours est aussi invalidé. Appeler `close()` au démontage,
puis recréer l’adaptateur après reconnexion : les méthodes originales
sont restaurées. L’adaptateur n’active ni animations ni visage procédural et ne commande aucun mouvement.
Le raccordement doit respecter les mêmes exclusions que les réactions existantes (séquence, sommeil, programme).
Voir le [détail du chemin et la proposition d’API PyCozmo](latences.md#chemin-implémenté-sans-modification-de-pycozmo).

## Validation du chemin réactif sur robot

Étape de validation de D1/REG-04, en complément de la voie caméra du
[protocole de latence](../specs/protocoles-evaluation.md#latence). Aucun résultat matériel n’a encore été recueilli
pour cet adaptateur. `IDLE_LEAD_FRAMES = 2`, `IDLE_LEAD_SLACK = 0` et `GAZE_STALE_SECONDS = 0.5` restent
**provisoires** jusqu’à cette étape.

1. Robot immobile, roues désactivées, caméra à environ 15 images/s. Noter firmware, matériel, version de PyCozmo,
   fréquence réelle de caméra et conditions Wi-Fi. Installer l’adaptateur et filmer à au moins 60 images/s dans
   le même plan la cible, l’écran de Cozmo et un repère visuel du PC. Synchroniser ce repère avec les identifiants
   et les instants monotones des commandes ; noter l’incertitude de synchronisation et celle de la vidéo
   (16,7 ms par image à 60 Hz).
2. Pour chaque commande, conserver séparément la date de réception de l’image caméra, la fin du traitement,
   l’instant monotone de l’appel à `set_gaze`, la date d’observation passée dans `now`, l’identifiant retourné et
   la position demandée. Pour une alternance synthétique, ces deux dernières dates peuvent coïncider. Récupérer
   régulièrement `adapter.samples` ; exporter chaque nouvelle entrée avec `dataclasses.asdict(sample)` et
   dédupliquer par `command_id` avant que l’historique borné à 300 entrées ne tourne. Chaque entrée contient
   `requested_at` (la date fournie dans `now`), `selected_at`, `sent_at`, `frame_number` et `frames_ahead`.
   Distinguer ainsi observation → envoi et appel → envoi. `sent_at` est pris après l’appel à
   l’envoi de connexion PyCozmo, **pas** à l’arrivée UDP ni à l’allumage de l’écran. `frames_ahead` estime les
   trames antérieures encore en tampon à cet instant ; `None` signifie absence de retour exploitable.
3. Effectuer 50 changements de position sans son, avec suivi lent puis inversions brusques. Mesurer sur la vidéo
   le premier déplacement visible de la cible et celui des yeux. Pour isoler l’adaptateur, faire aussi 50
   alternances gauche/droite commandées, espacées d’au moins 0,5 s, en changeant le repère PC à chaque commande.
   Distinguer le premier regard (avance initiale pouvant encore être de 7 images) du repos stabilisé après
   réduction de l’avance ; conserver les deux séries. Les commandes remplacées avant envoi n’ont pas d’entrée
   dans `samples` : compter ces remplacements, sans les traiter comme des envois instantanés.
4. Calculer médiane, 95e centile et maximum pour image caméra → commande, commande → sélection, commande →
   `sent_at`, puis mouvement de cible → yeux visibles. Estimer séparément la part après `sent_at` à l’aide du
   repère PC et de la vidéo ; ne pas assimiler l’envoi à l’affichage. Le critère REG-04 est **≤ 250 ms au 95e
   centile de cible → yeux**, sans son, avec incertitude et conditions de mesure indiquées. Un bon délai
   commande → envoi seul ne valide pas ce critère.
5. Répéter des demandes de regard avant, pendant et juste après au moins 10 phrases/sons connus : tester à la
   fois un clip contenant du son et `play_audio()` seul. Noter l’attente supplémentaire de démarrage, écouter
   chaque phrase entière et vérifier dans la capture de paquets qu’aucun `EndAnimation` ou annulation ne vient
   de l’adaptateur. Le clip garde ses images et chaque paquet audio ; les regards en attente sont remplacés
   pendant le son, puis seul le dernier revient après sa fin réellement jouée. Répéter avec gigue Wi-Fi et un
   retour `AnimationState` retardé, pour vérifier le repli conservateur.
6. Tester perte de cible, Arrêt, sommeil, image explicite et reconnexion : aucun ancien regard ne doit réapparaître
   après effacement, y compris si un résultat caméra antérieur arrive ensuite ou si un rendu était en cours.
   Interrompre aussi les observations sans appeler `clear()` : vérifier la reprise du fond après 0,5 s, au prochain
   tick puis après le tampon déjà envoyé. Répéter avec une commande qui expire pendant un son. Mesurer le coût du
   rendu et de l’encodage sur le PC cible, ainsi que la durée maximale d’un tick et l’attente au démarrage du son.
   Si le critère de latence ou la continuité sonore échoue, conserver le verdict **C**, limiter
   les cibles à ≤ 20 cm/s à 30 cm et documenter les résultats avant tout changement des constantes.

## Sources

- [Disney Research Makes Robotic Gaze Interaction Eerily Lifelike (IEEE
  Spectrum)](https://spectrum.ieee.org/disney-research-robotic-gaze).
- [In natural interaction with embodied robots, we prefer it when they follow our
  gaze](https://pmc.ncbi.nlm.nih.gov/articles/PMC6452241).
- [Realistic and Interactive Robot Gaze (Caltech)](https://resolver.caltech.edu/CaltechAUTHORS:20210216-102030617).
- PyCozmo : `procedural_face.py`, `anim_controller.py` ; [Cozmo
  Functions](https://pycozmo.readthedocs.io/en/latest/external/functions.html) (écran).
