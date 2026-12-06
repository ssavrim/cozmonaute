# N. Expression : animations et sons propres

*Cas d'utilisation, thème N. Vue d'ensemble, statut et étape de chaque cas : [`README.md`](README.md). Cozmo s'exprime
avec des animations et des sons créés pour Cozmonaute, sans dépendre des ressources de l'application Cozmo, en
s'inspirant des méthodes publiques de l'animation de personnages et des contraintes réelles du robot. Étude :
[`animations-sons.md`](../faisabilite/animations-sons.md) ; spec : [`animations-sons.md`](../specs/animations-sons.md).*

## N1. Vivant dès la première connexion

- **Situation** : la personne installe Cozmonaute sans avoir préparé les ressources de son application Cozmo.
- **Ce qu'on voit** : Cozmo a tout de même un regard vivant, des réactions, des sons et des jeux ; rien ne manque à la
  naissance, au compagnon ni aux jeux. Les ressources de l'application, si elles sont préparées, restent un supplément.
- **Existe** : séquences et sons propres, visage procédural de PyCozmo, replis sans catalogue modulés par le stade et
  les humeurs. **À faire** : une
  bibliothèque propre qui couvre toutes les réactions.
- **Étape** : en parallèle des étapes 1 à 4.

## N2. Jamais deux fois la même chose

- **Situation** : Cozmo réagit plusieurs fois au même événement (une tape, un visage, une victoire).
- **Ce qu'on voit** : la réaction est reconnaissable mais jamais identique : rythme, amplitude, petits détails et son
  varient un peu à chaque fois.
- **Existe** : choix des clips et phrases sans répétition immédiate lorsqu’il existe plusieurs variantes ; variations
  bornées du rythme, du visage, de l’amplitude et du son des séquences propres. **Étape** : 4.

## N3. L'expression suit l'humeur et l'âge

- **Situation** : la même réaction jouée dans des états différents.
- **Ce qu'on voit** : plus vive et ample quand Cozmo est joyeux ou joueur, plus lente et retenue quand il est fatigué ou
  prudent ; plus maladroite et plus aiguë au stade bébé.
- **Existe** : variantes pondérées par humeurs, stade et traits ; paramètres des séquences propres modulés dans les
  bornes, bébé sans phrases et réactions nocturnes discrètes. **À faire** : validation perceptive. **Étape** : 4.

## N4. Sa voix sans mots

- **Situation** : Cozmo exprime une émotion par le son (joie, tristesse, surprise, colère, peur, fatigue, curiosité).
- **Ce qu'on voit et entend** : de petites vocalisations, à la manière des robots de cinéma, dont on reconnaît l'émotion
  sans explication ; elles accompagnent les yeux et les mouvements, parfaitement synchronisées.
- **Existe** : sept contours émotionnels synthétisés, identité vocale persistante par robot, synchronisation du pic
  de l’enveloppe sonore avec un changement des yeux ou le début d’une commande de tête/bras
  à une trame près (hors clip trop court), réglage des vocalisations dans « Sa voix, ses mots » du Compagnon
  et Arrêt commun. Première série réelle du 30 novembre : les sept émotions et le babillage sont joués ;
  après comparaison, le niveau d’essai de 30 % est jugé convenable et propre sur joie, curiosité et fatigue.
  **À faire** : lisibilité des émotions, synchronisation perçue et mesures physiques du haut-parleur.
  Validation physique complète à poursuivre. **Étape** : 4.

## N5. Des transitions sans à-coups

- **Situation** : Cozmo passe du repos à une réaction, d'une réaction à une autre, ou est interrompu (Arrêt, événement
  plus important).
- **Ce qu'on voit** : aucun saut du visage, aucun mouvement sec : les yeux et la tête glissent d'un état à l'autre ; une
  interruption est nette mais pas brutale ; le son ne hache jamais.
- **Existe** : interpolation douce des paramètres du visage dans les réactions procédurales et anticipations.
  **À faire** : couches (fond, regard, réaction), mélanges entre clips et retour au fond. **Étape** : 4.

## N6. Il annonce ce qu'il va faire et réagit au résultat

- **Situation** : avant une action (aller vers un cube, chercher, jouer) et après son issue.
- **Ce qu'on voit** : il regarde d'abord la cible et se prépare (anticipation), puis se réjouit ou se désole selon le
  résultat.
- **Existe** : anticipation visuelle et réaction d’issue, avec événement d’humeur correspondant, pour la recherche
  du cube et le retour au chargeur ; Arrêt annule l’anticipation. **À faire** : étendre aux autres actions. **Étape** : 4.

## N7. Demander et conserver une expression personnelle

- **Situation** : la personne veut un salut ou une petite danse à rejouer.
- **Ce qu’on voit** : dans Studio → Demander, elle décrit son idée, vérifie les étapes,
  les lance ou les enregistre dans Créations. La liste propose Jouer, Exporter en .json,
  Supprimer avec confirmation et Importer un fichier .json. Aucun import ne lance le robot.
- **Existe** : séquences bornées, stockage local atomique, validation identique à la
  proposition, lecture par la protection commune et Arrêt prioritaire. Les modules et
  recettes de composition historiques restent conservés ; l’éditeur et le panneau de
  parole ont quitté l’interface. La parole se demande dans une séquence.
- **Expressions** : bibliothèque Animations / Sons utilisable sans assistant, recherche,
  favoris issus du catalogue disponible et « Tout voir ». Toucher une carte la joue.
  Les roues restent soumises au consentement existant, au sol et sous surveillance.
  Sans ressources d’origine, les expressions et sons inclus restent disponibles.
- **À faire** : qualification physique complète des sons, mouvements, interruptions
  et transitions. Les essais historiques des recettes restent documentés dans les
  Validation physique complète à poursuivre.
- **Étape** : 4.
