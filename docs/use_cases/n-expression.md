# N. Expression : animations et sons propres

*Cas d'utilisation, thème N. Vue d'ensemble, statut et étape de chaque cas : [`README.md`](README.md). Cozmo s'exprime
avec des animations et des sons créés pour Cozmonaute, sans dépendre des ressources de l'application Cozmo, en
s'inspirant des méthodes publiques de l'animation de personnages et des contraintes réelles du robot. Étude :
[`animations-sons.md`](../faisabilite/animations-sons.md) ; spec : [`animations-sons.md`](../specs/animations-sons.md).*

## N1. Vivant dès la première connexion

- **Situation** : la personne installe Cozmonaute sans avoir préparé les ressources de son application Cozmo.
- **Ce qu'on voit** : Cozmo a tout de même un regard vivant, des réactions, des sons et des jeux ; rien ne manque à la
  naissance, au compagnon ni aux jeux. Les ressources de l'application, si elles sont préparées, restent un supplément.
- **Existe** : 4 animations et 3 sons propres très simples ; visage procédural de PyCozmo. **À faire** : une
  bibliothèque propre qui couvre toutes les réactions.
- **Étape** : en parallèle des étapes 1 à 4.

## N2. Jamais deux fois la même chose

- **Situation** : Cozmo réagit plusieurs fois au même événement (une tape, un visage, une victoire).
- **Ce qu'on voit** : la réaction est reconnaissable mais jamais identique : rythme, amplitude, petits détails et son
  varient un peu à chaque fois.
- **À faire** : variantes et variation tirée au hasard dans des bornes. **Étape** : 4.

## N3. L'expression suit l'humeur et l'âge

- **Situation** : la même réaction jouée dans des états différents.
- **Ce qu'on voit** : plus vive et ample quand Cozmo est joyeux ou joueur, plus lente et retenue quand il est fatigué ou
  prudent ; plus maladroite et plus aiguë au stade bébé.
- **À faire** : modulation des animations et des sons par les humeurs, le tempérament et le stade. **Étape** : 4.

## N4. Sa voix sans mots

- **Situation** : Cozmo exprime une émotion par le son (joie, tristesse, surprise, colère, peur, fatigue, curiosité).
- **Ce qu'on voit et entend** : de petites vocalisations, à la manière des robots de cinéma, dont on reconnaît l'émotion
  sans explication ; elles accompagnent les yeux et les mouvements, parfaitement synchronisées.
- **À faire** : synthèse de vocalisations par émotion, adaptées au haut-parleur. **Étape** : 4.

## N5. Des transitions sans à-coups

- **Situation** : Cozmo passe du repos à une réaction, d'une réaction à une autre, ou est interrompu (Arrêt, événement
  plus important).
- **Ce qu'on voit** : aucun saut du visage, aucun mouvement sec : les yeux et la tête glissent d'un état à l'autre ; une
  interruption est nette mais pas brutale ; le son ne hache jamais.
- **À faire** : couches (fond, regard, réaction), mélanges et retour au fond. **Étape** : 4.

## N6. Il annonce ce qu'il va faire et réagit au résultat

- **Situation** : avant une action (aller vers un cube, chercher, jouer) et après son issue.
- **Ce qu'on voit** : il regarde d'abord la cible et se prépare (anticipation), puis se réjouit ou se désole selon le
  résultat.
- **À faire** : anticipation et réaction ajoutées aux actions du compagnon. **Étape** : 4.

## N7. Créer ou modifier une animation ou un son

- **Situation** : la personne veut une animation ou un son à elle (une danse, un salut, un cri de victoire).
- **Ce qu'on voit** : dans l'interface, elle compose visage, yeux, tête, bras, lumières et son sur une ligne de temps,
  choisit des courbes (doux, rebond, élan), génère un son à partir d'une émotion et d'une hauteur, prévisualise sur un
  robot simulé puis sur Cozmo ; les limites du robot sont respectées automatiquement.
- **Existe** : créations (assemblage de morceaux d'animations, points clés de tête, de bras et de lumières, sons à
  variantes). **À faire** : points clés du visage, courbes, sons synthétisés, aperçu. **Étape** : 4.
