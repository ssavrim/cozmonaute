# I. Mémoire et assistant

*Cas d'utilisation, thème I. Vue d'ensemble, statut et étape de chaque cas : [`README.md`](README.md).*

## I1. Se souvenir de ce qu'on a fait ensemble

- **Ce qu'on voit** : en revoyant une personne, Cozmo propose le jeu qu'ils ont fait la dernière fois, ou évite celui
  qu'il a perdu.
- **Existe dans la session** : rappel par personne avant la nouvelle visite ; proposition du dernier jeu gagné,
  exclusion des défaites récentes et date de la dernière visite dans la raison du compagnon. Les décisions restent
  soumises au calme, au repos et aux jeux débloqués. Validation physique encore à faire.
- **Interface** : Compagnon → Son journal regroupe les épisodes, les jalons,
  ses mots et ses compétences. Les interprétations restent identifiées. Les huit
  derniers messages distincts évitent les répétitions d’activité. Les observations
  détaillées restent consultables dans « Tous les souvenirs ».
- **Étape** : 9 ([`memoire.md`](../specs/memoire.md)).

## I2. Interroger la mémoire de Cozmo avec un assistant

- **Situation** : la personne demande à un assistant LLM « qu'a fait Cozmo cette semaine ? ».
- **Ce qu'on voit** : une réponse tirée de la mémoire, qui distingue ce que Cozmo a observé de ce qu'il en déduit.
- **Vie privée** : les noms ne sont partagés que si la personne l'a autorisé.
- **Existe** : six outils MCP en lecture seule, dont `memory_episodes` et `memory_reflections`, avec preuves,
  dates, confiance et nature. Les réflexions quotidiennes sont des interprétations, jamais des observations ;
  le jour courant reste transitoire jusqu’à la fin du jour UTC. Noms complets masqués aussi dans les vues
  imbriquées et les textes, sans altérer les champs du schéma ; les champs internes ne sont pas transmis.
- **Étape** : 9 ; protocole des 20 questions et essais sur robot encore à réaliser.

## I3. Faire oublier, faire renaître

- **Situation** : effacer une personne, une période, ou tout.
- **Ce qu'on voit** : après un effacement complet, la prochaine connexion rejoue le premier éveil (A1).
- **Existe** (dans le code, à valider sur le robot) : Réglages › Mémoire et vie privée efface une personne, ce qui précède une date ou
  tout ; après « Tout effacer », la connexion suivante rejoue la naissance.
- **Étape** : 3.

## I4. Demander une séquence à l'assistant

- **Situation** : demander un petit bonjour, une danse ou une interaction avec un ou plusieurs cubes.
- **Ce qu’on voit** : Studio → Demander, exemples cliquables, « Proposer les étapes »,
  proposition lisible, « Lancer », « Enregistrer dans mes créations » et « Changer ma demande ».
  Sans assistant disponible, une phrase le signale. Expressions et Créations restent accessibles.
- **Existe** : propositions et imports partagent le même parseur JSON strict (v1,
  64 Kio, 128 étapes, budget 60 s). L’assistant choisit les cubes 1, 2 ou 3 dans les
  étapes de lumière ou de tapotement ; sans numéro, un cube connecté suffit.
  Connexion dans les slots et clignotement sont automatiques ; un cube manquant est
  nommé avec une consigne pour le réveiller. Aucun sélecteur, aucun démarrage à l’import.
  Les créations locales ont un nom unique, une date et un nombre d’étapes, avec Jouer,
  Exporter, Supprimer après confirmation dans la liste et Importer un fichier .json.
  Les mouvements passent par la protection commune ; Arrêt annule aussi préparation
  et analyse. Le compagnon se met en pause puis reprend seul. Aucune image caméra
  n’est envoyée à l’assistant. Les anciennes recettes restent sur disque, hors liste.
- **À valider** : préparation et identification des cubes sur le robot physique.

## I5. Rencontrer un autre Cozmo

- **Situation** : deux robots, chacun avec son Cozmonaute, sur la même table (exploratoire).
- **Ce qu'on voit** : ils se remarquent, s'observent, se « saluent » ; avec le temps, ils deviennent familiers.
- **Contrainte** : un Cozmo ne se reconnaît pas comme les marqueurs des cubes ; il faut soit un repère visuel posé
  sur l'autre robot, soit un échange entre les deux Cozmonaute sur le réseau local.
- **Accès** : Réglages › Rencontre, avec appairage volontaire désactivé par défaut.
- **Existe dans la session** : activation volontaire, interface IPv4 précise et pair explicite, comparaison humaine
  du code sur les deux écrans, puis déclaration « Je vois l’autre Cozmo » de chaque côté. Le salut utilise la
  réaction existante `rea:bonjour` et MotionGate ; aucune approche. Familiarité locale mémorisée ; Arrêt et
  déconnexion ferment le réseau et imposent un nouvel appairage. La déclaration humaine explicite lève ensuite
  le verrou d’Arrêt ; les réglages réseau le conservent. L’état du cerveau est préservé. Désactivé par défaut.
- **À faire** : validation sur deux robots, audit du protocole et éventuelle détection visuelle.
  **Étape** : 9, exploratoire ; la déclaration humaine ne prouve aucune détection visuelle.
- **Faisabilité** : C — chaque Cozmo est son propre point d'accès à la même adresse : deux PC, ou deux interfaces Wi-Fi
  isolées ([`multi-robots.md`](../faisabilite/multi-robots.md)).
