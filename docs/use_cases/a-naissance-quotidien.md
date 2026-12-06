# A. Naissance et vie quotidienne

*Cas d'utilisation, thème A. Vue d'ensemble, statut et étape de chaque cas : [`README.md`](README.md).*

## A1. Premier éveil

- **Situation** : la première fois que Cozmonaute se connecte à ce robot (aucune mémoire pour lui).
- **Ce qu'on voit** : écran noir, puis les yeux s'ouvrent lentement, clignent, se ferment, se rouvrent ; Cozmo bouge la
  tête comme s'il découvrait qu'il le peut, puis le bras, prudemment, sans rouler. Il regarde autour de lui. Le premier
  visage qu'il voit le fait sursauter, puis il le fixe avec curiosité. L'interface propose alors de faire connaissance
  (B3) et de donner un nom au robot. « Faire connaissance » ouvre Lui apprendre,
  déplie l’enregistrement du visage et place le focus sur le prénom, sans défiler.
  L’information de conservation locale précède l’enregistrement volontaire.
- **Démarrage automatique** : la connexion puis le réveil démarrent le compagnon.
  Avec une mémoire neuve, la naissance reste le premier éveil scénarisé ; une lecture lente
  de la mémoire ne déclenche pas de réveil ordinaire à sa place. Aucun bouton d’activation.
- **Selon l'état** : tous les états partent de zéro ; la naissance ne se joue qu'une fois par robot.
- **Existe** (dans le code, à valider sur le robot) : séquence de naissance sans roues, jouée la première fois que le
  mode compagnon tourne avec un robot sans naissance en mémoire : quatre histoires choisies au hasard (l'œil qui
  réveille l'autre, l'étincelle, la voix et l'explorateur), avec tête, bras et sons. Le choix est conservé en RAM si
  elle est interrompue ; sursaut puis regard
  curieux au premier visage ; invitation à donner un nom et à faire connaissance
  ([`memoire.md`](../specs/memoire.md#vie--naissance-retrouvailles-nom)). **À faire** : découverte du corps (H1).
- **Étape** : 4 (elle s'appuie sur la mémoire des étapes 1 et 3).
- **Faisabilité** : F — mémoire par robot par son numéro de série (MEM-01).

## A2. Réveil de tous les jours

- **Situation** : connexion habituelle, Cozmo sur son chargeur ou sur la table.
- **Ce qu'on voit** : il se réveille, cherche du regard, salue la personne s'il la reconnaît.
- **Selon l'état** : humeur restaurée de la veille (décroissance appliquée) ; un réveil après une soirée où on l'a
  beaucoup secoué est plus calme.
- **Existe** : réveil, salut d’un visage, humeurs et besoins restaurés ensemble avec le temps écoulé
  ([`etats-personnage.md`](../specs/etats-personnage.md)).
- **Étape** : 1.

## A3. Retrouvailles après une longue absence

- **Situation** : pas de connexion depuis plusieurs jours.
- **Ce qu'on voit** : un réveil plus lent, puis une joie marquée en reconnaissant la personne, et une envie de jouer.
- **Selon la mémoire** : durée de l'absence, dernière personne vue, dernier jeu.
- **Existe** (dans le code, à valider sur le robot) : au-delà de 2 jours sans connexion, réveil lent, joie marquée au
  premier visage (plus forte pour une personne connue), puis envie de jouer ; jamais de reproche. **À faire** : tenir
  compte du dernier jeu.
- **Étape** : 3.

## A4. Fatigue et sommeil

- **Situation** : batterie basse, ou longue charge sans rien qui se passe.
- **Ce qu'on voit** : il demande son chargeur, y retourne, s'endort pendant la charge, se réveille si on le touche.
- **Existe** : tout cela, besoin de repos après activité prolongée, choix plus calmes le soir et sommeil nocturne sur
  le chargeur. **À faire** : validation des signes de fatigue sur le robot.
- **Étape** : 1.

## A5. Activités, pause et Arrêt

Jeux, séquences du Studio, apprentissages, enregistrement de visage et diagnostics
suspendent le compagnon. Il reprend à leur fin ; le pilotage manuel laisse deux
secondes de calme avant la reprise. Une coupure puis une reconnexion le reprennent
également, sauf après Arrêt : seul « Reprendre » dans l’accueil autorise la reprise.
Aucune commande ordinaire ni reconnexion automatique ne lève ce verrou.
Chargé et reposé, Cozmo quitte son chargeur ; batterie basse, fatigue ou nuit le
font rentrer. Voir le [protocole de validation supervisée](../protocoles/compagnon-chargeur-supervise.md).

## A6. Voir comment il va, en un regard

- **Situation** : retrouver son compagnon dans l’application, sur téléphone ou ordinateur.
- **Ce qu’on voit** : une caméra 4:3 avec étiquette d’état, micro et trois boutons
  ronds sans texte (Repos, Jeu, Soins). Sans image, ses yeux invitent à toucher pour
  voir par ses yeux. Une phrase résume l’état ; suivent Son journal et Lui apprendre.
  La manette ouvre Jeux ; la goutte déclare le nettoyage et affiche « Nettoyé »
  brièvement, ou « Tout propre » sans nouvelle déclaration si le soin est satisfait.
  Repos décrit son état dans la phrase, sans mouvement. Aucune carte de soin,
  bouton de félicitation ni bouton principal pour jouer.
- **Selon l’état** : posture inhabituelle, charge ou batterie basse apparaissent dans
  l’accueil quand elles comptent. Le même seuil serveur sert à l’en-tête et aux Jeux.
  Après Arrêt, « Reprendre » reste accessible, y compris depuis les sous-pages.
- **Parcours** : Son journal regroupe âge, stade, naissance, mots, jalons, épisodes,
  compétences et activité récente sans messages répétés. Lui apprendre conserve les
  consentements du visage, des gestes, signes et couleurs avant tout enregistrement.
- **Vérification** : 320 × 844 et 390 × 844 sans défilement horizontal, boutons d’au moins
  44 px ; ordinateur, colonne centrée et contenu essentiel visible en 900 px.
  Essais de mise en page automatisés fournis ; validation physique inchangée.

### Retouches du parcours validé

- « Faire connaissance » ouvre le prénom sans délai ni bande vide en tête de carte.
- Le titre du journal reçoit le focus pour la lecture assistée, sans cadre visuel.
- Les anciens épisodes de Cache-cache restent lisibles ; les impressions portent une seule explication courte.
- La caméra peut être désactivée même sans image reçue. Après Arrêt, seule une phrase
  et « Reprendre » accompagnent le widget. Un bouton principal paraît seulement
  lorsqu’une action est nécessaire : connexion, réveil, naissance, batterie basse ou erreur.
- Dans Lui apprendre, une phrase décrit le dernier signe reconnu ; sans observation, la ligne disparaît.
