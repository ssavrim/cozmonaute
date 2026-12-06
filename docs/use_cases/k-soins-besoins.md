# K. Soins et besoins

*Cas d'utilisation, thème K. Vue d'ensemble, statut et étape de chaque cas : [`README.md`](README.md). Inspiré des
animaux virtuels (Tamagotchi, 1996) et des besoins ajoutés à Cozmo en 2017, en retenant leurs leçons : pas de mort,
pas de culpabilité, des besoins réels plutôt que simulés quand c'est possible.*

## K1. Ses besoins : se reposer, jouer, être entretenu

- **Situation** : au fil de la journée, Cozmo a besoin de repos (sa vraie batterie), de jeu (sans jeu depuis
  longtemps) et parfois d'entretien (un vrai étalonnage de la tête et du bras, ou des roues à nettoyer quand
  l'odométrie dérive).
- **Ce qu'on voit** : des signes visibles et progressifs : il bâille et ralentit quand il est fatigué, apporte un cube
  ou tourne autour quand il veut jouer, grince et secoue la tête quand il a besoin d'entretien. L'interface montre ses
  trois besoins.
- **Selon l'état** : un besoin satisfait rend Cozmo plus content ; un besoin négligé le rend moins disponible (il joue
  moins bien, il réclame), jamais malade ni en danger.
- **Existe** : batterie et retour au chargeur ; étalonnage de la tête et du bras ; modèle de besoins de PyCozmo
  (`pycozmo.needs` : énergie, réparation, jeu), besoins du compagnon reliés au repos sur le chargeur, aux jeux et aux
  soins déclarés ; valeurs et causes disponibles dans le statut. La fatigue cumule 20 minutes d’activité dans la
  dernière heure. Les retours pour repos sont distincts des retours pour batterie faible et leurs tentatives sont
  bornées ; les jeux terminés satisfont le besoin de jeu, gagnés ou perdus, une fois par partie. Seuls les jeux
  partagés comptent pour la croissance. Un manque de jeu encourage le jeu sans bloquer l’exploration. L’entretien ne bloque ni exploration
  ni jeu et ne produit pas de refus : seulement une demande douce et occasionnelle.
  L’interface place les trois besoins sur la caméra : turquoise, ambre avec point,
  corail avec « ! ». La goutte déclare le nettoyage immédiatement, sans confirmation,
  puis affiche « Nettoyé » et une phrase avec son nom ; déjà propre, « Tout propre »
  sans nouvel enregistrement. **À faire** : validation sur le robot.
- **Étape** : 4.

## K2. Les caprices

- **Situation** : de temps en temps, Cozmo réclame de l'attention sans besoin réel.
- **Ce qu'on voit** : il appelle (son, yeux suppliants), tourne vers la personne. Si on le rassure (une tape sur la
  tête) ou si
  on l'ignore gentiment, il se calme ; au fil des jours, il en fait moins si on ne cède pas à chaque fois, et plus si on
  cède toujours.
- **Garde-fous** : au plus quelques caprices par heure de présence, jamais quand personne n'est là, jamais
  d'escalade ; ne pas y répondre n'a aucune conséquence durable.
- **Existe** : refus occasionnels d’activités volontaires, cause honnête dans le cerveau et budget persistant borné.
  Seuls les caprices effectivement choisis par le cerveau consomment le budget ; un candidat ignoré ne compte pas.
  La sécurité et Arrêt passent avant. **À faire** : mise en scène complète des envies d’attention. **Étape** : 4.

## K3. Le féliciter

- **Situation** : Cozmo vient de faire quelque chose (trouver un cube, réussir un tour, venir quand on l'appelle).
- **Ce qu'on voit** : la personne le félicite (un contact léger et isolé sur la tête, ou un geste) ;
  il se réjouit, et refait plus volontiers ce qui a été félicité.
- **Décision** : pas de réprimande. Une demande d'arrêt (Arrêt, geste « stop ») arrête sans valeur de punition.
- **Existe** : `RobotSession.praise(activity)` renforce temporairement confiance et préférence de l’activité récente.
  Un contact léger détecté immobile attend trois secondes de calme puis appelle ce
  parcours au plus une fois toutes les trois minutes (constante provisoire nommée).
  Secousses, contacts répétés, jeux et programmes ne félicitent pas. Leurs effets
  habituels restent conservés. Pas de bouton de félicitation dans Compagnon.
  L’IMU ne localise pas la tête par rapport au dos ; geste à valider physiquement.
  **À faire** : validation du contact et gestes de félicitation. **Étape** : 4.

## K4. Grandir selon la façon dont on s'occupe de lui

- **Situation** : sur des semaines.
- **Ce qu'on voit** : un tempérament durable se dessine et se voit dans ses choix : câlin (beaucoup de contacts et de
  félicitations),
  joueur (beaucoup de jeux), curieux (beaucoup de nouveautés), prudent (souvent soulevé, secoué ou surpris). Il évolue
  lentement et peut changer si on change de façon de faire.
- **Garde-fou** : aucun tempérament n'est « raté » ni puni ; tous sont attachants. L'interface explique ce qui l'a
  façonné.
- **Existe** : traits lentement façonnés par les événements, persistés et utilisés dans les choix et variantes
  ([`etats-personnage.md`](../specs/etats-personnage.md)). **À faire** : affichage et évaluation dans la durée. **Étape** : 4.
- **Faisabilité** : F techniquement ; effet perçu à évaluer après quelques semaines
  ([`personnage.md`](../faisabilite/personnage.md)).

## K5. Une absence sans culpabilité

- **Situation** : la personne n'a pas connecté Cozmo depuis longtemps.
- **Ce qu'on voit** : au retour, un réveil un peu lent puis une joie de retrouvailles (A3) ; jamais de reproche
  appuyé, de tristesse durable ni de perte.
- **Garde-fous** : aucune notification pour réclamer, rien ne se dégrade pendant l'absence, aucun compteur de jours
  manqués.
- **Existe** : restauration avec dérive hors ligne bornée, retour des humeurs au neutre et besoins moyens après une
  longue absence, tempérament préservé, retrouvailles sans reproche. **Étape** : 3.

## K6. Partir en vacances

- **Situation** : la personne indique dans l'interface qu'elle s'absente.
- **Ce qu'on voit** : Cozmo dit au revoir et s'endort ; au retour, il reprend exactement où il en était.
- **Existe** : `start_holidays()` / `stop_holidays()` figent humeurs, besoins et âge, y compris après reconnexion,
  avec cumul des vacances terminé persisté. **À faire** : commandes et au revoir dans l’interface. **Étape** : 3.
