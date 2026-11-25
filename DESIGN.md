# Interface de Cozmonaute

Mode : Operate. La console sert à interagir avec le robot depuis un navigateur
local. Le retour utilisateur du 10 novembre 2026 demande une interface plus
simple, après l'ajout de fonctions d'analyse et de programmation.

## Parcours à préserver

- Les quatre espaces restent Compagnon, Explorer, Cubes et Studio. La clé de
  l’en-tête ouvre une page Réglages à `/settings`, aussi accessible hors ligne.
  Elle propose quatre onglets : Connexion (adresse, Wi-Fi et mot de passe),
  Voix (moteur eSpeak NG ou Piper, voix à télécharger, hauteur et timbre), Moteur LLM
  et Informations (télémétrie, firmware et diagnostic exportable).
- L’en-tête n’affiche que des icônes : logo fixe, Wi-Fi (connecté, non connecté, en
  connexion), batterie (animée pendant la charge), réglages, thème et Arrêt. Le texte
  reste disponible pour les lecteurs d’écran et en infobulle. Le visage animé n’existe
  que dans le widget d’état de Cozmo, pour ne pas le répéter dans l’en-tête.
  Les informations robot sont visibles en mode normal uniquement dans cet onglet ;
  elles ne figurent plus dans le panneau partagé des autres espaces. Les options
  d’affichage, dont le mode avancé, restent en bas de cet onglet. Les onglets se
  parcourent au clavier et leur sélection est conservée dans l’adresse (`#llm`,
  `#robot`, `#connection`). Le lien depuis le Studio ouvre directement Moteur LLM.
  Enregistrer les paramètres ne change pas de réseau ; une action distincte
  rejoint le Wi-Fi, avec une explication de l’interruption possible depuis un téléphone.
  Les réseaux Cozmo détectés sont proposés dans le champ Wi-Fi ; sans réseau
  enregistré, le réseau actif (ou l’unique réseau détecté) est prérempli. La
  détection ne remplace ni un réseau enregistré ni une saisie en cours.
- Les actions courantes apparaissent d'abord : connecter, piloter, jouer,
  prononcer du texte, lancer une expression ou un son.
- Le Studio commence par la voix et les expressions. Une demande en langage
  naturel remplace « Ma séquence » et son éditeur manuel. Elle apparaît si
  Claude/Codex est installé sur l’ordinateur serveur ou si une API LLM est
  configurée. Un lien mène aux réglages du moteur sur la page dédiée, même sans
  moteur disponible ; le formulaire de configuration n’est plus dans le Studio.
- « Exécuter la demande » analyse le texte, valide les étapes puis lance la
  séquence. Les étapes et leur progression s’affichent près de la demande ;
  Arrêt annule aussi une analyse en cours. La recherche de visage peut activer
  la caméra, avec une explication visible ; les images restent locales.
- Les difficultés, la progression et les détails radio des cubes restent dans
  des panneaux secondaires. La connexion d'un cube précède son jeu.
- Dans Compagnon et Explorer, le widget caméra apparaît toujours sans contrôle
  de repli, y compris hors ligne. Dans Compagnon, il est sous « Mode compagnon »,
  à gauche de « Ce que Cozmo ressent » et « Visages et suivi », empilés à droite.
  Dans Explorer, il est sous le titre et le sous-titre, à gauche de « À tes
  commandes ». Sur écran compact, chaque disposition s’empile avec la caméra
  en premier. Le widget caméra est carré et suit la largeur de sa colonne
  (environ 612 px sur ordinateur) ; le flux garde ses proportions dans le cadre.
  Un seul widget est
  déplacé entre Compagnon et Explorer pour conserver son flux. Le widget n’apparaît
  ni dans Cubes, ni dans Studio, ni dans Réglages. Afficher le widget ne déclenche aucune activation de caméra
  ou commande robot.

## Accueil, hors ligne et mode avancé

- L'accueil, au-dessus des quatre espaces, montre d'abord le robot : ses yeux,
  son état en une phrase et une seule action principale qui suit la situation
  (connecter, le réveiller, activer le mode compagnon, retour au chargeur si la
  batterie est basse, voir la partie ou la séquence en cours, sinon jouer).
  Déconnecter reste à côté, en retrait ; l’adresse se modifie dans Réglages.
- Sans robot connecté, Compagnon, Explorer et Cubes remplacent leurs commandes
  inactives par une carte qui dit ce que l'espace permettra ; le Studio reste
  utilisable (parcourir, préparer une demande) avec un bandeau d'explication.
  Un élément marqué `data-needs-robot` est masqué hors ligne,
  `data-offline-only` ne s'affiche qu'hors ligne.
- Le mode simple, par défaut, masque l'outillage marqué `data-advanced` :
  détails radio et notes techniques. Télémétrie et diagnostic sont toujours
  accessibles dans Réglages → Informations.
  Le mode avancé s’active dans Réglages ; le choix est retenu par le navigateur.
  Les consignes de sécurité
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
De même, les scripts sont écrits en TypeScript (`frontend/ts/`) et livrés compilés
dans `static/`, sans module ni bibliothèque chargés depuis le réseau.

Les erreurs de programme restent près de la création concernée. Une capacité
optionnelle absente reçoit une explication ; ses commandes restent désactivées.
Les champs avancés se découvrent au moment de modifier leur valeur.

Les touches fléchées pilotent depuis Explorer, avec prise en compte du contrôle
qui possède le focus. Les champs, panneaux et boutons de navigation conservent
leur interaction clavier habituelle. Les validations, limites physiques et
interventions d'arrêt du serveur continuent à s'appliquer à tous les parcours.

Toute nouvelle fonction s'insère dans cette hiérarchie.
