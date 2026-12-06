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

## J4. Sur le dos

- **Implémenté, validation supervisée à compléter** : compagnon actif, sur le
  dos et parfaitement immobile depuis 3 s, Pixel annonce son intention par les
  yeux et un son, puis essaie le clip original de retournement avec chenilles.
  Trois états confirmant le retour à l’endroit coupent immédiatement le clip
  et les moteurs. Deux essais au plus ; ensuite il demande de l’aide et attend
  d’avoir été remis à l’endroit. Sans ressources originales, il demande
  directement de l’aide. Roues du compagnon désactivées : aide sans tentative,
  ou annulation du bail déjà actif. Arrêt, chute, liaison perdue, états trop
  anciens et batterie critique refusent ou interrompent la tentative. Le gyro
  interdit le départ en cas de manipulation ; pendant le clip, la rotation
  propre n’est pas un motif d’annulation.
  L’aide se voit et s’entend sur Pixel : yeux et son court, sans aucun moteur,
  y compris sans ressources originales ou roues autorisées. Le cerveau reste
  actif pendant l’attente et peut rappeler son besoin d’aide. Après remise à
  l’endroit, une préparation échouée peut être retentée au prochain épisode.
- **Risque accepté** : à l’envers, le capteur ne détecte pas un bord de table
  utilisable pour protéger ce mouvement. Essais au sol et sous surveillance.
  Les seuils et limites sont précisés dans la
  [protection commune](../specs/protection-mouvements.md).

## J5. Franchir la plateforme du chargeur

- **Implémenté, seuil provisoire** : les creux brefs du brut près du chargeur
  ne provoquent ni recul ni souvenir de bord, y compris si les contacts
  clignotent alors que Pixel est immobile. Un brut inférieur à 100 pendant
  150 ms arrête la sortie ou le retour, même avec des lectures irrégulières
  consécutives à zéro. La sortie rétablit la protection suspendue ; au retour,
  la protection firmware reste toujours activée. Hors de
  cette zone bornée, le drapeau de bord reste immédiatement protecteur.
  Pendant la grâce après descente, un vrai vide arrête aussi les activités
  du compagnon et tout recul en cours, avec une seule alerte au journal.
- Après une sortie ou un retour demandé à la main, réussi ou échoué, le
  compagnon reprend seul quand la protection est confirmée. Après Arrêt,
  il attend toujours « Reprendre ».
