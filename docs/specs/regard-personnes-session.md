# Regard et personnes dans la session

Raccordement du 28 novembre 2026 : D1, D2, B6, spectacle B7, commande B8 et C4.
Implémenté et testé hors ligne ; aucune mesure de retard visible ni validation physique annoncée.
D3, suivi en translation, reste reporté à la protection commune.

## Caméra et regard

`RobotSession._on_image` conserve la date monotone de réception et calcule le mouvement hors du verrou de session.
Un verrou distinct refuse un calcul concurrent, avec au plus 15 traitements/s. Première image, changement de taille,
éclairage global, rotation ou mouvement propre ne fournissent pas de cible de mouvement. La différence détecte une
région changée ; elle ne reconnaît ni doigt, ni main, ni objet. La reconnaissance des visages reste indépendante et
conserve la date d’entrée de l’image pour le regard. Une reconnaissance lente reste reçue par la présence,
les salutations et la mémoire à la fin du calcul : le filtre de 1,2 s ne concerne que les cibles du regard.
Le petit mouvement détecté ici ne déclenche pas la réaction historique `motion` du cerveau : celle-ci conserve
son seuil de plus de 10 % de l’image, la tête en position et plus d’une seconde après un mouvement automatique.
Toute image avec roues, tête ou bras en mouvement efface la référence de différence ; après la dernière de ces
images, `GAZE_SETTLE_S` de repos est requis avant une nouvelle référence, puis une image pour la comparaison.

Les centres normalisés des visages, du mouvement et des marqueurs de cube récents alimentent `regard.step`.
Les cubes viennent du guet existant toutes les 1,5 s : une position périmée n’est pas entretenue entre deux regards.
Les visages anonymes reçoivent des identifiants de proximité en RAM. Le nombre de visites module la durée du regard,
pas l’ordre des salutations. Envie de jouer haute favorise le mouvement ; faible confiance ou calme favorise les
regards fuyants. Les yeux se ferment davantage quand le rythme de vie indique la somnolence.

Un seul `ReactiveFace` appartient à la connexion et reprend le dernier visage complet, borné par `face_parameters`.
Il conserve le contrôleur et ses files ; les clips, images explicites et sons ont la priorité. Aucun regard n’appelle
`cancel_anim` ni n’envoie directement une image au robot. L’adaptateur est effacé à l’Arrêt, à la perte de cible ou
d’images, aux transitions de sommeil et au changement d’activité ; il est démonté à la déconnexion.
Le suivi manuel historique hors mode compagnon reste disponible.

Les relais sont des demandes relatives : tête entre −20° et 35°, correction au plus 8° ; pivot borné à 15° demandés,
réalisé par une courte commande de roues opposées (bail au plus 250 ms). Le calibrage angulaire reste provisoire.
Télémétrie récente, robot posé, absence de bord et `_turn_safe` sont vérifiés ; roues autorisées et hors chargeur
pour un pivot. Enrôlement, jeux, exploration, recherche, navigation, accostage, animations et réactions gardent leurs
moteurs. Le guetteur de bord et l’expiration du bail restent actifs.
Les demandes `turn_to_face` et `track_face` conservent le suivi protégé historique, y compris pendant une
salutation, lorsque le regard ne demande pas de relais du corps. Un arbitre unique et le bail des roues empêchent
de cumuler les commandes ; le suivi utilise le visage choisi par le regard quand il est disponible.

`status()['regard']` contient :

| Champ | Sens |
|---|---|
| `target_kind` | `face`, `motion`, `cube` ou `null` |
| `point` | `[x, y]` normalisé, lissé, x vers la droite et y vers le bas |
| `latency_estimate_ms` | dernier délai observation → envoi + avance estimée / 30 Hz ; `null` sans mesure récente exploitable |

Cette estimation ne comprend pas exposition, compression ni transmission caméra avant réception PC ; elle n’est pas
une mesure de l’allumage de l’écran. `ReactiveFace.samples` fournit les mesures d’envoi brutes bornées à 300 entrées.
Appliquer le [protocole de latence](protocoles-evaluation.md#regard-étape-4), notamment au premier regard et à la fin
d’un son. Les seuils de fraîcheur (image 0,5 s ; visage 1,2 s), association, repos et relais sont provisoires.

## Spectacle et réponse

Le cerveau reste pur : il reçoit le dernier instant d’une félicitation ou d’un jeu partagé attribuable aux personnes
reconnues en vue. Après les salutations, une sociabilité > 0,7, un calme > 0,3 et un événement positif depuis moins de
180 s autorisent un tirage de probabilité 0,25, au plus toutes les 30 s. Deux spectacles sont séparés d’au moins
600 s. Aucun départ la nuit, somnolent, au calme bas, au bord ou pendant un jeu.

`rea:cadeau` contient visage, lumière du dos, sons synthétiques et danse de tête/bras, sans paquet de chenilles.
Les cubes connectés s’allument temporairement ; leurs couleurs sont restaurées après le clip ou à l’Arrêt.
Les protections sont revérifiées juste avant lecture. Seul un spectacle effectivement lancé est enregistré, avec
le sujet de la personne et `donnees.spectacle = cadeau`, dans un événement `humeur` du vocabulaire existant.
Ce n’est pas un résultat de partie. Ensuite, attente jusqu’à 12 s après le spectacle ; une nouvelle félicitation ou
un jeu partagé provoque une réponse joyeuse. Les seuils sont provisoires.

`command('called_by_name', {})` requiert le mode compagnon et une télémétrie récente. Une demande attend au plus
10 s à partir du dernier appel, puis expire ; les réponses sont espacées d’au moins 4 s.
Un visage visible reçoit le regard et une correction de tête ;
sans visage, courte recherche de tête sans roues. Réponse « Oui ? » si une voix est disponible, sinon signal propre
`rea:reponse`. Une demande peut réveiller le compagnon endormi et remet alors son délai de sommeil à zéro.
Tant qu’elle attend, elle empêche le rendormissement sur le chargeur sans demander à elle seule d’en descendre.
Les recherches sans visage et les périodes de focalisation sur un visage s’excluent.
`brain.reason` mentionne le visage visible ou
l’absence de personne, sans identifier la source de la voix. Détection locale du nom et consentement micro relèvent
du navigateur ; aucune écoute n’est ajoutée au robot.

## Toucher et jeux

Les deux chemins de tape existants passent par le même compteur. Sur 20 s, trois tapes déclenchent l’agacement ;
calme > 0,4 donne une réaction contente, calme < −0,3 une réponse agacée, et le neutre garde sa réaction habituelle.
Le délai entre réactions reste 6 s. Les impacts pendant une commande de roues restent des collisions.
Les seuils sont provisoires ; aucune caresse n’est déduite.

Une partie active refuse tout nouveau `game_start` avec une erreur française et conserve son instance. Le cube
utilisé refuse `cube_color` ; le jeu autonome du compagnon protège aussi sa cible. Le statut de session ajoute
`game.max_length` pour Suite de couleurs, égal à `total_rounds` selon le stade (3, 5 ou 8). Le moteur de jeu pur
reste dans son fichier propre, en dehors du périmètre de ce raccordement.
Si une partie démarre pendant le spectacle, les couleurs du cadeau sont restaurées avant la sauvegarde des
couleurs du jeu, même sans préférence persistante.

## Vérification

`tests/test_regard_session.py` utilise des images synthétiques, un faux robot et le vrai contrôleur d’animation :
mouvement, cadence et verrou, alternance, relais et protections, priorité audio, Arrêt, nom, tapes et spectacle.
Il contient aussi un scénario de caméra diffusée par le simulateur sur `127.0.0.48:41048`, ignoré si les sockets UDP
sont interdites, ainsi qu’un test des images produites par son moteur de rendu sans réseau. Les tests du cerveau
couvrent les entrées neutres, le nom, le calme, la répétition, les conditions
du cadeau et son attente. Les tests de jeux vérifient l’exclusivité et le statut de longueur maximale.
