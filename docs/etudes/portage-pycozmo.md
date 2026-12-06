# Simplifier Cozmonaute par PyCozmo et les fonctions embarquées

Étude du 6 décembre 2026. Analyse du code uniquement ; aucune extraction, modification de PyCozmo ou expérimentation sur le robot n’a été effectuée.

## 1. Décision proposée et méthode

**Le portage vers la bibliothèque PyCozmo (A) apporte la simplification la plus importante et la plus prévisible.** Commencer par corriger ses lacunes de transport, réutiliser sa mémoire des bords, puis extraire un exécuteur de mouvements avec baux et des primitives de clips. Le firmware existant (B) fournit déjà les asservissements, des arrêts au vide et un lecteur de flux d’animation. Il ne fournit pas le compagnon autonome complet que l’application semble parfois lui attribuer. Lui déléguer davantage peut simplifier certains contrôleurs, mais ne permet pas aujourd’hui de supprimer les protections, la vision ou les décisions du compagnon.

Ordre de grandeur **estimé**, après conservation des adaptateurs : **1 315 à 1 755 lignes nettes** en moins dans le code de production de Cozmonaute pour les six premiers lots ci-dessous, puis **1 750 à 1 900** supplémentaires si le simulateur générique change de dépôt. Ce sont des transferts de maintenance vers PyCozmo, pas autant de code disparu de l’ensemble des deux projets. Les fonctions firmware déjà utilisées ne donnent **aucune suppression additionnelle démontrée** ; une étude ultérieure du suivi de chemin pourrait économiser environ 100 à 180 lignes de contrôleur, sans enlever le planificateur ni la surveillance.

La majeure partie de `robot.py` reste applicative. Sa décomposition est donc nécessaire même si tous les portages aboutissent. Déplacer 800 lignes vers un autre module de Cozmonaute réduit la taille de `robot.py`, mais économise zéro ligne à l’échelle du backend.

### Référentiel et comptage

- Lectures de départ : `docs/extraction-pycozmo.md:3–46`, `docs/specs/protection-mouvements.md:20–64,93–187,228–311`, `DESIGN.md:19–76` et les sources citées ci-dessous. Le premier document propose des extractions, sans établir leur parité avec le fork actuel.
- Référence : gitlink `third_party/pycozmo` à `a36c93007c27dc938646b51abdb37a015d8d7478`. `.gitmodules:1–3` désigne le fork `ssavrim/pycozmo` ; `pyproject.toml` le charge par chemin local editable. Épingler le gitlink et employer une installation editable sont deux propriétés distinctes.
- **Lignes = lignes physiques**, commentaires, docstrings et blancs compris, mesurées par `len(Path(...).read_text().splitlines())`. Les plages sont inclusives. Les chiffres mesurent le volume à examiner, pas la complexité ni les lignes exécutées. Les gains futurs sont des fourchettes nettes après ajout des façades et de la configuration.
- **Tests = définitions de fonctions/méthodes `test_*`**, comptées par `ast.walk(ast.parse(...))`, sans exécution ni développement des paramétrages et `subTest`. Ce n’est ni un taux de couverture, ni un nombre de scénarios matériel validés. Une suite de 52 tests n’exerce pas chaque ligne de sa responsabilité associée.
- Le [tableau de mesures](portage-pycozmo-mesures.csv) contient les plages et les suites associées. Les 23 lignes concernant `robot.py` en constituent une partition exhaustive et sans recouvrement. Les suites sont volontairement **non exclusives** : ne pas sommer les nombres de tests des tableaux.
- Base mesurée : **83 fichiers Python, 37 252 lignes** sous `cozmonaute/` ; **107 suites, 2 246 définitions de tests** sous `tests/`. `robot.py` : **10 312 lignes**, soit 27,7 % du Python de production ; **375 méthodes** de `RobotSession`, **286 attributs distincts affectés à `self` dans son constructeur**. Ce dernier chiffre ne compte pas les attributs créés plus tard.
- Périmètre détaillé : **17 168 lignes**, soit `robot.py`, les 18 modules de l’inventaire suivant et les sept fichiers du simulateur. Les autres modules produit ne sont pas tous audités ligne par ligne.

Reproduction minimale des mesures, depuis la racine du dépôt, sans importer le backend :

```python
import ast
from pathlib import Path

p = Path('cozmonaute/robot.py')
print(len(p.read_text().splitlines()))
p = Path('tests/test_protection.py')
print(sum(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
          and n.name.startswith('test_')
          for n in ast.walk(ast.parse(p.read_text()))))
```

## 2. Inventaire mesuré

Dans les verdicts, **A** signifie candidat PyCozmo, **B** fonction déjà embarquée ou délégation possible par le protocole, **app** maintien dans Cozmonaute. « Retirer » concerne une copie ou un contournement devenu inutile après migration, jamais une protection supprimée sur la seule foi d’un nom de commande.

### Modules autour de la session

Les suites sont nommées sans le préfixe `tests/test_` ni le suffixe `.py`. `U` désigne un sous-ensemble unitaire identifié, `I` l’intégration ; un nombre sans cette distinction porte sur la suite entière.

| Responsabilité / source | Lignes | Tests existants associés | Couplage réel | Verdict |
|---|---:|---|---|---|
| Transport, ACK et télémétrie brute — `protocol_client.py:1–95` | 95 | `protocol_client` 6 ; ACK : 2 dans `companion_always:603–622` | PyCozmo, threads, horloge ; import local de `cube_slots` | **A prioritaire** ; retirer le sous-classement et le remplacement de méthode privée après intégration amont |
| Commande radio 0x05 et réservations — `cube_slots.py:1–116` | 116 | `cube_slots` 11 ; `cubes_session` 42 ; 2 tests de paquets dans `simulateur_cubes3` | Protocole et identités radio ; aucun besoin du cerveau, de la mémoire ou du web | **A** ; choix des cubes d’une partie et couleurs restent app |
| Compatibilité du rendu — `face_compat.py:1–44` | 44 | `face_compat` 3 | Pillow et référence de module PyCozmo uniquement | **A**, puis **retirer** le correctif installé à l’exécution |
| Mouvements, arbitrage, baux — `protection.py:1–904` | 904 | `protection` 43 = 41 moteur + 2 gardes statiques ; `protection_session` 44 | Un seul import applicatif : `self_righting`. Mais priorités, textes français, budgets, exceptions et profil historique sont des politiques produit | **A partiel** pour l’exécuteur ; politiques **app** ; asservissement **B** |
| Vide brut de plateforme — `edge_sensor.py:1–46` | 46 | `edge_raw` 11 = 4 U + 7 I | `math` seulement ; seuils 100 / 150 ms et grâce 2 s / 100 mm issus d’un contexte matériel précis | **A configurable**, conserver le profil mesuré et le contexte d’activation dans l’app |
| Mémoire des bords, recul réflexe — `edges.py:1–180` | 180 | `edges` 7 ; PyCozmo possède déjà 17 tests `test_edges.py` | Bibliothèque standard seulement | Déjà **A** dans le fork ; **retirer la copie** après vérification de parité. Arrêt immédiat au vide **B**, mémoire spatiale hors robot |
| Décision de redressement — `self_righting.py:1–105` | 105 | `self_righting` 29 = 6 politique + 5 gate + 18 session | Calcul pur ; nom d’animation, seuils et annonces implicites figés | **A partiel**, paramètres explicites ; autorisation et aide **app**. Aucune commande firmware « redresse-toi » identifiée |
| Bibliothèque produit et médias — `media.py:1–572` | 572 | `media` 14 ; 3 tests de bibliothèque dans `original_media` | Répertoires, créations, voix, ressources sélectionnées, cycle de vie, gate | **App** ; sortir seulement chargeur de clips et décodeur génériques. Lecture des moteurs **B** |
| Catalogue original, mixage et grille — `original_media.py:1–286` | 286 | `original_media` 19, dont 3 I bibliothèque, 10 créations, 3 catalogue et 3 grille/DSP | `.audio`, chemins de ressources Anki, résolveur de sons des créations ; pas de cerveau ni mémoire personnelle | **A partiel / réemploi** de `anim_audio` existant ; ne pas recopier une seconde chaîne Wwise |
| Chorégraphies, composition voix et réactions — `sequences.py:1–207` | 207 | `sequence_catalog` 10 ; référence binaire `fixtures/sequences-v1-wire.json` | Catalogue produit, sons et choix d’expressions ; `with_voice:109–166` est plus générique | Chorégraphie **app** ; composition de pistes **A** ; lecture de flux **B** |
| Rendu de visages et tons — `sequence_render.py:1–81` | 81 | `visage_reactif` 19, suite partagée, pas 19 tests propres au module | `.audio`, Pillow, NumPy et renderer PyCozmo ; aucune mémoire | **A partiel** pour conversions et primitives ; apparence et presets du personnage app |
| PCM, rééchantillonnage et effets — `audio.py:1–158` | 158 | `audio` 4 ; 2 tests DSP dans `original_media:80–112` | NumPy et paquets seulement | **A** par extension de `pycozmo.audio`, avec comparaison du codec et des filtres |
| Cible du regard, géométrie et lissage — `regard.py:1–443` | 443 | `regard` 46 ; `regard_session` 39 | NumPy, état explicite ; pondérations de familiarité et d’humeur dans `:165–244` | **A partiel** pour géométrie/lissage/transfert yeux-tête ; préférence sociale app |
| Navigation sur carte déclarée — `navigation.py:1–505` | 505 | `navigation` 14 ; `navigation_session` 11 | Calcul pur ; parseur de commandes, référence de session et messages français mêlés au noyau | **A partiel** ; suivi de segments éventuellement **B** ; carte, validation produit et annulation de session app |
| Géométrie du docking — `firmware_dock.py:1–83` | 83 | `firmware_dock` 5 | `.perception`, `.markers`, OpenCV, calibration et facteur 1/1,058 | **A partiel** si calibration injectée ; boucle visuelle toujours hors robot, action motrice **B** |
| Transformation marqueur → objet — `localization.py:1–251` | 251 | `localization` 15 | `.markers`, validateurs de `.navigation`, OpenCV, NumPy ; CLI et géométries natives | **A** pour `:25–179`, CLI et sélection des ressources app |
| Observations et chargeur — `perception.py:1–173` | 173 | `perception` 6 | `.markers`, tailles et décalages calibrés localement `:20–32` | **A partiel**, dimensions et confiance explicites ; calibrations locales app |
| Catalogue de marqueurs — `markers.py:1–453` | 453 | `markers` 18 | OpenCV, NumPy, catalogue local et CLI ; PyCozmo a déjà un module homonyme | **App provisoirement** ; réemployer seulement les calculs de pose après comparaison. Aucun gain du catalogue entier compté |
| Simulateur complet — sept fichiers, détail §5 | 2 154 | 57 dans les cinq suites `simulateur*` | Trois dépendances vers l’app à couper ; scénarios de session et ressources spécifiques | **A partiel** pour le robot de protocole ; scénarios compagnon **app** |

L’absence d’import de `brain`, `vie`, `memoire` ou du web est établie par lecture des imports et appels dans les modules mentionnés. Elle ne suffit pas à prouver la neutralité : `regard` pondère une humeur, `protection` connaît l’apprentissage et `self_righting` choisit un clip précis. À l’inverse, la mécanique de baux, les conversions de coordonnées et les primitives PCM n’exigent intrinsèquement aucune donnée de compagnon.

### Les 10 312 lignes de `robot.py`

Les plages disjointes agrégées sont détaillées dans le CSV ; les nombres de tests sont ceux des **suites associées**, partagées entre plusieurs lignes. Ils évitent de prétendre à une couverture ligne par ligne inexistante dans cette analyse.

| Responsabilité (repères dans `cozmonaute/robot.py`) | Lignes | Tests associés | Couplage et verdict |
|---|---:|---:|---|
| Socle, adaptateur gate, constantes, constructeur `:1–576` | 576 | 52 (`robot`) | 286 attributs initialisés ; **app**, sauf adaptateur de suivi des mouvements **A** après découplage |
| Apprentissage corps et empilement `:577–1148` | 572 | 81 (`apprentissage`, `corps_session`) | Budget, compétences, mémoire ; **app** |
| Suivi et regard `:1149–1260,5469–5714` | 358 | 85 | Politique de cible et activités ; **app**, consomme géométrie **A** |
| État de protection et réflexes de bord `:1261–1366,2004–2016,6884–7074` | 310 | 51 | Activités et monde ; **app**, calcul de trajectoire candidat **A** |
| Connexion, états, surveillance et fermeture `:1367–1520,2017–2094,9997–10312` | 548 | 60 | Gestion des générations, pause/reprise et nettoyage ; **app**, santé générique de liaison **A** |
| Vie, mémoire, personnes, parole, événements `:1521–1935,2209–2481,2683–2876` | 882 | 62 | **App**, données et décisions du produit |
| Stockage cubes, chargeur porté et monde `:1936–2003,2877–3008` | 200 | 29 | Persistance, association aux identités et provenance ; **app** |
| Batterie et durée de charge `:2095–2208` | 114 | 52 (`robot`, suite mixte) | Filtrage réutilisable, stratégie de charge et récit **app** ; tension/contact **B** |
| Rencontre `:2482–2682` | 201 | 7 | Protocole social, souvenirs, consentements ; **app** |
| Navigation de session `:3009–3154` | 146 | 11 | Annulation, carte, commandes ; **app** |
| Réveil et sommeil `:3155–3301` | 147 | 11 | Identité, clips choisis, mémoire, déconnexion ; **app**, lecteur de clip **B** |
| Chargeur : brut, sortie, recherche, retour `:3302–3468,3654–4344` | 858 | 73 | Vision, repères, repos et batterie ; **app**, sortie bornée générique possible **A** après stabilisation |
| Redressement de session `:3469–3653` | 185 | 29 | Autorisations, préparation média et aide ; **app** |
| Radio, banc, perception cubes, jeu physique `:4345–4721,5416–5468,7075–7572,8931–9083` | 1 081 | 55 | Mélange réservation **A**, activités/banc/monde **app** |
| Jeux, préparation, lumières temporaires `:4722–5242` | 521 | 63 | Règles, score et souvenirs ; **app** |
| Exécution des programmes `:5243–5415` | 173 | 30 | Langage Studio et preuve de réalisation ; **app** |
| Mains, signes, couleurs, politique caméra `:5715–6601` | 887 | 57 | Apprentissage personnel et arbitrage ; **app**, état caméra générique **A** limité |
| Images, diagnostic, état UI, visages `:6602–6883` | 282 | 71 | Sérialisation et personnes ; **app** |
| Accostage firmware de session `:7573–7866` | 294 | 49 | Vision, activités, preuve de prise et journal ; **app**, contrôleur moteur **B** déjà sollicité |
| Compagnon, cerveau, recherche, exploration `:7867–8480,9084–9202` | 733 | 125 | Décision produit ; **app** |
| Expressions et réactions mises en cache `:8481–8930` | 450 | 54 | Personnage, voix et contexte ; **app**, primitives de clips **A** |
| Commandes et validation numérique `:9203–9846,9991–9996` | 650 | 99 | Contrat public du backend ; **app** |
| Inscription de visage et choix de voix `:9847–9990` | 144 | 46 | Données personnelles et préférences ; **app** |
| **Total sans double comptage du code** | **10 312** | **Non sommable** | Aucun déplacement de la session entière vers PyCozmo |

## 3. Ce que le firmware peut réellement prendre en charge

Le protocole accessible décrit des commandes et une télémétrie. Un nom évocateur ne démontre ni une autonomie complète ni une compatibilité matérielle. Les observations du fork sont résumées dans `third_party/pycozmo/docs/robot_support_audit.md:9–31` et `third_party/pycozmo/docs/specs/protocol-gaps.md:125–139`. Le [dépôt public PyCozmo](https://github.com/ssavrim/pycozmo) distingue également fonctions embarquées et calculs hors robot ; les conclusions détaillées ici reposent sur la révision locale épinglée.

| Fonction embarquée accessible | Ce que l’on peut lui laisser | Ce qui doit rester sur l’hôte / gain réaliste |
|---|---|---|
| `DriveWheels`, tête, bras, calibration, indicateurs en position | Asservissement des moteurs et réalisation des cibles ; ne pas réimplémenter une boucle de position à haute fréquence | Le paquet roues ne porte pas de bail. `Client.drive_wheels(duration=...)` dort sur l’hôte puis arrête (`client.py:492–500`). Aucun watchdog firmware de 600 ms démontré. Garder baux, limites contextuelles, Arrêt et échec d’envoi. Gain nouveau : 0 |
| `EnableStopOnCliff`, `CliffEvent`, `RobotStopped` | Premier arrêt local au vide, sans attendre le réseau ; activation explicite à chaque session | ACK de transport ≠ preuve du bon réglage du capteur. Garder aussi état postérieur, brut, mémoire du sol, recul contrôlé et exceptions de plateforme. Un seul capteur avant utile sur le matériel étudié ; aucune surveillance latérale/arrière garantie. Gain nouveau : 0 |
| `IS_PICKED_UP`, `IS_FALLING`, contacts/charge, positions et vitesses dans `RobotState` | Détection embarquée et retour de mesure | Les flags ne sont pas une politique d’autorisation ; « sur le dos » est inféré de la gravité et du pitch, pas un flag de posture équivalent dans `RobotStatusFlag`. Garder fraîcheur, rejet des anciens clients et coupure des activités |
| `EnableBraceWhenFalling`, seuil de vide réglable | Option de réflexe et paramétrage documentés par le protocole | Effet et valeurs sûres non établis ici. Pas un remplacement de la gate, pas de gain crédité. L’essai du seuil dans le fork n’a pas montré d’effet sur le brut à l’arrêt |
| `StartAnimation`, `AnimHead`, `AnimLift`, `AnimBody`, `DisplayImage`, `OutputAudio`, `EndAnimation` | Horloge et tampon de lecture synchronisée, interpolation motrice | Clips FlatBuffers, rendu procédural, résolution Wwise et synthèse sont sur l’hôte. Pas d’API identifiée pour installer durablement un clip nommé puis le rejouer hors connexion. Garder alimentation du flux, gestion du tampon, annulation et contrôle des pistes ; déjà largement dans PyCozmo |
| `DockWithObject`, `DockingErrorSignal`, `AbortDocking`, résultats | Approche motrice d’une cible et prise/pose/roulade selon l’action ; le contrôleur bas niveau existe dans le protocole `protocol_declaration.py:420–455` | La vision fournit encore l’erreur à chaque image. `robot.py:7769–7865` fait détection, suivi, calibration et signalement. Les structures sont décrites comme non validées matériellement dans la déclaration ; le simulateur renvoie un échec. Aucun remplacement chiffrable du retour au chargeur avant essai |
| Retour et sortie du chargeur | Contacts et charge sont embarqués ; des commandes motrices permettent la manœuvre | Aucun retour complet par simple commande n’a été identifié. `BehaviorDriveOffCharger` est une classe Python **inachevée**, pas un comportement firmware (`behavior.py:211–222`). La recherche visuelle, le prédock, le recul, les rebonds de contacts et la restauration de protection restent nécessaires |
| Pose odométrique, `SetOrigin`, segments de chemin et `ExecutePath` | Calcul d’odométrie et suivi de lignes/arcs/rotations déjà embarqués | La carte d’obstacles, le plan A*, les origines valides, la surveillance et l’arrivée observée restent hôte. `Client.go_to_pose:515–543` attend sans timeout et enregistre son handler après envoi : impropre à remplacer directement la navigation surveillée. Économie potentielle de 100–180 lignes du suivi `navigation.py:306–480`, à démontrer |
| Redressement | Exécution des pistes du clip de roulade | Aucun réflexe sûr, borné et autonome identifié. Calme 3 s, trois états à l’endroit, deux essais, arrêt immédiat et demande d’aide sont des règles hôte. Le gyro ne distingue pas la manipulation de la rotation produite par le clip lui-même |

Sources des limites et conversions : `third_party/pycozmo/pycozmo/robot.py:63–172`, `client.py:309–349,472–543,572–591,628–683`, `anim.py:145–253` et `third_party/pycozmo/docs/functions.md:112–292`. Les bornes d’encodage d’`AnimHead` / `AnimLift` (`anim.py:167–178`) ne constituent pas une enveloppe mécanique ou une autorisation de mouvement. Conserver des bornes logicielles explicites même si les moteurs ont leurs propres butées et calibrations.

### Ce qui ne se porte pas dans le robot stock

Il n’existe dans cette interface ni environnement Python embarqué, ni chargement de code métier, ni mémoire de scène générale permettant de déplacer `MotionGate`, OpenCV, la mémoire personnelle, les besoins ou le cerveau sur le robot. `NvStorageOp` accède à des tags de stockage déterminés, pas à un système de fichiers de déploiement (`third_party/pycozmo/docs/functions.md:298–324`). L’OTA transfère des images de firmware existantes ; ce n’est pas une extension de comportements (`:330–368`).

**Dans le périmètre supporté du projet, le firmware ne peut donc pas être modifié pour accueillir ces modules.** Le dépôt ne fournit pas la chaîne de compilation, les sources et une procédure de déploiement d’un firmware personnalisé. Cela n’est pas une preuve d’impossibilité matérielle absolue : la structure et les signatures sont partiellement documentées, et `cozmonaute/firmware.py:1–6,63–83` précise que l’identité annoncée ne prouve ni authenticité ni compatibilité. Ne pas transformer cette incertitude en affirmation de verrou cryptographique démontré. Un projet de remplacement de firmware serait une recherche distincte, sans économie de backend garantie ici.

## 4. Candidats PyCozmo : frontières, API et migrations

Toutes les signatures ci-dessous sont **proposées**, sauf les API explicitement indiquées comme existantes. Types, unités et horloge monotone doivent être publics ; les erreurs de bibliothèque portent un code stable, traduit en français par Cozmonaute. Les efforts sont des jours de travail pour une personne connaissant le dépôt, comprenant adaptation et tests automatisés ; délais de revue amont, publication et disponibilité du robot exclus. Les économies sont reprises sans addition des sous-parties au §7.

### A1 — Transport, accusés, capteurs bruts, slots et rendu robuste

**À déplacer.** `pace_blocked_sender:35–53`, `AcknowledgedWindow:13–32`, l’exposition des valeurs brutes avant les callbacks `ProtocolClient:63–95`, puis `cube_slots.py:1–116`. Corriger directement `SendThread._collect_messages` (`pycozmo/conn.py:78–111`) : quand la fenêtre est pleine ou après Disconnect, attendre de façon interruptible, en préservant la vérification des retransmissions avant chaque collecte. Ne plus remplacer une méthode d’instance depuis l’application. Porter la protection des formes inversées de `face_compat.py` à l’endroit du rendu fautif, sans remplacer globalement Pillow.

API proposée, compatible avec les appels existants :

```python
Connection.send_with_receipt(packet: Packet) -> CommandReceipt
CommandReceipt.wait(timeout: float | None = None) -> bool
CommandReceipt.done() -> bool
CommandReceipt.result() -> None  # exception si reset, fermeture ou échec
Client.enable_stop_on_cliff(enable: bool = True) -> CommandReceipt
Client.set_prop_slot(factory_id: int, slot: int) -> None
SlotAllocator.allocate(factory_id: int, cube_type: int | None = None,
                       *, one_per_type: bool = False,
                       preferred_slot: int | None = None) -> int
SlotAllocator.observe(slot: int, factory_id: int, connected: bool,
                      cube_type: int | None = None) -> None
SlotAllocator.free(slot: int) -> None
Client.cliff_data_raw: tuple[int, ...] | None
Client.backpack_touch_raw: int | None
```

Préserver le booléen historique `set_object_connection` pendant une transition documentée, mais ne pas présenter son dernier octet comme le protocole correct pour trois slots. Déclarer 0x05 dans le générateur et les références de protocole plutôt que maintenir la sous-classe `SetPropSlot`. Sur reset, terminer les reçus en échec, jamais en succès ; l’actuel `threading.Event` ne sait pas représenter cet échec. Un ACK cumulatif doit confirmer les paquets effectivement retirés, y compris au retour du numéro de séquence à zéro. L’activation de la protection exige toujours une télémétrie ultérieure ; le reçu ne prouve pas l’exécution mécanique.

**Migration.** Caractériser d’abord l’ordre des événements et les octets 0x05 ; modifier la bibliothèque dans son dépôt ; adopter une révision épinglée ; convertir le reçu dans le raccordement de connexion ; supprimer ensuite le sous-classement. Les slots et le rendu peuvent être livrés séparément du mécanisme de reçus.

**Tests qui suivent.** Les 2 `BlockedSenderTests` de `test_protocol_client.py:89–125`, le test de brut `:11–19`, les 2 `ProtectionReceiptTests` de `test_companion_always.py:603–622`, les 2 tests conversion/commande du bras `test_protocol_client.py:30–49` comme non-régression PyCozmo, les 11 `test_cube_slots.py` et les 3 `test_face_compat.py`. Le test de programme/état de `test_protocol_client.py:51–85`, les 24 autres tests de `companion_always` et les 42 de `cubes_session` restent dans l’app. Ajouter ACK perdu/dupliqué/cumulatif, wrap, reset avec reçus en attente et temps de réaction à l’arrêt du sender ; les deux tests existants de cadence ne mesurent pas la consommation CPU réelle.

**Perte côté backend.** 255 lignes sources concernées, **200–240 lignes nettes** retirables après façade ; suppression de trois dépendances à des détails privés. **Effort 2–4 jours ; risque moyen**, surtout sémantique des ACK, compatibilité 0x05 et courses de fermeture.

### A2 — Réemployer `pycozmo.edges`, exposer un filtre de vide configurable

`pycozmo.edges` existe déjà : 263 lignes contre 180 dans la copie locale. Ses `TableMemory` et `CliffRetreat` ont les méthodes nécessaires ; `observe(...)` apporte en plus les règles de grâce après soulèvement. L’application les applique déjà dans `_edge_tick:6925–6991`, avec un contexte chargeur et redressement plus précis. **Ne pas appeler simultanément les deux mécanismes de grâce.** Première étape : importer les classes et conserver les appels explicites `note_pose`, `note_edge`, `forget_edges_since` et les décisions de session.

API existante à réutiliser :

```python
TableMemory.note_pose(x, y, heading, origin) -> None
TableMemory.note_edge(x, y, heading, origin, now) -> None
TableMemory.backup_room(x, y, heading, origin, limit_mm=100.0, step_mm=5.0) -> float
TableMemory.can_turn(x, y, origin, now) -> bool
CliffRetreat.step(x, y, heading, cliff, now, can_turn) -> list[tuple]
```

Les types et noms d’arguments actuels doivent être conservés ; la signature publique typée peut être précisée sans renommer silencieusement les mots-clés. Nouveau filtre issu de `edge_sensor.py`, dans un second petit lot :

```python
RawCliffFilter(*, low_threshold: float, confirm_s: float,
               departure_grace_s: float, departure_grace_mm: float)
RawCliffFilter.update(now: float, raw: float | None, contacts: bool,
                     pose: tuple[float, float, int] | None = None) -> CliffReading
RawCliffFilter.near(now: float,
                   pose: tuple[float, float, int] | None = None) -> bool
# CliffReading : available, confirmed_void ; aucune décision motrice
```

Le profil 100 / 150 ms / 2 s / 100 mm reste dans Cozmonaute. L’absence de brut doit continuer à refuser une sortie ; deux valeurs basses espacées de plus de 100 ms confirment conservativement un vide persistant après 150 ms. Ne pas utiliser le filtre temporisé loin du chargeur : le flag immédiat y reste prioritaire. Le choix « près du chargeur » calculé dans `robot.py:3321–3340` reste applicatif.

**Migration/tests.** Rejouer les 7 tests `test_edges.py` sur les deux implémentations avant bascule, compléter les 17 tests PyCozmo sans dupliquer ceux déjà équivalents, puis retirer la copie locale. Les 4 `RawRuleTests:17–59` suivent le filtre ; les 7 `RawEdgeSessionTests:62–210` restent dans l’app. Dans la variante allégée, ces tests utilisent des signaux synthétiques ; les anciennes captures matérielles restent hors du dépôt. Les tests de session de `test_robot.py:620–777` vérifient les politiques restant locales.

**Gain/effort/risque.** Réemploi des bords : **165–175 lignes nettes**, **1–2 jours**, risque faible à moyen. Filtre : 46 lignes brutes, **20–35 nettes**, **1–2 jours**, risque moyen lié au domaine matériel ; intégré au lot A4 dans le classement pour éviter de multiplier les budgets.

### A3 — Un exécuteur de mouvements avec politiques injectées

**À déplacer.** Types `Limits`, `Motion`, `Lease`, `Refusal` (`protection.py:62–128`), arbitrage et époque d’Arrêt, renouvellement/expiration, dispatch, arrêt/repli, annulation du docking, surveillance indépendante (`:131–186,204–239,368–375,408–827,847–904`, avec tri interne des branches métier). La liste des paquets motrices et le calcul des bornes cachées dans les clips relèvent aussi de PyCozmo. Les conventions `AnimBody` et le rayon spécial doivent avoir une seule définition.

**À conserver.** Tableau des priorités françaises et des limites, textes `REASONS`, budgets 20 essais/600 s, autorisation des roues, batterie/retour, profil `migration`, règles de secousse et identité du clip de redressement (`:14–59,70–79,187–202,240–365,377–405,828–845`). Les vérifications génériques de fraîcheur et de corps peuvent devenir des règles réutilisables, mais la composition et les exceptions de Cozmonaute restent explicites. Le détail de cette séparation n’est pas encore une extraction mécanique de plages entières.

API cible :

```python
MotionController(client: MotionClient, *, state: Callable[[], MotionSnapshot],
                 policy: MotionPolicy, clock: Callable[[], float],
                 on_event: Callable[[MotionEvent], None] | None = None)
MotionController.request(origin: str, motion: Motion,
                         limits: Limits | None = None) -> Lease | Refusal
MotionController.renew(lease: Lease) -> Lease | Refusal
MotionController.finish(lease: Lease, *, stop: bool = True) -> bool
MotionController.stop(*, latch: bool = True, motors_first: bool = False) -> bool
MotionController.resume(*, explicit: bool = False) -> bool
MotionController.state_updated() -> None
MotionController.tick() -> None
MotionController.start_monitor(*, interval_s: float = 0.05) -> None
MotionController.close() -> None
MotionPolicy.check(snapshot: MotionSnapshot, motion: Motion,
                   lease: Lease, now: float) -> str | None
MotionPolicy.priority(origin: str) -> float
MotionPolicy.limits(origin: str) -> Limits
```

`MotionClient` définit `drive_wheels`, tête/bras, `stop_all_motors`, `play_anim_ppclip`, `cancel_anim` et l’envoi de paquets autorisés. `MotionSnapshot` est immuable et ne dépend pas d’un verrou de session ; `MotionEvent` expose code, origine, date et `stop_not_confirmed`. Les adaptateurs `wheels/head/lift/play_clip/send` peuvent être conservés pour une migration compatible avant stabilisation des noms.

**Migration sûre.** (1) Extraire la politique dans l’app, sans changer de dépendance ni de seuil. (2) Injecter une copie d’état cohérente et tester les profils strict/historique, y compris les échéances uniques. (3) Porter l’exécuteur et ses tests dans PyCozmo. (4) Conserver `cozmonaute.protection` comme façade, puis supprimer seulement les réexports devenus inutiles. Ne jamais activer deux exécuteurs réels en parallèle ; une comparaison en mode observation ne doit pas dispatcher une seconde commande. La surveillance ne renouvelle jamais un bail, et Arrêt doit continuer à agir avant la prise du verrou de session.

Le suivi de mouvement propre de `SessionMotionGate` (`robot.py:87–154`, 68 lignes) peut devenir un observateur de commandes acceptées. Il protège les détecteurs contre leurs propres mouvements, sans dépendance au cerveau. Conserver provisoirement cet observateur dans l’app ; la fin observée tête/bras et le délai des flags doivent être caractérisés avant généralisation.

**Tests.** Les 41 tests de moteur de `test_protection.py:12–519` sont une base à scinder : concurrence, échéances et défaillances suivent l’exécuteur ; tests des seuils/origines gardent aussi une version de contrat local. Les 2 gardes statiques `:641–681` et leur analyseur restent app, car ils vérifient le dépôt et l’unicité de la gate. Les 44 tests `test_protection_session.py` restent app. Ajouter au contrat PyCozmo l’Arrêt pendant envoi, renouvellement refusé, audio remis en file et dispatch tardif déjà exercés par la session (`:597–692`), en remplaçant seulement le montage applicatif par un faux client.

**Gain.** Sur 904 lignes mêlées, noyau transférable estimé à 600–750 lignes, puis façade/politique supplémentaire ; **450–600 lignes nettes** économisées, observateur compris dans cette enveloppe. **Effort 6–10 jours ; risque élevé.** Ne pas changer en même temps les seuils historiques 0,5/0,6/1,5/3 s, les échéances de clips ou les exceptions de sécurité.

### A4 — Santé de liaison, échantillons de pose et état caméra

Aujourd’hui `Client._on_robot_state:309–349` décode la pose, le bras et les flags, tandis que Cozmonaute date l’état dans `_on_state:2017–2029`, reconstruit un `PoseSample:3009–3020` et contrôle la perte de télémétrie dans `_watchdog:10012–10038`. L’événement d’état PyCozmo précède actuellement le calcul de son orientation : déplacer l’orientation avant le callback changerait l’ordre observable. Caractériser cet ordre avant d’enrichir l’événement.

API proposée :

```python
Client.state_snapshot() -> RobotStateSnapshot | None
RobotStateSnapshot.is_fresh(now: float, max_age_s: float) -> bool
RobotStateSnapshot.pose: PoseSample  # mm, radians, origin_id, frame_id, received_at
RobotStateSnapshot.cliff_data_raw: tuple[int, ...] | None
LinkMonitor.update(received_at: float) -> None
LinkMonitor.tick(now: float, *, max_age_s: float) -> LinkHealth
CameraStreamStats(*, window_s: float, gap_s: float)
CameraStreamStats.observe(received_at: float, mode: str) -> None
CameraStreamStats.fps(now: float) -> float | None
```

PyCozmo possède déjà `enable_camera(enable=True, color=False)` et `camera_settle_remaining(color=False)` (`client.py:572–591`). Ne pas créer un second protocole couleur/gris. L’état caméra générique se limite au mode effectivement demandé, à la mesure de débit et à la stabilisation ; le choix selon sommeil, mains et spectateur reste dans l’app (`robot.py:5847–5867,5876–5917`). Un mode demandé ne garantit pas que la prochaine image reçue est RGB ; conserver l’observation du format et les générations de worker.

**Migration/tests.** Fournir snapshots datés et capteurs bruts dans le client, puis faire consommer les mêmes snapshots aux contrôleurs. L’app décide toujours quoi annuler, journaliser et reprendre après perte de lien. Garder les 8 tests `test_connection.py`, les 44 de protection de session et les 57 de mains ; isoler les calculs de débit et de gaps (`test_mains_session.py:546–553,746–786`, 4 tests) pour tester aussi l’utilitaire de bibliothèque. Les non-régressions perte d’état et reprise restent `test_robot.py:238–270,847–861`. L’ajout de snapshot à l’API exige aussi des tests d’âge négatif, hors ordre, client remplacé, repère changé et image tardive.

**Gain.** Hors filtre A2, **60–110 lignes nettes**, sur plusieurs blocs mélangés ; pas les 548 lignes de connexion/surveillance. Avec le filtre, **80–145 nettes** au classement. **Effort 3–5 jours** avec filtre ; risque moyen. Ces utilitaires ne détectent pas un paquet perdu dans un firmware silencieux mieux que les observations reçues et ne remplacent pas le moniteur de baux.

### A5 — Clips, audio et bornes, en réemployant le fork actuel

`OriginalCatalog` charge et rend encore les clips lui-même, mais le fork offre désormais `AnimAudioRenderer` (583 lignes, 12 tests) et `PreprocessedClip.from_anim_clip(..., audio=...)`. La docstring locale « RobotAudio TODO » (`original_media.py:8–10`) n’est donc plus un état exact de la bibliothèque épinglée. Le rendu PyCozmo traite probabilités, conteneurs, Stop/Seek ; l’app choisit ses médias depuis un index et des paramètres statiques, et utilise des identifiants de création supérieurs à `1 << 40`. Ce sont des sémantiques différentes, pas un simple changement d’import.

**À déplacer/réemployer.** Chargement métadonnées/FlatBuffers et cache, codec PCM, resampling, placement/mixage des pistes, filtrage des types et analyse des bornes. Sources : `original_media.py:36–108,123–170,259–286`, `audio.py:25–158`, `sequences.py:109–166`, primitives de `sequence_render.py`. Garder sélection des ressources, recettes Studio, identifiants des créations, réveil/naissance, choix de voix, autorisation des moteurs et style dans l’app (`media.py:121–354,364–441`).

API proposée, prolongeant les modules existants :

```python
ClipLibrary(root: Path, *, audio_renderer: AudioRenderer | None = None)
ClipLibrary.metadata() -> Mapping[str, ClipMetadata]
ClipLibrary.load(name: str) -> AnimClip
ClipLibrary.prepare(name: str, *, tracks: TrackMask,
                    rng: Random | None = None) -> PreprocessedClip
inspect_clip(clip: PreprocessedClip, *, track_width_mm: float) -> ClipBounds
validate_clip(clip: PreprocessedClip, limits: ClipLimits) -> None
pcm_to_packets(pcm: ArrayLike, *, sample_rate: int = 22320) -> list[OutputAudio]
mix_tracks(sounds: Sequence[tuple[float, ArrayLike, float]]) -> PcmTrack
replace_audio(clip: PreprocessedClip, audio: Sequence[OutputAudio], *,
              peak_ms: float | None = None, max_visual_shift_ms: float = 100,
              shift_visuals: bool = True) -> PreprocessedClip
```

`ClipBounds` distingue durée totale, fin des pistes motrices, présence de roues, maxima et bornes **inconnues** ; une piste inconnue n’est jamais déclarée sûre. `ClipLimits` reçoit positions/durées/vitesses et types autorisés, sans nommer « secousse » ou un clip de retournement. La vérification d’identité de l’objet préparé reste locale : exposer un simple `allow_unsafe=True` affaiblirait le contrat actuel.

**Migration.** (1) Rendre grille, fin sonore et inventaire des pistes observables. (2) Comparer les codecs et octets audio avec les mêmes PCM. (3) Garder un adaptateur du résolveur historique pour les créations, et introduire le renderer Wwise existant seulement avec une décision explicite de compatibilité sonore. (4) Centraliser les bornes, laisser la gate seule envoyer les pistes motrices. (5) Retirer la duplication prouvée équivalente. Le rendu/chargement coûteux doit rester hors des verrous de session.

**Piège à conserver dans les tests.** `original_media.FRAME_MS` vaut 33, tandis que `anim_audio.FRAME_MS` vaut `1000/30` ; `with_voice` utilise aussi 30 Hz. Unifier sans décision peut déplacer des raccords. De même, les 20 trames de queue de silence de l’app évitent la troncature du tampon ; ne pas les retirer uniquement parce qu’un nouveau renderer produit des paquets valides. Une correction de cadence ou de son fait un lot distinct de l’extraction.

**Tests.** Les 4 `test_audio.py`, les 3 tests grille/DSP `test_original_media.py:65–112`, les 3 tests catalogue `:115–153` et les 3 tests de rendu robuste A1 sont des bases de bibliothèque. Les 10 tests de créations `:156–252` se scindent : WAV/bin/mixage génériques suivent ; résolution des identifiants Studio reste app. Les 14 tests `test_media.py`, les 10 `test_sequence_catalog.py`, les 19 `test_visage_reactif.py` restent des contrats produit, avec extraction ciblée des seules primitives. Garder `tests/fixtures/sequences-v1-wire.json` et les 2 tests de référence `test_sequence_catalog.py:24–55` **inchangés** pendant le transfert. Comparer à graine fixée les paquets, temps, amplitudes, filtres, queue sonore et arrêt ; une écoute matérielle reste nécessaire pour un changement de renderer.

**Gain.** **150–250 lignes nettes** pour les seules primitives ; **350–500** pour le lot complet incluant chargeur et réduction du catalogue historique, sous réserve de parité. **Effort 4–7 jours ; risque moyen à élevé** (temps et son). Pas de transfert de médias Anki dans la bibliothèque.

### A6 — Politique de redressement paramétrable

`self_righting.py:1–105` est une machine à états pure. Garder l’observation/confirmation et les transitions, rendre explicites les valeurs 3 s, 100 ms, deux essais, seuils gyro/accel et délai d’annonce. Le choix `anim_reacttocliff_turtleroll_04`, l’exception de la gate, les messages d’aide, les autorisations et le chargement restent dans Cozmonaute (`robot.py:3484–3653`, `protection.py:828–845`).

```python
SelfRightingPolicy(config: SelfRightingConfig)
SelfRightingPolicy.update(now: float, *, accel: tuple[float, float, float],
                         gyro: tuple[float, float, float], pitch_rad: float,
                         permitted: bool, wheels_still: bool) -> RecoveryAction | None
SelfRightingPolicy.started() -> None
SelfRightingPolicy.finished() -> RecoveryAction
SelfRightingPolicy.interrupt() -> bool
```

**Migration/tests.** Porter les 6 tests purs `test_self_righting.py:22–107`, puis remplacer le constructeur dans la session ; conserver les 5 tests de gate et les 18 tests de session. Les seuils restent provisoires ; aucune détection de manipulation pendant la roulade n’est ajoutée. Pas de suppression du contrôle de remise à l’endroit sur trois échantillons ni de l’annulation dans le callback d’état.

**Gain 70–95 lignes nettes ; 1–2 jours ; risque moyen.** Le gain est faible : une extraction autonome peut attendre la stabilisation de l’exécuteur et du format des échantillons.

### A7 — Géométrie, navigation et regard : extension facultative

Ces sous-lots sont techniquement plausibles mais ne réduisent presque pas l’orchestration de `robot.py`. Ils viennent après le découpage local, pour ne pas déplacer ses couplages dans une bibliothèque.

| Sous-lot | Périmètre exact / API proposée | Tests et migration | Gain net estimé / effort / risque |
|---|---|---|---|
| Géométrie de pose et docking visuel | `localization.py:25–179`, calculs `perception.py:35–130`, `firmware_dock.py:30–83`, solveur rectangulaire `markers.py:342–405`. `object_pose_hypotheses(observation, catalog, models, calibration, image_size, world_from_camera=None) -> list[PoseHypothesis]` ; `docking_error(corners, *, head_rad, marker_size_mm, calibration, height_mm, scale, x_offset_mm=0, previous_angle=None) -> DockingError | None` | Injecter dimensions, pivot caméra, facteur d’échelle et catalogue ; unités mm/radians et sens des axes documentés. Base : 15 tests localisation, 6 perception, 5 docking et 18 marqueurs, suites à scinder plutôt que toutes transférer ; CLI et calibration restent app | **220–320 lignes ; 3–5 jours ; moyen**, hypothèses de pose ambiguës et calibration encore physique |
| Carte déclarée et contrôleur planaire | Géométrie `navigation.py:67–178`, plan `:214–303`, contrôleur `:306–480`. `plan_path(floor: FloorMap, start: PoseSample, goal: Pose2D, limits: NavigationLimits) -> Path` ; `PathFollower.step(pose: PoseSample, now: float) -> DriveIntent | NavigationResult` | Séparer parseur `NavigationRequest.parse`, textes et référence de session. 14 tests `navigation` à scinder ; les 11 de session restent. Préserver non-progrès, origine, annulation du planner et cible inaccessible à travers obstacle mince. Étudier le suivi firmware comme implémentation alternative, jamais comme suppression de ces garanties | **280–350 lignes ; 4–6 jours ; moyen à élevé**, géométrie et concurrence |
| Regard générique | Détection `regard.py:54–145`, lissage/conversion/transfert `:246–395` ; sélection sociale `:165–244` reste locale. `detect_motion(previous, current) -> MotionBlob | None` ; `smooth_gaze(point, now, state) -> tuple[Point, SmoothState]` ; `handoff(target, now, state, *, config) -> Handoff` | Paramétrer les amplitudes et conserver sorties déclaratives ; aucune I/O motrice. Base 46 tests purs à scinder par algorithme, 39 de session restent ; familiarité et humeur fournies par la politique produit | **200–280 lignes ; 2–4 jours ; faible à moyen**, variation de personnalité si seuils modifiés |

Le total optionnel est **700–950 lignes nettes**, hors simulateur. Ne pas y additionner une suppression du suivi firmware : ce serait une autre implémentation du même sous-lot. Le catalogue complet des marqueurs et les autres candidats de l’ancienne étude (piles, gestes de cubes, vocalises) restent à étudier séparément ; aucun gain supplémentaire n’est attribué ici.

## 5. Simulateur et tests au niveau du fil

### Frontière à déplacer

| Fichier `cozmonaute/simulateur/` | Lignes | Destination / action |
|---|---:|---|
| `transport.py:1–301` | 301 | **PyCozmo** : RESET, fenêtres fiables, ACK, séquences, retransmission, ping et perte de pair. Remplacer l’import de `..cube_slots.SetPropSlot:27` après correction 0x05 |
| `simulateur.py:1–799` | 799 | **PyCozmo** : dispatch de paquets, horloge, RobotState, images, flux d’animation et cubes. Configuration explicite de version, capacité et fautes |
| `monde.py:1–442` | 442 | **PyCozmo** : cinématique, actuateurs, contacts, capteur avant et IMU synthétique. Injecter la courbe batterie, aujourd’hui importée de `..reactions:15` |
| `rendu.py:1–326` | 326 | **PyCozmo optionnel** : projection et encodage caméra ; injecter textures/catalogues, préserver leur provenance. Pillow/NumPy facultatifs pour les seuls tests de transport |
| `scenario.py:1–191` | 191 | **App** pour `RobotSession`, réveil sauté et `inject_faces`. Déplacer seulement les helpers réseau/horloge indépendants, si cela réduit vraiment les dépendances |
| `__main__.py:1–84`, `__init__.py:1–11` | 95 | CLI/app et façade à conserver ou réécrire ; ne pas importer automatiquement les scénarios produit depuis `pycozmo.simulator` |
| **Total** | **2 154** | Noyau brut 1 868 lignes (les quatre premiers fichiers) ; économie nette estimée **1 750–1 900** avec un petit jeu de helpers transférés |

API cible minimale :

```python
SimulatedRobot(*, host: str, port: int, world: World,
               firmware_profile: FirmwareProfile,
               clock: Callable[[], float] | None = None,
               fault_profile: FaultProfile | None = None)
SimulatedRobot.start() -> None
SimulatedRobot.stop() -> None
SimulatedRobot.commands() -> list[Command]
SimulatedRobot.snapshot() -> RobotSnapshot
SimulatedRobot.step(dt: float) -> None  # évolution déterministe hors threads réseau
```

**Effort 5–8 jours ; risque moyen.** Déplacer d’abord le transport et une réponse d’état minimale, puis le monde, les images et les animations. Garder l’API des helpers de tests de Cozmonaute pour limiter les modifications dispersées. L’ensemble n’a aujourd’hui pas zéro dépendance produit : transport → slots, monde → courbe de réaction, scénario → RobotSession. Ces trois liens sont identifiés, pas supposés.

### Répartition des 57 tests existants

- `test_simulateur.py` : **19** tests ; plusieurs passent par `RobotSession`. Les tests du client PyCozmo seul, du fil et des capteurs vont vers la bibliothèque ; réveil, baux du compagnon, reprise et image exposée à la session restent intégration app. Ne pas déplacer aveuglément le fichier entier.
- `test_simulateur_monde.py` : **24**, dont **19** monde/état, **3** images, **1** localisation par Cozmonaute et **1** CLI. Les 22 premiers peuvent suivre le noyau, le test localisation et le test de CLI produit restent dans l’app ou sont adaptés séparément.
- `test_simulateur_cubes3.py` : **9**, dont **2** tests `SimulateurSlotPacketsTests:20–52` transférables ; les 7 autres vérifient le parcours Mémoire et restent app.
- `test_simulateur_corps.py` : **3** et `test_simulateur_voix.py` : **2**, intégrations d’apprentissage, réactions et créations : restent app.
- S’y ajoutent des intégrations simulées dans d’autres suites, notamment `test_mains_session.py:906–953` et `test_regard_session.py` ; les 57 ne représentent donc pas toute la couverture utilisant le simulateur.

### Ce que les tests de fil doivent prouver

Conserver un vrai client PyCozmo et de vrais `Frame.to_bytes`/décodeurs sur UDP ; remplacer tous ces tests par des faux clients masquerait les erreurs de slots et de timing. Ajouter pertes et duplications d’ACK, fenêtre pleine, wrap, reset/reconnexion, reçu invalidé, silence de télémétrie avec ping encore vivant, arrêt pendant animation, mode caméra changé avec image en vol, changements d’origine et séquences hors ordre. Les suites du fork `test_protocol_reference.py` (8 définitions), `test_anim_protocol.py` (9), `test_anim_audio.py` (12) et `test_edges.py` (17) complètent ces contrats ; elles ne rendent pas les tests produit redondants.

Séparer trois niveaux : **octets et ordre des paquets**, **dynamique synthétique déterministe**, **comportement applicatif observé**. Conserver en plus les traces matérielles de bord et de redressement, avec unités et provenance ; ne pas remplacer leurs mesures par les sorties du simulateur.

Limite majeure : `_cmd_DockWithObject` (`simulateur.py:419–421`) renvoie explicitement `did_succeed=False`. Le simulateur ne prouve donc pas la prise/pose firmware, ni la qualité du suivi visuel réel. Son capteur, ses limites et sa batterie sont des modèles ; une règle partagée entre client et simulateur pourrait être fausse des deux côtés. Les choix de docking, seuils et arrêts au bord exigent toujours un protocole supervisé sur le robot.

**Vérification de cette étude : aucun socket ni test robot/simulateur n’a été lancé.** Les tests existants imposent souvent le port 5551 (`test_simulateur.py:1–5,52–55`, `robot.py:1429`) ; ils ne respecteraient pas la plage de ports autorisée pour ce travail. Un futur travail peut rendre l’adresse complète injectable dans le raccordement de session et utiliser des ports isolés. Le présent rapport ne modifie aucun code pour cela.

## 6. Décomposer `robot.py` dans l’application

### Contrats de séparation

Garder `RobotSession` comme façade de compatibilité pour `connect`, `disconnect`, `command`, `status`, mémoire et fermeture. Éviter les mixins qui continueraient à écrire librement les 286 attributs du constructeur. Extraire par composition des contrôleurs possédant leur état ; une petite façade temporaire peut conserver les noms privés utilisés par les tests.

Interfaces internes proposées, sans dépendance au web :

```python
ConnectionContext(client, generation, pose_reference)
ObservationSnapshot(received_at, pose, flags, accel, gyro, battery, camera)
ActivityController.tick(observation: ObservationSnapshot, now: float) -> None
ActivityController.cancel(reason: str) -> None
ActivityController.snapshot(now: float) -> Mapping[str, object]
ActivityCoordinator.request(activity: str, *, origin: str) -> ActivityResult
ActivityCoordinator.stop_all(reason: str) -> None
EventSink.emit(code: str, data: Mapping[str, object]) -> None
```

Le coordinateur règle les incompatibilités d’activités, la gate garde l’autorité motrice. Un `ActivityResult` indique terminé/refusé/annulé et la raison ; ne pas multiplier les booléens croisés. Chaque résultat de worker porte client + génération + jeton d’activité, comme les protections existantes. L’état pour la gate se lit sans verrou de session ; les événements et la persistance ne prennent pas le verrou de la gate en sens inverse. Pas de déplacement d’I/O lente dans `tick`.

### Ordre conseillé, par changements révisables

| Étape / module interne proposé | Sources actuelles et volume source | Interface et première limite sûre | Validation conservée |
|---|---|---|---|
| 1. `session_motion.py` | `SessionMotionGate:87–154`, **68 lignes** | Déplacement mécanique de la classe, import de compatibilité depuis `robot` ; aucun changement de politique ou d’état | `protection_session`, `self_righting`, réactions et mains ; garde statique adaptée au nouveau chemin autorisé |
| 2. `session_battery.py` | `:2095–2208`, **114 lignes** | `ChargeTracker.update(flags, voltage, now)`, `snapshot(now)` ; callbacks explicites pour journal/départ. D’abord déplacer le calcul pur du filtre, conserver la décision de retour | Tests batterie/charge de `test_robot.py:385–531` et `companion_always` |
| 3. `session_status.py` | `status:6691–6808`, **118 lignes**, puis diagnostic et effets dans le bloc de 282 lignes | `build_status(snapshot, now)` reçoit une vue immuable. Ne doit déclencher ni worker ni chargement de ressource | `robot`, `http`, `camera_effects` ; forme exacte du JSON et dates de péremption |
| 4. `session_connection.py` | Partie de **548 lignes**, état et nettoyage inclus | `connect/disconnect`, contexte/génération, écouteurs et santé de lien ; la session garde initialisation mémoire et réveil comme callbacks. Déplacer seulement la capture d’état avant de toucher à la fermeture | `connection` 8, reprises et Arrêt dans `protection_session` ; worker d’une ancienne connexion ignoré |
| 5. `session_camera.py` puis `session_hands.py` | Caméra `:5847–5867,5876–5917`, mains dans **887 lignes**, capture `:6602–6627` | Une seule autorité sur le mode caméra ; workers bornés hors verrou. `HandSession` possède enrollment/jetons, reçoit mémoire/événements via ports explicites | `mains_session` 57, `regard_session` 39, `camera_effects` 19 ; Arrêt par signe sans deadlock |
| 6. `session_games.py`, `session_programs.py` | Jeux **521 lignes**, programmes **173** | `start/input/tick/cancel/snapshot` ; service de réservation des cubes partagé et restauration par identité physique | `game_session`, `jeux_session`, `program_session`, `program_flow`, cubes3 |
| 7. `session_cubes.py` et `session_world.py` | Radio/perception/jeu physique **1 081 lignes**, stockage/monde **200** | Séparer liaison radio et sélection de jeu, observations et faits persistés. Événements datés et source explicite ; pas d’accès direct au cerveau dans le codec | `cubes_session`, `cube_play`, `nv_storage`, `monde`, localisation et reprise après remplacement de slot |
| 8. `session_navigation.py`, `session_charger.py`, `session_recovery.py` | Navigation **146**, chargeur **858**, redressement **185**, docking firmware **294** | Commencer par structures d’état typées et `cancel`, puis transférer un automate à la fois. Services partagés pose/caméra/gate ; restauration de protection dans chaque sortie de manœuvre | `navigation_session`, `docking`, `charger_exit`, `edge_raw`, `self_righting`, protection de session ; essais supervisés requis pour toute modification de mouvement |
| 9. `session_life.py`, `session_memory.py`, `session_expression.py`, `session_learning.py` | Vie/mémoire/événements **882**, expressions **450**, apprentissage **572**, cycle de vie **147** | Les décisions, données et ressources restent locales. Les expressions produisent un clip/intention, pas un accès libre aux moteurs. Persistance par service, opérations asynchrones identifiées | Vie, mémoire, naissance, voix, secousses, besoins et corps ; invariants de confidentialité |
| 10. `session_activities.py`, `session_commands.py` | Commandes **650**, orchestration compagnon/recherche **733**, suivi/regard **358**, rencontre **201**, inscription/voix **144** | Extraire les handlers par domaine après leurs contrôleurs. Conserver validation synchrone et ordre Arrêt → annulations → activité ; catalogue explicite de commandes | Contrats `robot`/`http`, activités, erreurs françaises et reprise du compagnon |

Les volumes indiquent des blocs sources et se recoupent parfois avec un sous-ensemble caméra/statut ; ils ne sont pas une promesse de taille des nouveaux modules. Les étapes 1–3 peuvent retirer environ **250–300 lignes de `robot.py`** en 2–3 jours cumulés, avec **presque aucune réduction du total de production**. La suite est un chantier d’environ 15–25 jours selon l’ampleur des interfaces, non additionnable mécaniquement aux extractions PyCozmo. Ne pas viser arbitrairement un nombre final de lignes avant d’avoir séparé les états.

**Plus petit premier changement sûr :** déplacer les 68 lignes de `SessionMotionGate` sans modifier une signature, garder le nom importable depuis `cozmonaute.robot`, et mettre à jour le contrôle statique qui autorise la frontière de transport. Ensuite isoler le filtre de tension dans un objet testé avec horloge fournie. Cela réduit le risque de réécrire simultanément connexion, ordonnanceur, sécurité et personnalité.

Lors du découpage de `_watchdog:10012–10100`, préserver d’abord **l’ordre actuel** des ticks et leurs garde-fous. Un ordonnanceur générique de tâches, ou une conversion async globale, n’est pas nécessaire au portage. La fermeture `:10154–10291` doit annuler tous les contrôleurs, workers et baux ; la déplacer avant qu’ils possèdent leur état rendrait les oublis plus probables.

## 7. Recommandation classée et économie attendue

Les gains concernent uniquement les lignes de **production** encore maintenues dans Cozmonaute ; tests déplacés exclus. Les estimations incluent les façades et politiques conservées, avec les frontières détaillées au §4. La somme n’inclut pas les sous-totaux répétés dans les paragraphes.

| Rang | Lot | Gain net estimé | Effort | Risque / condition de passage |
|---:|---|---:|---|---|
| 1 | A1 : sender, reçus, brut, slots, rendu | **200–240** | 2–4 j | Moyen ; octets et fermeture caractérisés, version amont épinglée |
| 2 | A2 : réutiliser la mémoire des bords existante | **165–175** | 1–2 j | Faible à moyen ; garder d’abord la politique de grâce locale |
| 3 | A5 : clips et audio génériques | **350–500** | 4–7 j | Moyen à élevé ; démarrer par 150–250 lignes de primitives, extension après parité sonore |
| 4 | A3 : exécuteur et baux injectables | **450–600** | 6–10 j | Élevé ; découpler la politique dans l’app avant transfert |
| 5 | A4 + filtre A2 : état frais, pose, statistiques caméra | **80–145** | 3–5 j | Moyen ; aucun changement de politique de reprise, d’ordre des callbacks ou de seuil |
| 6 | A6 : machine à états de redressement | **70–95** | 1–2 j | Moyen ; gain faible, paramètres et autorisation locale conservés |
| | **Lots 1–6** | **1 315–1 755** | **17–30 j** | Cible conditionnelle, pas un résultat déjà obtenu |
| 7 | Simulateur générique | **1 750–1 900** | 5–8 j | Moyen ; avantage de maintenance important, presque aucun allègement du runtime réel |
| 8 | A7 : géométrie, navigation, regard | **700–950** | 9–15 j | Optionnel ; profils et calculs purs séparés |
| 9 | Suivi de chemin firmware | **0 acquis ; 100–180 potentiels** | 3–5 j de faisabilité | Élevé ; preuve de préemption/arrêt, télémétrie et arrivée avant remplacement |

Le total des six lots détaillés est **1 315–1 755 lignes**, soit 3,5–4,7 % des 37 252 lignes de production. Avec simulateur, la cible devient **3 065–3 655 lignes** (8,2–9,8 %) ; les trois sous-lots optionnels ne sont pas nécessaires pour en tirer bénéfice. Ces fourchettes restent conditionnées à la parité : une incompatibilité nécessitant un adaptateur plus important réduirait le gain. Après chaque prototype, remplacer l’estimation par le diff net mesuré avant de planifier le lot suivant.

L’économie attendue **dans `robot.py` par ces seuls portages** est bien plus modeste : environ 100–250 lignes de suivi d’état, adaptation et calculs. Le reste des économies concerne les modules périphériques. La baisse massive de la taille de `robot.py` vient du découpage interne, pas d’une migration de toutes ses activités vers le firmware.

Ne rien supprimer immédiatement au titre d’un vieux jeu ou d’un seuil redondant. `DESIGN.md:44–47` retire certains jeux de l’interface mais maintient les épisodes historiques ; la disparition d’une carte n’établit pas l’absence d’utilisateurs du backend. Le seul « abandon » recommandé sans étude produit supplémentaire est celui des copies et correctifs privés **une fois leur remplacement démontré**.

## 8. Questions à trancher par le propriétaire

Ces questions restent ouvertes ; elles ne bloquent pas les mesures ni les petits découpages locaux.

1. **Licence du code transféré.** `third_party/pycozmo/LICENSE.md:1–21` porte MIT. Aucun fichier de licence propre à Cozmonaute n’a été trouvé à la racine par cet inventaire. Confirmer les droits et la licence souhaitée pour chaque contribution, les avis à conserver et la provenance historique avant transfert. La licence de la bibliothèque ne règle pas les droits des médias, des templates et des captures.
2. **Politique du fork.** Le fork accepte-t-il des API de sécurité, un simulateur et des extras OpenCV/Pillow/NumPy, ou doit-il rester plus bas niveau ? Qui maintient les contrats et décide des ruptures ? Souhaite-t-on proposer ces changements au projet d’origine, ou maintenir seulement ce fork ?
3. **Épinglage et livraison.** Garder le sous-module épinglé, y compris en développement editable, ou passer à une version publiée ? Recommandation provisoire : conserver l’épinglage du gitlink pendant les migrations, mettre à jour un lot à la fois ; une roue publiée peut venir ensuite avec une matrice de compatibilité. Aucun besoin de supprimer le sous-module pour obtenir les premiers gains.
4. **Compatibilité temporelle et sonore.** Préserver strictement la grille historique à 33 ms et le mixage actuel, ou accepter une évolution vers 30 Hz exact et la sémantique Wwise du fork ? Quelle écoute et quelles références matérielles valident ce changement ?
5. **Profil de sécurité historique.** Quelle étape permettra d’unifier ses tolérances avec le profil strict ? Le portage ne vaut pas autorisation de changer les comportements décrits dans `protection-mouvements.md:275–311`.
6. **Matériel visé.** Version 2381 uniquement, ou plusieurs versions/corps ? Les acquittements, le brut, les slots et les flags doivent rester déclarés « vérifiés sur ce profil » sans supposer une négociation de schéma inexistante.
7. **Délégation firmware.** Le suivi de chemin mérite-t-il une campagne dédiée au sol pour mesurer arrêt, délai réseau, état de fin, dérive et perte d’origine ? Docking cube et chargeur sont deux objectifs distincts ; quel niveau de preuve justifierait de retirer un contrôleur hôte ?
8. **Données de tests et dépendances.** Quelles traces matérielles peut-on publier, et sous quelle forme anonymisée ? Quels extras et quelle version minimale de Python le fork accepte-t-il ? Maintenir les ressources propriétaires préparées localement, jamais empaquetées avec les tests publics.

## 9. Vérifications et limites de l’étude

Comptage statique par Python standard, lecture AST des définitions de tests, comparaison des deux modules `edges`, inspection des API du fork épinglé et vérification de la partition exhaustive des 10 312 lignes de `robot.py`. Les références et les calculs du CSV ont été vérifiés sans importer l’application. Le contrôle d’existence demandé est `test -s docs/etudes/portage-pycozmo.md`.

**Non exécutés :** suites unitaires, tests UDP, validation visuelle, écoute sonore et essais physiques. Les nombres de tests ne signifient donc pas « tests passés ». Les jours et réductions futures sont des estimations d’ingénierie ; un prototype de l’exécuteur, une comparaison binaire des clips et des essais firmware sont encore nécessaires avant toute suppression de code. Seuls ce rapport et son petit tableau de mesures sont ajoutés.
