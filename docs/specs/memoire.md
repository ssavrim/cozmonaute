# Mémoire

*Spécification. Étapes 1 (minimale) et 3 de la [feuille de route](../ROADMAP-REALISME.md). Implémenté :
`cozmonaute/memoire.py` (tables, oubli, effacement), les événements écrits par la session, et le serveur MCP
`cozmonaute/memoire_mcp.py`, avec un outil `memory_robots` en plus pour choisir le robot. L'onglet
« Mémoire » des Réglages montre les derniers souvenirs, règle le partage des noms et efface. Reste à faire : les
déductions et les propositions de l'étape 9.*

## But

Que des expériences passées **changent le comportement** de Cozmo, y compris après un redémarrage, et qu'un assistant
puisse les **consulter** sans pouvoir les réécrire. Consulter ne suffit pas : la démonstration de l'étape 1 est une
décision du compagnon qui change grâce à un souvenir (voir [`boucle-continuite.md`](boucle-continuite.md)).

## Principes

- **Locale et par robot** : un fichier SQLite par robot, `~/.local/share/cozmo-console/memoire/<numéro de série>.sqlite`
  (numéro reçu à la connexion par PyCozmo, en hexadécimal), dans un dossier en permissions utilisateur seules (0700) qui
  protège aussi les fichiers annexes de SQLite, et en permissions 0600. Les dates sont en UTC, ISO 8601 à largeur fixe
  (l'ordre du texte est l'ordre du temps). Changer de robot change de mémoire ; un robot sans fichier vit sa naissance. Rien ne quitte la machine, sauf
  ce qu'un assistant lit par
  MCP.
- **Un seul écrivain** : Cozmonaute. Le serveur MCP ouvre le fichier en lecture seule et ne se connecte jamais au robot.
- **Provenance** : chaque fait garde sa source, sa date, sa confiance et sa **nature** : observation du robot, déduction
  de Cozmonaute, ou interprétation proposée par une personne ou un assistant.
- **Une interprétation n'est jamais relue comme une observation.**

## Tables

### `evenements` (ce qui s'est passé)

| Colonne | Contenu |
|---------|---------|
| `id` | entier |
| `a` | date UTC (ISO 8601) |
| `type` | liste fermée : `objet_deplace_hors_vue`, `cube_retrouve`, `cube_perdu`, `jeu_fini`, `visage_vu`, `souleve`, `retourne`, `retour_chargeur`, `etat_change`, … |
| `sujet` | objet (`cube:2`, `chargeur`) ou personne (étiquette de visage), ou vide |
| `donnees` | JSON borné (4 Kio), propre à chaque type |
| `source` | `robot`, `interface` |
| `importance` | 0 à 1, fixée par type |

### `faits` (ce que Cozmo croit)

| Colonne | Contenu |
|---------|---------|
| `id`, `sujet`, `predicat`, `valeur` | ex. `cube:2`, `dernier_endroit`, `{"x":…, "y":…, "repere":"chargeur"}` |
| `nature` | `observation`, `deduction`, `interpretation` |
| `source` | `robot`, `cozmonaute`, `personne`, `assistant` |
| `confiance` | 0 à 1 |
| `cree_a`, `confirme_a` | dates |
| `preuves` | identifiants d'événements |
| `expire_a` | date, ou vide |

### `etats`

Humeurs (valeur, âge), traits du tempérament, niveaux des besoins, avec leur date d'enregistrement
([`etats-personnage.md`](etats-personnage.md)).

### `vie`

Une ligne : date de naissance, nom donné à Cozmo, stade actuel et date d'entrée, mode vacances (depuis quand), heure de
coucher.

### `jalons` (journal de vie)

Date, type (`naissance`, `premier_visage`, `premier_cube`, `anniversaire`, `stade`, `competence`, `personne`), sujet,
texte court ; photo seulement si la personne l'a acceptée au moment de la prise (fichier local, chemin dans la ligne).

### `signes` et `gestes` (étape 6)

Pour chaque signe ou geste appris : nom, ce qu'il déclenche, personne qui l'a enregistré, et les **points** des mains, du
corps et des lèvres de chaque démonstration (jamais la vidéo). Effacés avec la personne.

### `competences` (étape 7 et suivantes)

Nom, nombre d'essais et de réussites, paramètres appris (JSON borné), date. Vide en v1.

Le schéma porte un numéro de version ; une version inconnue ou un fichier invalide est mis de côté (renommé) et la
mémoire repart vide, avec un message dans l'interface.

## Articulation avec l'existant

| Existant | Rôle conservé | Lien avec la mémoire |
|----------|---------------|----------------------|
| Journal d'événements (40 entrées, en mémoire vive) | diagnostic de la session | la mémoire reçoit une **sélection** d'événements (liste fermée ci-dessus), pas une copie du journal |
| Visages (`faces/`, OpenCV LBPH) | seul stockage des images et du modèle | la mémoire ne garde que l'étiquette ; supprimer un visage supprime aussi ses lignes de mémoire |
| Progression des jeux (`progress.json`) | niveau et scores | la fin d'un jeu est un événement ; la progression reste la référence des scores |

## Écriture

- Cozmonaute écrit des **observations** (ce que le robot a perçu) et des **déductions** (ex. « le cube 2 est souvent
  déplacé quand je dors », avec ses preuves).
- En v1, ni une personne ni un assistant n'écrit dans la mémoire.
- À l'étape 9, un assistant pourra **proposer** une interprétation : elle va dans une table `propositions`, s'affiche
  dans l'interface, et n'entre dans `faits` (nature `interpretation`, source `assistant`) qu'après acceptation
  explicite. Elle n'influence jamais une décision de sécurité.

## Oubli

- Événements : gardés 30 jours ; ceux d'importance ≥ 0,7, un an ; au plus 50 000 lignes (les moins importants et les
  plus anciens partent d'abord).
- Faits : un fait qui expire sans avoir été confirmé est supprimé ; une déduction perd ses preuves expirées et disparaît
  quand il ne lui en reste plus.
- Durées et limites réglables ; l'oubli tourne au démarrage puis une fois par jour.

## Effacement

Depuis l'interface (Réglages), avec confirmation :

| Portée | Effet |
|--------|-------|
| Tout | toutes les tables vidées, y compris les états, la vie et les jalons : la prochaine connexion rejoue la naissance |
| Une personne | événements et faits de ce sujet ; le visage enregistré est supprimé ou gardé selon le choix affiché |
| Avant une date | événements et faits créés avant cette date |

L'effacement supprime les lignes, l'index de recherche, puis compacte le fichier (`VACUUM`). Le serveur MCP voit le
résultat à sa lecture suivante.

## Lecture par MCP

Un serveur MCP séparé (`cozmonaute-memoire`, transport stdio), en lecture seule :

| Outil | Contenu |
|-------|---------|
| `memory_recent(limit=20, type=None)` | derniers événements (au plus 100) |
| `memory_search(query, since=None, limit=20)` | recherche plein texte (SQLite FTS5) sur les événements et les faits |
| `memory_facts(sujet)` | faits d'un sujet |

Chaque résultat porte `source`, `nature`, `confiance` et date. Les étiquettes de personnes (sujets `personne:<étiquette>`) ne sont transmises que si le
réglage « Partager les noms avec l'assistant » est activé (désactivé par défaut, fichier `partage.json` du dossier de la
mémoire) ; sinon elles sont remplacées par `personne:1`, `personne:2`, stables tant que le serveur tourne, et un nom
masqué ne peut être ni cherché ni demandé. La recherche utilise un index FTS5 construit en mémoire vive à chaque appel :
rien n'en reste sur le disque après un effacement.

## Usage par le compagnon

Des lectures courtes et synchrones, faites par `RobotSession` et passées à `brain.py` dans `Observation` : par exemple
le dernier endroit vu d'un cube (relatif au chargeur), le nombre de `objet_deplace_hors_vue` sur 7 jours, les échecs
récents. `brain.py` ne lit pas la base.

## Tests hors robot

Création, migration et fichier invalide ; permissions 0600 ; oubli ; chaque portée d'effacement (aucune trace restante,
index compris) ; lecture seule du serveur MCP (toute écriture refusée) ; masquage des noms ; une interprétation n'est
jamais renvoyée comme observation ; décision du compagnon qui change avec la mémoire (voir `boucle-continuite.md`).
