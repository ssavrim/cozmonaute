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
  (`pycozmo.needs` : énergie, réparation, jeu). **À faire** : besoins reliés aux faits réels, signes visibles,
  affichage.
- **Étape** : 4.

## K2. Les caprices

- **Situation** : de temps en temps, Cozmo réclame de l'attention sans besoin réel.
- **Ce qu'on voit** : il appelle (son, yeux suppliants), tourne vers la personne. Si on le rassure (une tape sur la
  tête) ou si
  on l'ignore gentiment, il se calme ; au fil des jours, il en fait moins si on ne cède pas à chaque fois, et plus si on
  cède toujours.
- **Garde-fous** : au plus quelques caprices par heure de présence, jamais quand personne n'est là, jamais
  d'escalade ; ne pas y répondre n'a aucune conséquence durable.
- **À faire** : tout. **Étape** : 4.

## K3. Le féliciter

- **Situation** : Cozmo vient de faire quelque chose (trouver un cube, réussir un tour, venir quand on l'appelle).
- **Ce qu'on voit** : la personne le félicite (une tape sur la tête, un geste, ou le bouton « Bravo » de l'interface) ;
  il se réjouit, et refait plus volontiers ce qui a été félicité.
- **Décision** : pas de réprimande. Une demande d'arrêt (Arrêt, geste « stop ») arrête sans valeur de punition.
- **À faire** : tout. **Étape** : 4.

## K4. Grandir selon la façon dont on s'occupe de lui

- **Situation** : sur des semaines.
- **Ce qu'on voit** : un tempérament durable se dessine et se voit dans ses choix : câlin (beaucoup de contacts et de
  félicitations),
  joueur (beaucoup de jeux), curieux (beaucoup de nouveautés), prudent (souvent soulevé, secoué ou surpris). Il évolue
  lentement et peut changer si on change de façon de faire.
- **Garde-fou** : aucun tempérament n'est « raté » ni puni ; tous sont attachants. L'interface explique ce qui l'a
  façonné.
- **À faire** : tout ([`etats-personnage.md`](../specs/etats-personnage.md), tempérament). **Étape** : 4.
- **Faisabilité** : F techniquement ; effet perçu à évaluer après quelques semaines
  ([`personnage.md`](../faisabilite/personnage.md)).

## K5. Une absence sans culpabilité

- **Situation** : la personne n'a pas connecté Cozmo depuis longtemps.
- **Ce qu'on voit** : au retour, un réveil un peu lent puis une joie de retrouvailles (A3) ; jamais de reproche
  appuyé, de tristesse durable ni de perte.
- **Garde-fous** : aucune notification pour réclamer, rien ne se dégrade pendant l'absence, aucun compteur de jours
  manqués.
- **À faire** : règles de restauration des états et des besoins. **Étape** : 3.

## K6. Partir en vacances

- **Situation** : la personne indique dans l'interface qu'elle s'absente.
- **Ce qu'on voit** : Cozmo dit au revoir et s'endort ; au retour, il reprend exactement où il en était.
- **À faire** : mode « absence » qui fige états, besoins et âge affiché. **Étape** : 3.
