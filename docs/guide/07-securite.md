# 7. Sécurité

[← Réglages et mémoire](06-reglages-memoire.md) · [Sommaire](README.md) · [Dépannage →](08-depannage.md)

Cozmo est petit mais il roule, il est posé sur une table et il n’a pas de détection générale d’obstacles. Ce chapitre explique comment Cozmonaute le protège, et ce qui reste de ta responsabilité.

> **Attention.** Utilise-le **au sol ou sur une table dégagée, loin des bords et des escaliers, et sous surveillance**, surtout en mode compagnon et pendant un retour au chargeur.

## Arrêt gagne toujours

Le bouton **Arrêt** est toujours visible : rouge en haut à droite sur ordinateur, rond rouge en bas à droite sur téléphone.

![Arrêt actif sur ordinateur : l’en-tête et le bouton Reprendre.](img/07-arret-bureau.png)

*Arrêt. ① Le bouton Arrêt. ② Reprendre.*

- Il **arrête tous les moteurs** : roues, tête, bras, animation, séquence et analyse du Studio en cours.
- Il **verrouille** : tant que tu n’as pas touché **Reprendre**, Cozmo refuse tout mouvement que tu ne demandes pas toi-même. L’image du Compagnon se fige en gris avec une pause.
- Rien ne lève ce verrou à ta place : ni un jeu, ni la lune, ni un apprentissage.
- Les roues s’arrêtent aussi **toutes seules** 600 ms après la dernière commande.

## Les bords

Cozmo ne regarde que vers l’avant et ne connaît un bord que s’il l’a vu ou y est passé. Pour cette raison :

- il **refuse d’avancer vers un bord connu** et de **tourner près d’un bord** ;
- il ne **recule** et ne tourne que **sur le sol qu’il a déjà parcouru**, puisque rien ne surveille l’arrière.

En conduite, cela se traduit par : il s’arrête avant le bord, et seule la marche arrière reste permise. La protection de bord doit être prête : si elle ne l’est pas, certains mouvements sont refusés.

> **Astuce.** Au moindre doute, repose-le au centre d’une zone dégagée.

## Le chargeur

- **Descendre du chargeur** et **Retour au chargeur** (dans Explorer) font la manœuvre pour toi. Pour le retour, il faut qu’il connaisse la position de son chargeur.
- Si le chargeur est introuvable, l’appli le dit : « Je n’ai pas trouvé mon chargeur. Pose-moi dessus. »
- La lune du Compagnon le renvoie se reposer (voir le [chapitre 2](02-compagnon.md#toucher-la-lune--le-renvoyer-à-son-chargeur)).
- Sur son chargeur, endormi, il se réveille batterie pleine ou si tu le soulèves.

![Il est sur son chargeur : l’état de charge est indiqué.](img/07-chargeur-mobile.png)

*Sur son chargeur, le Compagnon indique qu’il se recharge.*

## Soulèvement, chute, secousse

Si tu le **soulèves**, il le sait (« est dans tes bras ») et coupe le mouvement en cours. Une chute, un retournement ou un vide détecté arrêtent aussi un mouvement, et l’appli donne la raison. Si on le **secoue**, l’image du Compagnon affiche « Étourdi ».

## S’il est sur le dos

Sur le dos ou à l’envers, il demande de l’aide : « Retourne-moi ! » apparaît sur l’image, sans modifier l’image qu’il voit.

Il peut **essayer de se remettre sur ses roues lui-même**, mais seulement si tout est sûr : le compagnon est actif, il est éveillé, hors du chargeur, la télémétrie est fraîche, la protection de bord est prête, **Arrêt** n’est pas actif, aucune partie ni séquence n’est en cours et sa batterie est suffisante. Il doit rester **immobile un moment** (environ trois secondes) avant d’essayer, et il ne fait que **deux tentatives**. Si une tentative est interrompue, il peut réessayer quand il est de nouveau immobile.

Le résultat dépend du robot et de la surface : si ça ne marche pas, remets-le toi-même sur ses roues.

![Appel à l’aide : « Retourne-moi ! » sur l’image.](img/02-effet-dos.png)

*Sur le dos.*

## La batterie

La batterie s’affiche en haut (la pile, estimée à partir de la tension). Quand elle est basse :

- l’image prend des bords sombres et une petite pile (étiquette « Batterie faible ») ;
- l’appli refuse les mouvements autres que l’arrêt, la sécurité, le pilotage et le retour au chargeur ;
- le bouton **Retour au chargeur** apparaît, et il y retourne s’il connaît sa position.

![Batterie faible : bords sombres et petite pile.](img/02-effet-batterie.png)

*Batterie faible.*

## Ta checklist

1. Surface plane, dégagée, loin des bords.
2. Tu restes à portée de la main de **Arrêt**.
3. Cubes et objets rangés hors de sa trajectoire.
4. Batterie suffisante, ou chargeur à portée.
5. Pas de très jeunes enfants ou d’animaux près du robot pendant qu’il roule.

[← Réglages et mémoire](06-reglages-memoire.md) · [Sommaire](README.md) · [Dépannage →](08-depannage.md)
