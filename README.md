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

| Studio, thème sombre | Cubes et jeu Feu vert |
|---|---|
| ![Studio : voix, expressions et sons](assets/screenshots/studio-sombre.png) | ![Cubes : connexion et jeu Feu vert](assets/screenshots/cubes-clair.png) |

## Ce que fait l'appli

- **Accueil** : les yeux de Cozmo, son état en une phrase et l'action utile du
  moment (connecter, le réveiller, activer le mode compagnon, retour au chargeur…).
- **Compagnon** : Cozmo réagit quand on le touche, le soulève ou le retourne,
  détecte et reconnaît les visages, explore autour du chargeur et y retourne
  seul quand sa batterie baisse. Sur le chargeur, il en descend une fois chargé,
  ou quand on l'appelle (une tape, un cube manipulé) : tout de suite s'il a
  chargé puis cessé de charger pendant ce séjour, sinon après au moins 2 minutes
  sur le chargeur (il dit alors qu'il doit encore charger) ; poser le chargeur
  au sol, la protection de bord étant suspendue pendant la descente. Il juge sa
  batterie sur une tension filtrée (médiane de quelques secondes), ignore la
  baisse due aux roues juste après la descente et, s'il doit revenir pour
  batterie faible peu après être descendu, charge plus longtemps la fois
  suivante (« Ma batterie est encore faible : je recharge »). Le journal note la
  durée de chaque charge et la tension 10 s et 60 s après la descente. Il
  retient où il a vu chaque cube (relativement au chargeur, même après un
  redémarrage), remarque qu'on le lui déplace hors de sa vue, le cherche
  d'abord là où il l'a vu et, la fois suivante, proteste et le surveille de plus
  près. Le panneau « Ce que Cozmo ressent » dit ce qu'il sait de chaque cube,
  sans jamais affirmer une position qu'il n'a pas vue.
- **Naissance et retrouvailles** : la première fois que le mode compagnon
  s'active avec un robot (mémoire neuve), Cozmo naît au lieu de se réveiller :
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
  visage quelques secondes sans bouger la tête. Une fois les trois images
  capturées, il montre sa joie et dit le prénom. Sinon, l’interface invite à
  réessayer et aucune image n’est enregistrée. Avec plusieurs personnes, il salue chacune et suit surtout
  celle qu'il connaît le mieux. Le mode compagnon explique toujours son choix
  (« Je connais Léa : on joue ? », « Je ne te connais pas encore… »).
- **Explorer** : pilotage au clavier ou à l'écran, tête, bras, caméra en direct,
  descente du chargeur et retour au chargeur.
- **Cubes** : connexion des cubes, couleurs, et le jeu *Feu vert* (attends le
  vert, puis tapote le cube).
- **Studio** : faire parler Cozmo (eSpeak NG ou Piper), jouer expressions et sons, et
  demander une séquence en langage naturel avec Claude, Codex ou une API LLM.
- Thèmes clair et sombre, mode simple ou avancé (diagnostic), utilisable
  sur téléphone et installable comme une appli.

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
| `--companion` | Active le mode compagnon dès que le robot est réveillé. |
| `--host 0.0.0.0` | Ouvre la console au réseau local (téléphone, tablette). **Sans authentification** : toute personne du réseau peut piloter le robot. Ne jamais l'exposer sur Internet. |
| `--allow-host NOM` | Ajoute un nom d'hôte accepté (répétable). |
| `--resources [DOSSIER]` | Utilise les ressources d'origine préparées localement (voir plus bas). |
| `--port`, `--robot-ip` | Port de la console (8766) et adresse du robot (172.31.1.1). |

La page **Réglages**, accessible par la clé de l’en-tête ou à `/settings`,
propose quatre onglets : **Connexion**, **Voix**, **Moteur LLM** et
**Informations**. Ce dernier regroupe la télémétrie, le firmware et le diagnostic exportable,
auparavant dans le panneau commun des activités. Il est accessible en mode normal
et contient aussi l’option de mode avancé. Le widget caméra apparaît uniquement
dans Compagnon et Explorer, sans contrôle de repli. Dans Compagnon, il est
sous « Mode compagnon », à gauche des widgets de ressenti et de suivi des visages.
Dans Explorer, il est sous le titre et le sous-titre, à gauche des commandes.
Sur mobile, la caméra précède les widgets de droite.
Il reste visible hors ligne, avec le bouton d’activation désactivé. Afficher le
widget n’active pas la caméra. Les onglets se parcourent au clavier (flèches, Début et Fin) ; une
adresse comme `/settings#robot` ouvre directement l’onglet voulu.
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
souvenirs, son nom, son journal de vie (naissance, premier visage, personnes
rencontrées), le partage des noms avec un assistant, et l'effacement d'une
personne, de ce qui précède une date ou de tout (Cozmo renaît alors à la
connexion suivante).

## Mémoire et assistant

Un assistant compatible MCP (Claude Code, Claude Desktop…) peut **lire** la
mémoire de Cozmo, jamais l'écrire : le serveur `cozmonaute-memoire` ouvre le
fichier en lecture seule, ne se connecte pas au robot et n'écoute pas le réseau
(entrée et sortie standard). Outils : `memory_robots`, `memory_recent`,
`memory_search` (recherche plein texte, accents ignorés) et `memory_facts`.
Chaque résultat donne sa source, sa nature (observation, déduction,
interprétation), sa confiance et sa date. Les personnes y sont `personne:1`,
`personne:2`… : leurs noms ne sont transmis que si « Partager les noms avec
l'assistant » est coché dans Réglages › Mémoire.

```bash
claude mcp add cozmonaute-memoire -- uv run --directory "$PWD" --extra mcp cozmonaute-memoire
```

## Banc de mesure des cubes

Pour l’étape 0 de la [feuille de route](docs/ROADMAP-REALISME.md) : mesurer ce que
les cubes envoient vraiment par radio, à quel rythme, et si l’on peut distinguer
un cube tapé, secoué, retourné, glissé, soulevé ou lâché. Le protocole et ses
seuils sont dans [`protocoles-evaluation.md`](docs/specs/protocoles-evaluation.md#banc-des-cubes-étape-0).

Le banc est dans la vue **Cubes**, en **mode avancé** (Réglages › Informations ›
Options d’affichage). Pour chaque essai : choisir le geste, éventuellement la
personne (A, B…) et une note (éclairage, table), cliquer sur **Démarrer
l’essai**, attendre une seconde cube immobile, faire le geste, attendre une
seconde, puis **Arrêter l’essai**. Pendant l’essai, le tableau compte chaque
message (bougé, arrêté, face vers le haut, accéléromètre brut, tapé, tapé
filtré, connexion) et son débit ; chaque essai terminé est résumé (durée,
messages, accélération maximale, changements de face, tapes).

- Tous les champs de chaque message sont gardés, avec l’heure du PC (horloge
  monotone, au moment où PyCozmo distribue le message) et l’horodatage du robot.
- « Recevoir l’accéléromètre brut » demande au cube d’envoyer ses mesures
  (`StreamObjectAccel`) pendant l’essai seulement ; sans cette case, seuls les
  événements calculés par le robot arrivent. Si aucune mesure brute n’arrive,
  le banc le signale.
- Hors des essais, rien n’est enregistré et le compagnon se comporte comme
  d’habitude. Pour des mesures propres, désactiver le mode compagnon.
- Le bouton **Arrêt**, une déconnexion ou 15 minutes d’essai terminent l’essai
  en cours (marqué comme tel, et ignoré par l’analyse sauf la manipulation
  ordinaire arrivée à 15 minutes). **Écarter le dernier essai** le garde dans le
  fichier, marqué écarté.
- Chaque essai terminé est ajouté au fichier de la séance,
  `~/.local/share/cozmo-console/bancs/banc-cubes-….jsonl` (ou sous
  `XDG_DATA_HOME`), lisible seulement par le compte utilisateur.
  **Exporter la séance (JSON)** télécharge toute la séance en un fichier.
  Limites : 30 000 messages gardés par essai (les suivants sont comptés),
  400 essais par séance.

Analyse hors ligne d’une séance exportée ou gardée localement :

```bash
uv run python -m cozmonaute.banc_analyse banc-cubes-….json
uv run python -m cozmonaute.banc_analyse banc-cubes-….jsonl --json > rapport.json
```

Elle donne, par geste, le débit de chaque message, l’intervalle entre deux
mesures de l’accéléromètre et l’unité probable (d’après la gravité mesurée),
puis la matrice de confusion de deux classifieurs (événements du robot seuls ;
accéléromètre brut) et, pour chaque situation, le critère du protocole
(retenu, non retenu, abandonné pour « soulevé », ou non conclu si les essais,
les personnes ou les 10 minutes de manipulation ordinaire manquent). Les seuils
proposés se règlent sur une première séance ; une fois figés dans un fichier
JSON (`--parametres seuils.json`), ils sont évalués sur une autre séance.

## Séquences en langage naturel

Dans **Studio**, « À toi de lui demander » remplace l’éditeur « Ma séquence ».
Exemple : *Avance, tourne à gauche, cherche un visage et dis « Coucou ça va ? »*.
**Exécuter la demande** fait analyser le texte, valide les étapes puis les lance
sur Cozmo. Les étapes et la progression s’affichent dans le Studio. Les mouvements
restent courts et lents ; les angles et distances ne sont pas garantis.

Le champ de demande apparaît quand un moteur est disponible. Ouvrir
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

## Créations (expérimental)

En cours de mise au point : les créations ne sont pas encore proposées dans
l'interface, seulement par l'API ci-dessous.

Avec un catalogue local sélectionné (voir plus bas), tu peux écrire tes propres
sons et animations sous forme de recettes JSON. Une recette ne copie jamais tes
ressources : elle les désigne par leur nom ou leur identifiant, et le son est
recomposé à chaque lecture.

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

La charte graphique et les règles d'interface sont dans [DESIGN.md](DESIGN.md).
Les licences des composants tiers sont dans [`third_party/`](third_party/).
