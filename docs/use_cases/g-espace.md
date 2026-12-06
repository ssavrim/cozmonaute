# G. Espace

*Cas d'utilisation, thème G. Vue d'ensemble, statut et étape de chaque cas : [`README.md`](README.md).*

## G1. Explorer la table sans tomber

- **Existe** : exploration avec mémoire des bords et réflexe de recul.

## G2. Retourner à son chargeur

- **Existe** : retour au chargeur quand sa position est connue, recherche visuelle sinon.

## G3. Se retrouver après avoir été déplacé

- **Situation** : on l'a soulevé et reposé ailleurs.
- **Ce qu'on voit** : il regarde autour de lui, un peu perdu, puis se réoriente en revoyant son chargeur.
- **Existe** : perte de validité des positions après soulèvement ou changement de repère, réaction à la repose puis
  recherche visuelle du chargeur avec roues autorisées et protections de rotation. Revoir le chargeur revalide les
  souvenirs relatifs, sans les présenter comme de nouvelles observations caméra. Cette recherche ne monte pas sur
  le chargeur. Les essais sont bornés, espacés, après les interactions et seulement en état reposé ;
  ensuite il attend de revoir le chargeur sans tourner à nouveau. Le modèle interne distingue les états perdu, en cours et retrouvé.
  **À valider sur robot** : précision de la relocalisation ([modèle du monde](../specs/modele-monde.md)). **Étape** : 2.
