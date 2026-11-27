# Mémoire

*Spécification. Étapes 1 (minimale) et 3 de la [feuille de route](../ROADMAP-REALISME.md). Implémenté :
`cozmonaute/memoire.py` (tables, oubli, effacement), les événements écrits par la session, et le serveur MCP
`cozmonaute/memoire_mcp.py`, avec un outil `memory_robots` en plus pour choisir le robot. L'onglet
« Mémoire » des Réglages montre les derniers souvenirs, le nom et le journal de vie, règle le partage des noms et
efface. La naissance, les retrouvailles et le nom (section « Vie ») sont dans le code, à valider sur le robot. Reste à
faire : stade, vacances et heure de coucher de la table `vie`, les déductions et les propositions de l'étape 9.*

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

Personnes (B1, B6) : quand une personne est reconnue pour la première fois d'une visite, la session lit le nombre de
ses `visage_vu` (avant d'écrire celui de cette visite) et sa dernière partie (`jeu_fini` de ce sujet), puis les garde
jusqu'à la fin de la visite. Une partie de Feu vert terminée prend pour sujet la personne reconnue pendant la visite
(au début ou à la fin de la partie) quand elle est seule, et note `personnes_reconnues` (leur nombre) quand il y en a :
jamais de prénom dans `donnees`. Effacer une personne efface donc aussi ses parties. Un visage inconnu ne laisse que
le `visage_vu` sans sujet de la visite.

Chargeur (J3) : un `retour_chargeur` réussi garde dans `donnees` ce qui l'a précédé, pour mesurer ce que « chargé » veut
dire sur ce robot : `charge_precedente_s` (durée du séjour sur le chargeur avant la dernière descente),
`charge_terminee` (le robot a chargé puis cessé de charger pendant ce séjour), `charge_longue` (séjour allongé après un
retour rapide), `hors_chargeur_s`, `tension_10s_v` et `tension_60s_v` (tension filtrée après la descente),
`batterie_faible` (retour décidé pour batterie faible) et `tension_retour_v`.

## Vie : naissance, retrouvailles, nom

Cas A1, A3 et I3 ; exigences VIE-01, VIE-02, VIE-10, MEM-07, IHM-03. Code : `RobotSession` (`robot.py`) lit la
mémoire à son ouverture, `brain.py` reçoit dans `Observation` `first_face`, `reunion_days` et `reunion_known`.

- **Naissance** : un robot dont la table `vie` n'a pas de date de naissance naît la première fois que le **mode
  compagnon** tourne avec lui. Le réveil de la connexion attend la lecture de la mémoire (3 s au plus) : si le mode
  compagnon est voulu, il joue la naissance ; sinon le réveil ordinaire, et la naissance se joue quand on active le
  mode compagnon. Un tirage uniforme choisit une de nos quatre histoires (19 à 21 s environ) :
  « Un œil réveille l'autre », « La petite étincelle », « Il découvre sa voix » ou « Le petit explorateur prudent ».
  Elles utilisent le visage procédural, la tête, le bras et des sons synthétisés, jamais les roues ni un clip
  d'origine. Le choix reste en RAM après Arrêt, soulèvement ou reconnexion du même robot ; une nouvelle tentative
  après redémarrage complet de l'application peut choisir une autre histoire. « Tout effacer » annule le choix et
  permet un nouveau tirage à la naissance suivante. Aucun réveil ordinaire ne refait ce tirage.
  Jouée jusqu'au bout, l'histoire écrit `vie.naissance_a`, un événement `naissance` dont `donnees.sequence` donne
  son identifiant (`yeux`, `etincelle`, `voix`, `explorateur`) et un jalon `naissance` ; interrompue, aucune naissance
  n'est écrite et elle se rejoue la fois suivante. Le schéma SQLite reste en version 1. Le premier visage vu ensuite
  déclenche `first_face` (sursaut puis regard curieux,
  `rea:sursaut`) et le jalon `premier_visage` ; tant que ce jalon manque, le prochain visage le déclenche.
- **Retrouvailles** : à l'ouverture, `Memoire.last_activity` est la date la plus récente écrite dans la mémoire
  (événements, états, jalons), lue avant toute écriture de la connexion et avant l'oubli. Si elle date de plus de
  **2 jours** (`RobotSession.REUNION_AFTER`), le premier réveil est lent (`rea:reveil_lent`), puis le premier visage
  rencontré reçoit une joie marquée (`reunion`, `rea:joie`), plus forte pour une personne reconnue que la mémoire
  connaissait déjà (`reunion_known`, `rea:joie_forte`, avec son prénom). Un visage inconnu laisse 1,5 s à la
  reconnaissance. Ensuite : humeur `retrouvailles` (envie de jouer +0,5, sociabilité +0,3), événement
  `retrouvailles` (jours, reconnu ou non), invitation à jouer à la rencontre suivante, jeu immédiat si un cube est en
  vue. Aucune réaction triste ni reproche.
- **Nom** : `vie.nom`, 24 caractères au plus, donné depuis la carte « Cozmo vient de naître » (affichée 7 jours
  après la naissance tant qu'il n'a pas de nom ou qu'aucun visage n'est enregistré) ou Réglages › Mémoire ;
  l'interface l'emploie à la place de « Cozmo ». Enregistrer un visage note `personne_connue` et le jalon `personne`.
- **Renaître** : « Tout effacer » vide aussi `vie` et `jalons` ; la naissance se rejoue à la **connexion suivante**,
  pas au milieu de celle en cours.

Écarts assumés : la naissance attend le mode compagnon (le cas A1 dit « première connexion ») pour ne pas se jouer
pendant un pilotage ; aucun changement de schéma (la date de dernière connexion se déduit des écritures, à 60 s près
puisque les humeurs sont enregistrées chaque minute) ; l'invitation à nommer apparaît dès la naissance, sans attendre
le premier visage ; ces séquences restent les nôtres même quand un catalogue d'origine est choisi.

## Tests hors robot

Création, migration et fichier invalide ; permissions 0600 ; oubli ; chaque portée d'effacement (aucune trace restante,
index compris) ; lecture seule du serveur MCP (toute écriture refusée) ; masquage des noms ; une interprétation n'est
jamais renvoyée comme observation ; décision du compagnon qui change avec la mémoire (voir `boucle-continuite.md`).
