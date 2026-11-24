# Cas d'utilisation : un Cozmo plus réaliste

*Ce que la personne vit avec Cozmo, cas par cas. Complète la [feuille de route](ROADMAP-REALISME.md) ; rien ici n'est
implémenté au-delà de ce qui est marqué « existe ». État du code au 24 novembre 2026.*

Chaque cas indique : la **situation**, ce que **voit** la personne, ce qui change **selon l'état et la mémoire** de
Cozmo, ce qui **existe** déjà ou reste **à faire**, et l'**étape** de la feuille de route. Les règles de sécurité
s'appliquent partout : tout mouvement passe par la protection commune
([`protection-mouvements.md`](specs/protection-mouvements.md)) et Arrêt reste toujours opérant.

## Vue d'ensemble

| # | Cas | Statut | Étape |
|---|-----|--------|-------|
| **A** | **Naissance et vie quotidienne** | | |
| A1 | Premier éveil | nouveau | 4 |
| A2 | Réveil de tous les jours | partiel | 1 |
| A3 | Retrouvailles après une longue absence | nouveau | 3 |
| A4 | Fatigue et sommeil | existe | 1 |
| **B** | **Personnes** | | |
| B1 | Un visage connu : curieux et enjoué | partiel | 4 |
| B2 | Un visage inconnu : méfiant et timide, puis apprivoisé | nouveau | 4 |
| B3 | Faire connaissance | partiel | 4 |
| B4 | Quelqu'un de trop près | existe | 1 |
| B5 | Quelqu'un qui s'en va | existe | 1 |
| B6 | Plusieurs personnes | nouveau | 4 |
| **C** | **Mains et toucher** | | |
| C1 | Une main tendue : peur ou curiosité | nouveau | 6 |
| C2 | Taper dans la main avec son bras | nouveau | 6 |
| C3 | Gestes appris : stop, viens, tourne | nouveau | 6 |
| C4 | Être touché | partiel | 1 |
| C5 | Être soulevé, porté, retourné | existe | 1 |
| **D** | **Regard et attention** | | |
| D1 | Les yeux suivent un objet ou un doigt | nouveau | 4 |
| D2 | La tête et le corps suivent ce qui sort du champ | partiel | 4 |
| D3 | Suivre un objet en se déplaçant | nouveau | 4 |
| D4 | Remarquer un changement | nouveau | 2 |
| **E** | **Cubes** | | |
| E1 | Découvrir un cube | partiel | 4 |
| E2 | Se connecter à un cube et changer sa couleur | partiel | 4 |
| E3 | Sursauter quand on tapote ou secoue un cube | partiel | 4 |
| E4 | Le cube qu'on lui prend | partiel | 1 |
| E5 | Manipuler : pousser, rouler, porter | existe | — |
| E6 | Apprendre à pousser | nouveau | 7 |
| E7 | Empiler | nouveau | 8 |
| **F** | **Jeux** | | |
| F1 | Réflexes au cube | existe | — |
| F2 | Cache-cache du cube | nouveau | 2 |
| F3 | Réveille-moi : secouer le cube | nouveau | 4 |
| F4 | Suite de couleurs | nouveau | 4 |
| **G** | **Espace** | | |
| G1 | Explorer la table sans tomber | existe | — |
| G2 | Retourner à son chargeur | existe | — |
| G3 | Se retrouver après avoir été déplacé | partiel | 2 |
| **H** | **Apprentissage et progrès** | | |
| H1 | Découvrir son corps | nouveau | 4 |
| H2 | Apprendre une couleur montrée | nouveau | 6 |
| H3 | Voir ses progrès | nouveau | 7 |
| **I** | **Mémoire et assistant** | | |
| I1 | Se souvenir de ce qu'on a fait ensemble | nouveau | 3 |
| I2 | Interroger la mémoire de Cozmo avec un assistant | nouveau | 3 |
| I3 | Faire oublier, faire renaître | nouveau | 3 |
| I4 | Demander une séquence à l'assistant | existe | — |
| **J** | **Sécurité visible** | | |
| J1 | Arrêter Cozmo à tout moment | existe | — |
| J2 | Le bord de la table | existe | — |
| J3 | Batterie faible | existe | — |

## A. Naissance et vie quotidienne

### A1. Premier éveil

- **Situation** : la première fois que Cozmonaute se connecte à ce robot (aucune mémoire pour lui).
- **Ce qu'on voit** : écran noir, puis les yeux s'ouvrent lentement, clignent, se ferment, se rouvrent ; Cozmo bouge la
  tête comme s'il découvrait qu'il le peut, puis le bras, prudemment, sans rouler. Il regarde autour de lui. Le premier
  visage qu'il voit le fait sursauter, puis il le fixe avec curiosité. L'interface propose alors de faire connaissance
  (B3) et de donner un nom à Cozmo.
- **Selon l'état** : tous les états partent de zéro ; la naissance ne se joue qu'une fois par robot.
- **Existe** : réveil à la connexion (animation de réveil), visage procédural. **À faire** : séquence de naissance (sans
  roues tant que les bords ne sont pas connus), marqueur « déjà né » en mémoire, découverte du corps (H1).
- **Étape** : 4 (elle s'appuie sur la mémoire des étapes 1 et 3).

### A2. Réveil de tous les jours

- **Situation** : connexion habituelle, Cozmo sur son chargeur ou sur la table.
- **Ce qu'on voit** : il se réveille, cherche du regard, salue la personne s'il la reconnaît.
- **Selon l'état** : humeur restaurée de la veille (décroissance appliquée) ; un réveil après une soirée où on l'a
  beaucoup secoué est plus calme.
- **Existe** : réveil, salut d'un visage. **À faire** : états restaurés ([`etats-personnage.md`](specs/etats-personnage.md)).
- **Étape** : 1.

### A3. Retrouvailles après une longue absence

- **Situation** : pas de connexion depuis plusieurs jours.
- **Ce qu'on voit** : un réveil plus lent, puis une joie marquée en reconnaissant la personne, et une envie de jouer.
- **Selon la mémoire** : durée de l'absence, dernière personne vue, dernier jeu.
- **À faire** : lecture de la mémoire au réveil, réaction de retrouvailles.
- **Étape** : 3.

### A4. Fatigue et sommeil

- **Situation** : batterie basse, ou longue charge sans rien qui se passe.
- **Ce qu'on voit** : il demande son chargeur, y retourne, s'endort pendant la charge, se réveille si on le touche.
- **Existe** : tout cela. **À faire** : bâiller ou ralentir quand le calme est bas et la séance longue.
- **Étape** : 1.

## B. Personnes

### B1. Un visage connu : curieux et enjoué

- **Situation** : un visage enregistré entre dans le champ.
- **Ce qu'on voit** : les yeux s'agrandissent, il se tourne vers la personne, la salue (par son nom si la voix est
  disponible), l'invite à jouer.
- **Selon l'état et la mémoire** : plus enjoué si l'envie de jouer est haute ; rappelle le dernier jeu fait ensemble
  (I1) ; plus réservé si le calme est bas.
- **Existe** : reconnaissance locale des visages enregistrés, salut, suivi, invitation (variantes, jamais deux fois la
  même). **À faire** : réaction différente pour un visage connu et un inconnu, mémoire par personne.
- **Étape** : 4.

### B2. Un visage inconnu : méfiant et timide, puis apprivoisé

- **Situation** : un visage non enregistré.
- **Ce qu'on voit** : Cozmo garde ses distances, regarde par en dessous, détourne les yeux puis revient, recule un peu si
  la personne approche vite. Après quelques rencontres calmes dans la même séance, il s'enhardit.
- **Selon l'état** : plus méfiant si la confiance ou le calme sont bas.
- **Vie privée** : un visage inconnu n'est pas enregistré ; la mémoire garde seulement « une personne inconnue, à telle
  heure », sans image ni signature du visage.
- **À faire** : variantes timides, apprivoisement dans la séance. **Étape** : 4.

### B3. Faire connaissance

- **Situation** : la personne demande, dans l'interface, que Cozmo apprenne son visage.
- **Ce qu'on voit** : Cozmo la regarde attentivement, fait quelques petits mouvements de tête, puis montre qu'il a
  retenu (joie, nom prononcé).
- **Existe** : enregistrement local d'un visage avec un nom, à la demande. **À faire** : mise en scène, lien avec la
  naissance (A1). **Étape** : 4.

### B4. Quelqu'un de trop près

- **Existe** : un visage très proche ou qui arrive vite rend Cozmo effrayé (il recule), méfiant ou agacé.
- **À faire** : choix pondéré par les états (agacé si le calme est bas). **Étape** : 1.

### B5. Quelqu'un qui s'en va

- **Existe** : après un départ, Cozmo appelle la personne quelques fois, puis la cherche du regard.
- **À faire** : plus d'appels si la sociabilité est haute. **Étape** : 1.

### B6. Plusieurs personnes

- **Situation** : deux visages ou plus dans le champ.
- **Ce qu'on voit** : il regarde l'un puis l'autre, s'attarde sur la personne qu'il connaît le mieux, salue chacun une
  fois.
- **À faire** : attention répartie entre plusieurs visages. **Étape** : 4.

## C. Mains et toucher

### C1. Une main tendue : peur ou curiosité

- **Situation** : une main ouverte s'approche, paume vers lui.
- **Ce qu'on voit** : soit il a peur et recule de quelques centimètres ; soit il est curieux, s'approche doucement et
  lève son bras pour la toucher.
- **Selon l'état et la mémoire** : curieux si la personne est connue et la confiance haute ; craintif sinon, ou si on
  l'a beaucoup secoué ; avec l'habitude, de moins en moins craintif.
- **Sécurité** : approche de quelques centimètres au plus, bras lent, arrêt si la main disparaît ou bouge brusquement.
- **À faire** : détection de la main (gestes, étape 0 puis 6). **Étape** : 6.

### C2. Taper dans la main avec son bras

- **Situation** : la personne présente son poing ou sa main à hauteur du bras.
- **Ce qu'on voit** : Cozmo lève le bras et vient « taper » ; il se réjouit du contact (le choc se voit dans
  l'accéléromètre du robot).
- **À faire** : geste reconnu, détection du contact, réaction. **Étape** : 6.

### C3. Gestes appris : stop, viens, tourne

- **Situation** : un petit vocabulaire de gestes enregistré par la personne.
- **Ce qu'on voit** : « stop » l'arrête, « viens » le fait approcher (dans les limites de la table), « tourne » le fait
  pivoter.
- **Sécurité** : « stop » est un arrêt comme les autres ; un geste ne lève jamais le verrou d'Arrêt.
- **À faire** : tout. **Étape** : 6.

### C4. Être touché

- **Existe** : réaction à un toucher (tapotement sur le robot).
- **À faire** : content si le calme est haut, agacé après des touchers répétés. **Étape** : 1.

### C5. Être soulevé, porté, retourné

- **Existe** : réactions à la chute, au soulèvement, au port prolongé, à chaque orientation, à la repose.
- **À faire** : ces événements font baisser le calme ([`etats-personnage.md`](specs/etats-personnage.md)). **Étape** : 1.

## D. Regard et attention

### D1. Les yeux suivent un objet ou un doigt

- **Situation** : un doigt, un cube ou un objet bouge dans le champ de la caméra.
- **Ce qu'on voit** : **les yeux de Cozmo suivent le mouvement à l'écran**, sans que la tête bouge tant que l'objet
  reste dans le champ. La personne doit voir le regard se déplacer avec son doigt.
- **Selon l'état** : suivi attentif si curieux ; regard fuyant si méfiant.
- **Existe** : le visage procédural de PyCozmo a des paramètres de position du visage et des yeux. **À faire** :
  détection du mouvement à chaque image (environ 15 par seconde) et non toutes les 1,5 s, position du regard calculée à
  partir de la position dans l'image, lissage ; latence mesurée (voie caméra,
  [`protocoles-evaluation.md`](specs/protocoles-evaluation.md)).
- **Étape** : 4 (après les mesures de latence de l'étape 0).

### D2. La tête et le corps suivent ce qui sort du champ

- **Situation** : l'objet suivi s'approche du bord de l'image.
- **Ce qu'on voit** : la tête suit ; s'il sort sur le côté, Cozmo pivote.
- **Existe** : le corps se tourne vers un visage et le suit quelques secondes. **À faire** : même chose pour un objet
  ou un doigt, enchaîné avec D1. **Étape** : 4.

### D3. Suivre un objet en se déplaçant

- **Situation** : on déplace lentement un cube ou sa main devant lui.
- **Ce qu'on voit** : Cozmo roule pour le suivre, à distance, et s'arrête au bord de la table ou quand il le perd.
- **Sécurité** : nouveau chemin qui fait rouler le robot : il passe par la protection commune (vitesse faible,
  observation récente obligatoire, bords).
- **À faire** : tout, après la protection commune. **Étape** : 4.

### D4. Remarquer un changement

- **Situation** : un objet a été ajouté, retiré ou déplacé pendant qu'il regardait ailleurs.
- **Ce qu'on voit** : il marque un temps d'arrêt, regarde l'endroit, montre sa surprise.
- **À faire** : modèle du monde ([`modele-monde.md`](specs/modele-monde.md)). **Étape** : 2.

## E. Cubes

### E1. Découvrir un cube

- **Situation** : un cube est vu ou connecté pour la première fois.
- **Ce qu'on voit** : Cozmo s'en approche, l'examine sous plusieurs angles, le touche du bras, s'étonne quand il
  s'allume.
- **Existe** : examen d'un cube vu (jeu « inspect »). **À faire** : réaction de première fois, mémorisée. **Étape** : 4.

### E2. Se connecter à un cube et changer sa couleur

- **Situation** : Cozmo voit un cube non connecté, ou veut jouer.
- **Ce qu'on voit** : il « réveille » le cube (connexion), l'allume d'une couleur qui dépend de son humeur, change de
  couleur quand on le touche.
- **Existe** : connexion des cubes et lumières depuis l'interface et pendant les jeux. **À faire** : connexion décidée
  par Cozmo, couleur liée à l'humeur. **Étape** : 4.

### E3. Sursauter quand on tapote ou secoue un cube

- **Situation** : quelqu'un tapote ou secoue un cube pendant que Cozmo fait autre chose.
- **Ce qu'on voit** : il sursaute, se tourne vers le cube ; s'il était en train de jouer, il s'en réjouit au contraire.
- **Selon l'état** : sursaut plus fort si le calme est bas ; habituation si on recommence souvent.
- **Existe** : réaction à un cube manipulé (tapé ou bougé). **À faire** : distinguer tapé, secoué, retourné selon le banc
  d'essai de l'étape 0 ; sursaut et habituation. **Étape** : 4.

### E4. Le cube qu'on lui prend

- **Existe** : un cube qui bouge hors de vue déclenche une réaction et une recherche.
- **À faire** : surprise, mémoire, comportement qui change la fois suivante
  ([`boucle-continuite.md`](specs/boucle-continuite.md)). **Étape** : 1.

### E5. Manipuler : pousser, rouler, porter

- **Existe** : jeux avec un cube vu : bondir dessus, le pousser, inviter à le tapoter, l'examiner, le porter, le faire
  rouler sur une autre face.

### E6. Apprendre à pousser

- **Ce qu'on voit** : au début, ses poussées sont maladroites ; au fil des essais, il pousse le cube à la distance
  voulue. L'interface montre les progrès (H3).
- **Étape** : 7 (critères dans [`protocoles-evaluation.md`](specs/protocoles-evaluation.md)).

### E7. Empiler

- **Ce qu'on voit** : il pose un cube sur un autre et vérifie le résultat.
- **Étape** : 8, exploratoire.

## F. Jeux

### F1. Réflexes au cube

- **Existe** : jeu de réaction à un cube, avec niveaux et progression enregistrée.

### F2. Cache-cache du cube

- **Situation** : la personne cache le cube pendant que Cozmo ferme les yeux (il le montre à l'écran), puis dit « c'est
  bon » dans l'interface.
- **Ce qu'on voit** : Cozmo cherche, d'abord là où il l'a vu, puis autour ; il se réjouit de le trouver, boude s'il
  abandonne.
- **À faire** : modèle du monde, recherche existante. **Étape** : 2.

### F3. Réveille-moi : secouer le cube

- **Situation** : Cozmo fait semblant de dormir ; il faut secouer le cube pour le réveiller.
- **Ce qu'on voit** : plus on secoue fort, plus il se réveille vite ; s'il a été réveillé trop souvent, il grogne.
- **À faire** : détection de « secoué » validée à l'étape 0. **Étape** : 4.

### F4. Suite de couleurs

- **Situation** : Cozmo allume les cubes dans un ordre ; la personne doit les tapoter dans le même ordre.
- **Ce qu'on voit** : la suite s'allonge à chaque manche ; Cozmo encourage, se réjouit, ou se désole avec la personne.
- **À faire** : jeu original de Cozmonaute, avec ses propres règles et sa progression. **Étape** : 4.

## G. Espace

### G1. Explorer la table sans tomber

- **Existe** : exploration avec mémoire des bords et réflexe de recul.

### G2. Retourner à son chargeur

- **Existe** : retour au chargeur quand sa position est connue, recherche visuelle sinon.

### G3. Se retrouver après avoir été déplacé

- **Situation** : on l'a soulevé et reposé ailleurs.
- **Ce qu'on voit** : il regarde autour de lui, un peu perdu, puis se réoriente en revoyant son chargeur.
- **Existe** : réaction à la repose, recherche du chargeur. **À faire** : positions du modèle du monde marquées comme
  périmées, revalidées par le chargeur ([`modele-monde.md`](specs/modele-monde.md)). **Étape** : 2.

## H. Apprentissage et progrès

### H1. Découvrir son corps

- **Situation** : les premiers jours (après A1), dans des moments calmes.
- **Ce qu'on voit** : Cozmo essaie de petits mouvements de tête et de bras, regarde l'effet, recommence ; il roule de
  quelques centimètres sur le sol déjà connu.
- **Sécurité** : essais d'apprentissage, la catégorie la plus bridée de la protection commune.
- **Étape** : 4 pour la tête et le bras ; 7 pour les roues.

### H2. Apprendre une couleur montrée

- **Situation** : la personne montre un objet d'une couleur et la nomme dans l'interface.
- **Ce qu'on voit** : il la retrouve ensuite sur d'autres objets, et s'en réjouit ; il se trompe parfois au début.
- **Étape** : 6.

### H3. Voir ses progrès

- **Ce qu'on voit** : dans l'interface, ce que Cozmo sait faire et depuis quand (pousser à la bonne distance, couleurs
  reconnues, personnes connues).
- **Étape** : 7.

## I. Mémoire et assistant

### I1. Se souvenir de ce qu'on a fait ensemble

- **Ce qu'on voit** : en revoyant une personne, Cozmo propose le jeu qu'ils ont fait la dernière fois, ou évite celui
  qu'il a perdu.
- **Étape** : 3 ([`memoire.md`](specs/memoire.md)).

### I2. Interroger la mémoire de Cozmo avec un assistant

- **Situation** : la personne demande à un assistant LLM « qu'a fait Cozmo cette semaine ? ».
- **Ce qu'on voit** : une réponse tirée de la mémoire, qui distingue ce que Cozmo a observé de ce qu'il en déduit.
- **Vie privée** : les noms ne sont partagés que si la personne l'a autorisé.
- **Étape** : 3.

### I3. Faire oublier, faire renaître

- **Situation** : effacer une personne, une période, ou tout.
- **Ce qu'on voit** : après un effacement complet, la prochaine connexion rejoue le premier éveil (A1).
- **Étape** : 3.

### I4. Demander une séquence à l'assistant

- **Existe** : une séquence décrite en langage naturel est transformée en étapes JSON reconnues, puis exécutée dans les
  limites (128 étapes, 60 s), sans image de la caméra envoyée au LLM.

## J. Sécurité visible

### J1. Arrêter Cozmo à tout moment

- **Existe** : le bouton Arrêt interrompt tout, y compris une analyse en cours.

### J2. Le bord de la table

- **Existe** : arrêt au vide, recul, mémoire des bords ; près d'un bord connu, les réactions se font avec les yeux et le
  son seulement. **À faire** : montrer la prudence (regarder en bas, hésiter) quand il refuse d'avancer.

### J3. Batterie faible

- **Existe** : avertissement, retour au chargeur, recherche du chargeur.

## Points ouverts

- **Une mémoire par robot** : la naissance (A1) se joue une fois par robot ; la mémoire doit donc être rangée par robot
  (par exemple par numéro de série), ce que [`memoire.md`](specs/memoire.md) ne précise pas encore.
- **Nom de Cozmo** : où le garder, et qui le choisit (A1).
- **Voix** : prononcer le nom d'une personne suppose une synthèse vocale disponible et réglée.
- **Main tendue et regard** : faisabilité à mesurer à l'étape 0 (détection d'une main et latence de la voie caméra).
- Les cas marqués « existe » ont été vérifiés dans le code, pas sur le robot dans le cadre de ce document.
