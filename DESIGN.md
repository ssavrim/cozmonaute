# Interface de Cozmonaute

Mode : Operate. La console sert à interagir avec le robot depuis un navigateur
local. Le retour utilisateur du 10 novembre 2026 demande une interface plus
simple, après l'ajout de fonctions d'analyse et de programmation.

- Retour du 4 décembre 2026 : une histoire continue relie sursaut, étourdissement, agacement,
  air sonné dans la main puis après-coup groggy à la dépose, proportionnel au geste. Tête, bras,
  yeux et voix seulement. Une nouvelle secousse interrompt la récupération ; sans secousse,
  le « reposé » habituel reste discret. Les expressions concurrentes cèdent jusqu’à 2 s après
  la récupération. Le bref drapeau de chute à la dépose est filtré pour l’expression seulement ;
  protections motrices et Arrêt restent prioritaires et inchangés. Voir le
  [contrat des réactions](docs/specs/cubes-jeux-session.md).

## Ajustements de maquette demandés le 30 novembre 2026

Ajustements livrés dans la console : Studio sur demande avec proposition puis lancement, espace Jeux et parcours Mémoire. La sonde du 3 décembre 2026 confirme trois connexions simultanées avec `SetPropSlot` dans les emplacements `0..2`. Le lancement prépare automatiquement les cubes nécessaires ; la validation complète sur robot reste à exécuter.

- Livré et préservé : conserver la disposition et les commandes d’Explorer : caméra à gauche, pilotage à droite,
  puis empilement sur mobile. Corriger le focus clavier sans modifier cette disposition.
- Décisions Studio des 4 et 5 décembre 2026 : trois onglets Demander, Expressions,
  Créations. L’éditeur et le panneau « Faire parler » sont retirés de l’interface.
  Les anciennes recettes et leurs modules restent sur disque, hors de la liste des créations.
- Livré : renommer l’espace Cubes en Jeux, avec le choix du jeu en premier.
- Audit validé le 4 décembre 2026, lot 1 : Jeux présente deux cartes complètes,
  toutes cliquables en un geste : Feu vert et Mémoire. Une carte lance `game_play`.
  La préparation et la partie remplacent la liste : retour « ‹ Jeux », cubes utilisés
  (clignotants pendant la préparation), grand signal, score, « Arrêter la partie »,
  règles courtes. L’écran de fin affiche le score, une pastille accessible par essai,
  meilleur temps et record du niveau joué pour Feu vert ; suites retrouvées pour
  Mémoire. « Rejouer » relance le même jeu,
  « Changer de jeu » réaffiche la liste. Dans Jeux, la carte d’accueil est masquée pendant la partie et sur l’écran de fin.
  Elle est également masquée dans la liste quand Cozmo est relié.
  Le titre de liste est masqué pendant la partie et sur l’écran de fin.
  Le signal et le score doivent tenir en 390 × 844 au-dessus de la navigation,
  avec les commandes centrées et hors du rond Arrêt de 60 px.
  L’échec de préparation suit le nom du jeu dans l’état serveur et survit au
  rechargement du navigateur. La consigne qui nomme le cube apparaît aussi dans
  l’accueil ; « Réessayer » et « Vérifier les cubes » (Réglages → Cubes) permettent
  de reprendre. Les reprises automatiques restent limitées à 20 secondes ; Arrêt
  les annule. Les connexions et le clignotement de deux secondes restent automatiques.
  Réglages → Jeux conserve difficulté automatique, progression et historique ;
  Réglages → Cubes accueille couleurs et diagnostic ; Rencontre conserve son
  onglet et ses consentements explicites.
  Cache-cache, Réveille-moi et Suite de couleurs restent retirés de la page et des invitations ;
  leurs anciens épisodes restent lisibles.
- Les commentaires de la maquette restent un point de revue de la maquette ; ils ne sont pas un outil de commentaire de la console.
- Décision du 4 décembre 2026 : le compagnon est toujours actif après connexion et réveil.
  Aucune carte ni commande d’activation, aucune case de déplacement ou d’exploration.
  La carte d’accueil porte une courte ligne d’état. Jeux, séquences, pilotage,
  apprentissages, enregistrement et diagnostics le mettent en pause ; il reprend seul
  à leur fin, après deux secondes de calme pour le pilotage. Après Arrêt, seule
  l’action « Reprendre », visible dans l’accueil dans cet état, lève le verrou.
  La reconnexion automatique conserve ce verrou.
  Les commandes explicites d’arrêt de caméra, détection, suivi ou recherche
  suspendent également la reprise automatique jusqu’à leur réactivation ou à une
  nouvelle connexion explicite. La ligne d’état précise cette pause. Sous Arrêt,
  les désactivations, effacements, lumières et paroles restent disponibles sans
  lever le verrou des moteurs. Une erreur du compagnon espace les nouvelles
  tentatives de 2 à 60 secondes ; 30 secondes sans erreur rétablissent ce délai.
- La connexion reste en préparation jusqu’à l’acquittement de la protection de
  bord et à la réception d’une télémétrie postérieure. Cette attente est bornée
  et laisse Arrêt disponible ; le compagnon et le pilotage attendent sa réussite.
- Chargé et reposé, Cozmo quitte seul son chargeur ; batterie basse, fatigue ou nuit
  le font rentrer. Toutes les roues passent par la protection commune. La sortie
  garde son exception matérielle de plateforme, strictement bornée (90 mm, 6 s),
  avec rétablissement de la protection. Avant sortie ou retour : commande de
  protection de bord acquittée, télémétrie postérieure récente, robot à plat,
  ni tenu ni en chute. Une recherche infructueuse est annoncée puis abandonnée
  dans les limites existantes. La caméra suit l’éveil, éteinte pendant le sommeil,
  sauf désactivation explicite. Un contact chargeur pendant une activité ne force
  pas le sommeil : le compagnon reprend puis décide de se reposer.
  Voir le [protocole supervisé](docs/protocoles/compagnon-chargeur-supervise.md).

## Compagnon : décision du 5 décembre 2026

La décision du 5 décembre, section 19, remplace les anciennes cartes de l’accueil.
Compagnon présente une seule caméra 4:3 (image native 320 × 240), une phrase puis
les liens « Son journal » et « Lui apprendre ». Sur ordinateur, la même colonne
centrée mesure au plus 800 px et s’adapte à la hauteur pour conserver les liens
et « Reprendre » dans une fenêtre de 1440 × 900. Sur téléphone, la caméra vient
en premier. Explorer garde sa disposition caméra/commandes, avec une caméra 4:3.
Le même widget passe d’un espace à l’autre sans recréer son flux.

Sur l’image : une petite étiquette d’état, les options du micro et trois icônes
rondes sans texte visible, dont le soleil informatif. Repos utilise soleil, lune puis lune avec Zzz ; Jeu,
une manette ; Soins, des étincelles puis une goutte. Besoin satisfait : turquoise
sans badge ; intermédiaire : anneau ambre et point ; bas : anneau corail et « ! ».
Le rouge reste réservé à Arrêt. Les noms accessibles et titres disent le besoin,
son état et l’action ; les cibles mesurent au moins 44 px.

La manette ouvre Jeux. La goutte déclare immédiatement le nettoyage par le
parcours existant : « Nettoyé » sur l’image pendant 3,5 secondes et « Merci ! Pixel
est tout propre. » sous l’image, avec le nom réel du robot. Déjà propre, elle dit
seulement « Tout propre », sans nouvelle déclaration. Aucune confirmation : cette
décision remplace la proposition précédente. Le soleil de Repos reste informatif ; la lune devient une commande de retour
au chargeur pour se reposer (décision section 20 ci-dessous). Les boutons « Féliciter », « Je l’ai
nettoyé » et « Jouer avec lui », ainsi que la carte « Comment il va », disparaissent.
Une action principale paraît seulement pour relier, réveiller, reprendre après
Arrêt, nommer, faire connaissance, retourner au chargeur ou traiter une erreur.
La naissance ouvre le formulaire dans Lui apprendre. Les erreurs peuvent être
fermées ; Arrêt et Reprendre restent prioritaires sur les retours de soin.

Sans image, les yeux et « Toucher pour voir par ses yeux » occupent le widget.
Toucher active la caméra ; l’étiquette permet de la désactiver selon l’état
mémorisé, même sans image reçue. Le micro conserve son activation volontaire,
les informations de confidentialité et la consigne de recherche avant l’écoute.
La phrase d’humeur compose « Confiant et joueur, un peu agité. ».

Un contact léger et isolé à l’arrêt peut appeler le parcours de félicitation
existant, après trois secondes sans autre contact. Le délai provisoire entre
félicitations vaut 180 secondes (`PROVISIONAL_CARESS_PRAISE_INTERVAL_S`). Les
secousses, tapes répétées, parties, programmes, portage et Arrêt annulent ce
renforcement ; les tapes répétées gardent leurs effets habituels. Les capteurs
inertiels ne localisent pas la tête par rapport au dos : validation physique du
geste encore nécessaire, sans nouvelle commande de mouvement.

- **Son journal** (`/#journal`) : âge, stade, naissance, rythme, jalons, épisodes,
  réflexions identifiées comme interprétations par une courte ligne, mots et compétences
  en mots simples. Les épisodes restent lisibles sans mention « Déduction ».
  Les observations détaillées sont repliées ; les huit derniers messages distincts
  forment l’activité récente. Réglages → Mémoire et vie privée garde le nom,
  les vacances, le partage et les effacements, avec un lien vers le journal.
- **Lui apprendre** (`/#teach`) : visage, geste ou signe personnel et couleur.
  Les informations de conservation locale, consentements, démonstrations,
  autovérification et effacements sont conservés. Une navigation n’enregistre rien.
  Détection, suivi et recherche de visage sont accessibles dans Explorer, avec
  la consigne au sol, loin des escaliers et la limite de 45 secondes.

Le nom donné au robot remplace le nom générique dans l’accueil, les commandes,
le journal et les références au compagnon. Les mentions de marque restent dans
le pied de page. Celui-ci présente une courte ligne « Projet non officiel »,
les mentions complètes dans un repli lisible, et l’installation quand elle est
proposée. Les éléments s’alignent à gauche sur téléphone, sur une ligne quand
la largeur le permet. Toutes ces commandes ont une cible d’au moins 44 px.

## Caméra expressive et lune : décision du 5 décembre 2026, section 20

Dans Compagnon, une lune ambre (« fatigué ») ou corail (« épuisé ») est un bouton
qui fait rentrer le robot se reposer, sans confirmation. Le soleil est un élément
informatif, sans interaction. Le nom accessible et le titre indiquent l’état et
« Rentrer se reposer » ; la cible conserve ses 52 px (60 px sur ordinateur).
L’action réutilise `return_to_charger` avec `purpose: rest`, puis `_go_home` et
l’annonce « Je rentre me reposer. ». Le compagnon reste actif. Les protections
communes, la recherche visuelle, le contact chargeur et les contrôles de rotation
restent ceux du retour existant. L’étiquette dit « Il rentre se reposer » pendant
l’annonce, la recherche et le trajet ; les doubles touchers sont ignorés.
Hors ligne, Arrêt, partie, séquence, pilotage, posture et impossibilité de chercher
reçoivent une explication. Déjà sur le chargeur : « Il se repose déjà. », sans
mouvement. Seul Reprendre lève Arrêt. Les échecs différés paraissent aussi sur
l’étiquette pendant six secondes au plus et s’effacent dès l’arrivée sur le
chargeur. Voir le [contrat des effets](docs/specs/effets-camera.md).

Les douze effets de la maquette s’appliquent uniquement au widget de Compagnon,
en CSS et DOM, sans traitement de l’image serveur ni modification de la vision :

- Soins ambre : flou de 1,5 px et traces douces ; corail : 3,5 px et traces plus
  présentes ; étincelles : image nette. Le nettoyage réussi lance un essuyage de
  700 ms et le retour « Nettoyé ». Un échec conserve le flou et affiche sa cause.
- Repos ambre : luminosité réduite et paupières avec clignement lent ; corail :
  paupières presque fermées, centre visible, « z » montants. Jeu ambre : couleurs
  atténuées ; corail : presque gris. Les trois besoins peuvent se combiner.
- Partie gagnée : confettis et « Gagné ! » pendant quatre secondes, selon le verdict
  réel du jeu. Caresse douce isolée confirmée : cœurs pendant quatre secondes,
  avec le signal d’isolement de la félicitation existante, sans sa limite de fréquence
  pour ce seul retour visuel. Les capteurs ne permettent
  toujours pas de distinguer la tête du dos.
- Secousse et sa réaction : inclinaison, dédoublement, étoiles et « Étourdi ».
  Sur le dos ou à l’envers : l’image reste telle que le robot la voit (à l’envers) avec « Retourne-moi ! » (vignette « Sur le dos »). Batterie basse :
  bords sombres et pile, au même seuil que l’en-tête. Soirée et nuit : teinte chaude.
  Arrêt : dernière image figée en gris, pause, jusqu’à Reprendre.
- Un visage reconnu reçoit un cadre doux et son nom. Les boîtes normalisées
  proviennent des détections existantes, uniquement en mémoire et pendant deux
  secondes au plus depuis la capture. Aucun visage anonyme n’est nommé.

La priorité est Arrêt > dos > secousse > batterie > besoins > soir. Les quatre
premiers états masquent les récompenses, les cadres et les effets inférieurs ;
Arrêt masque tous les autres effets. Pause, demande d’aide et pile restent visibles
sur les yeux sans flux. Les filtres, traces, paupières et récompenses n’affectent
que l’image en direct. Étiquette, besoins, micro et yeux restent nets ; les couches
visuelles laissent passer tous les touchers. Explorer ne reçoit aucun effet,
y compris le gel sous Arrêt. Avec réduction des animations : états fixes et aucun
essuyage animé. Les captures de démonstration sont déclarées dans
`scripts/screenshots.py` ; leur inspection visuelle et le test robot restent à faire.

## Parcours à préserver

- Les quatre espaces restent Compagnon, Explorer, Jeux et Studio. La clé de
  l’en-tête ouvre une page Réglages à `/settings`, aussi accessible hors ligne.
  Elle propose notamment les onglets : Connexion (adresse, Wi-Fi et mot de passe),
  Voix (moteur eSpeak NG ou Piper, voix à télécharger, hauteur et timbre), Moteur LLM
  et Informations (télémétrie, firmware et diagnostic exportable).
- L’en-tête rassemble le logo, les quatre espaces sur ordinateur, la liaison,
  la batterie, Réglages et Arrêt. Les activités restent en bas sur téléphone.
  Le thème se règle dans Réglages → Informations → Options
  d’affichage. Les infobulles et les noms accessibles accompagnent les icônes.
  Les onglets de réglages restent accessibles au clavier, et les adresses
  `#llm`, `#robot` et `#connection` restent utilisables. La connexion Wi-Fi garde
  ses deux étapes, enregistrer puis rejoindre le réseau, avec son avertissement
  d’interruption possible depuis le téléphone.
- Les actions courantes apparaissent d'abord : connecter, piloter, jouer,
  lancer une expression ou un son. La parole se demande dans une séquence du Studio ;
  le volume du haut-parleur se règle dans Réglages → Voix.
- Le Studio commence par une demande en langage naturel. « Proposer les étapes » analyse
  et valide sans commande robot, même hors ligne. Les étapes lisibles et leurs limites
  précèdent « Lancer ». Une modification de demande invalide la proposition.
  Arrêter annule aussi une analyse en cours. Les images restent locales.
- Toucher une carte dans Jeux prépare les cubes et lance la partie.
  Mémoire confirme trois identités distinctes dans les trois slots ; une détection seule ne
  suffit pas. Difficultés, progression, diagnostic manuel et détails radio restent secondaires.
- Dans Compagnon et Explorer, la caméra apparaît sans repli, même hors ligne.
  Dans Compagnon, elle ouvre la colonne centrée, avec un flux en 4:3. Dans Explorer, elle reste à gauche des
  commandes sur ordinateur, au-dessus sur téléphone. Un seul widget se déplace
  entre les deux espaces pour conserver son flux. Il ne paraît ni dans Jeux,
  ni dans Studio, ni dans Réglages. Afficher le widget n’active aucune caméra. Sans image reçue, le widget propose
  ses yeux et une activation au toucher ; l’étiquette permet l’arrêt du flux même sans image.

## Studio : décisions des 4 et 5 décembre 2026

Trois onglets avec navigation clavier et cibles de 44 px : **Demander**, **Expressions**,
**Créations**. Sur ordinateur, demande à gauche et proposition à droite ; sur téléphone,
la proposition remplace la saisie et « Changer ma demande » y ramène. Les exemples sont
cliquables. « Proposer les étapes » n’envoie aucune commande au robot. « Lancer » et
« Enregistrer dans mes créations » sont deux actions distinctes. Sans assistant disponible,
une phrase seulement le signale ; l’icône de navigation ouvre les réglages.

Expressions ne contient que la bibliothèque Animations / Sons, sa recherche, une courte
sélection de favoris présents dans le catalogue et « Tout voir ». Les ressources incluses
assurent le repli sans catalogue d’origine. Toucher une carte joue l’entrée ; les roues
restent soumises au consentement « Autoriser les roues », au sol et sous surveillance.
Le panneau de texte parlé et l’éditeur ne figurent plus dans l’interface.

Créations liste seulement les programmes de l’assistant : nom, nombre d’étapes développées,
date ; Jouer, Exporter en .json, Supprimer avec confirmation dans la carte ; Importer un
fichier .json. Le titre s’affiche comme texte et ne sert jamais de chemin. Les écritures
locales sont atomiques, les noms uniques, le nombre borné à 100 et chaque fichier à 64 Kio.
Propositions et imports passent exactement par le même parseur strict de programmes v1
(128 étapes, budget 60 s). Aucun import ni enregistrement ne lance la séquence.

Aucun sélecteur de cube : l’assistant peut fixer `cube: 1`, `2` ou `3` dans `cube` et
`wait_tap` ; l’absence de numéro utilise un cube connecté. Au lancement, les slots
connectent automatiquement les cubes nécessaires, puis chaque cube choisi clignote
pendant deux secondes. Un cube absent reçoit une consigne courte pour le réveiller et
relancer. La séquence utilise le parcours `program_start` existant, avec la protection
commune pour tous les mouvements. Arrêt annule aussi la préparation et l’analyse ;
aucune réponse tardive ne relance le robot. Le compagnon reprend seul après la séquence.

## Accueil et hors ligne

- L'accueil, au-dessus des quatre espaces, montre d'abord le robot : ses yeux,
  son état en une phrase et une seule action principale qui suit la situation
  (connecter, le réveiller, reprendre après Arrêt, retour au chargeur si la
  batterie est basse, voir la partie ou la séquence en cours, sans bouton supplémentaire quand tout va bien).
  Déconnecter reste dans Réglages → Connexion ; l’adresse se modifie au même endroit.
- Sans robot connecté, Compagnon, Explorer et Jeux remplacent leurs commandes
  inactives par une carte qui dit ce que l'espace permettra ; le Studio reste
  utilisable (parcourir, préparer une demande) avec un bandeau d'explication.
  Un élément marqué `data-needs-robot` est masqué hors ligne,
  `data-offline-only` ne s'affiche qu'hors ligne.
- Télémétrie et diagnostic restent accessibles dans Réglages → Informations.
  Les consignes de sécurité restent visibles près des commandes concernées.
- La console s'installe comme une appli (manifeste, icônes, plein écran). Le
  bouton « Installer l'appli » apparaît quand le navigateur le propose, en
  pratique sur le PC (adresse locale) ; depuis un téléphone en HTTP sur le
  réseau local, utiliser « Sur l'écran d'accueil » du navigateur.

## Repères visuels et comportement

Charte du 14 novembre 2026, qui remplace les couleurs reprises de l'application
d'origine : deux thèmes daisyUI, clair (par défaut) et sombre
(suivi automatiquement selon le système ou choisi dans les options
d’affichage des Réglages). Le cyan des yeux (`#0bb5a8` / `#2ee6d6`) sert aux actions, l'ambre
à l'énergie et à la charge, le corail aux moments joyeux ; le rouge est réservé à
l'arrêt. Titres en Nunito, texte en Inter, deux polices libres (OFL) servies
depuis `static/fonts` sans CDN.

Le logo représente les yeux du robot. Dans l’accueil, ils suivent son état : éveillé (clignement), content (visage vu ou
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

## Évolution envisagée : jouer contre Cozmo (non implémentée)

Le retour du 3 décembre 2026 propose de faire de Cozmo un adversaire, avec son propre
tour et son score, plutôt qu’un simple animateur. Deux niveaux sont à explorer :

1. Sans roues : Cozmo annonce et joue son tour avec ses yeux, son bras et ses sons.
   Feu vert devient un concours de réaction ; Mémoire alterne les tours de la personne
   et du robot, avec deux scores lisibles. Les règles, l’équité et les retours restent à concevoir.
2. Avec déplacement : Cozmo rejoint un cube et le tape physiquement avec son bras,
   en s’appuyant sur le jeu au cube existant (`pounce`, `tap`). Tout mouvement passe
   par la protection commune (`cozmonaute/protection.py`) ; Stop reste prioritaire.
   Approche, portée du bras, contact, stabilité et détection de tape exigent une validation
   sur le robot avant toute mise à disposition.

Ces deux niveaux sont uniquement documentés ; aucun comportement adversaire n’est ajouté.
