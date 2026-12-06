# Protocoles d'évaluation

> **Note.** Les scripts de validation, les enregistrements du robot et les relevés de mesure cités dans ce
> document ont servi à valider le projet ; ils sont conservés sur la branche de développement et ne font
> pas partie de cette branche.

*Spécification des essais de la [feuille de route](../ROADMAP-REALISME.md). Les seuils ci-dessous sont des
propositions : ils sont relus, puis figés **avant** les essais. Un seuil changé après avoir vu les résultats fait un
nouveau protocole, avec une nouvelle série d'essais.*

## Règles communes

- Chaque essai est consigné (date, personne, éclairage, version du code, résultat) dans un rapport local séparé, hors du dépôt ; les traces brutes restent locales.
- On distingue toujours « testé hors ligne » (traces rejouées, robot simulé) et « vérifié sur robot ».
- Un critère porte sur des essais **nouveaux** : ni ceux qui ont servi à régler, ni ceux de l'enrôlement.
- Chaque protocole dit ce qui se passe en cas d'échec : poursuite, nouveau réglage (une fois), ou abandon du chantier.

## Latence

Le délai se mesure entre deux horodatages du PC, par voie :

| Voie | Départ | Arrivée |
|------|--------|---------|
| Radio (cube) | réception de `ObjectTapped` ou `ObjectMoved` | envoi de la première commande de la réaction (lumière, animation) |
| Toucher | détection du toucher par `RobotSession` | envoi de la première commande de la réaction |
| Caméra | date de l'image où l'objet ou le visage est détecté | envoi de la première commande de la réaction |

Le délai jusqu'au mouvement visible du robot (Wi-Fi + robot) est mesuré une fois à part, par vidéo à 60 images par
seconde, pour savoir ce qu'il ajoute.

| Voie | Objectif proposé | Mesure |
|------|------------------|--------|
| Radio | ≤ 300 ms au 95e centile | 50 essais |
| Toucher | ≤ 300 ms au 95e centile | 50 essais |
| Caméra | pas d'objectif en v1 : la surveillance des cubes tourne toutes les 1,5 s ; mesurer et décider s'il faut la changer | 50 essais |

## Gestes sur les cubes

Les réactions aux tapes et aux secousses utilisent les classifieurs en continu. Les seuils de secousse sont provisoires. Les autres gestes restent désactivés sans validation externe explicite : rappel et précision d’au moins 0,9, au plus un faux déclenchement par 10 min, sur des essais nouveaux (deux personnes, vingt essais chacune par geste). Un mouvement non validé ne doit pas recevoir de réaction spécifique. Ces contrôles se réalisent hors de l’application ; aucun outil de collecte n’est livré.

## Gestes de la main (étapes 0 et 6)

- **Enrôlement** : séance A, la personne fait chaque geste.
- **Test** : séance B, un autre jour, 3 éclairages (jour, lampe, pénombre), distances de 30 et 60 cm.
- **Contenu** : 20 essais par geste connu ; 40 gestes non enrôlés ; 10 minutes de mouvements de main ordinaires (parler,
  boire, montrer) ; 5 minutes sans main.
- **Mesures** : reconnaissance par geste, rejet des gestes inconnus, déclenchements intempestifs par minute, comparés en
  gris et en couleur.
- **Étape 0 (faisabilité)** : go si, sur au moins 5 gestes, reconnaissance ≥ 0,85, rejet des inconnus ≥ 0,9 et au plus
  1 déclenchement intempestif par 10 minutes ; sinon le chantier est mis en attente.
- **Étape 6** : mêmes seuils, avec la version intégrée et une deuxième personne.

## Modèle du monde (étape 2)

20 scénarios sur robot : cube déplacé hors de vue, cube retiré, robot soulevé et reposé ailleurs, cube revu ailleurs,
redémarrage avec et sans chargeur connu.

**Critère** : aucune réponse qui affirme comme actuelle une position non observée (0 sur 20) ; état et validité du
repère justes dans au moins 19 scénarios sur 20.

## Mémoire (étape 3)

- Chaque portée d'effacement : aucune trace restante (requête directe sur le fichier, index compris).
- Par MCP : 20 questions sur des événements connus ; l'événement attendu figure dans les 5 premiers résultats au moins
  18 fois ; chaque résultat porte source, nature, confiance et date.
- Aucune interprétation renvoyée avec la nature `observation` (0 cas).

## Piles (étape 5)

- 20 piles de 2 cubes, à différentes distances et orientations.
- 20 essais de chaque contre-exemple : cubes alignés dans l'image mais éloignés en profondeur ; cube tenu à la main
  au-dessus d'un autre ; cubes côte à côte ; cube posé sur un autre objet.
- **Critère** : au moins 18 piles détectées sur 20, au plus 1 faux positif sur les 80 contre-exemples.

## Visages (étapes 0 et 4)

- **Personnes** : toutes celles du foyer enregistrées (séance A) ; au moins 3 personnes non enregistrées.
- **Test** (séance B, un autre jour) : 0,5, 1 et 1,5 m ; face et trois quarts ; 3 éclairages ; 20 passages par
  personne et condition.
- **Mesures** : détection par distance ; reconnaissance des personnes enregistrées ; inconnus classés « inconnu » ;
  confusions entre personnes enregistrées.
- **Critère** : détection ≥ 0,95 jusqu'à 1,5 m ; jusqu'à 1 m, reconnaissance ≥ 0,9, inconnus rejetés ≥ 0,95, confusion
  entre personnes enregistrées ≤ 0,02. En dessous, la reconnaissance est réservée à 0,5 m et INT-01 / INT-02 sont
  revus.
- **Vie privée** : aucune empreinte d'un participant non enregistré n'est conservée après l'essai (inspection du
  dossier des visages).

## Main tendue (étape 0)

Avec le protocole des gestes : 20 mains tendues qui approchent de 60 à 30 cm, 20 mains qui passent sans approcher,
20 mains fermées. **Critère** : main tendue détectée ≥ 0,9, au plus 1 détection à tort sur les 40 autres.

## Regard (étape 4)

Le [raccordement de session](regard-personnes-session.md) est disponible. `regard.latency_estimate_ms` est une
estimation observation PC → envoi + tampon, pas une mesure du retard visible. Conserver la date d’entrée caméra,
les `ReactiveFace.samples` (`requested_at`, `selected_at`, `sent_at`, `frames_ahead`), le point et la vidéo.
Le protocole détaillé de [validation réactive](../faisabilite/regard.md#validation-du-chemin-réactif-sur-robot)
distingue premier regard, repos stabilisé et sortie de son. Les constantes de fraîcheur, de relais et d’avance restent
provisoires ; les tests synthétiques et simulateur ne valident aucun percentile sur robot.

- **Mesure** : vidéo à 60 images/s de l'écran de Cozmo et d'un doigt qui bouge devant la caméra ; retard entre le
  mouvement du doigt et celui des yeux, 30 mouvements, avec et sans le mode visage réactif.
- **Critère** : retard ≤ 250 ms au 95e centile sans son en cours, avec le mode réactif ; son toujours fluide quand un
  son démarre juste après (10 essais, aucun trou audible). Sinon, suivi des yeux réservé aux cibles lentes (REG-04).

## Écoute du nom (étape 4)

- **Mesure** : 50 appels du nom par 2 personnes, à 1 et 3 m du micro ; 1 heure de conversation ordinaire et de
  télévision sans le nom.
- **Critère** : nom reconnu ≥ 0,85 à 1 m ; au plus 1 détection à tort par heure. Aucun paquet réseau émis par la
  reconnaissance pendant l'essai (contrôle du trafic).

## Couleurs (étape 6)

5 couleurs franches (rouge, vert, bleu, jaune, blanc) sur 3 objets chacune, à 20 et 40 cm, sous 3 éclairages, 10
présentations par cas. **Critère** : ≥ 0,85 par couleur ; sinon le vocabulaire est réduit aux couleurs qui passent.

## Objet en mouvement (étape 4)

Robot immobile : 20 objets sans marqueur déplacés devant la caméra entre 20 et 60 cm ; 10 minutes sans mouvement
(lumière qui varie, personne qui passe au loin). **Critère** : objet suivi au moins 2 s dans ≥ 0,8 des essais ; au plus
2 déclenchements à tort sur les 10 minutes.

## Contact du bras (étape 6)

20 contacts d'une main ou d'un poing avec le bras qui se lève lentement, 20 levées sans contact. **Critère** : contact
détecté ≥ 0,9, au plus 1 à tort ; le bras redescend en moins de 300 ms après le contact.

## Charge de calcul (étape 0)

Sur le PC de la personne : charge d'un cœur et images traitées par seconde avec visages, main, marqueurs et suivi
actifs, 5 minutes, puis avec les points du corps et des lèvres pour les signes ; pendant ce temps, aucune connexion
réseau ne doit partir des bibliothèques de vision (contrôle du trafic, ETH-12). **Critère** : ≥ 14 images/s traitées,
cœur le plus chargé ≤ 80 %. Sinon, alternance des détecteurs (une image sur deux pour la main) puis nouvelle mesure.

## Précision des poses (étape 0)

Un cube posé à des positions connues (règle) à 20, 30, 40 et 60 cm, de face et à 45°, 10 mesures par position.
**Résultat** : erreur de position et de hauteur par distance et par angle, qui fixe les coefficients d'incertitude du
modèle du monde et la distance maximale d’approche protégée.

## Fréquences et débits (étape 0)

Fréquence des états du robot, débit de l'accéléromètre des cubes et délai d'arrivée des images, mesurés sur 5 minutes ;
ils servent de base aux objectifs de latence.

## Signes (étape 6)

- **Préalable** : vocabulaire et réactions choisis avec des personnes sourdes signantes (ETH-11) ; chaque participant
  donne son accord pour l'usage des points de ses signes.
- **Apprentissage** : séance A, chaque personne qui signe enregistre les signes du vocabulaire (3 à 5 démonstrations).
- **Test** : séance B, un autre jour, 3 éclairages, à 0,6, 0,8 et 1 m, personne assise face à Cozmo ; 20 occurrences de
  chaque signe, isolées ; 40 signes hors vocabulaire ; **10 minutes de conversation en LSF entre deux personnes**, à
  côté de Cozmo, sans s'adresser à lui ; 10 minutes de gestes ordinaires.
- **Mesures** : reconnaissance par signe et par distance ; rejet des signes hors vocabulaire ; réactions à tort pendant
  la conversation et les gestes ; part des cas où les mains sortent du champ.
- **Critère** : reconnaissance ≥ 0,9 et rejet ≥ 0,9 jusqu'à la distance retenue ; au plus 1 réaction à tort par
  10 minutes de conversation entre personnes ; sinon le vocabulaire est réduit aux signes qui passent, ou la distance
  ramenée à celle qui passe.
- **Avis** : les participants sourds jugent les réactions de Cozmo et les textes de l'interface (oui / à revoir).

## Limites des moteurs (étape 0)

Tête et bras commandés de bout en bout à vitesse croissante, 10 fois par réglage, en relevant angle ou hauteur dans les
états du robot. **Résultat** : vitesses et accélérations atteignables sans dépassement ni vibration, qui deviennent les
limites du format d'animation.

## Haut-parleur (étape 0)

Balayage de fréquences de 100 Hz à 10 kHz et sons de niveaux croissants joués par Cozmo, enregistrés à 30 cm par un
micro de téléphone. **Résultat** : bande utile (à −10 dB du maximum), niveau maximal sans distorsion audible ; ils
bornent la conception des sons.

## Fluidité (étape 4)

10 minutes de compagnon avec réactions fréquentes : trames manquantes ou en retard dans le flux, saccades visibles du
visage (vidéo à 60 images/s), son haché. **Critère** : aucune trame manquante, aucun trou audible ; une interruption se
voit dans le délai de l'avance du flux plus 100 ms.

## Lisibilité des expressions (étape 4)

12 personnes qui ne connaissent pas Cozmo voient et entendent 7 réactions (joie, curiosité, surprise, tristesse,
colère, peur, fatigue), 3 fois chacune dans un ordre aléatoire, puis choisissent une émotion dans la liste. **Critère** :
chaque émotion reconnue par au moins 70 % des réponses (le hasard est à 14 %) ; une émotion confondue est revue.
Variante : le son seul, puis l'animation seule, pour savoir ce qui porte l'émotion.

## Validation de la vague 7 — voix, parole et éditeur

**État au 30 novembre 2026** : session et interface implémentées sur `develop`, validation automatisée réussie
sur `06c644b`. Après rétablissement du Wi-Fi, la première série technique sur Cozmo réussit ses 13 contrôles.
Le son à 15 % est jugé « un peu faible » ; après comparaison à 20 %, 25 % puis 30 %, la personne retient
30 % pour les essais, avec un son jugé propre. Les critères acoustiques complets restent ouverts.
Le bilan (archive hors du dépôt) consigne les preuves hors robot ; le
suivi des premiers essais (archive hors du dépôt) distingue les résultats réels,
le retour d’écoute, les répétitions simulées et le blocage réseau initial.

### Préparation hors robot

Créer un jeu d’écoute reproductible (sept émotions et babillage, trois prises chacun) :

```bash
.venv/bin/python scripts/ecouter_vocalises.py /tmp/cozmonaute-vague7-ecoute --variants 3 --seed 0
```

Le dossier contient 24 WAV mono à 22 320 Hz et `reperes.json` (paramètres, graines, début, pic et fin).
L’écoute dans le navigateur ou sur un ordinateur aide au réglage ; elle ne valide pas le haut-parleur de Cozmo.
Le corpus mesuré le 29 novembre est décrit dans
un relevé local conservé hors du dépôt.

### Première série courte

`scripts/valider_vague7_robot.py` prépare une série de contrôle technique : huit sons synthétisés
(sept émotions et babillage) au volume matériel de 15 %, sauvegarde/réouverture d’une création,
aperçu, lecture des cinq pistes, puis interruption audio et moteur par Arrêt. Le réveil ordinaire
à la connexion conserve le volume initial de la session (25 %), puis les essais passent à 15 %.
Les mouvements de l’essai se limitent à environ 6° de tête et 5 mm de bras depuis la pose mesurée,
avec retour à cette pose. Les roues ne sont pas commandées. La télémétrie est surveillée pendant les essais ;
une liaison périmée, un mouvement de roues, un soulèvement, un bord ou une batterie trop faible interrompt la série.

Répéter d’abord sur le simulateur, avec un chemin de rapport neuf :

```bash
.venv/bin/python scripts/valider_vague7_robot.py --simulate --report /tmp/vague7-simulation.json
```

Une fois l’accès au robot rétabli et le sol dégagé confirmé :

```bash
.venv/bin/python scripts/valider_vague7_robot.py --robot-ip 172.31.1.1 --report /tmp/vague7-robot.json
```

Le mode robot vérifie d’abord l’accès réseau, puis suspend le service utilisateur `cozmo-console.service`
pour utiliser le code du checkout courant et des données isolées. Pendant les essais, la console habituelle
expose le statut et Arrêt, les autres commandes sont refusées. Le service est rétabli en fin de session,
avec Arrêt demandé pour empêcher une reprise spontanée du compagnon. SIGINT/SIGTERM annulent également la série.
Le rapport distingue strictement `simulation` et `robot`, garde l’empreinte du script et ne certifie
ni l’écoute ni l’acoustique. Cette série ne vérifie pas encore les quatre paliers de parole,
la personnalité vocale persistante, les réactions automatiques ni la fluidité sur dix minutes.

Pour comparer des niveaux sonores sans pistes de moteurs, le mode `--audio-only` garde aussi le réveil immobile
et utilise le premier volume dès la connexion. Les volumes de cette première série sont bornés à 30 %,
niveau essayé à la demande de la personne puis retenu pour les prochains essais :

```bash
.venv/bin/python scripts/valider_vague7_robot.py --audio-only --volumes 20 25 --emotions joie curiosite fatigue --report /tmp/vague7-comparaison-volumes.json
.venv/bin/python scripts/valider_vague7_robot.py --audio-only --volumes 30 --emotions joie curiosite fatigue --report /tmp/vague7-volume30.json
```

Le rapport nomme chaque contrôle avec son volume. La pause initiale de reconnexion automatique de la console
habituelle est conservée à la restauration. Un échec conserve son instantané de connexion et de télémétrie.

### Séance sur Cozmo, à réaliser ultérieurement

Consigner la révision, le robot, les réglages de voix et de volume, la distance du microphone et les conditions
d’enregistrement. Utiliser une mémoire et un dossier de créations isolés pour préparer les stades et les
effacements, sans changer la mémoire personnelle. Commencer sans mouvement, puis utiliser seulement la tête et
le bras, robot au sol dans un espace dégagé. Les timelines v2 n’utilisent pas les roues.

| Volet | Essais et traces attendus | Condition de clôture |
|-------|---------------------------|----------------------|
| N4, acoustique | Jouer les sept émotions et le babillage ; enregistrer à 30 cm ; mesurer bande utile, niveau et distorsion selon « Haut-parleur » | Bornes acoustiques relues puis figées avant la série de validation ; rapport acoustique disponible |
| N4, lisibilité | Son seul, visage seul, puis ensemble, selon « Lisibilité des expressions » | Chaque émotion reconnue dans au moins 70 % des réponses ; une émotion confondue est revue |
| N4, synchronisation | Filmer à 60 images/s dix réactions avec leur son ; comparer le pic sonore aux changements des yeux et aux mouvements ; noter séparément les clips trop courts | Décalages observés et incertitude consignés ; seuil perceptif fixé avant la série, puis évalué ; l’alignement des paquets ne vaut pas mouvement physique atteint |
| N4, silence et Arrêt | Couper les vocalisations avant une réaction et pendant sa préparation ; vérifier les sons propres conservés ; interrompre une réaction et une création | Respect du volume courant, absence de vocalise désactivée et arrêt commun ; délai visible selon « Fluidité » |
| L2, progression | Avec mémoire isolée, préparer les quatre paliers ; vérifier mots réellement exposés, prénom enregistré, repli sans Piper et affichage du vocabulaire daté | Réaction conforme au palier ; aucun prénom effacé réutilisé ; aucune utilisation mémorisée après une parole annulée |
| N7, montage et lecture | Créer une animation avec les cinq pistes, courbes et sons ; prévisualiser, enregistrer, rouvrir, exporter puis jouer | Document conservé ; aperçu silencieux et écoute séparée compris ; rendu réel et limites appliquées consignés |
| N7, protections | Jouer depuis plusieurs poses mesurées ; Arrêt pendant préparation et lecture ; tenter de jouer pendant jeu, programme ou navigation | Refus des activités concurrentes, absence de commande de roues, arrêt commun et limites de tête/bras respectés |
| Fluidité | Dix minutes de compagnon avec réactions et paroles fréquentes | Critères de « Fluidité » satisfaits ; pas de trou audible ni de saccade inexpliquée |

Les limites de vitesse de tête/bras (60°/s et 60 mm/s), tolérances de pose (3° et 3 mm) et constantes acoustiques
restent provisoires jusqu’aux mesures correspondantes. Un échec reste visible dans le bilan ; un réglage impose
une nouvelle série avec les paramètres figés. Aucun résultat synthétique ou avis d’écoute sur ordinateur ne ferme
une ligne de validation physique.

## Boucle de continuité

Pour chaque scénario de [`boucle-continuite.md`](boucle-continuite.md), 10 répétitions sur robot avec la mémoire et
les états préparés, et 10 répétitions témoins avec mémoire et états vides.

**Critère** : la décision attendue est prise au moins 9 fois sur 10, et jamais dans les répétitions témoins.

## Non-régression du compagnon

### Câblage cubes et jeux du 28 novembre 2026

Les gestes supplémentaires exigent un rapport externe de seuils validés via `COZMONAUTE_CUBE_THRESHOLDS`. Les marges de
secousse `PROVISIONAL_SHAKE_ENERGY_FACTOR` et `PROVISIONAL_SHAKE_EXTRA_ALTERNATIONS` restent **provisoires** même si
les tests synthétiques passent. Ne pas confondre confiance du classifieur et force physique : le jeu reçoit pour
l’instant une force neutre.

Les tests de session vérifient découverte unique par type, persistance de couleur, séparation entre entrées de jeu et
sursaut, issue caméra de Cache-cache, fin des trois jeux, résultat unique, arrêt et relocalisation sans translation.
Les scénarios simulateur de `tests/test_jeux_session.py` vérifient départ et fin par jeu et une secousse radio vers le
compagnon. Ils ne remplacent ni les mesures de faux positifs, ni la validation des marqueurs et de l’incertitude sur
robot. Ils sont ignorés lorsque le sandbox interdit les sockets UDP.

Avec des états à zéro et une mémoire vide, les décisions du compagnon sont identiques à celles d'avant (tests et
traces existants rejoués).

### Découverte corporelle autonome

Vérifier sur robot la tête et le bras, sous surveillance, sans déplacement des roues. Arrêt, posture dangereuse, télémétrie ancienne et budget épuisé doivent bloquer ou interrompre chaque essai. Les détails sont dans [corps-session.md](corps-session.md).

## Validation autonome sur chargeur, sans roues (3 décembre 2026)

`scripts/valider_robot_autonome.py` réalise une séance non supervisée, limitée par défaut à 20 minutes,
avec un rapport JSON à chemin neuf obligatoire. Le robot reste sur son chargeur pendant toute la séance.
Le garde est installé avant le démarrage du client et n’autorise qu’une liste explicite de paquets
(tête/bras bornés, visage, son, lumières, caméra, cubes, lectures d’état et arrêts). Tout autre paquet
interrompt la séance avant son envoi, y compris les actions firmware de placement, prise, roulade,
alignement, trajectoire et franchissement de bord. L’annulation d’urgence du docking reste autorisée ;
les écritures de stockage firmware et la désactivation de la protection des bords sont refusées. Le compagnon, l’exploration et les apprentissages avec roues restent désactivés.
L’absence du drapeau `IS_ON_CHARGER` initial interdit le réveil ; une sortie du chargeur, un soulèvement,
une chute, un bord, des roues mesurées en mouvement ou une télémétrie périmée de plus d’une seconde
provoquent immédiatement Arrêt et l’annulation des animations. Le rapport conserve la chronologie des drapeaux.

La tête reste entre −12° et 18°, le bras entre 32 et 48 mm. Les déplacements directs passent par le
MotionGate à 0,15 rad/s au plus et les clips sont contrôlés à 20°/s et 20 mm/s au plus. Le réveil et
le sommeil emploient les clips de cycle de vie sans pistes motrices. Les essais H1 renouvellent
explicitement leur bail après contrôle de sûreté jusqu’à la cible (tolérance de 0,25° ou 0,25 mm)
ou la limite de durée consignée, puis le terminent sans couper les moteurs. Le visage procédural
est désactivé avant chaque sommeil ; l’image finale reste affichée même après une confirmation
tardive de fin d’animation. Le sommeil n’est déclaré que si une image a effectivement été envoyée. Le spectacle cadeau reprend
l’expression du catalogue avec une petite chorégraphie tête/bras bornée ; son déclenchement social
reste non vérifié, puisque le compagnon reste éteint. Après un Arrêt terminal ou l’expiration du budget,
seule la dernière image silencieuse du sommeil peut être envoyée, si la posture sur chargeur est encore sûre.

```bash
.venv/bin/python scripts/valider_robot_autonome.py --simulate --stop-port 41001 --report /tmp/autonome-simulation-neuf.json
.venv/bin/python scripts/valider_robot_autonome.py --volume 30 --report /tmp/autonome-robot-neuf.json
```

Les douze contrôles couvrent connexion et télémétrie, réveil/sommeil, essais corporels H1 tête/bras,
caméra grise puis couleur (20 secondes chacune, encodage reçu consigné), pipelines visage et mains,
sept émotions et babillage, création v2 à cinq pistes avec Arrêt et reprise, expression cadeau,
diagnostic radio des cubes, mémoire et Arrêt/restauration de console. Chaque verdict vaut `reussi`,
`echoue` ou `non_verifiable`, avec ses mesures. Sans modèles locaux utilisables, les mains restent
`non_verifiable` ; sans réponse de cube, le diagnostic reste également non vérifiable. Les temps des
pipelines et les détections sont consignés sans attendre de visage ou de main ; une latence de regard
absente reste explicitement non vérifiable. Les images ne sont pas enregistrées.

La mémoire réelle par défaut est `~/.local/share/cozmo-console/memoire/<serial>.sqlite` ; `--memory`
permet de choisir un fichier ou un dossier. L’original est ouvert en lecture seule et copié, journal SQLite
compris, dans le dossier privé du rapport ; seuls ces fichiers isolés reçoivent les écritures de séance.
La simulation prépare une histoire synthétique. Les rappels concernent chaque personne connue de la copie ;
les sorties du lecteur MCP sont contrôlées avec le partage des noms désactivé. Le rapport n’exporte que des
alias « personne N » dans les textes libres (frontières de mots, sans modifier les clés ni les valeurs
d’énumération du rapport), les nombres d’épisodes et les sources des réflexions de nature « interprétation ».
Il conserve aussi révision, empreinte du script, série du robot, paquets et tensions de début et de fin.

Sur robot, la console habituelle est arrêtée par `systemctl --user`, puis remplacée temporairement par
le statut et Arrêt sur **127.0.0.1:8766**. Seul `POST /api/command/stop` est autorisé ; SIGINT et SIGTERM
interrompent aussi la séance. La console est restaurée dans `finally`, puis reçoit Arrêt ; sa pause
initiale de reconnexion est conservée, comme pour le validateur de la vague 7. Le simulateur possède
sa propre adresse de boucle locale ; si le port 8766 est occupé, il choisit automatiquement un port
libre dans 41000–41019. Le robot réel conserve exclusivement le port 8766. Le délai de première
télémétrie commence à la connexion, indépendamment du temps d’arrêt du service. Si la séance
s’arrête avant la mesure de latence d’Arrêt, ce contrôle reste non vérifiable, sauf échec de restauration.

Cette séance ne valide ni reconnaissance des visages, mains, signes ou couleurs, ni toucher et taps,
ni perception, écoute, lisibilité des émotions ou qualités physiques déduites d’images synthétiques.
Elle ne valide aucun déplacement avec roues, sortie/retour au chargeur, docking, exploration, D3,
poussée ou empilement. Les compteurs de paquets, télémétries et sorties logicielles constituent des
traces techniques ; ils ne certifient aucun résultat perceptif. Une interruption conserve les contrôles
non exécutés comme non vérifiables. Les tests de répétition UDP sont ignorés si le sandbox interdit la boucle locale.


## Secousses du corps de Cozmo — 3 décembre 2026

Les seuils restent provisoires ; les scénarios synthétiques ne constituent pas une validation physique indépendante.

Règle **provisoire** : RMS vectorielle après retrait de la gravité > 5 000 mm/s² **et** pic de norme gyro
> 2 rad/s sur les derniers 0,5 s, trois échantillons consécutifs. La gravité suit seulement les échantillons
calmes. Le réfractaire vaut 1,5 s et le réarmement exige 0,5 s de calme, afin de ne pas recompter une longue
secousse. Tout trou > 0,25 s efface la fenêtre. Un mouvement commandé des roues, de la tête ou du bras
inhibe la fenêtre, sans exclure le portage. Le verrou d’épisode et le réfractaire survivent à ces exclusions.
La protection commune observe les commandes acceptées et prévoit 0,25 s de stabilisation (provisoire).
Les vitesses de roues mesurées pendant les secousses peuvent être non nulles sans commande ; elles ne
doivent pas inhiber le détecteur. La fenêtre est bornée à 128 échantillons.

Les tests synthétiques couvrent cinq secousses séparées et les contrôles calmes, avec le cerveau et la protection réels. Des séries physiques indépendantes restent nécessaires : tapes, chocs isolés, portage doux, mouvements commandés et faux positifs.

La mesure PC initiale donnait environ 475 ms de synthèse par vocalise et 150 ms de construction de clip
par réaction. Les sursauts et secousses utilisent maintenant un cache borné préparé par le travailleur de
connexion hors verrou de session, après la transition de réveil et uniquement pour le stade courant.
Un changement de stade prépare ses trois réactions à la demande ; la déconnexion annule et rejoint le travailleur.
Le test à horloge/client factices mesure 2 ms jusqu’au premier paquet
avec 2 ms injectées dans l’annulation ; il vérifie qu’aucune synthèse ni construction ne se produit pendant
la détection. Ce n’est pas une mesure de latence physique. Sur le robot, relever le journal `robot.latence`
au niveau INFO et filmer le geste et l’écran pour mesurer aussi Wi-Fi, tampon et délai d’affichage.
Tester Arrêt juste avant/après la détection et vérifier qu’aucun paquet de réaction ne suit le verrouillage.

Pour le cube de Réveille-moi, les marges provisoires passent de ×1,5 à ×1,25 pour l’énergie et de deux à une
alternance supplémentaire : seuil 0,625 g, cinq alternances dans 0,5 s, durée minimale 0,18 s. La détection
peut commencer cube en main, sans repos antérieur ; les tests synthétiques excluent une tape ou un choc
isolé. Cette modification des seuils du cube demande encore des essais physiques indépendants.


## Secousses vives — 4 décembre 2026

Le retour « J’ai secoué plusieurs fois mais Cozmo n’est pas très réactif » concerne l’expression et la
concurrence des comportements. La réaction d’alors ne bougeait ni la tête ni le bras : yeux pendant
0,8 s et vocalise. Le journal montrait aussi des tapes accumulées, des retournements et une intention de
repos, alors que les besoins repos et entretien étaient à zéro. Deux latences détection → premier paquet
étaient visibles : 2 et 53 ms. Cela ne mesure pas le délai entre le geste physique et la détection.

Les scénarios synthétiques couvrent neuf débuts, dont des gestes brefs et une longue secousse avec une pause calme. Les réactions passent par la session et les ticks du cerveau ; seuls les gestes forts récents autorisent les renouvellements.

Le déclenchement reste à trois échantillons, RMS > 5 000 mm/s² et pic gyro > 2 rad/s sur 0,5 s.
La fin d’épisode exige maintenant 1,5 s de calme continu ; les courts relâchements de la longue secousse
ne recomptent plus un début. La fenêtre forte exige RMS > 6 000 mm/s² et pic gyro > 2 rad/s ; sans
cette preuve pendant 2,5 s, le suivi cesse. Ce suivi d’épisode conserve la priorité et déclenche la
récupération ; il n’autorise pas à lui seul un renouvellement. Le signal « secoué maintenant » demande
aussi une accélération relative instantanée > 6 000 mm/s² et une norme gyro > 2 rad/s dans les dernières
0,25 s. Les clips de secousse et les expressions interruptibles tête/bras sans roues ne masquent pas l’IMU.
Une enveloppe synthétique de mouvement propre (accélération alternée ±1 600 mm/s², gyro 0,6 puis 1 rad/s)
ne crée pas de début et ne peut pas entretenir le suivi ; une secousse forte reste détectée pendant le clip.
Le plafond de six renouvellements interdit une boucle expressive illimitée. Tous ces seuils restent
**provisoires**, issus du même robot et de la même personne ; cette enveloppe n’est pas une mesure des
nouveaux gestes. Un nouvel essai doit relever leur bruit IMU à vide et tenu, filmer tête/bras et yeux,
puis mélanger gestes propres et vraies secousses pour vérifier les faux positifs et les épisodes manqués.

Les tests vérifient aussi les réactions malgré repos/entretien à zéro, la suppression des tapes et de
leurs effets d’humeur pendant la priorité, les retournements concurrents, Arrêt et la chute, ainsi que
Réveille-moi. Les clips muets sont préparés avec leurs pistes motrices dès la création de la session ;
le travailleur unique ne synthétise que trois vocalises pour le stade courant. La détection ne construit
aucune image, piste motrice ni vocalise. Les tests de protection de l’exception de portage sont décrits
[dans le contrat commun](protection-mouvements.md#exception-bornée-pour-les-secousses-4-décembre-2026).

Les tests vérifient les pauses sans relance, les épisodes brefs, les réactions sans moteurs et la libération des baux par les commandes explicites.

### Histoire naturelle des secousses et de la dépose — 4 décembre 2026

Le [contrat des réactions](cubes-jeux-session.md) décrit le sursaut, les relances seulement pendant
le geste fort, le moment sonné dans la main, puis un seul après-coup à la dépose. Le [cas C5](../use_cases/c-mains-toucher.md#c5-être-soulevé-porté-retourné-ou-secoué)
couvre aussi la secousse au sol et la dépose sans secousse. Les limites de protection ne changent pas.

Les tests synthétiques couvrent dépose après secousse, dépose sans secousse, secousse au sol,
secousse pendant l’après-coup, chute réelle, bref drapeau de dépose et Arrêt. Les seuils de début
restent 5 000 mm/s² et 2 rad/s, trois fenêtres hautes ; seuls les débuts après dépose sont filtrés.
Restent à vérifier physiquement : l’amplitude des oscillations, le petit grognement, les durées
perçues et le bruit IMU propre, ainsi qu’une vraie chute supervisée selon le protocole de sécurité.
