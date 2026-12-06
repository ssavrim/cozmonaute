# Modèle du monde

*Modèle pur dans `cozmonaute/monde.py`, utilisé par le compagnon pour la recherche de cubes, les réactions spatiales et la relocalisation. La session transmet les dates de perte de repère et la distance parcourue. Les observations 3D alimentent les hypothèses internes de support ; elles ne sont pas un outil d’empilement. La validation physique reste nécessaire.*

## But

Savoir **ce que Cozmo sait vraiment** d'un objet, et le dire honnêtement. Si quelqu'un déplace un cube hors de la vue
de la caméra, Cozmo connaît seulement l'endroit où il l'a vu en dernier, et peut savoir qu'il a bougé depuis. La bonne
réponse à « où est mon cube ? » est alors : « Je l'ai vu ici il y a 2 min ; il a bougé depuis ; je dois le chercher. »

## Point de départ (code au 24 novembre 2026)

- `perception.Sighting` : position au sol (x, y) en mm dans le repère d'odométrie, orientations candidates, distance,
  cap, date ; pas de hauteur.
- `RobotSession.cube_seen` : un seul cube (le plus proche), oublié quand ce cube signale un mouvement par radio.
- `cube_moved_at` : date du dernier `ObjectMoved` par cube.
- La famille du marqueur vu est reliée au cube connecté par radio (`_target_cube_id`, par le type du cube).
- Bords de table : `cozmonaute/edges.py` et `pycozmo.edges` (`TableMemory`).

## Objets suivis

| Objet | Identité | Observations |
|-------|----------|--------------|
| Cube (3 au plus) | type du cube : famille du marqueur ↔ cube connecté | caméra (marqueur), radio (tapé, bougé, arrêté, axe) |
| Chargeur | marqueur du chargeur | caméra ; « sur le chargeur » par l'état du robot |
| Personne | étiquette du visage enregistré, ou « inconnu » | caméra ; pas de position durable en v1 (seulement « vue à ») |

## Ce que le modèle sait d'un objet

Pour chaque cube et le chargeur :

| Champ | Contenu |
|-------|---------|
| `etat` | `observe`, `connu`, `deplace`, `inconnu` (voir ci-dessous) |
| `position` | (x, y) en mm, et plus tard z ; `None` si jamais vu |
| `repere` | l'identifiant du repère d'odométrie où la position est exprimée, ou `chargeur` si elle est relative au chargeur |
| `repere_valide` | la position est-elle utilisable pour se déplacer maintenant |
| `incertitude_mm` | erreur estimée de la position (mesure + dérive) |
| `vu_a` | date de la dernière observation par la caméra |
| `bouge_a` | date du dernier signal de mouvement reçu après `vu_a` |
| `raison` | phrase courte qui explique l'état |

Les quatre états :

- **`observe`** : vu par la caméra dans les 3 dernières secondes (deux périodes de surveillance des cubes).
- **`connu`** : vu plus tôt, sans aucun indice de mouvement depuis ; sa position est la dernière connue, pas une
  certitude.
- **`deplace`** : vu plus tôt, puis il a bougé (signal radio), ou Cozmo a regardé l'endroit connu sans le voir. La
  dernière position reste enregistrée comme « dernier endroit vu », jamais comme position actuelle.
- **`inconnu`** : jamais vu depuis le démarrage, ou plus aucune information utilisable.

La confiance ne décroît pas avec le temps selon une loi supposée : elle change sur des **événements** (vu, bougé, absent
à l'endroit attendu, robot soulevé). L'âge de la dernière observation est toujours donné avec la position.

## Transitions

| Événement | Avant | Après |
|-----------|-------|-------|
| marqueur vu | tout état | `observe`, position et `vu_a` mis à jour |
| plus vu depuis 3 s | `observe` | `connu` |
| `ObjectMoved` pendant qu'il est vu | `observe` | `observe` (on le voit bouger) |
| `ObjectMoved` sans être vu | `connu` | `deplace` (« il a bougé depuis ») |
| `ObjectStoppedMoving`, si le robot l'envoie | `deplace` | `deplace`, `bouge_a` mis à jour |
| endroit connu bien dans le champ de la caméra (à plus de 8° de ses bords, entre 120 et 300 mm), marqueur absent pendant 4 surveillances espacées de moins de 30 s chacune, cube plus vu depuis au moins 10 s | `connu` | `deplace` (« pas là où je l'avais vu »), signalé une seule fois pour cet endroit |
| cube déconnecté par radio | `connu` | `connu`, avec la raison « je ne saurais pas s'il bouge » |
| robot soulevé, retourné, ou repère d’odométrie changé (`frame_lost(now)`) | tout état | `observe` devient `connu`, les autres états restent inchangés ; `repere_valide = faux`, relocalisation `perdu` |
| début de recherche du chargeur (`start_relocalisation()`) | relocalisation `perdu` | relocalisation `en cours`, positions toujours invalides |
| chargeur revu après une perte de repère (`charger(home, origin)`) | relocalisation `perdu` ou `en cours` | relocalisation `retrouvé`, positions relatives au chargeur revalidées dans le nouveau repère ; aucune nouvelle observation des cubes |
| cube vu ailleurs que lors d’une vue caméra depuis la dernière perte de repère, dans un repère valide commun (écart ≥ `SAME_PLACE_MM`) | cube déjà vu | `observe`, événement `deplacement` sous réserve du délai par cube |
| premier marqueur du cube vu | `inconnu` | `observe`, événement `apparition` sous réserve du délai par cube |
| axe supérieur radio valide différent du précédent, cube déjà vu | tout état connu | état inchangé, `retourne = vrai`, événement `retournement` sous réserve du délai par cube |

La détection des marqueurs clignote de loin et près des bords de l'image : le 27 novembre 2026, un cube vu quelques
secondes plus tôt était dit absent toutes les 12 s environ (« Je l'ai vu là à l'instant ; il n'y est plus »). D'où les
marges, le nombre de surveillances et le délai depuis la dernière observation (jamais « à l'instant » pour un cube
absent) ; un échec isolé loin des autres ne compte pas. Un cube revu puis de nouveau absent au même endroit (à moins de
50 mm) n'est pas signalé une deuxième fois ; il l'est de nouveau s'il est revu ailleurs ou s'il signale un mouvement.
Ces valeurs sont provisoires, à mesurer (distance et angle auxquels le marqueur est encore détecté de façon fiable).

## Repère et incertitude

- Une position est exprimée dans le repère d'odométrie où elle a été observée. Quand le robot est soulevé, retourné ou
  que le repère change, elle n'est plus utilisable pour se déplacer : elle reste vraie comme souvenir (« je l'ai vu près
  du chargeur »), pas comme destination.
- Quand le chargeur est connu dans le même repère, chaque position est aussi enregistrée **relativement au chargeur**.
  C'est elle qui survit à une perte de repère et à un redémarrage : elle redevient utilisable dès que le chargeur est
  revu (ou que le robot est sur son chargeur).
- `incertitude_mm` = erreur de la mesure de pose (selon la distance) + dérive de l'odométrie (proportionnelle à la
  distance parcourue par le robot depuis l'observation). Les deux coefficients sont à mesurer à l'étape 0 ; d'ici là,
  `UNCERTAINTY_MM + UNCERTAINTY_RATE × (distance de mesure + distance parcourue depuis la vue)`, soit
  10 mm + 5 % de chacune des deux distances, marqués comme provisoires.
- La session transmet le compteur cumulé de trajet en mm par `odometry(distance_mm)` avant les observations.
  Il s’agit de la longueur parcourue, y compris les retours en arrière, pas du déplacement net. Une baisse du compteur
  ouvre un nouveau segment sans diminuer la dérive déjà accumulée ; transmettre la remise à zéro avant les nouvelles
  distances. Une nouvelle vue remet à zéro la dérive de ce cube, pas celle des autres. Le temps seul ne la fait pas
  croître, et revoir le chargeur ne supprime pas l’erreur accumulée du souvenir.
- Après restauration depuis la mémoire persistante, les distances de mesure et de trajet depuis l’observation sont
  inconnues : `incertitude_mm` vaut `None`, même après revalidation par le chargeur, jusqu’à une nouvelle vue caméra.
- `frame_lost(now)` mémorise la date de perte ; les appels répétés pendant la recherche ne la réinitialisent pas.
  Chaque nouvelle perte ramène l’état à `perdu`, y compris pendant une recherche `en cours`.
  `relocalisation(now)` renvoie `etat` (`perdu`, `en cours`, `retrouvé`), `perdu_a` et `depuis_s` (âge depuis la perte,
  même après récupération). Sans perte, l’état initial est `retrouvé` et les dates valent `None` ; l’ancien appel
  `frame_lost()` reste accepté mais laisse l’âge inconnu (`None`). Le début de recherche ne fabrique pas cette date.
  Seule la vue du chargeur rétablit cet état ; une vue de cube ne suffit pas. Les souvenirs sans position relative au
  chargeur restent invalides même après récupération du repère.

## Requêtes

`where(objet)` renvoie une réponse structurée (`etat`, `position`, `repere_valide`, `depuis_s`, `raison`) et une phrase
en français construite uniquement à partir de ces champs :

| État | Phrase |
|------|--------|
| `observe` | « Il est devant moi, à 25 cm. » |
| `connu` | « Je l'ai vu là il y a 2 min ; rien ne dit qu'il a bougé. » |
| `deplace` | « Je l'ai vu là il y a 2 min ; il a bougé depuis ; je dois le chercher. » |
| `inconnu` | « Je ne l'ai pas vu. » |

Quand `repere_valide` est faux, la phrase ajoute « mais on m'a déplacé depuis ». Aucune phrase n'affirme une position
actuelle qui n'a pas été observée.

Le passage `connu → deplace` sans que Cozmo le voie produit l'événement `objet_deplace_hors_vue`, utilisé par les états
du personnage et la mémoire.

### Changements et état internes

`snapshot(now)` renvoie `cubes` (les trois identifiants `LIGHTCUBE1` à `LIGHTCUBE3`, chacun avec la réponse de
`where(name, now)` et son `repere`), `changements` et `relocalisation`. Les structures renvoyées sont détachées du
modèle. `changements` conserve les `CHANGE_HISTORY_SIZE` derniers événements (32), sans les consommer à la lecture.
La session peut reconnaître un événement par son cube et sa date `a`.

Chaque événement contient `cube`, `numero`, `type`, `a`, les faits utiles et une `phrase` construite à partir de ces
champs. `CHANGE_COOLDOWN` (10 s, provisoire) limite tous les types ensemble, séparément pour chaque cube. Un événement
supprimé ne retarde pas la mise à jour des faits et n’est pas rejoué ensuite.

| Type | Faits supplémentaires | Phrase |
|------|-----------------------|--------|
| `apparition` | `position`, `repere` observés | « Tiens, je vois le cube 1. » |
| `disparition` | `derniere_position`, `repere` ; aucune position nouvelle | « Tiens, le cube 2 n’est plus là où je l’avais vu. » |
| `deplacement` | `avant`, `position`, `repere` commun valide | « Tiens, je vois le cube 1 ailleurs qu’au dernier endroit vu. » |
| `mouvement` | signal radio hors de vue, aucune position nouvelle | « Le cube 1 a bougé depuis que je l’ai vu. » |
| `retournement` | `face_avant`, `face_haut` issues de la radio | « Le cube 1 a été retourné. » |

Une absence utilise les mêmes marges et séries de surveillances que la transition existante. Après une perte de repère,
la position revalidée par le chargeur reste une estimation du souvenir : elle ne permet de conclure ni à un déplacement
ni à une disparition. Il faut d’abord une nouvelle vue caméra dans le repère courant ; elle seule fournit la référence
des comparaisons suivantes et la `derniere_position` d’une disparition. Deux positions de repères différents ou
invalides ne permettent pas de conclure à un déplacement. Un changement radio d’axe inconnu, identique,
ou concernant un cube jamais vu ne produit pas d’événement ; aucun seuil supplémentaire de repos n’est supposé. Les
mouvements radio faits par Cozmo ne produisent pas de surprise. Les événements restent des faits disponibles pour la
session, sans déclencher d’action ni d’entrée-sortie dans ce modèle pur.

## Usage par le compagnon

- `look_for_cube` commence par regarder vers le dernier endroit vu quand le repère est valide, puis tourne comme
  aujourd'hui.
- Les booléens `cube_seen` et `cube_recently_seen` restent compatibles avec les décisions existantes.
  `Observation.world_change` transmet la phrase factuelle du changement au cerveau ; la réaction `notice` conserve
  cette phrase comme raison. Les changements de plus de `WORLD_NOTICE_MAX_AGE = 60 s` (provisoire) sont
  écartés ; ceux reçus pendant le sommeil ou compagnon arrêté sont consommés sans annonce au réveil. Une seule
  phrase récente par cube reste en attente, avec `NOTICE_COOLDOWN = 30 s` entre deux réactions. Le mouvement radio déjà traité par E4 ne produit pas un second avis qui masquerait
  `cube`, `cube_again` ou la recherche du cube emporté. La première apparition passe par la découverte mémorisée du cube. Un retournement ne
  déclenche pas de réaction sans seuil validé ; repos et face restent des faits radio affichables.
- Les vues caméra, les arrêts et faces radio, les pertes de repère et le chargeur alimentent le modèle en session.
  Le chemin parcouru cumulé alimente son incertitude **provisoire**, sans ajouter le déplacement subi dans les bras.
- `status.monde` expose directement `world.snapshot(now)` : cubes, changements bornés et relocalisation. Le champ
  historique `world` reste disponible pour les clients existants.
- Une perte de repère invalide aussi l’ancienne position de chargeur de la session. Après la repose, le compagnon
  cherche visuellement son chargeur quand les roues sont autorisées et la rotation sûre. Cette recherche réutilise
  les observations du retour au chargeur, mais s’arrête quand le chargeur est confirmé, sans approche ni accostage.
  Les souvenirs relatifs sont alors revalidés, sans être présentés comme de nouvelles vues caméra. En cas d’échec,
  l’état reste `perdu`. Les tentatives par déplacement sont bornées à quatre, avec des délais croissants
  de 90, 150, 240 puis 360 secondes, dans la fenêtre `FRAME_LOST_TIMEOUT = 120 s` (provisoire). Aucun échec de recherche ne recrée une perte de repère. Nuit, somnolence,
  agitation ou besoin de repos bas interdisent ces recherches ; les interactions passent avant. Après épuisement,
  il reprend sa vie au repos (attention, réactions et exploration locale autorisée) en indiquant honnêtement qu’il
  ne sait plus où il est. Après cette fenêtre, la perte de repère ne modifie plus les choix du cerveau ; les anciennes
  positions restent invalides jusqu’à confirmation visuelle du chargeur. Un nouveau déplacement réarme le budget.

Voir [cubes et jeux en session](cubes-jeux-session.md) pour les commandes et les seuils.

## Relation « sur » (étape 5)

Prérequis : une position 3D des cubes. Deux marqueurs superposés dans l'image ne suffisent pas.

1. Garder la hauteur du marqueur issue de l'estimation de pose (aujourd'hui seul le sol est conservé), et mesurer son
   erreur selon la distance.
2. Hypothèse de pile quand deux cubes ont un écart horizontal sous une tolérance et un écart vertical proche d'une
   hauteur de cube (44 mm), tolérances mesurées.
3. Contre-exemples à rejeter : cubes alignés dans l'image mais à des distances différentes ; cube tenu à la main
   au-dessus d'un autre ; cubes côte à côte ; cube posé sur un autre objet.
4. Indice radio : le cube du dessus est immobile et son axe vertical est normal.

## Hors périmètre v1

Carte de l'espace libre (les bords restent dans `edges`), objets autres que cubes et chargeur, position des personnes.

## Tests hors robot

Traces de signaux et d'observations rejouées : chaque ligne du tableau des transitions ; aucune phrase n'affirme une
position non observée ; positions relatives au chargeur revalidées après perte de repère ; redémarrage sans chargeur
connu → positions non restaurées comme destinations.

### Raccordement 3D en session

`seen_3d(positions, now)` reçoit des centres `CubePosition` dans un repère commun immobile ;
`snapshot(now).piles` donne les supports récents selon `piles.on_top_of`. Chaque relation est une hypothèse,
avec confiance et phrase « Le cube 2 est sur le cube 1 ». L’événement `pile` a son propre délai par cube pour
ne pas être masqué par l’apparition des cubes du même regard. Les observations 3D sont invalidées après mouvement
radio ou perte du repère, sans restauration comme des observations après redémarrage.
Les positions caméra servent aussi au suivi protégé des cibles ; détails dans [corps-session.md](corps-session.md).
