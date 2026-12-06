# Cozmonaute

*Compagnon pour Cozmo.* Une appli locale, dans le navigateur, pour jouer avec le
petit robot Cozmo depuis un ordinateur relié à son Wi-Fi : le piloter, le laisser
vivre en mode compagnon, jouer avec ses cubes et créer des séquences.

*A local, browser-based companion app for the Cozmo robot (French UI), built on
[PyCozmo](https://github.com/ssavrim/pycozmo).*

> Projet non officiel, non affilié à Anki ni à Digital Dream Labs.
> « Cozmo » est une marque de son propriétaire. Aucun fichier de l'application
> d'origine n'est inclus dans ce dépôt.

![Cozmonaute : l'espace Compagnon, thème clair](assets/screenshots/compagnon-clair.png)

<p align="center">
  <img src="assets/screenshots/mobile-clair.png" width="260" alt="Accueil sur téléphone, thème clair">
  &nbsp;&nbsp;
  <img src="assets/screenshots/mobile-sombre.png" width="260" alt="Pilotage sur téléphone, thème sombre">
</p>

| Studio, thème sombre | Jeux et jeu Feu vert |
|---|---|
| ![Studio : demande et proposition](assets/screenshots/studio-sombre.png) | ![Jeux : connexion et choix du jeu](assets/screenshots/cubes-clair.png) |

## Ce que fait l’appli

- **Sa voix, ses mots** : dans Compagnon → Son journal, active ou coupe les vocalisations
  émotionnelles ; consulte son palier de parole, ses mots disponibles, leur date
  de première mémorisation et sa dernière parole ou vocalise. Une date absente
  reste indiquée comme non renseignée. Son vocabulaire ne prouve pas une
  compréhension du langage.
- **Studio sur demande** : dans **Demander**, décris une idée ou touche un exemple,
  puis « Proposer les étapes » prépare un plan lisible sans commander Cozmo.
  Vérifie les actions et les limites, puis touche « Lancer » ou « Enregistrer dans
  mes créations ». « Changer ma demande » permet de recommencer. Arrêt reste
  prioritaire ; aucune image caméra ne part à l’assistant. Sans moteur disponible,
  une phrase le signale ; Expressions et Créations restent accessibles.
- **Expressions et sons** : dans **Expressions**, recherche une animation ou un
  son, touche un favori pour le jouer ou « Tout voir » pour parcourir le catalogue.
  Les favoris se limitent aux ressources présentes, avec les expressions incluses
  en repli. La parole se demande dans une séquence ; le volume est dans Réglages → Voix.
- **Créations de l’assistant** : conserve une proposition pour la rejouer,
  l’exporter en `.json` ou la supprimer après confirmation dans la liste. Importe
  un fichier `.json` sans déclencher de lecture. Les anciennes animations composées
  manuellement restent sur disque, hors de cette liste.

- **Mains et signes** : dans Compagnon → Lui apprendre, consulte la disponibilité des modèles,
  le geste vu et le dernier signe.
  Installation locale : `uv run python scripts/modeles_mains.py`.
  Apprends un geste ou un signe personnel avec un prénom,
  un consentement explicite et 3 à 5 démonstrations avec compte à rebours.
  Les signes demandent une autovérification supplémentaire. Choisis une action
  ou « juste le reconnaître », puis efface ou réapprends chaque modèle depuis
  la liste. Une reconnaissance incertaine demande « Tu as signé JOUER ? »
  avec Oui / Non. Ce vocabulaire personnel
  ne traduit pas la LSF. Aucun geste ni signe ne lève le verrou Arrêt.
- **Couleurs** : donne un nom libre à une couleur, consens à sa mémorisation
  puis montre l’objet à la caméra couleur. Le vocabulaire appris est effaçable
  pour chaque personne. Chaque ligne affiche le prénom associé.

- **Accueil** : les yeux de Cozmo, son état en une phrase et l'action utile du
  moment (connecter, le réveiller, reprendre après Arrêt, retour au chargeur…).
- **Compagnon** : toujours actif après connexion et réveil, sans bouton d’activation
  ni case de déplacement. Jeux, Studio, apprentissages, enregistrement et diagnostics
  le mettent en pause ; il reprend seul ensuite, après deux secondes de calme en
  pilotage manuel. **Arrêt** le suspend jusqu’à **Reprendre**, dans la carte d’accueil,
  y compris après reconnexion automatique. Cozmo réagit quand on le touche, le soulève ou le retourne,
  détecte et reconnaît les visages, explore autour du chargeur et y retourne
  seul quand sa batterie baisse. Sur le chargeur, il en descend une fois chargé,
  ou quand on l'appelle (une tape, un cube manipulé) : tout de suite s'il a
  chargé puis cessé de charger pendant ce séjour, sinon après au moins 2 minutes
  sur le chargeur (il dit alors qu'il doit encore charger) ; poser le chargeur
  au sol, la protection de bord étant brièvement suspendue pendant la descente bornée.
  Avant toute manœuvre du chargeur, la protection doit être acquittée et une télémétrie
  récente doit confirmer sa posture. La caméra reste allumée éveillé et s’éteint au sommeil,
  sauf désactivation explicite. Désactiver caméra, détection, suivi ou recherche suspend
  la reprise automatique jusqu’à réactivation de chaque commande ou nouvelle connexion
  explicite. Après Arrêt, les désactivations et effacements restent disponibles sans
  relancer les moteurs.
  Le [protocole supervisé](docs/protocoles/compagnon-chargeur-supervise.md) reste à exécuter sur robot. Il juge sa
  batterie sur une tension filtrée (médiane de quelques secondes), ignore la
  baisse due aux roues juste après la descente et, s'il doit revenir pour
  batterie faible peu après être descendu, charge plus longtemps la fois
  suivante (« Ma batterie est encore faible : je recharge »). Le journal note la
  durée de chaque charge et la tension 10 s et 60 s après la descente. Il
  retient où il a vu chaque cube (relativement au chargeur, même après un
  redémarrage), remarque qu'on le lui déplace hors de sa vue, le cherche
  d'abord là où il l'a vu et, la fois suivante, proteste et le surveille de plus
  près, sans jamais affirmer une position qu’il n’a pas vue.
- **Regard et appels** : dans Explorer, « Il regarde » indique la cible
  (visage, mouvement ou cube) et si les yeux, la tête ou le corps suivent ;
  depuis l’accueil de Compagnon, active explicitement le micro pour dire son nom actuel
  (accents et casse ignorés), « viens » ou « on joue ? » en mode compagnon.
  L’écoute privilégie la reconnaissance locale lorsqu’elle est disponible. Selon
  le navigateur, la transcription peut être envoyée à un service externe.
  Elle s’arrête après une phrase ou à la demande. Les appels ne commandent aucune approche en roulant.
  Une félicitation ou un jeu partagé peut encourager un cadeau spontané :
  lumières, son et danse sur place, sans pousser de cube.
- **Vie et besoins** : Compagnon montre trois anneaux (Repos, Jeu, Soins), une
  phrase d’humeur et les actions Féliciter et Je l’ai nettoyé. Son journal rassemble
  âge, stade, naissance, rythme, jalons, mots et compétences en mots simples.
  Lui apprendre ouvre les parcours visage, geste, signe et couleur, avec leurs
  consentements.
- **Mémoire et réflexion** : Son journal présente ce qu’on a fait ensemble,
  les dates, les résultats des jeux et les ressentis déduits. Les interprétations
  restent séparées des observations ; la journée UTC en cours reste provisoire.
  L’activité récente affiche les huit derniers messages distincts.
  Réglages → Mémoire et vie privée conserve le nom, les vacances, le partage
  volontaire des noms et l’effacement par personne, période ou en totalité.
- **Rencontrer un autre Cozmo** : Réglages › Rencontre propose un essai
  exploratoire désactivé par défaut. Choisis l’adresse IPv4 précise de
  l’interface locale, le pair et les ports, puis active l’appairage. Compare
  le code sur les deux écrans, recopie-le et confirme des deux côtés. Après
  appairage, « Je vois l’autre Cozmo » déclare brièvement la présence de chaque
  robot ; ce n’est pas une détection visuelle. Le salut reste sur place et
  soumis aux protections. Arrêt ou déconnexion ferme la rencontre et impose
  un nouvel appairage. Les essais sur deux robots restent à faire.
- **Naissance et retrouvailles** : à la première connexion avec
  un robot (mémoire neuve), Cozmo naît au lieu de se réveiller :
  une histoire est tirée au hasard parmi quatre : un œil réveille l'autre,
  une petite étincelle devient ses yeux, il découvre sa voix, ou il explore
  prudemment son corps. Chacune a ses expressions, ses gestes de tête et de bras
  et ses sons, sans jamais rouler. Arrêt, un soulèvement ou une déconnexion
  l'interrompent ; il rejoue la même histoire tant que l'application reste ouverte. Le
  premier visage qu'il voit le fait sursauter, puis il le fixe avec curiosité.
  L'interface propose ensuite de lui donner un nom (affiché partout à la place
  de « Cozmo ») et de faire connaissance en enregistrant son visage. Après plus
  de deux jours sans connexion, il se réveille plus lentement, accueille le
  premier visage avec une joie marquée (plus forte pour quelqu'un dont il se
  souvient) et propose de jouer ; jamais de reproche pour l'absence.
- **Personnes** : quelqu'un dont le visage est enregistré est salué par son
  prénom une fois par visite, les yeux qui s'agrandissent de joie, souvent avec
  une invitation à jouer, au dernier jeu fait ensemble s'il y en a un (« On
  rejoue au Feu vert, Léa ? ») ; plus tranquille quand Cozmo a besoin de calme.
  Un visage inconnu le rend timide : il garde ses distances et le regarde par
  en dessous, puis, après quelques rencontres calmes, lui fait confiance et le
  traite en ami jusqu'à son départ ; rien de ce visage n'est enregistré et la
  confiance s'oublie avec la visite. Pour faire connaissance, Cozmo étudie le
  visage quelques secondes (petits mouvements de tête), puis montre sa joie et
  dit le prénom. Avec plusieurs personnes, il salue chacune et suit surtout
  celle qu'il connaît le mieux. Le mode compagnon explique toujours son choix
  (« Je connais Léa : on joue ? », « Je ne te connais pas encore… »).
- **Explorer** : pilotage au clavier ou à l'écran, tête, bras, caméra en direct,
  descente du chargeur et retour au chargeur.
- **Jeux** : touche une carte pour lancer la préparation et la partie. Les cubes se connectent automatiquement,
  pendant la pause du compagnon, puis clignotent deux secondes pour montrer lesquels utiliser.
  Deux jeux : *Feu vert* (tapote au vert) et *Mémoire* (rejoue la suite sur trois cubes). Mémoire prépare et confirme les trois slots
  sans diagnostic manuel. Réveille-moi est retiré ; son module pur et ses anciens
  souvenirs restent lisibles. Un cube absent reçoit une consigne de réveil qui le nomme ; les
  connexions reprennent pendant 20 secondes au maximum. **Arrêter** annule aussi la préparation.
  La partie remplace la liste, puis l’écran de fin présente le score, les essais et **Rejouer**.
  Couleurs et diagnostic sont dans **Réglages → Cubes** ; difficulté, progression et
  historique sont dans **Réglages → Jeux**. `/#cubes` redirige vers `/#jeux`.
  La sonde du 3 décembre confirme trois connexions simultanées ; une partie complète sur robot
  reste à valider. Les seuils de secousse restent provisoires. Les commandes historiques restent
  disponibles, et les souvenirs des anciens jeux restent lisibles. Cache-cache et Suite de couleurs
  ne sont plus affichés ni proposés ; le stade limite les suggestions du compagnon, pas les lancements explicites.
- **Ce que Cozmo remarque** : les derniers changements observés et ses repères
  après un déplacement à la main (perdu, recherche en cours ou repères retrouvés).
- **Studio** : proposer des étapes depuis une demande en langage naturel, puis
  les lancer ou les enregistrer ; parcourir Expressions et gérer Créations. La voix
  (eSpeak NG ou Piper) et le volume se règlent dans Réglages → Voix.
- Thèmes clair et sombre, diagnostic dans les réglages, utilisable
  sur téléphone et installable comme une appli.

## Guide d’utilisation

Un guide complet en français, avec captures d’écran reproductibles, accompagne
l’appli : [démarrage](docs/guide/01-demarrage.md), [Compagnon](docs/guide/02-compagnon.md),
[jeux](docs/guide/03-jeux.md), [Explorer](docs/guide/04-explorer.md),
[Studio](docs/guide/05-studio.md), [réglages et mémoire](docs/guide/06-reglages-memoire.md),
[sécurité](docs/guide/07-securite.md), [dépannage](docs/guide/08-depannage.md) et
[glossaire](docs/guide/09-glossaire.md). Commence par le [sommaire](docs/guide/README.md).
Les images se régénèrent avec `scripts/guide_screenshots.py`, sans robot.

## Installation

Le projet se gère avec [uv](https://docs.astral.sh/uv/getting-started/installation/),
qui installe aussi la bonne version de Python (3.12 ou plus). Le fork PyCozmo
est un sous-module :

```bash
git clone --recursive https://github.com/ssavrim/cozmonaute.git
cd cozmonaute
uv sync
```

`uv sync` crée l'environnement `.venv` avec les versions verrouillées dans
`uv.lock`, celles testées avec le robot. Après une mise à jour du sous-module
(`git submodule update`), relancer `uv sync`.

Pour que Cozmo parle, deux moteurs au choix :

- **Piper** est installé avec Cozmonaute (voix naturelle). Il faut télécharger au moins une
  voix : **Réglages → Voix**, bouton *Télécharger* (60 à 80 Mo par voix, une seule fois ; les
  voix sont rangées dans `~/.local/share/cozmonaute/voices`). Trois réglages de hauteur et de
  timbre sont proposés : naturelle, claire, aiguë.
- **eSpeak NG**, plus léger : `sudo apt install espeak-ng`.

Le choix du moteur et de la voix se fait dans **Réglages → Voix** et est mémorisé.

## Démarrer

1. Allumer Cozmo et connecter l'ordinateur à son Wi-Fi (`Cozmo_XXXXXX`).
   Sous Linux, fixer la MTU de cette connexion à 1500, sinon la liaison se fige
   après quelques secondes :
   `nmcli con mod <connexion> 802-11-wireless.mtu 1500`.
2. Lancer la console :

   ```bash
   uv run cozmonaute
   ```

3. Ouvrir <http://127.0.0.1:8766> et cliquer sur **Connecter Cozmo**.

Options utiles :

| Option | Effet |
|---|---|
| `--auto-connect` | Se connecte dès que le robot répond, et après une perte de liaison. |
| `--companion` | Option historique ignorée : le compagnon démarre toujours seul. |
| `--host 0.0.0.0` | Ouvre la console au réseau local (téléphone, tablette). **Sans authentification** : toute personne du réseau peut piloter le robot. Ne jamais l'exposer sur Internet. |
| `--allow-host NOM` | Ajoute un nom d'hôte accepté (répétable). |
| `--resources [DOSSIER]` | Utilise les ressources d'origine préparées localement (voir plus bas). |
| `--port`, `--robot-ip` | Port de la console (8766) et adresse du robot (172.31.1.1). |

La page **Réglages**, accessible par la clé de l’en-tête ou à `/settings`,
propose Connexion, Voix, Mémoire et vie privée, Informations, Jeux et Cubes,
ainsi que la configuration de l’assistant du Studio. Informations regroupe la
télémétrie, le firmware, le diagnostic exportable et les options d’affichage
(thème). Rencontre reste accessible dans les réglages.
Le widget caméra reste visible, sans repli, dans Compagnon et Explorer.
Dans Compagnon, une seule colonne centrée présente le cadre 4:3, une phrase et
les liens Son journal et Lui apprendre. Les trois icônes de besoin sont des boutons :
Repos décrit son état, la manette ouvre Jeux, la goutte déclare le nettoyage et
répond « Nettoyé » (ou « Tout propre » s’il l’est déjà). Aucun bouton principal
pour jouer ; seuls les états qui demandent une action en proposent un.
Sans image, toucher ses yeux active la caméra ; l’étiquette permet de l’éteindre
même sans image reçue. Dans Explorer, le cadre 4:3 reste à gauche des commandes
sur ordinateur.
Afficher le widget n’active pas la caméra. Les onglets de réglages se parcourent
au clavier ; `/settings#robot` ouvre directement les informations. Les liens
`/#journal` et `/#teach` ouvrent les sous-pages du compagnon.
L’adresse enregistrée sert à la connexion manuelle et automatique ;
`--robot-ip` permet de la remplacer pour un lancement.

Les réseaux `Cozmo_…` détectés par NetworkManager sont proposés dans le champ
Wi-Fi. Sans réseau enregistré, le réseau Cozmo actuellement connecté est
prérempli ; à défaut, un unique réseau détecté est proposé. **Actualiser les
réseaux** relit la liste connue du système sans changer de connexion ni lancer
de balayage radio. Le réseau enregistré et une saisie en cours sont préservés.

**Enregistrer la connexion** ne change pas de réseau. **Se connecter au Wi-Fi**
rejoint explicitement le réseau du robot via NetworkManager (`nmcli`, sous Linux),
avec les autorisations du compte qui exécute la console. Déconnecter Cozmo avant
ce changement. Depuis un téléphone, un changement de réseau sur l’ordinateur
peut interrompre l’accès à la console. Sans NetworkManager, rejoindre le Wi-Fi
depuis les réglages réseau du système.

Les paramètres de connexion restent dans `~/.config/cozmonaute/connection.json`
(ou sous `XDG_CONFIG_HOME`), accessible seulement au compte utilisateur. Le mot
de passe n’est pas renvoyé au navigateur ni passé dans les arguments des processus.
Laisser le champ vide conserve le mot de passe du même réseau ; changer le nom
du réseau nécessite d’en saisir un nouveau. Le profil Wi-Fi propre à Cozmonaute
utilise une MTU de 1500 et ne se reconnecte pas automatiquement au niveau système.

Les apprentissages des mains sont personnels et demandent un consentement
explicite : seuls les points des mains et leur modèle dérivé sont conservés,
dans la mémoire SQLite locale sur ce PC, dans le dossier de données de
Cozmonaute, jamais la vidéo ni les images de ces démonstrations. Les couleurs
sont des statistiques locales associées au prénom consenti, sans image. Les listes « Mains et signes » permettent
d’effacer un modèle ou une couleur ; l’effacement d’une personne ou de toute
la mémoire supprime également ses apprentissages. Les modèles peuvent être effacés individuellement.

Les visages enregistrés et la progression du jeu restent sur l'ordinateur,
dans `~/.local/share/cozmo-console/`. La mémoire de chaque robot (ce qu'il a vécu,
ses humeurs, sa vie) est un fichier SQLite par numéro de série, dans
`~/.local/share/cozmo-console/memoire/` (ou sous `XDG_DATA_HOME`, ou
`COZMO_MEMORY_DIR`), lisible seulement par le compte utilisateur. Cozmo y note
ce qui compte : contacts, soulèvements, retournements, retours au chargeur,
visites (un visage, puis le départ après une minute sans visage), parties
(avec la personne reconnue qui jouait, le cas échéant) et cubes pris hors de sa
vue. Effacer les visages enregistrés efface aussi ce que
sa mémoire sait de ces personnes. Dans **Réglages › Mémoire** : les derniers
souvenirs, les épisodes déduits et les réflexions explicitement marquées comme
interprétations, son nom, son journal de vie (naissance, premier visage, personnes
rencontrées), le partage des noms avec un assistant, et l'effacement d'une
personne, de ce qui précède une date ou de tout (Cozmo renaît alors à la
connexion suivante).

La rencontre réseau est volontaire, sans découverte automatique ni écoute
sur toutes les interfaces : seuls l’interface et le pair choisis sont utilisés.
Les deux ordinateurs doivent disposer d’un réseau local entre eux en plus de
leur liaison à leur propre robot (voir [multi-robots](docs/faisabilite/multi-robots.md)).
Ils échangent uniquement des messages d’appairage, de présence (alias générique
« Cozmo », stade, humeur neutre), de visibilité déclarée et de salut : aucun
prénom, nom personnalisé, visage, image ou souvenir personnel. Un compteur
de familiarité associé à l’empreinte locale du pair reste sur cet ordinateur et
s’efface avec la mémoire. L’appairage expire ; les codes doivent être comparés
à nouveau après Arrêt, déconnexion ou redémarrage du réseau.

## Mémoire et assistant

Un assistant compatible MCP (Claude Code, Claude Desktop…) peut **lire** la
mémoire de Cozmo, jamais l'écrire : le serveur `cozmonaute-memoire` ouvre le
fichier en lecture seule, ne se connecte pas au robot et n'écoute pas le réseau
(entrée et sortie standard). Outils : `memory_robots`, `memory_recent`,
`memory_search` (recherche plein texte, accents ignorés), `memory_facts`,
`memory_episodes` et `memory_reflections`. Les épisodes sont des déductions ;
les réflexions quotidiennes sont toujours des interprétations, avec leurs sources.
Chaque résultat donne sa source, sa nature (observation, déduction,
interprétation), sa confiance et sa date. Les personnes y sont `personne:1`,
`personne:2`… : leurs noms ne sont transmis que si « Partager les noms avec
l'assistant » est coché dans Réglages › Mémoire.

```bash
claude mcp add cozmonaute-memoire -- uv run --directory "$PWD" --extra mcp cozmonaute-memoire
```

## Séquences en langage naturel

Dans **Studio → Demander**, écris une demande ou touche un exemple.
Exemple : *Avance, tourne à gauche, cherche un visage et dis « Coucou ça va ? »*.
**Proposer les étapes** analyse le texte et valide la proposition sans la lancer.
**Lancer** transmet ensuite les étapes vérifiées à Cozmo. Les étapes et la progression s’affichent dans le Studio. Les mouvements
restent courts et lents ; les angles et distances ne sont pas garantis.

Le champ de demande apparaît quand un moteur est disponible ; sinon une phrase
indique son absence. Expressions et Créations restent utilisables. Ouvrir
**Réglages → Moteur LLM** pour choisir :

- **Claude** ou **Codex** : leur commande doit être installée dans le `PATH` de
  l’ordinateur qui lance Cozmonaute, avec une authentification fonctionnelle.
  Les CLI tournent dans un dossier temporaire, sans outils de commande activés.
  Installé sur cet ordinateur ne signifie pas que le modèle fonctionne hors ligne.
- **API LLM** : choisir le protocole compatible OpenAI ou Anthropic, l’adresse de
  base (avec `/v1` si nécessaire), le modèle et éventuellement une clé. Exemple
  local : `http://localhost:1234/v1` ou `http://localhost:11434/v1` ; API distante :
  `https://api.openai.com/v1` ou `https://api.anthropic.com/v1`.
  Les protocoles suivent les références officielles
  [Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)
  et [Messages](https://platform.claude.com/docs/en/api/messages/create).
- **Automatique** : Claude, puis Codex, puis l’API configurée, selon disponibilité.

La détection des CLI vérifie leur installation ; une erreur d’authentification
ou de connexion apparaît lors de l’exécution. Aucune clé ni aucun modèle n’est
fourni par Cozmonaute. Les réglages sont conservés dans
`~/.config/cozmonaute/llm.json` (ou sous `XDG_CONFIG_HOME`), avec des permissions
réservées au compte utilisateur. La clé API n’est jamais renvoyée au navigateur.

Le LLM reçoit le texte et les capacités disponibles, sans images de caméra.
Le serveur n’exécute que des étapes JSON reconnues, dans la limite de 128 étapes
et 60 secondes. La recherche de visage active la détection locale ; si aucun
visage n’est trouvé avant son délai, la suite est interrompue. La parole utilise
le moteur et la voix choisis dans les réglages (eSpeak NG ou Piper). **Arrêt**
annule aussi une analyse en cours : une réponse tardive ne lance pas de séquence.
L’assistant choisit les cubes selon la demande : `cube` et `wait_tap` acceptent
un champ optionnel `cube`, entier 1, 2 ou 3. Sans numéro, un cube connecté est
utilisé. Au lancement, l’application connecte les cubes nécessaires dans les slots
et les fait clignoter. Si un cube manque, elle indique lequel réveiller ; secoue-le,
puis touche de nouveau Lancer ou Jouer. Aucun sélecteur de cube n’est nécessaire.
Le compagnon se met en pause pendant la séquence et reprend seul ensuite.

## Créations (expérimental)

**Studio → Créations** liste uniquement les séquences enregistrées depuis
l’assistant ou importées au même format. Chaque carte donne le nom, le nombre
d’étapes et la date, avec **Jouer**, **Exporter** (`.json`) et **Supprimer**
(confirmation dans la carte). **Importer un fichier .json** valide sans rien lancer.

Le parseur est exactement celui des propositions : format `cozmo-rea.program`,
version 1, opérations et champs connus seulement, 128 étapes après répétition,
60 secondes, fichier de 64 Kio au plus. Les cubes suivent les mêmes règles à
l’import. Le stockage atomique accepte 100 créations au plus, avec des noms uniques
(80 caractères au plus) et des identifiants de fichier indépendants des titres.
Dossier : `~/.local/share/cozmo-console/creations/studio/`, sous `XDG_DATA_HOME`
ou `COZMO_CREATIONS` si ces chemins sont personnalisés. Les anciennes recettes
restent dans `sounds/` et `animations/`, sans apparaître dans la nouvelle liste.

API Studio : `GET /api/studio/creations`, `POST /api/studio/creations/save`
avec `{ "program": … }`, `/import` avec `{ "json": "contenu du fichier" }`,
`/play` et `/delete` avec `{ "id": "identifiant" }` ;
`GET /api/studio/creations/<id>.json` exporte la séquence.
La lecture passe par `program_start`, la protection commune des mouvements et Arrêt.

Les modules de composition et leur API historique restent disponibles pour
les anciennes recettes, sans éditeur dans l’interface :

Avec un catalogue local sélectionné (voir plus bas), tu peux écrire tes propres
sons et animations sous forme de recettes JSON. Une recette ne copie jamais tes
ressources : elle les désigne par leur nom ou leur identifiant, et le son est
recomposé à chaque lecture.

Routes historiques de composition (hors interface) : `POST /api/creations/preview`, `/load`, `/save` et
`/play` transmettent les commandes `creation_*` et renvoient leur résultat.
L’aperçu et la sauvegarde attendent `{ "document": … }`, le chargement
`{ "kind": "animation", "name": "mon_salut" }`. Les corps sont limités à
256 Kio, comme les documents de création. `POST /api/creations/sound` renvoie
un WAV généré depuis `emotion`, `intensity` et `pitch_hz` ; les valeurs sont
validées et bornées par le même parseur de timeline.

Dossier de stockage : `~/.local/share/cozmo-console/creations` (`sounds/` et
`animations/`), modifiable avec `COZMO_CREATIONS`. Les noms sont en minuscules,
chiffres et soulignements (40 caractères au plus).

Un son : des variantes tirées au hasard selon leur poids (un média ou un
événement sonore, volume de 0 à 1).

```json
{"version": 1, "kind": "sound", "name": "salut", "label": "Salut",
 "variants": [{"media": "123456", "weight": 2, "volume": 0.8},
              {"event": "Play__Robot_Vo__Greeting", "weight": 1}]}
```

Une animation : des pistes découpées et décalées dans une animation existante
(`face`, `head`, `lift`, `lights`, `audio`, `wheels`, `events`), des points clés
écrits à la main (tête, bras, lumières) et des sons placés dans le temps.

```json
{"version": 1, "kind": "animation", "name": "bonjour_long", "label": "Bonjour long",
 "parts": [{"clip": "anim_greeting_happy_01", "tracks": ["face", "head"], "from_ms": 0, "to_ms": 1500},
           {"keyframes": [{"track": "lights", "at_ms": 0, "duration_ms": 300, "color": [0, 255, 0]}]},
           {"sound": "salut", "at_ms": 200, "volume": 1}]}
```

L'API : `GET /api/creations` liste les recettes, `POST /api/creations`
enregistre une recette valide, `POST /api/creations/delete` (`kind`, `name`) la
supprime. Elles se jouent avec les commandes habituelles `animation` (`name`) et
`voice` (`id`), identifiant `mine:<nom>`.

Exports : `GET /api/creations/animation/<nom>.bin` (clip FlatBuffers ; les
sons de création sont remplacés par un événement sonore de leur variante, ou
retirés s'il n'y en a pas), `/api/creations/animation/<nom>.wav` (bande son
mélangée) et `/api/creations/sound/<nom>.wav`.

## Catalogue des séquences propres

Les animations, les quatre variantes de naissance et les signaux sonores sont
décrits dans [`cozmonaute/resources/sequences/`](cozmonaute/resources/sequences/README.md).
Un index charge les fichiers JSON ; chaque séquence possède des pistes
horodatées pour le visage, la tête, le bras, les lumières et le son, sur le modèle
des clips `.bin` Anki. Ajouter ou modifier une chorégraphie se fait dans ces
ressources, sans écrire de fonction Python. Elles sont livrées avec l’application
et fonctionnent sans les ressources d’origine.

## Sécurité

- Le bouton **Arrêt** (en haut, ou rond rouge sur téléphone) arrête tous les
  moteurs. Les roues s'arrêtent aussi seules après 600 ms sans commande.
- Cozmo n'a pas de détection générale d'obstacles : utilisez-le au sol, dans un
  espace dégagé, loin des bords et sous surveillance, surtout en mode compagnon
  et pendant le retour au chargeur.
- La connexion initialise le robot et peut recalibrer sa tête et son bras.

## Ressources d'origine (facultatif)

L'appli fonctionne seule, avec ses propres expressions, lumières et sons. Si
vous possédez l'application Cozmo d'origine (version Android 3.4.0, APK et OBB),
Cozmonaute peut aussi jouer ses animations avec leurs sons. Ces fichiers ne
sont jamais distribués : ils sont préparés sur votre machine, dans le dossier
`resources/` (ignoré par Git), puis utilisés avec `--resources`.

Une commande de préparation automatique est en cours d'écriture. En attendant,
le dossier doit contenir :

- `obb/assets/cozmo_resources/…` : le contenu extrait de l'OBB (animations, sons) ;
- `audio-index.csv`, `wwiser-candidate-media.json` et `wwise-media-params.json` :
  les index qui relient les animations à leurs sons ;
- `marker-catalog-local.json` (facultatif) : les repères visuels du chargeur et
  des cubes (la détection des repères en a besoin). Les symboles des cubes affichés
  dans l'interface viennent d'abord de la bibliothèque de marqueurs que PyCozmo
  prépare depuis l'APK (`pycozmo_resources.py prepare`), et de ce catalogue à défaut ;
- et le décodeur [`vgmstream-cli`](https://github.com/vgmstream/vgmstream) dans
  le `PATH`, dans `vendor/bin/` ou désigné par `VGMSTREAM_CLI`.

## Développement

Tests :

```bash
uv run python -m unittest discover -s tests
node tests/test_interface.js
npm run check:js
```

Pour ajouter une dépendance : `uv add <paquet>` (met à jour `pyproject.toml` et `uv.lock`).

L'interface utilise Tailwind CSS et daisyUI, compilés dans
`cozmonaute/static/style.css` (aucun CDN). Après une modification de
`frontend/styles.css` ou des classes dans `cozmonaute/static/` :

```bash
npm ci --ignore-scripts
npm run build:css
```

Les scripts de l'interface sont écrits en TypeScript dans `frontend/ts/` (types de
l'API dans `frontend/ts/globals.d.ts`) et compilés dans `cozmonaute/static/*.js`,
livrés avec l'application comme le CSS : Python et le navigateur n'ont besoin
d'aucun outil Node. Ne pas modifier les `.js` de `cozmonaute/static/` à la main.
Après une modification de `frontend/ts/` :

```bash
npm ci --ignore-scripts
npm run build:js     # vérifie les types, puis régénère cozmonaute/static/*.js
npm run check:js     # échoue si les .js livrés ne correspondent plus aux sources
```

Les captures du README se régénèrent avec un robot simulé, sans robot ni caméra :
`uv run --with playwright python scripts/screenshots.py`.
La démonstration couvre le direct illustré (scène dessinée de la maquette), les yeux
en pause, le nettoyage, Arrêt et les largeurs de 320 px à 1440 px. Le serveur utilise
le port 41000 (modifiable avec `COZMO_SCREENSHOT_PORT`) ; les captures de mémoire attendent les données effectivement chargées.

La charte graphique et les règles d'interface sont dans [DESIGN.md](DESIGN.md).
Les licences des composants tiers sont dans [`third_party/`](third_party/).
