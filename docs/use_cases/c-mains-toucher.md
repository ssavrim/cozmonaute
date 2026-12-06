# C. Mains et toucher

*Cas d'utilisation, thème C. Vue d'ensemble, statut et étape de chaque cas : [`README.md`](README.md).*

## C1. Une main tendue : peur ou curiosité

- **Situation** : une main ouverte s'approche, paume vers lui.
- **Ce qu'on voit** : soit il a peur et recule de quelques centimètres ; soit il est curieux, s'approche doucement et
  lève son bras pour la toucher.
- **Selon l'état et la mémoire** : curieux si la personne est connue et la confiance haute ; craintif sinon, ou si on
  l'a beaucoup secoué ; avec l'habitude, de moins en moins craintif.
- **Sécurité** : approche de quelques centimètres au plus, bras lent, arrêt si la main disparaît ou bouge brusquement.
  Pas de mouvement pendant une partie ; bras ramené au repos à la fin ou à l’abandon, dès que la posture le permet.
  Le bouton Arrêt ne provoque aucun mouvement de retour.
- **Existe en session, à valider sur robot** : points de main, curiosité/prudence et mouvement borné ;
  [seuils et limites](../specs/mains-signes-session.md). **Étape** : 6.
- **Faisabilité** : M — main détectable jusqu'à environ 60 cm avec cette caméra ; au-delà, hors périmètre
  ([`vision.md`](../faisabilite/vision.md)).

## C2. Taper dans la main avec son bras

- **Situation** : la personne présente son poing ou sa main à hauteur du bras.
- **Ce qu'on voit** : Cozmo lève le bras et vient « taper » ; il se réjouit du contact (le choc se voit dans
  l'accéléromètre du robot).
- **Existe en session, à valider sur robot** : offre immobile, bras lent, contact inertiel et délai ;
  [seuils provisoires](../specs/mains-signes-session.md). **Étape** : 6.
- **Sécurité** : refus pendant une partie active ; cadrage réservé au contact, retour du bras au repos après
  succès, délai ou abandon, différé si la posture est dangereuse. Aucun retour sur Arrêt.
- **Faisabilité** : M — détection du contact par le bras à mesurer ([`cubes.md`](../faisabilite/cubes.md)).

## C3. Gestes appris : stop, viens, tourne

- **Situation** : un petit vocabulaire de gestes enregistré par la personne.
- **Ce qu'on voit** : « stop » l'arrête, « viens » le fait approcher (dans les limites de la table), « tourne » le fait
  pivoter.
- **Sécurité** : « stop » est un arrêt comme les autres ; un geste ne lève jamais le verrou d'Arrêt.
- **Existe en session, à valider sur robot** : paume levée immobile pendant plusieurs images pour Stop (hors apprentissage), gestes personnels associés aux actions,
  consentement et effacement ; [commandes](../specs/mains-signes-session.md). Interface à raccorder. **Étape** : 6.
- **Faisabilité** : M — 3 à 5 gestes jusqu'à 60 cm, d'après les résultats publiés d'apprentissage sur une démonstration
  ([`vision.md`](../faisabilite/vision.md)).

## C4. Être touché

- **Situation** : on lui tapote la tête ou le dos.
- **Ce qu'on voit** : il se tourne, content si son calme est haut, agacé après des tapes répétées.
- **Contrainte** : le capteur du dos lit toujours 0 ; seuls les contacts inertiels à
  l’arrêt sont détectables. Un contact léger isolé peut être interprété comme une
  caresse, sans distinguer tête et dos : seuils à valider sur le robot.
- **Félicitation** : trois secondes sans autre contact avant validation, puis au plus
  une fois par 180 secondes (`PROVISIONAL_CARESS_PRAISE_INTERVAL_S`). Une secousse,
  partie, séquence, portage ou Arrêt annule l’attente. Les tapes répétées ne donnent
  aucun renforcement et gardent leurs réactions habituelles. La logique est pure et testée.
- **Existe, à valider sur robot** : réaction joyeuse quand le calme est haut, réponse habituelle au neutre,
  agacement quand le calme baisse ou après des tapes répétées. Les vrais contacts de la session sont comptés dans
  une fenêtre courte, y compris pendant une réaction ; les chocs en roulant restent des obstacles.
  [Seuils provisoires et tests](../specs/regard-personnes-session.md). **Étape** : 1 / 4.

## C5. Être soulevé, porté, retourné ou secoué

- **Existe** : réactions à la chute, au soulèvement, au port prolongé, à chaque orientation, à la repose.
- **Existe** : en main comme au sol, une secousse provoque un sursaut visible de la tête et du bras,
  avec les yeux et la voix, sans roues ni chenilles. Si elle continue, il devient étourdi puis agacé,
  au plus tôt toutes les 1,5 s et au plus six fois.
- **Après le geste** : encore tenu, il reste brièvement sonné. Reposé dans les 6 s, il est groggy une
  seule fois : tête qui oscille, yeux dépareillés, petit grognement sans mot, puis il se ressaisit.
  Un geste bref et léger donne un clignement de soulagement ; un geste fort ou long laisse des yeux
  grognons plus longtemps et abaisse davantage le calme. Une nouvelle secousse interrompt cet après-coup.
  Les yeux restent dépareillés pendant les 1,5 s de l’après-coup moyen ou les 3 s du fort,
  même avec un visage visible. Un pic bref seul ne suffit pas à rendre l’après-coup fort.
  Une dépose commencée dans les 6 s garde son après-coup même si sa confirmation arrive plus tard.
  Une dépose sans secousse garde le « reposé » habituel.
- **Priorité** : pendant l’histoire et les 2 s après sa récupération, dépose, ennui, main trop proche,
  tapes, retournements, soulèvements, fatigue et repos ne produisent aucune expression concurrente.
  Le regard et le suivi du visage ne remplacent ni les yeux ni la tête et ne font pas tourner les roues.
  Les tapes ne comptent pas et ne modifient pas l’humeur. La dépose stable et la fin IMU empêchent
  les drapeaux intermittents en main de lancer l’après-coup. Un bref signal de chute à la dépose
  cède seulement pour l’expression ; l’arrêt moteur brut est immédiat. Une chute confirmée, la
  liaison perdue et Arrêt restent prioritaires. Toute commande explicite libère les moteurs.
- **Vérifié en rejeu** : cinq épisodes du 3 décembre, neuf du premier essai du 4 décembre, puis
  des scénarios synthétiques de secousse longue, dépose et Arrêt. Les seuils restent à valider physiquement.
  Seuils et durées restent provisoires ; nouveaux mouvements et bruit IMU restent à mesurer sur robot. Voir le
  [protocole du 4 décembre](../specs/protocoles-evaluation.md#secousses-vives--4-décembre-2026).
