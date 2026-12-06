# Protection commune des mouvements

*Contrat implémenté par `MotionGate`, avec un profil de migration explicite pour préserver les comportements
existants (voir « Écarts assumés »). Prérequis de l’apprentissage moteur (étape 7). Voir la
[feuille de route](../ROADMAP-REALISME.md).*

## Problème

Aujourd'hui (code au 24 novembre 2026), les commandes de mouvement sont dispersées : environ 90 appels dans
`robot.py` (pilotage, recherche de personne, exploration, jeu de cube, recul, recherche de cube, retour et descente du
chargeur, navigation, séquences, jeux) et un dans `firmware_dock.py`. Chaque chemin a son propre état
(`charger_exit`, `docking`, `charger_search`, `navigation`, `program`, `game`, `cube_play`, …) et ses propres
vérifications. Arrêt les annule un par un. Les règles du projet (Arrêt toujours opérant, roues coupées après 600 ms
sans commande, mouvements courts et lents, gestion de la déconnexion, de la batterie faible, du soulèvement, du
retournement et du vide) sont respectées chemin par chemin, pas par construction.

L'apprentissage moteur ajoutera des essais décidés par Cozmo lui-même : ils ne doivent pas être un chemin de plus avec
ses propres contrôles.

## Règle

**Toute commande qui bouge les roues, la tête ou le bras passe par un seul contrôleur, `MotionGate`.** Aucun autre code
n'appelle directement `drive_wheels`, `set_head_angle`, `set_lift_height`, les commandes d'accostage ou une animation
avec mouvement de roues.

## Demande de mouvement

`gate.request(origine, mouvement, limites=None)` renvoie un **bail** (accepté) ou un **refus** avec sa raison en
français. Le bail est renouvelé par `gate.renew(bail)` au plus tard toutes les 0,6 s ; sans renouvellement, la gate
arrête les moteurs (le bail de 0,6 s des commandes de roues reste en plus côté commande).

| Origine | Priorité | Exemples |
|---------|----------|----------|
| `arret` | 0 (absolue) | bouton Arrêt, déconnexion |
| `securite` | 1 | réflexe de recul au bord, arrêt sur vide ou soulèvement |
| `secousse` | 1,5 | clips courts de réaction du corps, tête et bras seulement |
| `redressement` | 1,6 | seul clip original de retournement sur le dos, chenilles comprises |
| `interface` | 2 | pilotage manuel, navigation demandée |
| `sequence` | 3 | séquence LLM, programme, jeu |
| `compagnon` | 4 | recherche, exploration, jeu de cube, retour au chargeur |
| `animation` | 4 | animation jouée avec ses mouvements de roues (aujourd'hui aucune : `motion=False`) |
| `apprentissage` | 5 | essais d'apprentissage moteur |

Un seul mouvement est actif. Une demande de priorité plus forte interrompt le mouvement en cours (qui reçoit la raison)
;
une demande de priorité égale ou plus faible est refusée tant qu'il dure.

## Contrôles

À l'acceptation, puis à chaque renouvellement et à chaque nouvel état du robot pendant le mouvement, dans cet ordre :

1. **Arrêt** : verrou d'arrêt levé ? (voir plus bas)
2. **Liaison** : robot connecté ; dernier état reçu il y a moins de 0,6 s.
3. **Corps** : ni soulevé, ni en chute, ni retourné.
4. **Vide** : pas de vide détecté (sauf recul de l'origine `securite`).
5. **Bords connus** : avancer, tourner ou reculer reste compatible avec la mémoire des bords (`edges`).
6. **Batterie** : sous le seuil critique, seuls `arret`, `securite`, `interface` et le retour au chargeur sont acceptés.
7. **Limites de l'origine** (tableau ci-dessous).
8. **Fraîcheur** : un mouvement guidé par la perception (aller vers un cube, suivre un visage) s'arrête si l'observation
   qui le guide a plus de 1,5 s.
9. **Budget** (apprentissage) : nombre d'essais et durée totale de la séance.

Un contrôle qui échoue pendant le mouvement arrête les moteurs immédiatement et termine le bail avec sa raison
(`stopped_by`), consignée dans le journal.

## Exception bornée pour les secousses (4 décembre 2026)

L’origine explicite `secousse` reçoit uniquement les clips préparés de sursaut, étourdissement, agacement,
et récupération **déclenchés par l’IMU du corps**. Le sursaut ordinaire et le cube
secoué gardent un clip sans moteurs, y compris dans le cache vocalisé. Réveille-moi est retiré. Elle utilise le profil strict, même pendant la migration. Les seuls
paquets acceptés sont `AnimHead`, `AnimLift`, `DisplayImage` et `OutputAudio` ; les deux pistes motrices sont
obligatoires. Aucune commande directe de tête, de bras, de roues ou de chenilles ne reçoit cette exception.

Bornes **provisoires** : tête de 12 à 26°, bras de 34 à 44 mm ; mouvements de 300 à 600 ms, première cible
à 0 ms avec au moins 350 ms de trajet, pistes motrices terminées avant 1 s, clip complet (audio compris)
de 2 s au maximum. Les cibles successives restent sous 90°/s et 40 mm/s ; la première cible, depuis toute
la course physique, reste sous 200°/s et 180 mm/s. Une tolérance de 34 ms sur les raccords prend en compte
la grille à 30 Hz, sans élargir les bornes de durée, de position ou de vitesse.

Le portage, le retournement et les capteurs de vide pendant la manipulation sont permis explicitement ;
les besoins bas, la batterie critique et les roues désactivées ne bloquent pas ces seuls gestes.
La chute, la liaison perdue, un état de plus de 0,6 s et Arrêt refusent ou révoquent le bail. Le moniteur
arrête alors les moteurs et annule l’animation et son audio. Le bail se termine à l’échéance calculée du clip ;
un renouvellement de bail ne repousse jamais cette échéance. Chaque nouvelle réaction repasse les contrôles.
Toute commande explicite termine d’abord ce bail et annule le clip, audio compris ; le pilotage manuel
ne peut donc pas être refusé à cause de cette réaction. Cette exception ne s’étend pas aux autres réactions
du compagnon ni aux clips de vie. Le test de session vérifie aussi le profil strict sous migration.

Les tests vérifient les quatre clips en portage, les limites, le refus des autres commandes, la révocation
sur chute, liaison perdue et télémétrie périmée, ainsi que l’interruption par Arrêt. Les amplitudes et vitesses
restent à évaluer sur le robot tenu ; le bruit IMU produit par ces nouveaux clips n’a pas encore été mesuré.

## Bord brut près du chargeur (5 décembre 2026)

Règle nommée **« vide brut du chargeur »**, provisoire : capteur avant
`RobotState.cliff_data_raw[0] < 100` pendant au moins **150 ms** d’échantillons
bas consécutifs. La valeur 100 ne satisfait pas la règle. Une remontée ou une
valeur absente recommence l’observation ; l’absence du brut interdit une
manœuvre de chargeur. Par prudence, deux lectures basses séparées par un trou
de télémétrie confirment aussi le vide dès qu’elles couvrent 150 ms : des
intervalles irréguliers de plus de 100 ms ne peuvent pas masquer un zéro
persistant. La limite existante d’âge des états reste applicable.
`ProtocolClient.cliff_raw` expose cet échantillon avant les événements d’état,
sans modifier PyCozmo ; la télémétrie de session l’exporte aussi.

Les mesures du 5 décembre donnent environ 920 sur le sol et le chargeur,
153 et 179 pendant les deux creux de plateforme de 123 et 104 ms de la trace
`descente`, contre zéro prolongé au vrai bord. Le filtrage s’applique à la sortie
bornée, à la marche arrière à moins de 40 mm du point de chargeur connu ou vu,
aux contacts établis, puis pendant **2 s au plus et 100 mm au plus** après leur
perte, dans le même repère. Un simple clignotement des contacts à l’arrêt ne
déclenche ni recul ni mémoire de bord. Les creux de plateforme n’en créent pas
non plus. Ailleurs, le drapeau de vide conserve l’arrêt immédiat historique.

Chaque état surveille le brut à la sortie et près de la rampe au retour.
Un vide confirmé arrête les moteurs et termine la manœuvre avec sa raison au
journal. **Seule la sortie suspend `EnableStopOnCliff`** ; elle le rétablit
aussi sur Arrêt, échec ou perte de liaison. L’acquittement et un état postérieur
au rétablissement restent exigés avant de nouvelles roues. **Au retour, la
protection firmware reste activée pendant toutes les phases**, y compris
recul, poussée finale, contacts clignotants et nouvel essai : seul le traitement
du drapeau dans l’application utilise le brut dans la zone bornée. Cette règle
ne constitue pas un nouveau calibrage général.
Dans la grâce après perte des contacts, un vide confirmé arrête aussi toutes
les activités du compagnon, annule un recul réflexe éventuel et est signalé
une fois au journal, même sans manœuvre de chargeur en cours. Aucun bord de
table n’est mémorisé dans cette zone.

## Exception de redressement sur le dos (5 décembre 2026)

Le compagnon actif peut essayer de se retourner après **3 s continûment
immobile** : accélération brute z < −7 000 mm/s², |pitch| ≥ 2,6 rad, roues
< 1 mm/s, chaque axe gyro ≤ 0,01 rad/s et étendue de chaque axe d’accélération
≤ 150 mm/s² sur toute la fenêtre. Un trou de plus de 100 ms ou du bruit de
manipulation recommence les 3 s. Les seuils restent provisoires. Le drapeau
« soulevé » seul n’est pas discriminant ici : les captures le montrent aussi
quand le robot repose sur son dos ; le gyro et la stabilité restent obligatoires.

Le catalogue, le clip et le signal sont préparés et conservés dans un worker
sans commander de mouvement ; le décodage ne bloque pas les états ni Arrêt.
La session revalide l’immobilité avant de consommer ces ressources.
Une préparation échouée est abandonnée après confirmation du retour à
l’endroit ; le prochain épisode recharge les ressources. La déconnexion
abandonne également la préparation, sans réarmer une tentative sur le dos.
Avant la tentative, les yeux et un son de 120 ms l’annoncent, avec au moins
400 ms avant les moteurs. Seul `anim_reacttocliff_turtleroll_04` issu des
ressources originales, préparé avec ses chenilles, est autorisé. Les variantes
01 et 03 et tout remplacement fabriqué sont exclus. Sans ces ressources, il
demande de l’aide, sans mouvement. La lecture conserve tête, bras et chenilles ;
son audio original est remplacé par l’annonce courte.

L’origine stricte `redressement` conserve un bail indépendant de **14 s au plus** (le clip original dure 12,5 s et ses chenilles ne roulent qu’après 6,9 s ; le bail est coupé dès qu’il est à l’endroit),
non renouvelable au-delà de la fin du clip. Elle accepte uniquement l’objet
préparé par la session depuis ce nom original, avec pistes `AnimBody`, `AnimHead`,
`AnimLift`, `DisplayImage`, `OutputAudio` et `AnimBackpackLights`, et durées
bornées. Aucune commande directe de roues, tête, bras ou paquet ne reçoit cette
exception, ni les autres animations ou origines. Elle n’autorise aucune
exploration à l’envers. Le moniteur de 50 ms garde la surveillance sans verrou
de session : Arrêt, liaison perdue, état de plus de 100 ms, chute, batterie
critique, désactivation du compagnon ou de ses roues (`companion_wheels`)
révoquent le bail et annulent le clip et ses moteurs. Roues désactivées avant
le départ : demande d’aide, aucune tentative. Le gyro exige le calme avant
le clip ; **aucun seuil gyro n’interrompt le clip en cours**, car sa propre
roulade produit une forte rotation. Une manipulation pendant cette roulade
ne peut donc pas être distinguée de son mouvement propre par le gyro seul ;
les autres refus et le plafond du bail restent actifs.

Dès **trois états distincts consécutifs avec z > 7 000 mm/s²**, l’animation et
les moteurs sont annulés dans le traitement du troisième état, sans attendre
la surveillance périodique ni la fin du clip. Au plus deux tentatives ; après
un échec, il faut à nouveau 3 s de calme. Deux échecs ou une interruption de
sécurité conduisent à la demande d’aide, sans nouvel essai jusqu’à trois états
à l’endroit. Arrêt garde son verrou même après cette remise à l’endroit.
La demande d’aide est visible et audible sur le robot dès son déclenchement :
yeux et son local de 220 ms, sans piste de tête, bras ni chenilles, même sans
ressources originales ou sans autorisation des roues. Arrêt et la perte de
liaison interdisent cet envoi. Le cerveau continue de traiter ses observations
sur le dos ; ses réactions physiques et rappels d’aide restent sans moteur.
L’annonce et le clip de redressement gardent seuls l’animation pendant leur
lecture. Le rappel habituel après 8 s reste possible en attendant de l’aide.

**Risque accepté par l’utilisateur : sur le dos, près d’un bord de table, le
capteur de vide ne peut pas protéger ce retournement.** Le bail déroge donc
explicitement au vide et à la posture pour ce seul clip. La validation physique
doit se faire au sol ou sur une grande surface avec retenue prête ; les tests
factices ne valident pas la discrimination parfaite d’une main immobile, ni
le résultat mécanique du clip sur le robot.

## Limites par origine (valeurs initiales)

| Origine | Vitesse roues | Distance / angle par bail | Durée par bail | Exigence en plus |
|---------|---------------|---------------------------|----------------|------------------|
| `interface` | 220 mm/s | — | renouvelée par l'utilisateur | — |
| `sequence` | celles de la séquence (128 étapes, 60 s) | 200 mm, 180° par étape | 60 s au total | — |
| `compagnon` | 100 mm/s | celles du comportement | 30 s | — |
| `animation` | celle de l'animation | non bornée d'avance | 20 s | arrêt sur vide et soulèvement |
| `apprentissage` | 40 mm/s | 100 mm, 90° | 3 s | roues : sol déjà parcouru (`edges`), espace libre de 150 mm ; au plus 20 essais et 10 min par séance |

## Arrêt prioritaire

- Arrêt (bouton, raccourci clavier, commande) pose le **verrou d’arrêt** : la gate arrête roues, tête et bras, annule
  l'animation en cours, termine tous les baux, et annule aussi une analyse LLM en cours (règle existante).
- Pendant le verrou, toute demande est refusée sauf `securite`.
- Le verrou est levé uniquement par « Reprendre » dans l’accueil ; aucune autre commande,
  séquence, reconnexion automatique ou séance d’apprentissage ne le lève.
- Un Arrêt est traité même si un autre mouvement tient le verrou interne de la gate (il ne l'attend pas).

## Ce que la gate ne fait pas

- Elle ne choisit pas les mouvements (ce sont les comportements).
- Elle ne remplace pas le serveur MCP de PyCozmo, qui a ses propres limites et tourne dans un autre processus ;
  Cozmonaute et ce serveur ne pilotent pas le robot en même temps.

## Migration

1. Introduire la gate, avec des origines et limites qui reproduisent le comportement actuel.
2. Passer les chemins un par un, en gardant leurs tests ; test qui échoue si un module appelle une commande de
   mouvement sans passer par la gate.
3. Ensuite seulement, ajouter `apprentissage`.

## Tests hors robot

Avec un client simulé et une horloge injectée : priorité et préemption ; refus pendant le verrou d'arrêt ; arrêt sans
renouvellement à 0,6 s ; chaque contrôle qui échoue pendant un mouvement (soulevé, vide, retourné, bord, état périmé,
observation périmée, batterie) arrête dans la période de surveillance ; Arrêt traité pendant un mouvement ; budget
d'apprentissage épuisé ; aucun appel direct aux commandes de mouvement hors de la gate.

## Raccordement et API

`cozmonaute/protection.py` implémente le contrat avec une horloge et un fournisseur d’état injectables, sans dépendance
au robot pour les tests. `Motion` décrit les roues (`left`, `right`, en mm/s), la tête (`kind='head'`, `value` en radians),
le bras (`kind='lift'`, `value` en mm), un clip ou un paquet d’accostage. Les champs `distance_mm`, `angle_deg` et
`duration_s` donnent les bornes prévues ; `observed_at` et `perception_guided` identifient une observation qui guide le
mouvement ; `returning_to_charger` et `retreat` identifient les deux exceptions du contrat. `Limits` ne peut que
resserrer les limites de l’origine. Les vitesses cachées dans les paquets et les clips sont également contrôlées dans
le profil strict.

Un `Lease` accepté conserve son origine, ses dates, `stopped_by`, la raison en français et `stop_not_confirmed`. Un
`Refusal` est faux dans un test booléen et expose `code` et `reason`. `tick()` et `state_updated()` révoquent les baux
sans les renouveler. Hors session, appeler `start_monitor()` pour une horloge réelle, ou `tick()` avec
une horloge simulée ; `close()` arrête aussi un bail encore actif. `stop()` fonctionne sans prendre le verrou d’arbitrage ; l’origine `arret` appelle ce même arrêt,
sans jamais envoyer de consigne de déplacement. `resume(user=True)` est la seule levée du verrou. Un envoi qui termine
après Arrêt est suivi d’un nouvel arrêt et ne conserve aucun bail.
Les adaptateurs vérifient aussi l’époque d’Arrêt avant et après `renew()`, même si celui-ci refuse le bail :
aucune consigne de roues ni aucun signal d’accostage ne part ensuite. Si le verrou de session est occupé, la commande
Arrêt effectue un premier arrêt sans attendre, puis le répète sous le verrou pour couper aussi l’audio mis en file entre
les deux. Sans concurrence, un seul arrêt suffit.

Le fournisseur d’état donne la liaison et sa date, le corps, le vide, la batterie critique, le réglage des roues,
`edges_safe`, `known_floor` et `clearance_mm`. Les deux contrôles de sol peuvent être des fonctions du mouvement.
En session, ces contrôles utilisent `TableMemory` et la pose courante : bords connus, recul sur les empreintes déjà
parcourues et rotation hors des bords. La vérification du sol d’apprentissage échantillonne les empreintes du trajet et
de la rotation ; la marge de 150 mm utilise les bords connus. Cela ne crée pas une détection d’obstacles inconnus.
Les limites physiques et le pas d’échantillonnage restent provisoires, à valider sur le robot. Les clips composites ne fournissent pas de trajectoire d’empreintes vérifiable et échouent au contrôle du sol.
L’accostage firmware par l’origine `apprentissage` reste interdit. La découverte autonome n’utilise que la tête et le bras, sans exiger de sol connu. Voir [le contrat corps](corps-session.md).

`start_learning_session(user=True)` ouvre explicitement une séance. Pour H1 seulement,
`start_learning_session(autonomous=True)` peut ouvrir le premier budget sans commande humaine ; cette séance est
limitée à la tête et au bras, toute roue y est refusée (`learning_autonomous`). Les deux drapeaux sont exclusifs.
Les limites restent 20 essais et 10 min. Une ouverture autonome ne remplace jamais un budget existant ; aucun
refus, renouvellement, moniteur ou reconnexion ne réinitialise le budget. Chaque demande acceptée compte un essai, y compris si son envoi
échoue. Les 10 min sont le temps écoulé depuis l’ouverture de la séance. Le trajet et l’angle sont aussi bornés pendant
le bail, par intégration conservatrice des consignes de roues (voie provisoire de 45 mm). Cette intégration ne prétend
pas mesurer le déplacement du cube ou le succès d’un apprentissage.

`RobotSession.motion` est l’unique frontière de transport des mouvements. Les chemins autonomes (recherche,
exploration, cubes, chargeur, regard, mains), puis navigation, séquences, jeux et pilotage utilisent ses adaptateurs.
`MediaLibrary.play_animation` reçoit cette gate ; une lecture autonome sans gate ne peut pas lancer de roues.
Un moniteur indépendant surveille les baux toutes les 50 ms, même si le verrou de session est occupé. Le contrôleur
d’accostage possède le bail de sa tentative, indépendamment de la réception de `DockingErrorSignal`. Une interruption de ce
contrôleur envoie aussi `AbortDocking`. Le garde statique teste les références aux méthodes, les paquets construits
avant leur envoi et la lecture d’animations via `MediaLibrary`.

## Écarts assumés

Les règles et tableaux ci-dessus restent le contrat du profil strict, appliqué à toute demande `request()` et à
l’origine `apprentissage`. La migration de session utilise explicitement `migration=True` pour les origines
existantes. Les écarts suivants préservent leur comportement antérieur ; ils ne s’étendent pas à l’apprentissage.

- **Contrôles et limites historiques.** Les contrôleurs existants gardent leurs vérifications de liaison, corps,
  batterie, bords, observation et durée, à leur emplacement et avec leurs seuils actuels. La gate ne leur ajoute pas
  les seuils stricts : la télémétrie est notamment tolérée pendant 1,5 s pour certains trajets et 3 s pour d’autres,
  les recherches peuvent dépasser les 30 s du tableau, les observations de cubes ont leurs délais propres, et le
  pilotage manuel conserve sa limite de 80 mm/s. Appliquer partout 0,6 s de fraîcheur, 1,5 s d’observation ou un nouveau
  refus de pose aux commandes manuelles aurait changé le comportement. Les consignes périodiques conservent le bail
  de roues de 0,6 s. Les échéances historiques plus courtes restent opérantes.
- **Commandes uniques avec échéance.** Contrairement au renouvellement toutes les 0,6 s du contrat strict, une
  étape de programme `drive`, un recul « éloigne-toi » et une réponse motrice à la main possèdent un bail qui finit à
  leur échéance historique, plafonné par la durée de l’origine (60 s pour `sequence`, 30 s pour `compagnon`). Une
  animation avec roues garde son bail jusqu’au dernier créneau à 30 Hz, plafonné à 20 s et par la durée de son
  origine. L’accostage firmware garde son bail jusqu’à l’échéance de la tentative (30 s), plafonnée par son origine,
  même si le marqueur disparaît momentanément ; résultat et annulation rendent le bail, et sa révocation termine
  la tentative. Ces contrôleurs envoyaient auparavant une seule commande ; les interrompre à 0,6 s raccourcirait
  leurs mouvements. Aucune surveillance ne prolonge ces échéances. Arrêt, perte de liaison ou de télémétrie (seuil
  historique de 3 s), soulèvement, chute, retournement et vide restent révocatoires pendant ces baux.
  Le contrôle de posture lit l’IMU courante sans attendre le prochain passage du cerveau.
- **Expiration ordinaire des roues.** Un bail historique de roues qui expire arrête uniquement les roues, pour
  préserver les mouvements simultanés de tête et de bras. Un échec de cet envoi déclenche un arrêt de tous les moteurs
  et reste signalé par `stop_not_confirmed`. Une révocation de sécurité conserve l’arrêt de tous les moteurs. Les
  expirations ordinaires, les refus, les Arrêts demandés et les déconnexions volontaires restent dans l’historique
  technique de la gate sans remplir le journal utilisateur ; celui-ci reçoit les révocations inattendues et les
  arrêts non confirmés. Cela conserve le silence et les actuateurs indépendants des contrôleurs historiques.
  Le pilotage manuel conserve explicitement son ancien arrêt de tous les moteurs à 0,6 s ; ses commandes ne
  partageaient pas la distinction `search_wheels_active` des mouvements autonomes.
- **Commandes successives d’un même propriétaire.** L’API stricte refuse une seconde demande de priorité égale. Les
  adaptateurs historiques reconnaissent au contraire une nouvelle consigne explicite du propriétaire actuel comme un
  renouvellement de son bail, avec mise à jour des vitesses. C’est nécessaire aux contrôleurs qui corrigent leur
  trajectoire à chaque surveillance. Une surveillance sans consigne, une image reçue sans signal d’accostage et une
  simple mise à jour d’état ne renouvellent rien.
  Si le bail de roues vient d’expirer sans passage du moniteur, une nouvelle consigne explicite du même propriétaire
  rend ce bail et le remplace sans arrêt intermédiaire ; le nouveau bail repasse les contrôles de son profil.
- **Tête, bras et clips sans roues.** Le profil strict possède un seul bail. Les commandes historiques de tête et de
  bras, ainsi que les clips sans roues, sont envoyés puis rendent immédiatement leur autorisation, sans prendre le
  bail de roues du comportement. Le contrôleur et la file d’animation conservent leur durée existante. Cela préserve
  le regard pendant une rotation et les séquences qui combinent ces actuateurs. Arrêt bloque ces nouveaux envois et
  annule bien la file d’animation et son audio. Les clips avec roues ont toujours un bail surveillé.
- **Transitions de vie après Arrêt.** La session ne démarre plus de réveil ni de sommeil sous
  le verrou Arrêt. Une transition en cours est annulée. La déconnexion ferme directement
  le transport quand Arrêt est posé ; la reconnexion automatique conserve le verrou.
  Seul le bouton « Reprendre » appelle `resume(user=True)` ; aucune autre commande
  ne le lève. Les commandes de fin d’activité gardent leurs effets de nettoyage.
- **Déconnexion sans Arrêt utilisateur.** La déconnexion arrête moteurs, animation et audio et invalide les envois
  en cours, mais ne pose pas le verrou utilisateur (contrairement à l’exemple `arret` du tableau). Elle conserve un
  éventuel verrou déjà posé. Une déconnexion normale joue donc le sommeil complet ; après une perte de liaison,
  la reconnexion automatique joue le réveil complet et le compagnon permanent peut reprendre sans
  nouvelle commande. Poser le verrou à chaque perte de liaison empêchait cette reprise historique.
  Une nouvelle demande pendant le sommeil de déconnexion arrête seulement les moteurs et un éventuel bail actif ;
  elle ne vide pas la file du clip en cours.
- **Compagnon permanent.** Les roues et l’exploration sont toujours permises quand il est actif.
  `companion_settings.wheels` et `.explore` acceptent les booléens des anciens clients mais
  ignorent leur valeur ; les seuils de batterie et vocalisations gardent leur validation.
  Les séquences et jeux sont `sequence`, le pilotage, la recherche manuelle et la navigation
  demandés sont `interface`. Les trajets autonomes du chargeur sont `compagnon`.
- **Protection confirmée avant les roues.** À chaque connexion, le transport acquitte
  `EnableStopOnCliff(True)` dans sa fenêtre fiable ; la session attend cet acquittement
  et un état postérieur à la demande. La protection commune refuse les roues jusque-là.
  Une manœuvre de chargeur exige aussi une télémétrie de moins de 0,5 s et une posture
  à plat, sans portage ni chute. La sortie conserve son exception de plateforme bornée,
  puis demande et attend à nouveau l’acquittement du rétablissement. Les roues du chargeur
  restent surveillées par la protection commune pendant toute la manœuvre.
- **Recul réflexe existant.** Le profil historique conserve le petit recul minimal de `CliffRetreat`, y compris quand
  la mémoire ne peut pas confirmer tout le sol derrière le robot. Modifier ce réflexe laisserait son capteur au-dessus
  du vide. L’apprentissage ne reçoit jamais cette exception.

Les annulations de programme gardent leur nettoyage existant (`cancel_anim()`, donc arrêt de l’audio, moteurs,
visage, lumières et cube). Un échec d’envoi d’arrêt reste visible sous `stop_not_confirmed`, y compris quand le
contrôleur historique intercepte l’exception. Un refus ou une erreur ne conserve aucun propriétaire fictif ; un refus
pour priorité ne retire pas le bail valide d’un autre propriétaire. Les reprises automatiques du compagnon et sa
recherche interne ne lèvent pas le verrou d’Arrêt.

Le raccordement H1/E6/E7 vérifie aussi `learning_motion_allowed(now)` lorsqu’il est fourni par la session ;
le moniteur peut ainsi révoquer une réservation expirée sans attendre le verrou de session. Les budgets de la gate
et de la séance sont deux plafonds, jamais une mesure du déplacement du cube. D3 et les nouveaux essais utilisent
le profil strict même si la session conserve `migration=True` pour les contrôleurs historiques.

## Vide en pilotage manuel (essai du 5 décembre 2026)

Piloté à la main jusqu’au bord, Cozmo est tombé : les commandes historiques ne vérifiaient pas le
capteur de bord. Désormais un vide devant arrête tout mouvement des roues, quel qu’en soit l’auteur,
sauf une marche arrière droite ; la descente, la montée et la recherche du chargeur gardent leurs
règles. En pilotage manuel ou en séquence, le vide rencontré reste mémorisé jusqu’à une marche
arrière droite ou jusqu’à ce que la personne soulève Cozmo. **Limite :** le capteur est sous l’avant ;
il ne protège ni la marche arrière ni le côté pendant une rotation.
