# Modèle du monde

*Spécification. L'étape 1 (cubes seulement) est dans `cozmonaute/monde.py` et dans le panneau « Ce que Cozmo
ressent », sans les champs `cube_etat` du compagnon. Étapes 1 (cubes seulement) et 2 de la [feuille de route](../ROADMAP-REALISME.md) ; la
relation « sur » relève de l'étape 5.*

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
| endroit connu dans le champ de la caméra, à moins de 400 mm, marqueur absent pendant 2 surveillances | `connu` | `deplace` (« pas là où je l'avais vu ») |
| cube déconnecté par radio | `connu` | `connu`, avec la raison « je ne saurais pas s'il bouge » |
| robot soulevé, retourné, ou repère d'odométrie changé | tout état | même état, `repere_valide = faux` |
| chargeur revu après une perte de repère | `repere_valide = faux` | positions relatives au chargeur revalidées dans le nouveau repère |

## Repère et incertitude

- Une position est exprimée dans le repère d'odométrie où elle a été observée. Quand le robot est soulevé, retourné ou
  que le repère change, elle n'est plus utilisable pour se déplacer : elle reste vraie comme souvenir (« je l'ai vu près
  du chargeur »), pas comme destination.
- Quand le chargeur est connu dans le même repère, chaque position est aussi enregistrée **relativement au chargeur**.
  C'est elle qui survit à une perte de repère et à un redémarrage : elle redevient utilisable dès que le chargeur est
  revu (ou que le robot est sur son chargeur).
- `incertitude_mm` = erreur de la mesure de pose (selon la distance) + dérive de l'odométrie (proportionnelle à la
  distance parcourue par le robot depuis l'observation). Les deux coefficients sont à mesurer à l'étape 0 ; d'ici là,
  10 mm + 5 % de la distance, marqués comme provisoires.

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

## Usage par le compagnon

- `look_for_cube` commence par regarder vers le dernier endroit vu quand le repère est valide, puis tourne comme
  aujourd'hui.
- `Observation` reçoit l'état du cube cible (`cube_etat`, `cube_depuis_s`) à la place des booléens actuels
  (`cube_seen`, `cube_recently_seen`), qui en sont dérivés pour garder les décisions existantes.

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
