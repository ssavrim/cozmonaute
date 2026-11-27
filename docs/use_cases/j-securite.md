# J. Sécurité visible

*Cas d'utilisation, thème J. Vue d'ensemble, statut et étape de chaque cas : [`README.md`](README.md).*

## J1. Arrêter Cozmo à tout moment

- **Existe** : le bouton Arrêt interrompt tout, y compris une analyse en cours.

## J2. Le bord de la table

- **Existe** : arrêt au vide, recul, mémoire des bords ; près d'un bord connu, les réactions se font avec les yeux et le
  son seulement. **À faire** : montrer la prudence (regarder en bas, hésiter) quand il refuse d'avancer.

## J3. Batterie faible

- **Existe** : avertissement, retour au chargeur, recherche du chargeur.
  Les décisions portent sur une tension filtrée (médiane sur 15 s) restée 10 s sous le seuil ; pendant les 2 minutes
  qui suivent la descente du chargeur, seul un seuil abaissé de 0,1 V le fait revenir (la tension baisse sous la charge
  des roues). « Ne charge plus » ne veut pas dire « plein » : il descend seul quand il a chargé puis cessé de
  charger et passé au moins 15 min sur le chargeur, ou après 30 min de toute façon. Revenu pour batterie faible moins de 10 min après sa descente, il charge plus
  longtemps la fois suivante (45 min, 90 min au plus) et le dit quand on l'appelle : « Ma batterie est encore faible :
  je recharge ». Valeurs provisoires, à mesurer : le journal note la durée de chaque charge et la tension filtrée 10 s
  et 60 s après la descente, et l'événement `retour_chargeur` de la mémoire garde la charge et la descente qui l'ont
  précédé.
