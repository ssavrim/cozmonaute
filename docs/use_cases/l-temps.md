# L. Le temps qui passe

*Cas d'utilisation, thème L. Vue d'ensemble, statut et étape de chaque cas : [`README.md`](README.md). Inspiré du
Tamagotchi (stades de vie, rythme réel) et du Furby (il « apprend » à parler), deux jouets dont le succès venait de
l'impression qu'ils grandissaient.*

## L1. Son âge et ses stades

- **Situation** : depuis sa naissance (A1).
- **Ce qu'on voit** : les premiers jours, un « bébé » : mouvements plus lents et hésitants, babillage, peu de jeux.
  Puis un « enfant » plus vif et curieux, puis un « adulte » plus assuré. Le passage d'un stade à l'autre se fête et
  se voit.
- **Règle** : les stades dépendent de l'âge **et** de ce qu'il a vécu (personnes rencontrées, jeux joués,
  compétences acquises), pas du seul calendrier.
- **Existe** : âge et stade calculés à la connexion et périodiquement, progression sans régression selon rencontres,
  et parties terminées (gagnées ou perdues), activité et jeux spontanés modulés par le stade ; conditions du prochain stade dans le statut.
  Les compétences restent optionnelles tant que leur acquisition n’est pas produite. Les commandes de jeu explicites
  restent indépendantes du stade. Les jeux avancés sont proposés moins souvent aux plus jeunes ; l’adulte conserve
  le catalogue complet sans prérequis de compétence.
  **À faire** : affichage et fête du passage. **Étape** : 4.

## L2. Apprendre à parler

- **Situation** : au fil de sa vie.
- **Ce qu'on voit** : d'abord des sons, puis quelques mots simples, puis le prénom des personnes qu'il connaît, enfin
  de courtes phrases ; il « répète » parfois un mot nouveau. Il ne dit jamais qu'il comprend ce qu'il ne comprend pas.
- **Existe** : planificateur de babillage, mots, prénoms connus et phrases courtes, selon âge et expérience ;
  expositions factuelles aux personnes, jeux, couleurs, gestes et signes, vocabulaire versionné en mémoire.
  Répétition hésitante possible d’un mot nouvellement acquis. Les réactions parlent avec Piper installé,
  sinon produisent des vocalises ; aucune affirmation de compréhension. Arrêt annule l’usage prévu.
  Le panneau « Sa voix, ses mots » du Compagnon affiche le palier, le vocabulaire disponible et ses dates
  de première mémorisation, ainsi que la dernière parole ou vocalise.
  **À faire** : validation à l’écoute sur le robot, notamment de la distinction entre babillage, mots,
  prénoms et phrases courtes. Validation physique complète à poursuivre. **Étape** : 4.

## L3. Le rythme de la journée

- **Situation** : selon l'heure.
- **Ce qu'on voit** : plus vif le matin, plus calme et somnolent le soir ; il « va se coucher » vers une heure réglable
  s'il est sur son chargeur.
- **Existe** : rythme calculé depuis l’heure locale et l’heure de coucher mémorisée, soirée calme, nuit discrète et
  un seul retour nocturne vers le chargeur connu. Le sommeil respecte le délai après réveil, même batterie pleine,
  sans réveils répétés en fin de charge pendant la nuit. **À faire** : réglage dans l’interface et validation physique.
  **Étape** : 4.

## L4. Anniversaires et étapes

- **Situation** : une semaine, un mois, un an après sa naissance ; passage d'un stade.
- **Ce qu'on voit** : une petite fête (lumières, son, danse sur place), mentionnée dans son journal de vie.
- **Existe** : anniversaires et changements de stade ajoutés au journal sans doublon ; anniversaires manqués hors
  connexion rattrapés à leur échéance, prochain anniversaire dans le statut. Les jalons antérieurs à la limite
  d’effacement restent effacés.
  **À faire** : petite fête dédiée. **Étape** : 4.

## L5. Débloquer jeux et tours

- **Situation** : en grandissant.
- **Ce qu'on voit** : de nouveaux jeux et tours apparaissent quand il est assez grand ou a acquis la compétence
  nécessaire (par exemple pousser un cube avant de jouer à le pousser vers un but). L'interface annonce la nouveauté.
- **Existe** : jeux de cube autonomes limités au stade ; catalogue complet au stade adulte. Les commandes
  explicites restent disponibles. **À faire** : acquisition des compétences et annonce dans l’interface. **Étape** : 7.

## L6. Son journal de vie

- **Situation** : à tout moment, dans l'interface.
- **Ce qu'on voit** : ses étapes marquantes (naissance, premier visage, premier cube, anniversaires, nouvelles
  compétences, personnes connues), sans photo par défaut.
- **Vie privée** : une photo n'est ajoutée qu'avec l'accord explicite de la personne, au moment de la prise, et reste
  locale.
- **Existe** : jalons persistants (naissance, premiers visage/cube, anniversaires, stades), journal accessible par la
  mémoire existante ([`memoire.md`](../specs/memoire.md)). **À faire** : présentation enrichie. **Étape** : 3.
