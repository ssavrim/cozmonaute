# Mémoire

*Spécification. Étapes 1 (minimale), 3 et 9 de la [feuille de route](../ROADMAP-REALISME.md). Implémenté :
`cozmonaute/memoire.py` (tables, oubli, effacement), les événements écrits par la session, et le serveur MCP
`cozmonaute/memoire_mcp.py`, avec un outil `memory_robots` en plus pour choisir le robot. L'onglet
« Mémoire » des Réglages montre les derniers souvenirs, le nom et le journal de vie, règle le partage des noms et
efface. La naissance, les retrouvailles et le nom (section « Vie ») sont dans le code, à valider sur le robot. Reste à
faire : validation sur le robot et propositions externes acceptées explicitement. Les épisodes, le rappel,
les réflexions locales et la rencontre exploratoire sont raccordés à la session ; leurs commandes et vues sont
décrites ci-dessous.
Depuis le 28 novembre 2026, stade, anniversaires, rythme local, vacances, besoins et tempérament sont câblés dans
la session ; schéma 3, avec migration sur place des mémoires de versions 1 et 2.*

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
| `type` | liste fermée : `objet_deplace_hors_vue`, `cube_retrouve`, `cube_perdu`, `jeu_fini`, `jeu_solo`, `visage_vu`, `souleve`, `retourne`, `retour_chargeur`, `etat_change`, … |
| `sujet` | objet (`cube:2`, `chargeur`) ou personne (étiquette de visage), ou vide |
| `donnees` | JSON borné (4 Kio), propre à chaque type |
| `source` | `robot`, `interface` |
| `importance` | 0 à 1, fixée par type |

Une partie de cube en solo est un événement `jeu_solo` : elle satisfait le besoin de jeu sans compter pour
la croissance. `jeu_fini` compte les parties partagées (personne présente ou Feu vert avec l’interface).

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
La colonne facultative `donnees` garde l’état JSON complet des besoins (historiques, budgets, félicitations), borné à
256 Kio, dans la ligne `besoins`. `save_states` remplace toute la table : la session lui transmet humeurs et besoins
ensemble, avec leurs détails, en une seule transaction.

### `vie`

Une ligne : date de naissance, nom donné à Cozmo, stade actuel et date d'entrée, mode vacances (depuis quand), heure de
coucher, et `vacances_cumul_s REAL NOT NULL DEFAULT 0` (durée des vacances terminées).
`activite_vacances_cumul_s` conserve le compteur à la dernière activité pour calculer l’absence hors vacances ;
`oubli_avant` conserve la limite ISO d’effacement (NULL initialement), même après un effacement complet.
`start_holidays()` et `stop_holidays()` persistent le départ et le résultat de `vie.end_holidays` ; le cumul sert au
calcul de l’âge et une référence du cumul accompagne chaque sauvegarde des besoins. `status()['vie']` expose âge,
stade, conditions du prochain stade, phase locale, vacances et prochain anniversaire. Rafraîchissement à l’ouverture,
toutes les 60 secondes et après une rencontre ou un jeu ; aucun retour vers un stade antérieur.

### `jalons` (journal de vie)

Date, type (`naissance`, `premier_visage`, `premier_cube`, `anniversaire`, `stade`, `competence`, `personne`), sujet,
texte court ; photo seulement si la personne l'a acceptée au moment de la prise (fichier local, chemin dans la ligne).

### `signes` et `gestes` (étape 6)

Pour chaque signe ou geste appris : nom, ce qu'il déclenche, personne qui l'a enregistré, et les **points** des mains, du
corps et des lèvres de chaque démonstration (jamais la vidéo). Effacés avec la personne.

### `competences` (étape 7 et suivantes)

Nom, nombre d'essais et de réussites, paramètres appris (JSON borné), date. Vide en v1.

Le schéma 3 migre les versions 1 et 2 en place, par transaction (`ALTER TABLE`), sans déplacer ni recréer le fichier et sans
perdre naissance, personnes, événements, états ou jalons. Avant cette migration, `quick_check` vérifie le fichier et
une copie `<numéro de série>.v1.sqlite` ou `.v2.sqlite` conserve la version initiale. Un échec de migration laisse le fichier original
en place et la mémoire fermée pour cette connexion, avec un message ; la connexion suivante réessaie.
Une version inconnue est mise de côté (renommée), puis la mémoire repart vide, avec un message dans l’interface.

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
| Avant une date | événements, faits et jalons créés avant cette date |

L'effacement supprime les lignes, l'index de recherche, puis compacte le fichier (`VACUUM`). Le serveur MCP voit le
résultat à sa lecture suivante.

Avant l’effacement, la session suspend les calculs de vie et invalide les calculs déjà en cours sous le verrou du
robot ; l’effacement attend le disque hors de ce verrou. Un effacement complet retire aussi la vie en mémoire vive.
Les jalons périodiques se calculent depuis `life()` et `milestones()` persistés : les anniversaires manqués
hors connexion sont rattrapés à leur date d’échéance, après la limite `oubli_avant`. Les observations restent limitées
aux deux dernières minutes. Les entrées antérieures à la limite d’effacement ne sont jamais reconstruites. Une trace interne des signatures effacées et de la date limite empêche leur réapparition après
une reconnexion ; elle ne contient pas le texte du souvenir. Humeurs et besoins sont sauvegardés ensemble à la
déconnexion. Les lectures et calculs périodiques de vie s’exécutent hors du verrou du robot.

## Lecture par MCP

Un serveur MCP séparé (`cozmonaute-memoire`, transport stdio), en lecture seule :

| Outil | Contenu |
|-------|---------|
| `memory_recent(limit=20, type=None)` | derniers événements (au plus 100) |
| `memory_search(query, since=None, limit=20)` | recherche plein texte (SQLite FTS5) sur les événements et les faits |
| `memory_facts(sujet)` | faits d'un sujet |
| `memory_episodes(limit=20)` | épisodes déduits des 100 derniers événements, sources et complétude explicites |
| `memory_reflections(limit=20)` | réflexions quotidiennes persistées, nature `interprétation`, avec sources |

Chaque résultat porte `source`, `nature`, une confiance (`confiance` pour les lignes historiques, `confidence`
pour les vues dérivées) et `date`. Les vues dérivées exposent aussi `sources` (identifiants des événements). Les étiquettes de personnes (sujets `personne:<étiquette>`) ne sont transmises que si le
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
  compagnon** tourne avec lui. Le réveil de la connexion attend la lecture de la mémoire, sans se rabattre sur un
  réveil ordinaire si elle est lente. Le compagnon est toujours voulu après connexion,
  sauf après Arrêt ; « Reprendre » autorise alors son premier éveil. Une déconnexion pendant la naissance l’interrompt
  directement, sans ajouter une animation de sommeil ni enregistrer une naissance inachevée.
  Un tirage uniforme choisit une de nos quatre histoires (19 à 21 s environ) :
  « Un œil réveille l'autre », « La petite étincelle », « Il découvre sa voix » ou « Le petit explorateur prudent ».
  Elles utilisent le visage procédural, la tête, le bras et des sons synthétisés, jamais les roues ni un clip
  d'origine. Le choix reste en RAM après Arrêt, soulèvement ou reconnexion du même robot ; une nouvelle tentative
  après redémarrage complet de l'application peut choisir une autre histoire. « Tout effacer » annule le choix et
  permet un nouveau tirage à la naissance suivante. Aucun réveil ordinaire ne refait ce tirage.
  Jouée jusqu'au bout, l'histoire écrit `vie.naissance_a`, un événement `naissance` dont `donnees.sequence` donne
  son identifiant (`yeux`, `etincelle`, `voix`, `explorateur`) et un jalon `naissance` ; interrompue, aucune naissance
  n’est écrite et elle se rejoue la fois suivante. Le schéma SQLite est en version 3 (migration des versions 1 et 2). Le premier visage vu ensuite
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


## Étape 9 : épisodes, rappel et réflexion

`Memoire.episodic()` calcule paresseusement les épisodes depuis les **100 derniers événements au plus**. Le cache
est lié au robot, à la génération d’effacement, aux identifiants et dates des preuves et au jour UTC. Une fenêtre
tronquée porte `complete: false` et une confiance réduite ; elle ne décrit jamais toute la vie du robot. Les événements
explicitement déduits ou interprétés sont exclus des entrées du calcul. Les épisodes restent des vues jetables,
sans nouvelle table. Les visites, jeux, séances d’apprentissage et sommeils suivent les preuves explicites ; aucun
sommeil n’est déduit du silence ou du chargeur.

Avant d’enregistrer la première observation d’une nouvelle visite, `RobotSession` appelle `recall_person` sur les
100 derniers événements de ce sujet et transmet le résultat dans `Observation.recall` (dictionnaire vide par défaut).
Le cerveau reste pur. Il propose le dernier jeu **gagné**, s’il est débloqué, sauf s’il a aussi été perdu dans la fenêtre
récente provisoire de sept jours. Une défaite récente empêche aussi la reprise de l’ancien champ `last_game`.
La dernière visite et les motifs du rappel sont affichés dans `brain.reason`. Calme bas, repos et sécurité gardent
leur priorité. Sans rappel, les décisions et tirages existants sont conservés. Une partie sans sujet ne se voit jamais
attribuer une personne par proximité ; les jeux de cube sans sujet restent donc anonymes pour ce rappel.

Une réflexion est persistée **une fois par jour UTC terminé et par sujet** : le premier calcul après minuit UTC
résume les preuves conservées de la veille (les jours antérieurs présents dans la fenêtre sont rattrapés).
La vue du jour courant reste transitoire (`transient: true`) et intègre les événements suivants ; elle n’est
jamais enregistrée au premier événement. Le sujet est une personne unique, ou `episodes`
pour les preuves anonymes. Les réflexions concernant plusieurs personnes sont séparées pour que leur effacement
reste exact. Le prédicat est `reflexion:AAAA-MM-JJ` ; la nature SQLite est `interpretation`, affichée
`interprétation`, la source est `cozmonaute`. Le fait compact ne contient ni prénom, ni prose, ni empreinte personnelle ;
il garde les identifiants de preuves, la date, la confiance et les compteurs. Le texte français est reconstruit uniquement
à partir de ces preuves conservées. Il n’entre jamais dans les observations ni dans le rappel du cerveau.

Le calcul est demandé par la lecture mémoire et par un thread dédié toutes les 60 secondes, hors du verrou du
robot et de la boucle de surveillance de sécurité. Chaque erreur de rafraîchissement est journalisée ; le thread
poursuit ses essais. Le statut renvoie uniquement un instantané déjà masqué et détaché des vues internes, sans
requête SQLite ni attente du verrou mémoire. Effacement, changement de robot et réglage du partage invalident
cet instantané ; un calcul engagé avant invalidation ne peut pas le republier.
Les faits de réflexion dont **une seule preuve disparaît** sont supprimés dans la transaction d’oubli ou
d’effacement ; ils peuvent ensuite être recalculés depuis les événements restants. Une génération d’effacement
empêche un calcul déjà engagé de réécrire des preuves supprimées. Les autres producteurs de vues dérivées conservent
le contrat `affected_view_facts` de `episodes.py`.

Les champs commençant par `_`, dont `_person_binding` (vérification interne pour `as_fact`), sont retirés récursivement
avant le statut, l’interface ou MCP, même avec consentement de partage. Les sujets personnels des épisodes et du rappel
restent internes ; toute vue publiée passe par `public_view`, avec masquage des noms dans les listes, valeurs et textes
imbriqués si le partage est désactivé. Les écrans historiques de gestion des personnes gardent leur fonction locale de
sélection pour l’effacement. Le MCP applique le même filtre aux lignes et à leur index de recherche en RAM.
Le masquage reconnaît les mots entiers avec des limites Unicode et les sujets `personne:X` comme des valeurs
structurées. Les champs du schéma (source, type, nature, libellé, dates et identifiants) restent inchangés :
le prénom « Rob » ne modifie donc pas la source `robot`.

## I5 : commandes de rencontre exploratoire

Le statut `rencontre` est indépendant de l’état du cerveau (notamment repos et compagnon désactivé).
Il ne contient ni secrets, ni données personnelles : activation, appairage, interface choisie,
code à comparer pendant l’appairage, état de rencontre, familiarité et erreur française. Aucun datagramme n’est envoyé
et aucune socket n’existe avant activation. Interface par défaut : `127.0.0.1`, jamais `0.0.0.0`. L’adresse et le port
du pair sont explicites ; pour le LAN, choisir une IPv4 privée distincte du réseau du robot. Les commandes de session :

| Commande | Données et effet |
|----------|-----------------|
| `rencontre_interface` | `interface`, éventuellement `port`, `peer_address`, `peer_port` ; sélection seule, sans ouvrir de socket |
| `rencontre_settings` | `enabled: true`, `interface`, `port`, `peer_address`, `peer_port` ; ouvre un endpoint unicast précis et lance un nouvel appairage |
| `rencontre_code` | affiche le code de comparaison, disponible après échange des engagements et révélations |
| `rencontre_pair` | `code` recopié après comparaison des deux écrans ; confirmation humaine obligatoire des deux côtés |
| `rencontre_seen` | action « Je vois l’autre Cozmo » ; lève le verrou d’Arrêt sur action humaine explicite après réappairage ; déclaration valable brièvement, aucune détection visuelle |
| `rencontre_settings` | `enabled: false` ; fermeture et destruction des états cryptographiques et intentions |

Les deux déclarations signées et leurs références doivent se croiser pour échanger les salutations. Un compteur de
rencontres mutuelles est enregistré sous un sujet local `robot_pair:<empreinte de l’endpoint>` et le prédicat
`rencontres`. Le compteur enregistré est relu et fusionné avant écriture, même après activation réseau hors connexion.
L’endpoint est un repère choisi par la personne, **pas une identité authentifiée persistante** : la
réutilisation de cette familiarité exige toujours un nouvel appairage humain. Le seuil de familiarité et les délais
restent provisoires. Les messages ne partagent que le pseudonyme de robot « Cozmo », son stade et une humeur neutre ;
aucun visage, prénom, épisode ou réflexion n’est transmis au pair. L’authentification ne chiffre pas le trafic LAN.

Le salut `robot_greeting` réutilise `rea:bonjour`, passe par les réactions existantes et `MotionGate`, et ne lance
aucune approche. Il peut être joué après activation de la rencontre même si le compagnon est désactivé ; repos,
activité en cours, télémétrie et protection commune peuvent le refuser. Arrêt ferme le transport et détruit
l’appairage ; les commandes réseau seules ne lèvent jamais son verrou moteur. Déconnexion, effacement total ou
par période interrompent aussi la rencontre. Un redémarrage réseau nécessite un nouvel appairage.

Tests : `test_memoire_riche_session.py`, `test_memoire_mcp.py` et `test_rencontre_session.py` ; les deux sessions sont
exercées avec des datagrammes simulés et sur loopback UDP (ignoré explicitement si la sandbox interdit UDP).
Les mesures sur deux robots, l’audit du protocole et toute reconnaissance visuelle restent ouverts.
