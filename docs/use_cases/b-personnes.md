# B. Personnes

*Cas d'utilisation, thème B. Vue d'ensemble, statut et étape de chaque cas : [`README.md`](README.md).*

## B1. Un visage connu : curieux et enjoué

- **Situation** : un visage enregistré entre dans le champ.
- **Ce qu'on voit** : les yeux s'agrandissent, il se tourne vers la personne, la salue (par son nom si la voix est
  disponible), l'invite à jouer.
- **Selon l'état et la mémoire** : plus enjoué si l'envie de jouer est haute ; rappelle le dernier jeu fait ensemble
  (I1) ; plus réservé si le calme est bas.
- **Existe** (dans le code, à valider sur le robot) : une personne reconnue est saluée par son prénom une fois par
  visite, avec des yeux qui s'agrandissent puis plissent de joie (`rea:ravi`), en se tournant vers elle : « Coucou
  Léa ! » ou une invitation, « Léa ! On joue ? ». Le dernier jeu fait ensemble est proposé à nouveau (« On rejoue au
  Feu vert, Léa ? ») ; une personne vue au moins 5 fois est invitée plus souvent, l'envie de jouer aussi ; calme bas :
  un simple « Bonjour Léa. », sans invitation. Ensuite, dans la même visite, les variantes habituelles, l'invitation un
  peu plus probable. L'interface explique : « Je connais Léa : on joue ? », « Je connais bien Léa : on rejoue au Feu
  vert ? ». Les retrouvailles (A3) et le premier visage (A1) tiennent lieu de salut.
- **Mémoire** : nombre de visites (`visage_vu` de la personne) et dernière partie jouée avec elle, lus une fois par
  visite. Une partie de Feu vert terminée garde comme sujet la personne reconnue pendant la visite quand elle était
  seule, et le nombre de personnes reconnues, jamais de prénom dans les données
  ([`memoire.md`](../specs/memoire.md#usage-par-le-compagnon)).
- **Écart** : seul Feu vert compte comme jeu partagé ; les jeux de cube du compagnon se jouent sans la personne.
- **Étape** : 4.
- **Faisabilité** : M — reconnaissance fiable jusqu'à 1 m à mesurer (protocole « Visages ») ; LBPH actuel à comparer à
  un descripteur appris ([`vision.md`](../faisabilite/vision.md)).

## B2. Un visage inconnu : méfiant et timide, puis apprivoisé

- **Situation** : un visage non enregistré.
- **Ce qu'on voit** : Cozmo garde ses distances, regarde par en dessous, détourne les yeux puis revient, recule un peu
  si
  la personne approche vite. Après quelques rencontres calmes dans la même séance, il s'enhardit.
- **Selon l'état** : plus méfiant si la confiance ou le calme sont bas.
- **Vie privée** : un visage inconnu n'est pas enregistré ; la mémoire garde seulement « une personne inconnue, à telle
  heure », sans image ni signature du visage.
- **Existe** (dans le code, à valider sur le robot) : une fois au moins un visage enregistré, un visage non reconnu
  après 1,5 s rend Cozmo timide : il reste où il est (pas de salut, pas d'approche, pas de jeu de cube, pas
  d'exploration) et, toutes les 15 s, regarde par en dessous, détourne les yeux puis revient (`rea:timide`, yeux
  seulement). Après **3 regards calmes** (`TAME_AFTER`, un de plus si la confiance est basse, un de plus si le calme est
  bas) il s'enhardit : il se tourne vers la personne et la salue, puis la traite comme un visage ami. Un visage qui
  s'approche trop près ou trop vite reprend la réaction existante (peur avec un petit recul par la protection commune
  si les roues sont permises, ou méfiance ; rarement agacé devant un inconnu) et retire un regard calme. Après son
  départ, il ne l'appelle pas. L'interface explique : « Je ne te connais pas encore… », « Je m'habitue à toi… »,
  « Je commence à te faire confiance ».
- **Vie privée** (code) : la confiance n'existe qu'en mémoire vive dans le compagnon et s'oublie après une minute sans
  visage ou à l'arrêt du mode compagnon ; la mémoire ne reçoit que la visite (`visage_vu` sans sujet).
- **Écarts** : tant qu'aucun visage n'est enregistré, Cozmo n'a personne à reconnaître et accueille tout visage comme
  avant. Si une personne connue a été reconnue dans les 30 dernières secondes, un visage non reconnu est pris pour elle
  (la reconnaissance vacille) : un nouveau venu avec quelqu'un qu'il connaît ne l'intimide pas.
- **Étape** : 4.
- **Faisabilité** : M pour la reconnaissance, F pour la vie privée : l'empreinte d'un inconnu est jetée aussitôt,
  l'apprivoisement ne vaut que pendant sa présence ([`vie-privee.md`](../faisabilite/vie-privee.md)).

## B3. Faire connaissance

- **Situation** : la personne demande, dans l'interface, que Cozmo apprenne son visage.
- **Ce qu'on voit** : Cozmo la regarde attentivement, fait quelques petits mouvements de tête, puis montre qu'il a
  retenu (joie, nom prononcé).
- **Existe** (dans le code, à valider sur le robot) : enregistrement local d'un visage avec un nom, à la demande,
  proposé après la naissance (A1). En mode compagnon : regard attentif (`rea:etude`), petits mouvements de tête de 3°
  autour de son regard entre trois prises du visage (jamais près d'un bord ni tenu en l'air), puis joie et prénom
  (« Enchanté, Léa ! ») ; ce salut compte pour la visite. L'interface dit « Regarde Cozmo bien en face : il étudie ton
  visage… ». Le visage enregistré garde ces trois images.
- **Écart** : hors mode compagnon, Cozmo apprend le visage (trois prises) sans mise en scène.
- **Étape** : 4.

## B4. Quelqu'un de trop près

- **Existe** : un visage très proche ou qui arrive vite rend Cozmo effrayé (il recule), méfiant ou agacé.
- **À faire** : choix pondéré par les états (agacé si le calme est bas). **Étape** : 1.

## B5. Quelqu'un qui s'en va

- **Existe** : après un départ, Cozmo appelle la personne quelques fois, puis la cherche du regard.
- **À faire** : plus d'appels si la sociabilité est haute. **Étape** : 1.

## B6. Plusieurs personnes

- **Situation** : deux visages ou plus dans le champ.
- **Ce qu'on voit** : il regarde l'un puis l'autre, s'attarde sur la personne qu'il connaît le mieux, salue chacun une
  fois.
- **Existe** (dans le code, à valider sur le robot) : chaque visage du champ est comparé aux visages enregistrés ;
  chaque personne reconnue est saluée une fois par visite, la mieux connue (le plus de visites) d’abord. Le regard
  alterne entre les personnes, avec un temps plus long pour la mieux connue ; les identités anonymes sont suivies
  en mémoire vive par proximité. L’ordre des salutations reste indépendant. **Étape** : 4.

## B7. Faire un cadeau

- **Situation** : Cozmo est content d'une personne (souvent vue, félicité, jeu partagé).
- **Ce qu'on voit** : il pousse un cube jusqu'à elle, ou lui offre un petit spectacle (lumières des cubes et du dos,
  son, danse sur place), puis attend sa réaction.
- **Sécurité** : pousser un cube vers une personne est un mouvement du compagnon, sous la protection commune.
- **Existe, à valider sur robot** : spectacle propre avec lumières des cubes et du dos, petit son et danse de tête et
  de bras sans chenilles ; puis attente de réaction. Après les salutations, avec une personne reconnue, sociabilité
  et calme hauts, félicitation ou jeu partagé récent ; jamais la nuit. Le spectacle joué est mémorisé et les couleurs
  des cubes sont restaurées. Seuils provisoires dans le
  [contrat de session](../specs/regard-personnes-session.md).
- **À faire** : cube apporté, étape 7 (poussée apprise). **Étape** : 4 pour le spectacle.

## B8. L'appeler par son nom

- **Situation** : la personne dit le nom de Cozmo, ou une courte phrase connue (« viens », « on joue ? »).
- **Ce qu'on voit** : il se tourne vers la personne s'il la voit, ou la cherche du regard, et répond.
- **Contrainte** : Cozmo n'a pas de micro utilisable ; l'écoute passe par le micro du PC ou du navigateur, activée
  explicitement par la personne, et s'arrête sur demande.
- **Existe côté session, à valider sur robot** : commande `called_by_name`, regard et tête vers un visage visible,
  sinon courte recherche du regard sans roues ; réponse vocale si disponible, sinon son propre. La raison ne prétend
  pas reconnaître la personne qui appelle. **À raccorder côté navigateur** : émission de la commande après détection
  locale du nom et consentement au micro ; ce raccordement appartient à la tâche interface. **Étape** : 4.
- **Faisabilité** : C — écoute locale (Vosk ou reconnaissance sur l'appareil du navigateur), jamais par un service
  distant ; fausses détections à mesurer ([`voix.md`](../faisabilite/voix.md)).
