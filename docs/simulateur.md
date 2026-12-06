# Simulateur de Cozmo

Le paquet `cozmonaute/simulateur/` fournit un Cozmo simulé auquel Cozmonaute se connecte **exactement comme à un vrai
robot** : même client PyCozmo, même UDP, même port 5551, mêmes messages. Il sert à valider le comportement de la console
et du mode compagnon sans le robot : tests automatiques, essais à la main, reproduction d’un problème.

Il ne remplace pas la validation sur le robot. Les valeurs physiques sont des approximations choisies pour ressembler à ce
que Cozmonaute lit sur le vrai Cozmo (voir « Ce qui est simulé » et « Écarts connus ») ; elles ne disent rien de la
mécanique réelle.

## Lancer le simulateur et y connecter la console

```bash
# 1. Le robot simulé (laisser tourner ; Ctrl-C pour l’arrêter)
.venv/bin/python -m cozmonaute.simulateur --host 127.0.0.2

# 2. La console, dans un autre terminal
.venv/bin/cozmonaute --host 127.0.0.1 --robot-ip 127.0.0.2
```

Ouvrir ensuite `http://127.0.0.1:8766` et cliquer sur « Connecter ». Sans `--robot-ip`, saisir `127.0.0.2` dans le champ
d’adresse du robot (ou dans Réglages) avant de connecter. `--host` de la console reste l’adresse d’écoute de la page web ;
celle du simulateur est l’adresse du robot.

Toute adresse de la boucle locale convient (`127.0.0.1` aussi). Prendre une adresse dédiée, `127.0.0.2` par exemple,
évite tout conflit avec un autre programme qui occuperait déjà le port 5551 sur `127.0.0.1`.

Le simulateur affiche son état toutes les 5 s (`--quiet` pour s’en passer). Options :

| Option | Effet |
| --- | --- |
| `--host ADRESSE` | adresse d’écoute (défaut `127.0.0.1`) |
| `--serial N` | numéro de série du corps (défaut `0x51c0de00`, propre au simulateur) |
| `--battery 0..1` | charge de la batterie au départ (défaut 0,8) |
| `--charge-duration S` | durée du drapeau « en charge » une fois posé sur le chargeur (défaut 1800 s) |
| `--off-charger` | démarrer sur la table, devant le chargeur, plutôt que dessus |
| `--cubes 0..3` | nombre de cubes (défaut 3) |
| `--cube-slots 1..3` | capacité simultanée (défaut 3 ; réduire pour simuler un défaut) |
| `--markers FICHIER` | bibliothèque de marqueurs pour dessiner les symboles des cubes et du chargeur |

**Mémoire du robot.** La console garde une mémoire par numéro de série (naissance, personnes, cubes vus…). Le numéro par
défaut du simulateur n’est celui d’aucun robot réel : essayer le simulateur n’écrit rien dans la mémoire de son propre
Cozmo. `--serial 0x00c0ffee` (par exemple) se fait passer pour un robot précis, **mémoire comprise**.

## Ce qui est simulé

### Liaison

- Transport fiable de PyCozmo côté robot (`transport.py`) : réponse `Connect` à la trame de réinitialisation, numéros de
  séquence, acquittements, renvoi des paquets non acquittés au bout de 0,1 s, réponse aux pings, déconnexion propre
  (`Disconnect`, trame de fin) ou par silence du client pendant 5 s. Les paquets sont ceux de
  `pycozmo.protocol_encoder` et les trames celles de `pycozmo.frame` : les octets sont exactement ceux que PyCozmo
  décode.
- Présentation du robot : `HardwareInfo`, `FirmwareSignature` version 2381 (build `SIMULATOR`), `BodyInfo` avec le
  numéro de série choisi en réponse à `Enable`.
- Lectures NV : étalonnage de la caméra (les intrinsèques que Cozmonaute suppose), identifiants des cubes enregistrés
  (entrée `OMZC`, configurable avec `saved_cubes=`), « introuvable » pour le reste. Chaque lecture reçoit la longueur
  demandée, comme sur le robot.
- Après `SyncTime` : `RobotState` toutes les 33 ms environ, `AnimationState` avec lui une fois l’état d’animation
  demandé, annonces `ObjectAvailable` des cubes non connectés chaque seconde, `ObjectPowerLevel` des cubes connectés
  toutes les 10 s.

### Monde physique (`monde.py`)

Repère du monde en millimètres, angles en radians (sens trigonométrique). Le chargeur est décrit par la pose du robot
quand il y est posé (il recule dessus et regarde vers l’extérieur) ; par défaut au centre d’une table de 600 × 400 mm,
robot posé dessus, cubes devant lui.

- **Roues** : `DriveWheels` (avec accélération si elle est donnée), `TurnInPlace`, `TurnInPlaceAtSpeed`,
  `TurnInPlaceAtAngularSpeed`, `StopAllMotors`. Le robot garde la dernière consigne de roues **sans limite de temps** :
  le bail de 0,6 s est celui du client (Cozmonaute arrête les roues s’il n’est pas renouvelé), et c’est lui que les
  tests vérifient.
- **Tête et bras** : `SetHeadAngle`, `MoveHead`, `SetLiftHeight`, `MoveLift`, vitesse bornée (10 rad/s au plus, ou la
  vitesse et la durée demandées), butées réelles (−25° à 44,5°, 32 à 92 mm). Drapeaux `HEAD_IN_POS` et `LIFT_IN_POS`.
- **Batterie** : tension tirée de la courbe de Cozmonaute (`reactions.BATTERY_CURVE`, inversée). Hors du chargeur elle se
  décharge (environ 90 min au repos, trois fois plus vite roues à fond) et baisse un peu sous la charge des roues. Sur le
  chargeur elle lit 4,6 V avec `IS_ON_CHARGER` (0x1000), et `IS_CHARGING` (0x2000) pendant la durée de charge réglable.
- **Chargeur** : contacts tant que le robot est à moins de 15 mm de sa pose de charge, à peu près aligné. Le bord avant de
  la plateforme se lit comme un vide par le capteur de bord (comme les 22 mm observés sur le robot le 2026-11-12) :
  c’est pourquoi la descente du chargeur de Cozmonaute suspend la protection de bord, et le simulateur le reproduit.
- **Table et bord** : capteur de vide 20 mm devant l’origine du robot ; `CLIFF_DETECTED` (0x4000) quand il dépasse la
  table. Avec `EnableStopOnCliff`, le robot s’arrête dès que le capteur voit le vide en avançant, envoie `CliffEvent`
  puis `RobotStopped` ; reculer reste possible. Sans protection, le robot tombe quand son centre de gravité dépasse le
  bord (`fell_off`, il ne bouge plus).
- **Corps** : soulevé (`IS_PICKED_UP`, et le capteur de vide voit alors l’air), chute (`IS_FALLING`, `FallingStarted`
  et `FallingStopped`), orientation (`upright`, `upside_down`, `on_back`, `on_face`, `on_left`, `on_right`) rendue par
  l’accéléromètre et le tangage comme `reactions.orientation()` les interprète, tapes sur le corps (secousse brève de
  l’IMU, au-dessus des seuils de détection de PyCozmo et de Cozmonaute), `RobotPoked`.
- **Odométrie** : la pose envoyée suit `SetOrigin` ; reposé ailleurs, PyCozmo change de repère comme avec le robot.

### Cubes

Jusqu’à trois cubes (`Block_LIGHTCUBE1` à `3`, identifiants d’usine configurables) annoncés tant qu’ils ne sont pas
connectés. Le paquet `0x05` est décodé en `SetPropSlot` : identité sur quatre octets en petit-boutiste,
puis emplacement `0..2` sur un octet, préservé sans conversion en booléen. Une identité se connecte dans
l’emplacement demandé, en remplaçant seulement son occupant ; une identité nulle le libère. Les rapports
portent `object_id = slot`. Les trois emplacements fonctionnent simultanément par défaut, comme confirmé
par la sonde du 3 décembre 2026. L’ancien octet `1` cible toujours le même emplacement `1`.
Réduire `cube_slots` limite la capacité pour tester un refus, sans remapper les emplacements.
Le compagnon garde un seul cube ; le diagnostic explicite ouvre les trois connexions et permet Mémoire.
Évènements injectables : tape (`ObjectTapped`), déplacement
(`ObjectMoved` puis `ObjectStoppedMoving`), changement de face (`ObjectUpAxisChanged`), flux `ObjectAccel` toutes les
30 ms quand `StreamObjectAccel` le demande. Les lumières (`CubeId`, `CubeLights`, `SetCubeGamma`) sont acceptées et
gardées par cube.

### Caméra (`rendu.py`)

Après `EnableCamera`, 15 images par seconde en `ImageChunk` de 1000 octets, 320 × 240, en `JPEGMinimizedGray` comme le
robot (JPEG qualité 50 sans ses en-têtes, que PyCozmo remet). Vue synthétique : mur, table, sol plus sombre au-delà des
bords, cubes en boîtes claires avec leur marqueur sur chaque face, marqueur du chargeur. Perspective depuis la pose du
robot et l’angle de tête, avec les intrinsèques que Cozmonaute suppose (pas de distorsion).

Les symboles des marqueurs ne sont pas livrés avec Cozmonaute : ils viennent d’une bibliothèque locale, cherchée dans
cet ordre : option `markers=` (ou `--markers`), variable `COZMONAUTE_SIM_MARKERS`, puis la bibliothèque des ressources
préparées de PyCozmo (`markers.npz`). Le catalogue JSON de Cozmonaute (`marker-catalog-local.json`) et `markers.npz`
sont acceptés. Sans bibliothèque, les cubes sont dessinés sans symbole et `sim.markers_available` vaut `False` : les tests
qui en ont besoin sont alors ignorés.

Les visages ne sont pas dessinés : `inject_faces(session, [(x, y, l, h)])` remet une détection directement à la session.

### Animations et son

Le flux d’animation (`OutputAudio`, `OutputSilence`, `DisplayImage`, `AnimHead`, `AnimLift`, `AnimBody`, lumières,
`StartAnimation`, `EndAnimation`, `AnimEvent`) est accepté, compté et journalisé, sans rendu. Chaque paquet est
horodaté à sa réception (temps monotone et temps du monde). Les gros tableaux audio et image sont représentés par
leur longueur dans le journal, dont la taille reste bornée par `log_size` (20 000 entrées par défaut). Le robot simulé « joue » une image
d’animation tous les 1/30 s : `AnimationState` rend compte des octets et des images jouées (le contrôleur
d’animation de PyCozmo s’y règle), `AnimationStarted`, `AnimationEnded` et `AnimationEvent` sont envoyés au bon moment,
`IS_ANIMATING` est levé entre le début et la fin d’une animation, et `AnimHead` et `AnimLift` bougent la tête et le
bras. La dernière image du visage est gardée (`sim.face()` la rend en image 128 × 32).

## API de scénario (tests)

```python
from cozmonaute.simulateur import connected_session, simulated_robot, wait_until

with simulated_robot(markers=False) as sim, connected_session(sim) as session:
    sim.place_robot(-150, 0, math.pi)               # hors du chargeur, en millimètres
    session.command('drive', {'left': 50, 'right': 50})
    sim.wait_for(lambda s: s.world.robot.x < -160)
    stop = sim.wait_for_command('StopAllMotors', timeout=2)   # le bail de 0,6 s
```

- Démarrage : `simulated_robot(host=None, **options)` (contexte), `start_simulator(...)`, ou
  `SimulatedCozmo(host).start()` / `.stop()`. Sans adresse, une adresse libre `127.0.0.x` est prise : plusieurs
  simulateurs tournent en même temps, un par adresse (PyCozmo vise toujours le port 5551).
- Session : `connected_session(sim, wake=False)` (contexte), `connect_session(session, sim)`, `close_session(session)`.
  `wake=False` saute l’animation de réveil jouée à la connexion ; `close_session` déconnecte sans l’animation
  d’endormissement.
- Temps : par défaut le monde avance avec l’horloge. `SimulatedCozmo(realtime=False)` le fige ; `sim.advance(secondes)`
  le fait avancer d’un coup (dans les deux modes). La télémétrie continue d’être envoyée en temps réel.
- Mise en scène : `place_robot`, `place_robot_on_charger`, `place_charger`, `set_table`, `place_cube`,
  `set_cube_available`, `set_battery(charge=… ou voltage=…)`, `set_charge_duration`, `pick_up`, `put_down`,
  `set_falling`, `set_orientation`, `tap_robot`, `poke`, `tap_cube`, `move_cube`, `flip_cube`, `disconnect_client`.
- Relecture : `commands(name=None, since=None)` (journal horodaté de tout ce que le client a envoyé, y compris le flux
  d’animation, audio et visage ; `since` utilise le temps monotone), `wait_for(prédicat)`, `wait_for_command(nom, where=…)`, `snapshot()`, `face()`,
  `status_flags()`, `odometry_pose()`, et le monde lui-même dans `sim.world`.
- Vérifications d’environnement : `loopback_available()` dit si l’UDP sur la boucle locale est permis (les tests sont
  ignorés sinon, avec la raison).

Tests : `tests/test_simulateur_monde.py` (monde, rendu, encodage, sans réseau) et `tests/test_simulateur.py` (session
réelle contre le simulateur), environ 40 s en tout :

```bash
.venv/bin/python -m unittest discover -s tests -p 'test_simulateur*.py' -v
# Avec les marqueurs (catalogue local, non livré) :
COZMONAUTE_SIM_MARKERS=chemin/vers/marker-catalog-local.json .venv/bin/python -m unittest discover -s tests -p 'test_simulateur*.py'
```

`tests/test_scenarios_vie.py` ajoute cinq scénarios de compagnon : première connexion et naissance complète suivies
de trois minutes simulées d’activité, soirée puis sommeil nocturne sur le chargeur, retrouvailles après trois jours,
dix jours de vacances avec âge et besoins préservés, et priorité de Stop pendant un caprice. Chaque scénario utilise
une adresse de boucle locale dédiée et un dossier de mémoire temporaire. L’horloge civile injectée dans `Memoire`
permet les sauts de jours ; les ticks explicites des besoins permettent les minutes d’activité sans accélérer
les délais du transport. Le délai d’attente avant le sommeil est raccourci sur le cerveau de cette session de test.
Les autres transitions sont jouées sur la liaison réelle, avec attentes bornées sur les états et les commandes.
Un test supplémentaire, sans réseau, vérifie les horodatages, les champs compacts, les compteurs et la borne du journal.

```bash
.venv/bin/python -m unittest discover -s tests -p 'test_scenarios_vie.py' -v
```

Si le bac à sable interdit l’UDP local, les cinq scénarios sont ignorés explicitement ; le test du journal reste exécuté.

## Écarts connus

- `AnimBody` (les chenilles d’une animation) est compté et journalisé mais ne déplace pas le robot.
- Suivi de trajectoire du robot (`AppendPathSeg…`, `ExecutePath`) non simulé ; `DockWithObject` répond toujours par un
  échec (`PickAndPlaceResult`).
- Pas de collisions : le robot traverse les cubes et le corps du chargeur ; un cube soulevé disparaît de l’image, un cube
  retourné reste dessiné debout.
- Images couleur envoyées en JPEG complet (`JPEGColor`, que PyCozmo lit aussi) et non en `JPEGMinimizedColor` ;
  Cozmonaute n’utilise que le gris.
- Capteurs sans bruit : IMU parfaite au repos, `cliff_data_raw` à deux valeurs (vide ou table) ; unités de
  l’accéléromètre des cubes supposées en mm/s².
- Pas de visages dessinés, pas de reconnaissance de la voix ni du toucher du dos (`backpack_touch` à 0, comme sur le
  robot testé).
- Glissement des chenilles non modélisé : le robot tourne exactement de (droite − gauche) / 47,7 mm.

## Points d’accroche à ajouter

Le simulateur n’a modifié aucun module existant. Ces petits points d’accroche rendraient les tests plus simples ou plus
complets :

1. **Port du robot.** `RobotSession._connect` crée le client avec `robot_addr=(ip, 5551)`. Un paramètre de port
   permettrait plusieurs simulateurs sur `127.0.0.1` ; aujourd’hui chaque simulateur prend sa propre adresse
   `127.0.0.x`, ce qui marche sous Linux mais pas partout (macOS ne répond par défaut que sur `127.0.0.1`).
2. **Injection de visages.** `RobotSession._on_detection` est privée et ignore les détections quand `vision` vaut
   `None`. `inject_faces` installe donc une vision de remplacement puis appelle cette méthode. Une méthode publique (ou
   une fabrique de vision passée au constructeur) serait plus sûre.
3. **Déconnexion immédiate et réveil sauté.** `disconnect()` joue l’animation d’endormissement et la connexion celle du
   réveil (plusieurs secondes chacune). Les aides de test appellent `_disconnect_now()` et remplacent
   `_start_lifecycle` sur l’instance. Un paramètre `animate=False` (ou équivalent) éviterait d’utiliser l’intérieur
   de la session.
4. **Lecture NV des cubes enregistrés.** Juste après la réponse de l’étalonnage de la caméra, PyCozmo demande lui-même
   l’entrée des cubes enregistrés (28 octets), au moment où `_read_saved_cubes` lit la même entrée (1024 octets). Les
   réponses ne portent pas de numéro de transaction : Cozmonaute peut prendre la réponse de 28 octets et noter « Cubes
   enregistrés illisibles ». Le simulateur répond comme le robot (la longueur demandée), donc le problème y apparaît ;
   il est probablement présent sur le robot aussi (à vérifier). Correction possible : ne retenir que les réponses dont
   la longueur correspond à la demande dans `nv_storage.read_nv_records`, ou ne pas laisser PyCozmo lire cette entrée.
5. **Catalogue de marqueurs.** La session ne charge son catalogue que depuis le dossier des ressources d’origine
   (`_marker_catalog_loaded`). Pour tester la recherche du chargeur ou la surveillance des cubes par la caméra contre
   le simulateur, il faudrait pouvoir lui donner le chemin du catalogue ; les tests actuels passent les images reçues
   au détecteur de Cozmonaute directement.
6. **Horloge.** La session lit `time.monotonic()` directement : le temps manuel du simulateur (`realtime=False`) ne peut
   pas accélérer ses délais (bail, télémétrie, sommeil). Une horloge injectable permettrait des scénarios longs
   (décharge, sieste sur le chargeur) en quelques secondes.
