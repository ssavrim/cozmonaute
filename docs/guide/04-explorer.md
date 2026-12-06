# 4. Explorer

[← Les jeux](03-jeux.md) · [Sommaire](README.md) · [Le Studio →](05-studio.md)

Dans **Explorer**, tu prends les commandes : tu vois par ses yeux et tu le guides.

![Explorer sur ordinateur : caméra 4:3 à gauche, commandes à droite.](img/04-explorer-bureau.png)

*Explorer. ① La caméra en 4:3. ② Les flèches de conduite. ③ La vitesse. ④ La tête. ⑤ Le bras. ⑥ Descendre du chargeur. ⑦ Retour au chargeur.*

Sur ordinateur, la caméra reste à gauche des commandes. Explorer montre l’**image telle que le robot la voit**, sans effets. Comme dans le Compagnon, la caméra ne s’active que si tu le demandes (touche l’étiquette).

![Explorer sur téléphone : la caméra en haut.](img/04-explorer-mobile.png)

*Sur téléphone, la caméra puis les commandes plus bas. ① La caméra. ② Les flèches.*

## Conduire

![Les commandes d’Explorer sur téléphone : flèches, vitesse, tête, bras, chargeur.](img/04-explorer-mobile-commandes.png)

*Les commandes. ② Les flèches. ③ La vitesse. ④ La tête. ⑤ Le bras. ⑥ Descendre du chargeur. ⑦ Retour au chargeur.*

- **Maintiens** une flèche (↑ avancer, ↓ reculer, ← tourner à gauche, → tourner à droite) : il bouge tant que tu appuies. Les touches fléchées du clavier font la même chose.
- Dès que tu relâches, il s’arrête. Il s’arrête aussi tout seul **600 ms** après la dernière commande.
- **Vitesse** : de 10 à 80 mm/s, 40 par défaut. Commence doucement.
- **Tête** : de −25° à 44°. **Bras** : de 32 à 92 mm.
- **Descendre du chargeur** et **Retour au chargeur** font ces manœuvres pour toi.

## Chercher un visage

Plus bas, **Chercher un visage** : **Activer la détection** (la tête suit alors les visages en hauteur), **Suivre le visage**, **Rechercher** (il se déplace aussi ; 45 secondes au plus). Pour la recherche, pose-le au sol, dans un espace dégagé, loin des escaliers.

![Chercher un visage : trois boutons.](img/04-explorer-recherche-visage-bureau.png)

*Chercher un visage. ① Activer la détection. ② Suivre le visage. ③ Rechercher.*

## Sécurité en conduisant

> **Attention.** Cozmo n’a **pas de détection générale d’obstacles**. Utilise-le au sol, dans un espace dégagé, **loin des bords**, et surveille-le.

Une protection s’applique à toutes tes commandes :

- **Il s’arrête avant un bord** qu’il connaît, et refuse d’avancer ou de tourner près d’un bord. Dans ce cas, **seule la marche arrière est permise** (sur le sol qu’il a déjà parcouru).
- Il coupe le mouvement si on le **soulève**, s’il **tombe** ou se **retourne**, et dit pourquoi.
- **Arrêt** (en haut, ou le rond rouge sur téléphone) coupe tout.

Lis le [chapitre 7](07-securite.md) pour le détail.

[← Les jeux](03-jeux.md) · [Sommaire](README.md) · [Le Studio →](05-studio.md)
