# Interface de Cozmonaute

Mode : Operate. La console sert à interagir avec le robot depuis un navigateur
local. Le retour utilisateur du 10 novembre 2026 demande une interface plus
simple, après l'ajout de fonctions d'analyse et de programmation.

## Parcours à préserver

- Les quatre espaces restent Compagnon, Explorer, Cubes et Studio.
- Les actions courantes apparaissent d'abord : connecter, piloter, jouer,
  prononcer du texte, lancer une expression ou un son.
- Le Studio commence par la voix et les expressions. Une création possède un
  aperçu lisible et une action de lecture qui vérifie les données avant l'envoi.
- La personnalisation ouvre l'éditeur. Chaque étape présente un résumé ; ses
  paramètres apparaissent à la demande. Variables, JSON et résultats détaillés
  restent accessibles dans ce parcours.
- Les difficultés, la progression et les détails radio des cubes restent dans
  des panneaux secondaires. La connexion d'un cube précède son jeu.
- Caméra et état sont consultables dans un panneau commun. Il est replié par
  défaut sur écran compact et dans Studio/Cubes. L'ouverture du panneau ne
  déclenche aucune activation de caméra ou commande robot.

## Accueil, hors ligne et mode avancé

- L'accueil, au-dessus des quatre espaces, montre d'abord le robot : ses yeux,
  son état en une phrase et une seule action principale qui suit la situation
  (connecter, le réveiller, activer le mode compagnon, retour au chargeur si la
  batterie est basse, voir la partie ou la séquence en cours, sinon jouer).
  Déconnecter et l'adresse du robot restent à côté, en retrait.
- Sans robot connecté, Compagnon, Explorer et Cubes remplacent leurs commandes
  inactives par une carte qui dit ce que l'espace permettra ; le Studio reste
  utilisable (parcourir, préparer une séquence) avec un bandeau d'explication.
  Un élément marqué `data-needs-robot` est masqué hors ligne,
  `data-offline-only` ne s'affiche qu'hors ligne.
- Le mode simple, par défaut, masque l'outillage marqué `data-advanced` :
  état technique et diagnostic, détails radio, adresse IP, variables, JSON,
  import/export et notes techniques. Le bouton clé de l'en-tête active le mode
  avancé ; le choix est retenu par le navigateur. Les consignes de sécurité
  restent visibles dans les deux modes.
- La console s'installe comme une appli (manifeste, icônes, plein écran). Le
  bouton « Installer l'appli » apparaît quand le navigateur le propose, en
  pratique sur le PC (adresse locale) ; depuis un téléphone en HTTP sur le
  réseau local, utiliser « Sur l'écran d'accueil » du navigateur.

## Repères visuels et comportement

Charte du 14 novembre 2026, qui remplace les couleurs reprises de l'application
d'origine : deux thèmes daisyUI, « Atelier » (clair, par défaut) et « Regard »
(sombre, suivi automatiquement selon le système ou choisi avec le bouton de thème
de l'en-tête). Le cyan des yeux (`#0bb5a8` / `#2ee6d6`) sert aux actions, l'ambre
à l'énergie et à la charge, le corail aux moments joyeux ; le rouge est réservé à
l'arrêt. Titres en Nunito, texte en Inter, deux polices libres (OFL) servies
depuis `static/fonts` sans CDN.

Le logo représente les yeux du robot. Dans l'en-tête et sur la carte du mode
compagnon, ils suivent son état : éveillé (clignement), content (visage vu ou
réaction), endormi, en charge (jauge ambre) et hors ligne.

L'appli s'appelle Cozmonaute (choix du 14 novembre 2026), sous-titre
« compagnon pour Cozmo ». Le nom vient des balises `application-name` et
`app-tagline` de `index.html`, que `brand.js` reporte dans le titre et
l'en-tête, et que le serveur reprend dans le manifeste d'installation. Le pied
de page et le README précisent que le projet n'est pas officiel.

Tailwind CSS 4.3.5 et daisyUI 5.7.50 fournissent les composants, avec les jetons
définis dans `frontend/styles.css`. Boutons, champs, alertes, badges et panneaux
repliables utilisent ce socle commun. Les panneaux blancs (ou ardoise en sombre)
se posent sur le fond papier ; éviter les cartes imbriquées. Les contrôles HTML
natifs, des libellés courts et une hiérarchie stable servent les tâches. Sur
mobile, la navigation reste en bas de l'écran et l'arrêt devient un bouton rond
rouge, toujours visible au même endroit au-dessus de la navigation.
Le CSS compilé est livré avec l'application, sans CDN ni dépendance réseau.

Les erreurs de programme restent près de la création concernée. Une capacité
optionnelle absente reçoit une explication ; ses commandes restent désactivées.
Les champs avancés se découvrent au moment de modifier leur valeur.

Les touches fléchées pilotent depuis Explorer, avec prise en compte du contrôle
qui possède le focus. Les champs, panneaux et boutons de navigation conservent
leur interaction clavier habituelle. Les validations, limites physiques et
interventions d'arrêt du serveur continuent à s'appliquer à tous les parcours.

Toute nouvelle fonction s'insère dans cette hiérarchie.
