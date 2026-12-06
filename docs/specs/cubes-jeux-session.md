# Cubes et jeux : câblage de session

Implémentation du 28 novembre 2026. Les modules `jeux`, `gestes_cube` et `monde` sont purs ; `RobotSession` possède
les horloges, la mémoire, les abonnements radio et les commandes physiques. La sonde du 3 décembre 2026 confirme les trois connexions simultanées ; la validation complète des jeux sur robot reste à effectuer.

## Commandes

Décision du 4 décembre 2026 : seuls Feu vert et Mémoire sont proposés. Réveille-moi
est refusé par `game_play`, `game_start` et son ancien alias de lancement. Son module
pur et ses souvenirs restent lisibles. Les passages ci-dessous décrivant ses anciennes
mesures sont historiques ; les réactions du compagnon aux secousses restent présentes.
Après préparation, partie ou diagnostic, le compagnon reprend automatiquement.
L’ancienne commande `companion` reste acceptée : `enabled:false` est ignoré ;
`enabled:true` peut réveiller le robot, sans jamais lever Arrêt.


| Commande | Données | Effet |
|---|---|---|
| `cube_color` ou `cube_lights` | `object_id`, `color` | Choix persistant (`red`, `green`, `blue`, `white`, `off`), bref regard joyeux |
| `cubes_diagnostic` | `{}` | Demande explicite de connexion simultanée des trois cubes ; met le compagnon en pause |
| `game_play` | `name`, `level` facultatif pour Feu vert | Prépare les connexions, identifie les cubes par clignotement puis lance le jeu |
| `game_start` | `object_id`, `game` | `cache_cache`, `suite_couleurs` ; `memoire_cubes` réserve les trois cubes, sans `object_id` ; sans `game`, Feu vert existant |
| `game_stop` | `{}` | Annulation sans score, nettoyage des recherches et lumières |
| `game_ready` | `{}` | Confirmation du cube caché ; attend aussi la fin du compte |
| `game_color` | `color` | Choix explicite pendant la phase de réponse de Suite de couleurs |
| `stop` | `{}` | Priorité sur tous les modes, annulation des actions encore en préparation |

Les alias `<nom_du_jeu>_start` et `<nom_du_jeu>_stop` sont disponibles. Une seule partie utilise le contrôleur `game`.
Le statut `game.name` donne son nom et le reste du dictionnaire vient de la machine à états. Feu vert garde ses
niveaux, sa progression et son enregistrement existants. Les nouvelles parties gardent nom, score, manches et niveau :
`jeu_fini` exige une personne vue ou reconnue pendant la partie et au moins une entrée du jeu (confirmation, choix,
tape acceptée, mouvement de cachette ou secousse). Sans présence ou sans entrée, le résultat est `jeu_solo`, qui
ne compte pas pour la croissance. Une personne reconnue seule est le sujet, plusieurs sont comptées sans noms.
Une annulation ne compte pas comme une partie terminée. Les humeurs et besoins reçoivent le résultat une seule fois.

Les commandes explicites sont disponibles à tout stade. Pour les invitations spontanées, le choix conservateur de
cette version est : Feu vert selon son déblocage et Mémoire au stade
adulte. Une personne présente, un besoin de jeu bas et un délai entre invitations sont nécessaires. Une invitation
ne lance pas une partie à l’insu de la personne.

## Jouer en un geste — retour du 3 décembre 2026

La page Jeux présente deux cartes ; toucher une carte lance la préparation.
La partie remplace la liste : cubes utilisés, grand signal, score, règles courtes et
« Arrêter la partie ». L’écran de fin affiche score, pastilles par essai, meilleur
temps et record pour Feu vert, puis « Rejouer » et « Changer de jeu ».
Aucun choix de cube n’est demandé. Difficulté et progression sont dans Réglages → Jeux,
couleurs et diagnostic dans Réglages → Cubes.

`POST /api/command/game_play {"name":"memoire_cubes"}` suffit ; les deux autres noms
sont `feu_vert` et `reveille_moi`. Cache-cache et Suite de couleurs sont refusés par `game_play`
et ne figurent ni dans l’interface ni dans les invitations, même fondées sur un souvenir.
Les modules, commandes historiques et anciens épisodes et réflexions restent compatibles. Le compagnon est mis en pause,
qu’il ait été actif ou non. Un jeu à un cube conserve une connexion existante, sinon choisit
une identité détectée (enregistrée en priorité) et demande sa connexion par slot. Mémoire
conserve les cubes présents, connecte les types manquants un à un et exige les trois rapports
simultanés dans `0..2`, avec trois identités et trois types distincts. Aucun diagnostic manuel
préalable n’est nécessaire. Une détection radio seule ne suffit jamais.

`game.preparation` expose `name`, `state` et `message`. Les états sont `searching`,
`connecting`, `blinking`, `ready`, `failed`. La recherche dure au plus 20 secondes ;
chaque demande attend au plus quatre secondes, libère sa réservation en attente puis peut
réessayer. De nouvelles annonces radio sont prises en compte pendant cette période.
Le message nomme le cube manquant : « Secoue le cube 2 pour le réveiller. »
À expiration, il propose de toucher Réessayer ; aucune reprise ne suit sans nouvelle demande.

Les cubes choisis clignotent pendant deux secondes (240 ms allumé / 240 ms éteint,
blanc si leur couleur était éteinte), avant toute action du jeu. Les couleurs capturées
sont restaurées avant le départ et lors d’un arrêt, seulement si l’identité physique correspond.
Les rapports de connexion répétés ne coupent pas le clignotement. Une perte de cube pendant
celui-ci revient en recherche dans le budget restant. Perte de liaison, télémétrie ou état
incompatible interrompt la préparation. Stop et `game_stop` annulent immédiatement la
préparation, restaurent les lumières et libèrent les slots en attente. Un rapport tardif
ne peut pas lancer la partie ; le lancement interne ne lève jamais le verrou Stop.

Les commandes
historiques `game_start`, alias, `game_ready`, `game_color` et `/api/games/*` restent disponibles.
`game_start` conserve son contrat manuel, dont le diagnostic explicite préalable pour Mémoire.

## Emplacements radio

Le paquet `0x05` est `SetPropSlot(factory_id: uint32, slot: uint8)`, malgré son nom `ObjectConnect`
et son champ booléen dans PyCozmo. Cozmonaute utilise une sous-classe locale, avec identité d’usine
sur quatre octets en petit-boutiste puis emplacement sur un octet. `connect_cube` envoie l’identité
et l’emplacement `0..2` ; `free_slot` envoie `factory_id = 0` dans cet emplacement.
L’ancien booléen faux connectait dans `0` et ne doit jamais servir à déconnecter.

`ObjectConnectionState.object_id` désigne l’emplacement ; `factory_id` conserve l’identité physique.
L’allocateur réserve aussi les demandes en attente, garde un emplacement préféré par identité et
limite par défaut à un cube par type. Un emplacement encore signalé connecté ne peut pas être réattribué.
Le compagnon conserve sa connexion unique, initialement dans `1` comme auparavant. Un changement
manuel libère le cube courant et attend sa déconnexion avant la nouvelle demande.

## Mémoire et diagnostic des trois cubes

Le statut `cubes_multi` contient `confirmed`, `connected_count`, `diagnostic_running`, `last_result`,
`reports` et `cubes` (trois entrées ordonnées par `number`, avec `available`, `connected`, `state`,
`object_id` et `factory_id`). `available` signifie détecté récemment ou connecté ; seul `connected`
autorise l’usage en jeu. Une détection radio seule ne prouve pas une connexion.

`cubes_diagnostic` essaie au plus trois identités, une par type de cube, en privilégiant les identités
enregistrées. Les cubes déjà connectés sont conservés. Une demande attend son rapport de connexion ou
quatre secondes avant l’essai suivant ; aucune boucle de reconnexion ne suit un échec. Les rapports du
robot et les remplacements d’un `object_id` par un autre `factory_id` sont conservés dans le journal
`cubes.multi` et dans les rapports bornés du statut. Le mode compagnon ne lance jamais ce diagnostic
et garde la précaution à un cube. Stop et perte de liaison annulent les tentatives restantes.

La confirmation exige simultanément trois slots, trois `factory_id` distincts et les trois types de cube.
Perte ou remplacement révoque la confirmation, y compris après une partie ; `game_play`
la reconstruit automatiquement lors de la demande suivante. La confirmation n’est pas conservée après reconnexion du robot. Une ancienne demande `game_start` pour Mémoire
sans les trois connexions refuse en français en nommant les cubes manquants ; sans confirmation, elle
invite à lancer le diagnostic. Le parcours `game_play` prépare lui-même ces connexions.

`game.name = memoire_cubes` expose `sequence` (identités physiques), `sequence_length`, `current_step`
(index commençant à zéro), `input_index`, `input_deadline`, `max_length`, `total_rounds` et `cubes`
(identité, slot, numéro, connexion, couleur, état `showing`, `waiting` ou `idle`). La suite commence à un
cube et s’allonge jusqu’à 3, 5 ou 8 éléments selon le stade. Les durées d’allumage sont respectivement
1,2 s, 0,9 s et 0,65 s, séparées par une extinction ; une boucle retardée ne saute aucune consigne visible.
Chaque tape correcte laisse 16, 18 ou 20 secondes pour la suivante. Une erreur ou un délai dépassé
termine la partie après encouragement, en conservant les points des manches précédentes.
Les retransmissions de tape sont filtrées par le compteur radio ; deux tapes distinctes du même cube
peuvent répondre à deux éléments consécutifs. Les trois slots sont réservés et chaque entrée est
associée à l’identité physique capturée au départ. Perte ou remplacement interrompt la partie ; les
couleurs des cubes encore présents sont restaurées, sans appliquer une ancienne couleur à un nouveau cube.

Ces comportements sont disponibles sur le robot après préparation automatique ou diagnostic confirmé et dans le simulateur
à trois emplacements par défaut. Ils sont couverts par `test_cube_slots`,
`test_jeu_memoire_cubes`, `test_cubes_session`, `test_jeux_session` et `test_simulateur_cubes3`.
Les scénarios UDP de Mémoire utilisent `127.0.0.78:41002` et sont ignorés si les sockets sont interdites.
La sonde du 3 décembre a confirmé trois connexions sans remplacement dans `0`, `1`, `2` et la libération
par identité nulle. Les anciens remplacements sous `object_id=1` venaient du booléen envoyé par PyCozmo.
La validation complète de cette intégration et d’une partie sur le robot reste à exécuter.

## Découverte et couleur

`premier_cube`, sujet `cube1` à `cube3`, distingue les types plutôt que les identifiants temporaires de connexion.
La mémoire du robot est chargée avant la décision de première découverte. La curiosité peut être suivie d’une
inspection du cube vu, avec les protections de déplacement existantes. Sans roues autorisées, le regard suffit.
Le regard joyeux lié au choix de couleur attend que Cozmo soit éveillé ;
un choix fait pendant le sommeil est conservé sans animation. Les lumières temporaires des jeux ne modifient ni
le choix mémorisé ni la couleur du slot ; fin et annulation rétablissent cette couleur.

Le fait `couleur` sur le même sujet, de nature `observation`, source `personne`, conserve un choix explicite par robot.
Les lumières temporaires des jeux ne remplacent jamais ce fait. À la connexion le choix prime sur la couleur du slot ;
sans choix explicite, le comportement historique du slot reste actif.

## Gestes et mesures

Quand la reconnaissance est nécessaire, le cube connecté fournit son flux `ObjectAccel`, ainsi que les messages de tape, mouvement,
arrêt et changement de face. Les messages d’une autre connexion sont ignorés ; changer de cube dans un slot efface
l’historique inertiel de ce slot. Le compagnon
redemande le flux après son arrêt si nécessaire. Le flux est actif seulement pour un compagnon éveillé ou le cube
de la partie en cours. La boucle réévalue le besoin de reconnaissance après chaque activité.

Par défaut, seuls `tape` et `secoue` sont actifs. `secoue` utilise les constantes **provisoires**
`PROVISIONAL_SHAKE_ENERGY_FACTOR = 1,25` et `PROVISIONAL_SHAKE_EXTRA_ALTERNATIONS = 1` : RMS dynamique
supérieure à 0,625 g et au moins cinq alternances au-delà de ±0,2 g dans une fenêtre de 0,5 s,
sur au moins 0,18 s de points actifs. Les alternances sont centrées sur la médiane pour exclure la queue
immobile après un choc ; la moyenne de la fenêtre retire la gravité pour reconnaître une secousse même si le flux
commence cube en main. Les autres gestes inertiels gardent leur repos initial confirmé ; ce n’est pas une
compétence mesurée. `ObjectMoved` seul ne suffit pas à réveiller Cozmo. La force passée au jeu vaut 1 : aucune intensité physique n’est annoncée comme mesurée.

Pour les autres gestes, définir `COZMONAUTE_CUBE_THRESHOLDS=/chemin/rapport.json` avant de démarrer. Le fichier est le
rapport externe de validation des seuils, avec `parametres` et `classifieurs` ; seuls les verdicts `retenu` du classifieur
concerné ouvrent le geste correspondant. Un fichier absent, illisible, de paramètres nus ou malformé produit un événement français et un repli sur les
valeurs par défaut ; il ne bloque pas le démarrage. Ne marquer `retenu` qu’après le protocole de mesure.

Les entrées du cube d’une partie vont seulement aux méthodes supportées par ce jeu : aucun sursaut ou réaction
de manipulation concurrent. Une tape pendant Cache-cache est ignorée. Une exception de traitement annule le jeu
avec une raison française sans interrompre le gestionnaire de paquets.
Le sursaut hors jeu utilise l’événement d’humeur existant `cube_manipule` (calme légèrement réduit, envie de jouer
augmentée), jamais `touche` : aucune fausse mémoire de contact sur le robot. La réaction au mouvement attend
`CUBE_SHAKE_GRACE_S = 0,8 s`, **provisoire**, pour laisser arriver les alternances du flux brut ; une secousse
annule cette attente et peut interrompre une recherche ordinaire de cube. Le mouvement hors vue reste traité
par E4 (`cube`, `cube_again`, recherche), sans avis `notice` concurrent pour le même mouvement. Les autres gestes
restent soumis au rapport validé, y compris
une réaction de retournement ; les faits bruts de repos et de face restent visibles indépendamment.

## Sécurité et limites

Cache-cache utilise la caméra pour gagner, jamais la radio pour prétendre avoir trouvé. Bébé, chargeur ou roues
désactivées : regards seulement. Aux autres stades, recherche vers le dernier endroit valide, puis rotations sur place
avec `_turn_safe`, contrôle de soulèvement, télémétrie récente et bail des moteurs. Aucun déplacement linéaire de
recherche. Si la rotation devient impossible près d’un bord, Cache-cache cherche du regard et le dit.
Perte de cube, de liaison, batterie basse, bord détecté par les capteurs ou Stop annulent la partie.

Les réactions des jeux empruntent le chemin de réaction existant, avec visage et son seulement ; le sommeil est joué,
sans changer le cycle d’alimentation du robot. Une réaction en préparation vérifie encore la génération et la phase
de la partie avant de jouer. Les signaux de résultat remplacent les anciennes consignes de sommeil ou de recherche.
Stop, déconnexion et
transition de cycle appliquent seulement le nettoyage : moteurs arrêtés, lumière restaurée, une image silencieuse
pour rouvrir les yeux si nécessaire ; aucun nouveau fil de réaction ou clip de réinitialisation.

Tests : `test_cubes_session`, `test_jeux_session`, `test_brain` et scénarios UDP dans `test_jeux_session` (un départ et
une fin par jeu, une secousse provoquant un sursaut). Les scénarios UDP utilisent `127.0.0.76:41001` ; ils sont ignorés
si le sandbox interdit les sockets. Le scénario Cache-cache exige l’effet du mouvement et de l’arrêt radio sur son
état, puis une réussite caméra
synthétique via la session. Suite de couleurs exige qu’une tape radio augmente le score. La secousse UDP inclut
les notifications `ObjectMoved`, pour couvrir l’ordre réel des signaux, sans bibliothèque caméra locale requise.

Le jalon `premier_cube` est unique par robot, sans sujet ; le cube figure dans son texte. Le fait `decouvert`
conserve séparément la découverte de chaque type. Mémoire fermée : la découverte attend son ouverture avant
d’être mémorisée et jouée. Une secousse conserve l’horodatage d’une vraie tape récente.

### Historique : secouer Cozmo dans Réveille-moi (jeu retiré)

L’entrée pure `ReveilleMoiGame.robot_shaken(now)` réveille au même titre que `gesture(..., 'secoue', now)`.
La session transmet uniquement une détection IMU du corps, jamais le simple drapeau « soulevé » ni une tape.
Le portage reste permis pour cette partie déjà lancée, même si les capteurs de vide voient le sol loin dessous ;
la chute, un bord lorsque Cozmo est posé, la déconnexion et Stop restent des causes d’arrêt.
Le réveil par secousse du corps utilise un clip préparé avec yeux, vocalise, tête et bras, sans roues, sous
l’[exception bornée de la protection commune](protection-mouvements.md#exception-bornée-pour-les-secousses-4-décembre-2026). Le délai de résultat
est `WAKE_DELAY_SECONDS = 0,25 s` avec la force neutre utilisée par la session. Un réveil par cube
conserve les yeux et la vocalise, sans piste motrice.

Le détecteur pur `cozmonaute/secousses.py` suit la gravité pendant le calme et calcule une RMS vectorielle
(accélération moins gravité) et un pic de norme gyro sur 0,5 s. Les seuils **provisoires** sont 5 000 mm/s²
et 2 rad/s, dépassés pendant trois échantillons consécutifs. Le délai réfractaire est de 1,5 s ; le verrou
se libère après 0,5 s de fenêtre calme (RMS < 1 900 mm/s² et pic gyro < 0,72 rad/s), ou à la fin confirmée
de l’épisode même si le calme reste imparfait. Un trou supérieur
à 0,25 s, un échantillon invalide ou un mouvement propre efface la fenêtre. Être tenu seul ne l’inhibe pas.
Ces exclusions conservent le réfractaire et le verrou. Un épisode reste actif jusqu’à 1,5 s de calme
observé ; les pauses plus courtes ne créent pas de nouveaux débuts. Sans nouvelle énergie forte pendant
2,5 s, le suivi se termine aussi, même si du bruit empêche de reconnaître le calme.
Les mouvements propres sont les commandes acceptées par la protection commune, dont les animations avec
tête, bras ou corps, avec 0,25 s de stabilisation après mouvement (provisoire). Une commande ponctuelle
de tête ou de bras réserve au plus 1,5 s avant cette stabilisation (provisoire).
Les clips bornés de secousse et les expressions interruptibles de tête/bras sans roues constituent une
exception à l’exclusion du mouvement propre : l’IMU reste observée pour ne pas masquer une vraie secousse continue. La continuation demande une RMS > 6 000 mm/s²
et un pic gyro > 2 rad/s (**provisoires**, au-dessus du bruit propre synthétique testé). Le renouvellement demande en plus un échantillon de moins de 0,25 s dont l’accélération relative
dépasse 6 000 mm/s² et la norme gyro dépasse 2 rad/s. Le calme et l’âge de cette preuve restent observés
pendant ces clips ; un épisode encore protégé ne signifie pas que la personne secoue encore. Les vitesses de roues et drapeaux de moteurs
bruts ne suffisent pas à exclure des échantillons.

Le cerveau pur décide d’une histoire de secousse commune à la main et à la surface :

1. Sursaut dès le début, puis étourdissement et agacement au plus tôt toutes les 1,5 s,
   avec six renouvellements au maximum. Seule une preuve IMU forte récente autorise ces relances.
2. Après 0,45 s sans cette preuve, un bref air sonné remplace l’escalade, une seule fois dans la main.
   Une pause suivie d’une reprise garde l’escalade du même épisode.
3. La dépose exige 0,35 s de drapeau « soulevé » absent et la fin IMU de l’épisode : le drapeau
   intermittent pendant un geste violent ne suffit pas. Dans les 6 s suivant la pause, elle donne
   un seul après-coup. Une dépose commencée dans cette fenêtre reste admissible si la stabilité
   ou la fin IMU n’est confirmée qu’après son expiration ; l’histoire garde sa priorité en attendant.
   Sans dépose dans cette fenêtre, Cozmo retrouve ses esprits dans la main.
4. Geste bref et léger : clignement et soulagement muets. Sinon : tête qui oscille, yeux dépareillés,
   petit grognement sans mot, puis geste pour se ressaisir. L’étourdissement dure 1,5 s ou 3 s ;
   le cas fort garde des yeux grognons. Les cibles motrices de chaque clip finissent avant 1 s,
   conformément à la protection existante. Le contrôleur maintient la dernière image du clip
   pendant toute la fenêtre, puis celle de la récupération jusqu’à la fin de la priorité.
   Les yeux procéduraux et réactifs, le regard et le suivi du visage (tête et roues) cèdent pendant
   toute cette priorité. Arrêt, commande explicite et vraie chute libèrent le maintien ; une nouvelle
   secousse remplace immédiatement l’image et le clip précédents.
5. Une nouvelle secousse interrompt immédiatement l’après-coup et repart au sursaut. La fin précédente
   est abandonnée ; aucune dépose ou tape ne rejoue l’escalade. Sans secousse, la réaction « reposé »
   habituelle est conservée.

L’intensité **provisoire** accumule le temps de preuve récente pondéré par la RMS divisée par 5 000,
avec un pas plafonné à 0,1 s pour ne pas intégrer les trous du flux. Charge < 0,6 et pic < 1,8 : léger ;
charge ≥ 10, ou charge ≥ 6 avec pic ≥ 4,5 : fort ; sinon moyen. Un pic bref ne suffit donc plus à
classer le geste comme fort. Ces limites sont recalées sur la distribution des trois relevés :
par exemple charge 4,10 / pic 2,17 et charge 5,53 / pic 4,80 donnent un après-coup moyen ;
la longue secousse du direct vers 88 s (charge 6,61 / pic plafonné à 5) reste forte.
La force RMS et le pic utilisés sont plafonnés à 5. L’après-coup moyen ajoute −0,1 au calme, le fort −0,3,
en plus de l’événement initial (−0,2). La décroissance ordinaire du calme s’applique : maintien 60 s,
retour vers le neutre à 600 s. Les seuils de début des secousses douces restent inchangés.

Pendant l’histoire et les 2 s qui suivent sa récupération, dépose, ennui, main trop proche, tapes,
retournements, soulèvements, fatigue et intentions de repos cèdent. Les tapes ne comptent pas et
n’affectent pas l’humeur. Une réaction lente commencée avant le début est invalidée immédiatement.
La chute conserve l’arrêt moteur immédiat sur le drapeau brut. Seule son **expression** est filtrée
pendant l’histoire : sous 0,35 s sans preuve de faible gravité, le bref signal de dépose reste dans
l’histoire ; faible gravité (< 4 000 mm/s², maintenant ou dans les 0,5 s précédentes) ou drapeau durable
rendent l’expression de chute prioritaire. Arrêt et perte de liaison restent prioritaires.
La protection commune, ses limites et son exception bornée restent inchangées ; aucune chenille.

Le détecteur exclut le signal de chute et les 0,35 s de stabilisation qui le suivent. Un début exige
un échantillon courant encore mobile (norme gyro ≥ 0,72 rad/s ou variation de norme d’accélération
≥ 1 900 mm/s²) ; pendant une réaction, le gyro > 2 rad/s doit dater d’au plus 0,12 s. Cela retire
les débuts dus à la queue de fenêtre après dépose, sans abaisser les seuils RMS/gyro du début.
Ces filtres sont **provisoires**, issus du relevé instrumenté du 4 décembre.
Voir le [protocole du 3 décembre](protocoles-evaluation.md#secousses-du-corps-de-cozmo--3-décembre-2026).

Sept clips muets avec leurs pistes motrices sont préparés à la création de la session : sursaut,
étourdissement, agacement, récupération, air sonné, groggy et très groggy. Aucun rendu n’est nécessaire
à la première détection, même si les vocalises ne sont pas prêtes. L’air sonné et la récupération restent muets.
Le travailleur de connexion attend la fin du réveil puis prépare les vocalises du sursaut, de l’étourdissement
et de l’agacement pour le seul stade courant. Deux variantes de grognement sans mot pour les après-coups
moyen et fort sont dérivées de cette préparation : cinq clips sonores en plus des sept clips muets,
sans conserver le PCM. Un changement de stade prépare le nouveau jeu de clips hors verrou, en remplaçant
les anciens. La déconnexion et `close()` annulent le travail et rejoignent le travailleur.
La détection réutilise ces clips ; elle ne synthétise ni voix ni images. Pendant la préparation, le clip muet
correspondant, déjà encodé avec ses mouvements, reste disponible. Le premier paquet d’image est envoyé immédiatement après
acceptation du clip par la protection ; le journal `robot.latence`, niveau EVENT, mesure détection → premier
paquet côté hôte. Cette durée exclut le transport Wi-Fi et l’affichage physique. Les réactions lentes déjà
préparées dans un autre travailleur sont invalidées par la génération du cerveau. Le réglage sans vocalises
et le calme nocturne sélectionnent le clip muet, sans reconstruire la réaction.
