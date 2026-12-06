# Deux Cozmo

*Étude de faisabilité du cas I5 (rencontrer un autre Cozmo).*

## Contraintes

- Chaque Cozmo est **son propre point d’accès Wi-Fi** et répond toujours à la même adresse (172.31.1.1) ; il n’accepte
  que des paquets venant de son réseau (172.31.1.0/24). Un PC rejoint un seul robot par interface Wi-Fi.
- Deux robots sur un même PC demandent deux interfaces Wi-Fi **et** une séparation réseau (même adresse des deux
  côtés : espaces de noms réseau sous Linux). Plus simple : **deux PC**, chacun avec son robot et son Cozmonaute,
  reliés par le réseau filaire ou un autre réseau.
- Un Cozmo n’a pas de marqueur : reconnaître physiquement l’autre demande un **repère posé sur le robot** ou un
  **détecteur appris** (images à collecter). Un échange réseau seul ne prouve ni la présence sur la même table, ni
  une reconnaissance visuelle, ni une position relative fiable.

## Protocole exploratoire retenu

Le module `cozmonaute/rencontre.py` fournit le protocole et la machine de rencontre. Le cœur est déterministe :
les transitions renvoient de nouveaux états, les dates et l’aléa sont fournis par l’appelant. Il ne consulte pas la
mémoire, la caméra ou le robot et ne produit **aucune commande de mouvement**. Une petite classe `UDPTransport`
isole les entrées et sorties. Cette livraison ne branche ni la session ni les interfaces : les écrans, boutons et
la persistance décrits ci-dessous sont le contrat de cette future intégration.

### Activation et appairage

1. Sur chaque ordinateur, la personne active explicitement les rencontres, choisit une **adresse IPv4 de son
   interface LAN**, l’adresse et le port de l’autre instance, puis lance l’appairage. Aucune découverte, diffusion,
   résolution DNS ou confiance automatique. Le transport accepte les adresses privées RFC 1918 et la boucle locale
   pour les tests ; il refuse les adresses génériques, publiques, multicast et le sous-réseau du robot
   **172.31.1.0/24**, tant pour la liaison que pour le pair. Il ne crée aucune socket avant
   `start()` et lie celle-ci à l’adresse choisie, jamais à `0.0.0.0`, puis la connecte au pair choisi pour que le noyau
   filtre les autres adresses et ports source. Un échec de création, de liaison ou de connexion de la socket
   devient une erreur `ProtocolError('interface')` en français, avec l’erreur système conservée comme cause.
2. `start_pairing(enabled=True, entropy=secrets.token_bytes(64), now=monotonic())` crée un échange éphémère
   Diffie–Hellman, groupe fixe MODP 2048 bits nº 14. Chaque côté échange d’abord son engagement SHA-256 (`commit`)
   sur sa clé publique et son nonce aléatoire. Le premier engagement distant est verrouillé : impossible de le
   remplacer pendant cette tentative. Les révélations (`reveal`) ne sont émises qu’après ce verrouillage ; elles
   doivent correspondre à l’engagement. Les clés publiques triviales et celles hors du sous-groupe sont refusées.
3. Le secret partagé et les engagements ordonnés alimentent HKDF-SHA-256. Les deux interfaces affichent le même
   **code de huit chiffres**, groupé `1234-5678`, dérivé de cette transcription. Ce code est une comparaison visuelle,
   **pas un mot de passe court servant seul à dériver une clé**. La personne compare réellement les deux écrans.
   En cas de différence, elle abandonne avec `cancel_pairing()` et recommence avec un nouvel aléa. Une nouvelle
   tentative exige une nouvelle action ; ne jamais recommencer ou accepter des codes automatiquement.
4. Chaque personne confirme localement le code avec `confirm_pairing()`. Un message `confirm`, authentifié et
   distinct selon le sens, atteste cette confirmation à l’autre côté. `open_channel()` exige la confirmation locale
   **et** celle du pair. Un seul accord ne suffit pas. L’appairage expire après **120 s**. Les trois types de paquets
   peuvent être retransmis à débit limité, sans changer l’engagement. Un message réordonné peut être ignoré :
   l’appelant réessaie jusqu’à l’échéance, sans contourner la comparaison humaine.

La comparaison limite une interposition active à une tentative de deviner le code par appairage accepté par les
personnes ; elle ne protège pas si celles-ci valident sans comparer. Les engagements empêchent de modifier une
révélation après avoir vu celle de l’autre côté. Le protocole expérimental et son implémentation en Python ne sont
pas audités ; les exponentiations ne garantissent pas un temps constant. Une revue de sécurité est nécessaire avant
une diffusion publique. Une machine compromise ou un pair accepté malveillant sont hors de cette garantie.

### Messages autorisés et protection

Après l’appairage, chaque datagramme JSON contient uniquement l’enveloppe (`v`, identifiant de session aléatoire,
compteur, date UTC en millisecondes, type), sa charge utile et une signature HMAC-SHA-256. Les clés d’envoi et de
réception sont distinctes et liées à la transcription ; refléter son propre message ne l’authentifie pas.

| Type | Charge utile autorisée |
|------|------------------------|
| `presence` | `nickname` : pseudonyme de robot explicitement choisi pour le partage, 1 à 24 caractères ; `stage` : `bebe`, `enfant`, `adulte` ; `mood` : `neutre`, `joyeux`, `calme`, `curieux`, `fatigue` |
| `seen` | Objet vide : déclaration « je vois un autre robot », sans personne ni image |
| `greeting` | Deux compteurs identifiant précisément les déclarations `seen` locale et distante |

Les champs supplémentaires, doublons de clés JSON, versions inconnues, valeurs non finies et types incorrects sont
refusés. Le pseudonyme est un alias de partage indépendant : **ne jamais recopier un nom de personne, le nom privé
du robot ou un autre champ de mémoire automatiquement**. Il n’existe aucun champ pour les visages, personnes,
numéros de série, jeux, souvenirs, photos, sons, positions ou texte libre. Le validateur borne l’alias et refuse les
caractères de contrôle et adresses courriel ; il ne peut pas savoir si un alias choisi par la personne est son
prénom. L’interface devra expliquer de choisir un pseudonyme sans donnée personnelle. L’humeur est un état grossier
du personnage, aucune observation sur une personne et aucune interprétation mémorielle.

- **Taille** : au plus **1 024 octets**, vérifiés avant de parser, également pour l’appairage. La socket lit au plus
  1 025 octets pour repérer les datagrammes trop longs sans accepter leur préfixe tronqué.
- **Rejeu** : compteurs entiers strictement croissants par sens, entre 1 et 2⁶³−1, et date distante à **30 s** au plus
  de l’heure locale. Les trous sont permis ; doublons et paquets arrivés dans le désordre sont ignorés. Une mauvaise
  signature ou une date refusée n’avance jamais le compteur ni la date de dernière présence valide.
- **Débit** : **10 messages par fenêtre glissante de 1 s**, dans chaque sens. Les échecs de décodage, signatures
  incorrectes et replays consomment aussi le budget entrant. Les transitions `receive_pairing()` et `receive()`
  renvoient l’état à conserver **même en cas de rejet**. Le transport limite aussi les émissions d’appairage et
  connecte la socket UDP au pair : le noyau filtre les sources étrangères avant la file de réception du pair.
  Une seule lecture est effectuée par `poll()`, même en cas de rejet. Les budgets ont une taille bornée
  et ne créent pas une table par adresse source.
- **Indisponibilité** : `channel_status()` signale le pair injoignable après **15 s** sans message authentifié.
  L’appelant peut envoyer une présence toutes les quelques secondes ; l’absence de réponse ne prouve pas une
  absence physique. Aucun acquittement ni dialogue de mouvement n’est implicite.

Les clés et compteurs restent en mémoire vive. `pairing, channel = open_channel(pairing, now=...)` renvoie un
appairage désactivé dont les secrets sont effacés ; une nouvelle ouverture avec cet état échoue. Comme pour les
autres transitions pures, l’appelant conserve le remplacement et jette l’ancien objet. Un seul propriétaire
sérialise les transitions et conserve l’état d’émission avant d’envoyer. Après arrêt réseau,
redémarrage ou perte de cet état, on refait un appairage avec **un nouvel aléa**, jamais une remise à zéro des
compteurs sous les anciennes clés. Ne pas enregistrer les objets d’appairage ou les clés dans les journaux.

### Machine de rencontre et familiarité

La session fournit une déclaration locale par action explicite de la personne, ou ultérieurement par une heuristique
documentée. `seen` signifie seulement que cette déclaration existe ; il ne démontre pas une reconnaissance du robot.
Un résultat d’heuristique restera une déduction dans la mémoire, jamais une observation visuelle inventée.

| État | Transition |
|------|------------|
| `waiting` | Une déclaration seule attend ; deux déclarations reçues localement à moins de **5 s** d’intervalle ouvrent `greeting`. Jusqu’à **64 références non expirées par côté** sont conservées malgré les répétitions, chacune avec sa propre échéance ; les plus anciennes sont évincées si nécessaire. |
| `greeting` | `greeting_request()` propose les deux références ; l’appelant signe et envoie, puis confirme `local_greeting`. Un `peer_greeting` authentifié confirme les références inversées. Si elles diffèrent mais figurent toutes deux dans les historiques non expirés, la machine les adopte, invalide sa salutation précédente et propose une réponse correspondante. Ce choix reste fixé jusqu’à la réponse ou l’expiration, même si les salutations se croisent. |
| `cooldown` | Après les **deux** salutations, le nombre de rencontres augmente une seule fois ; aucune nouvelle rencontre avant **60 s**, puis il faut deux nouvelles déclarations. |
| `stopped` | Arrêt efface toute rencontre en cours avant validation, même si le compteur restauré est invalide. Une horloge invalide conserve `last` ; une horloge reculant ne le diminue pas. Les événements suivants restent sans effet jusqu’à `resume`, action locale explicite, sous réserve d’un état et d’une horloge valides. |

L’échange de salutations expire **5 s** après la réception de la seconde déclaration ; une adoption prend les
dates des références adoptées, sans les rafraîchir. Les répétitions récentes
restent disponibles après expiration de l’échange précédent : la perte d’une déclaration ne fige pas les deux
côtés sur des références incompatibles. Le temps de la machine est
monotone ; la fenêtre de rencontre est une fenêtre **locale de réception**, pas une preuve d’observations physiques
simultanées. Les dates signées réduisent l’ancienneté d’un paquet, mais un retard de réseau reste possible dans la
tolérance de fraîcheur. Une salutation perdue peut laisser un seul côté comptabiliser la rencontre ; UDP ne donne
pas d’accord distribué certain. L’échec reste sans mouvement ni augmentation au côté qui n’a pas reçu les deux
salutations. Aucune retransmission tardive ne peut confirmer une rencontre aux nouvelles références.

Les seuils de **5 s**, **60 s** et **3 rencontres** pour `familiar` sont des constantes **provisoires**, à mesurer sur
les robots. La familiarité est un compteur local sans jugement négatif et n’est jamais transmise. L’appelant charge
`Meeting(meetings=...)` depuis son propre enregistrement de pair choisi par la personne, puis persiste le nouveau
compteur à l’entrée dans `cooldown`. Il doit aussi conserver la date de dernière rencontre pour rétablir le délai
restant après redémarrage, sans persister une valeur d’horloge monotone. Le pseudonyme distant modifiable n’est pas
une preuve d’identité durable ; rattacher un nouvel appairage à une familiarité existante demande un choix local.
Effacer cet enregistrement efface la familiarité, sans modifier la mémoire des personnes.

### Contrat d’intégration de la session

La session appelle `meeting_step(..., 'tick', now=...)` avant d’examiner une intention de salutation. Elle transmet
les événements distants **uniquement après un `receive()` réussi**, avec le compteur et la charge utile vérifiés.
Les déclarations locales et `local_greeting` correspondent à un encodage réussi et à un envoi accepté par le
transport, jamais à une simple intention. Un échec d’envoi laisse la rencontre incomplète.

Le bouton « Désactiver les rencontres » appelle `UDPTransport.stop()`, `cancel_pairing()`, `disable()` pour le canal
et `meeting_step(..., 'stop')`, et abandonne les intentions déjà en file. L’arrêt de la socket ne supprime pas à lui
seul les objets immuables détenus par l’appelant : celui-ci doit les remplacer par les états désactivés et les jeter.
La reprise réseau exige un nouvel appairage ; la reprise du personnage exige une action locale explicite.

Une salutation est un **événement**, jamais une autorisation de se rapprocher. Si la session choisit ensuite un
regard, son ou geste, toute tête, bras, roue ou animation concernée passe par `MotionGate` et ses contrôles communs
(SEC-01 à SEC-09). **Arrêt gagne toujours** ; une signature correcte ne contourne ni son verrou ni la protection de
la table. Aucun déplacement de rapprochement n’est prévu dans ce module.

Les erreurs ont des libellés français dans `ERRORS`, notamment « Les deux instances ne sont pas appairées »,
« L’autre instance ne répond pas », « Message trop ancien ou horloges décalées » et « Signature incorrecte ».
La session doit les afficher sans annoncer une reconnaissance ou un salut réussi après un refus.

## Menaces et limites

| Menace | Défense et limite restante |
|--------|---------------------------|
| Usurpation d’une adresse LAN, interposition | Endpoint choisi, appairage avec comparaison humaine, HMAC ensuite. L’adresse IP ne constitue jamais une identité. Un pair accepté peut mentir sur ce qu’il voit ; aucune action physique ne lui est confiée. |
| Rejeu, duplication, réordonnancement | Session éphémère, compteurs, dates, références des déclarations et délais. Après perte d’état : nouvel appairage. Un paquet jamais reçu peut encore être retardé dans sa fenêtre de fraîcheur. |
| Inondation de datagrammes et messages malformés | Taille avant parsing, budgets bornés incluant les rejets, une seule lecture par `poll()`, pas de thread ni d’état par source. La socket connectée filtre les sources étrangères dans le noyau avant la file du pair. Usurper à la fois l’adresse et le port du pair peut encore épuiser sa file et son budget avant authentification ; HMAC empêche l’acceptation du message, pas ce déni de service. La session borne aussi sa fréquence de scrutation et ses journaux ; le protocole ne peut empêcher la saturation du lien LAN ou du système. |
| Écoute et vie privée | Liste fermée de données de robot, alias volontaire, aucune donnée de personne extraite. **HMAC authentifie mais ne chiffre pas** : pseudonyme partagé, stade, humeur, horaire et métadonnées IP sont visibles sur le LAN. Utiliser un réseau de confiance ; pas de télémétrie, service externe, broadcast ni journal de paquets. |
| Redémarrage, perte de paquets, horloges décalées | Échec explicite, échéances et réappairage ; ni présence réseau ni absence de réponse ne sont présentées comme une perception physique. Aucun mouvement de secours automatique. |

## Vérification

`tests/test_rencontre.py` couvre l’activation explicite, engagements, validation des clés publiques, comparaison et
double confirmation, consommation de l’appairage à l’ouverture, annulation et expiration, altération/reflet des signatures, rejeu et réordonnancement,
fraîcheur, tailles limites, schéma fermé et budgets incluant les échecs. La machine est testée sur les deux côtés,
avec perte d’une déclaration et répétitions décalées, références incorrectes, historique borné et expirations,
délais, familiarité restaurée, répétitions croisées et priorité d’Arrêt avant validation. Des sockets simulées
vérifient les erreurs de liaison et de réception ainsi que leur cause ; les tests UDP vérifient le filtrage des
sources étrangères avant réception du pair.
Les tests UDP utilisent exclusivement `127.0.0.1` et les ports 41020 à 41039 ; ils sont ignorés avec un motif explicite
si la sandbox interdit UDP. Il reste à exécuter ces tests sur un hôte autorisant UDP, à auditer le protocole et à
mesurer le comportement sur deux vrais robots.

## Verdict

**C** — exploratoire : le cœur du protocole et ses tests existent ; l’activation dans les deux interfaces, les
déclarations de visibilité dans la session, la persistance locale, le repère visuel éventuel et les essais sur table
restent à réaliser. Architecture cible : deux PC, chacun avec son Cozmo et une interface LAN distincte du réseau du
robot. Rien de cela n’est nécessaire aux autres cas ; cette fonction n’active aucun comportement existant par défaut.

## Sources

- PyCozmo, [Capturing Cozmo Communication](https://pycozmo.readthedocs.io/en/latest/external/capturing.html) (point
  d’accès, adresses, filtrage du sous-réseau).
- [RFC 3526, groupe 14](https://www.rfc-editor.org/rfc/rfc3526#section-3) : paramètres du groupe MODP.
- [RFC 5869](https://www.rfc-editor.org/rfc/rfc5869) : dérivation HKDF ; cela ne normalise ni ne certifie le protocole
  de comparaison de codes décrit ici.
