# États du personnage

*Implémentée côté compagnon : humeurs, besoins, tempérament, rythme local et expression (28 novembre 2026).
Affichage des besoins et commandes de soins/vacances à relier à l’interface ; validation physique à faire.
Étapes 1 et 4 de la [feuille de route](../ROADMAP-REALISME.md). Liée à
[`memoire.md`](memoire.md) (persistance) et [`boucle-continuite.md`](boucle-continuite.md) (première démonstration).*

## But

Que les réactions du compagnon dépendent de son histoire récente, de façon explicable :

- après plusieurs échecs, Cozmo **hésite** ;
- après une réussite, il **recommence volontiers** ;
- après trop de sollicitations, il **se calme** (il refuse, il s'éloigne moins, il s'agace) ;
- après une longue absence de visage, il **recherche le contact**.

Avec tous les états à zéro, le compagnon se comporte exactement comme aujourd'hui.

Le cerveau reçoit uniquement des données dans `Observation` : niveaux et disponibilité des besoins, poids des traits,
préférences après félicitation, candidats de caprice, disponibilité du budget et propension, activité du stade,
jeux débloqués et phase de la journée.
Les valeurs par défaut conservent les décisions et les tirages précédents. Une envie de jouer peu satisfaite augmente
les invitations ; le manque de repos favorise le chargeur. Le soir espace les explorations et réduit le jeu. La nuit
autorise un seul retour pour repos vers un chargeur connu, puis maintient Cozmo au calme sur place. Le sommeil
respecte le délai après réveil ; la nuit, il dort aussi sur un chargeur avec une batterie pleine, même après une
longue présence. La fin de charge ne le réveille pas pendant la nuit.
Les contacts, cubes et prises en main conservent leurs déclencheurs de réveil. Un refus volontaire explique sa cause dans
`brain.reason` ; la sécurité, la batterie et Arrêt passent toujours avant.

`RobotSession` applique les événements constatés (charge/repos, jeux, cube, activité prolongée), propose `praise(activity)`
et `declare_maintenance(action)` et expose `status()['besoins']` (valeur et cause par besoin, disponibilité, traits).
Les besoins complets, leurs historiques et budgets de caprices sont sauvegardés avec les humeurs dans la même
transaction. Les vacances figent leur évolution et celle des humeurs, y compris après reconnexion.

Le cerveau ne consomme un caprice qu’en choisissant effectivement le refus ou l’envie d’attention ; son action
`consume_whim` fait enregistrer ce choix par la session. Les candidats non utilisés ne dépensent rien.
La fatigue compte 20 minutes d’activité cumulée dans une fenêtre glissante de 60 minutes, pauses comprises.
Un retour pour repos utilise `rest_on_charger`, avec au plus trois tentatives espacées de 90 puis 150 secondes,
sans déclarer une batterie faible. Sans roues ou chargeur connu, Cozmo se repose sur place et répond encore aux
touches, cubes et visages. La nuit limite ce budget à un retour. Arrêt, désactivation des roues et déconnexion
annulent aussi les intentions différées ; les conditions de déplacement sont revérifiées avant leur départ.

Les jeux de cube terminés nourrissent le besoin de jeu, gagnés ou perdus, une fois par partie.
La progression ne compte que les jeux partagés (présence vue ou reconnue pendant la partie, ou Feu vert avec
l’interface) ; les parties en solo sont enregistrées sous `jeu_solo`. Un besoin de jeu bas augmente les invitations
sans bloquer l’exploration ni imposer le repos ; seul le besoin de repos limite l’activité.
Une partie abandonnée avant son démarrage ou interrompue par la personne ou la sécurité ne compte pas.
Le besoin d’entretien ne réduit pas la disponibilité et ne motive aucun refus dans le compagnon : il suscite
seulement une demande douce, au plus une fois par heure. `declare_maintenance` reste disponible pour le futur
bouton « Je l’ai nettoyé ». Sans mémoire ouverte, les soins et félicitations lèvent une erreur explicite en français.
Le stade exclut les jeux autonomes non débloqués chez le bébé et l’enfant ; l’adulte dispose du catalogue complet.
Les commandes explicites restent disponibles quel que soit le stade.
L’adulte conserve tous les jeux, y compris pousser, transporter et rouler. En attendant
l’acquisition effective de compétences, la session calcule les stades avec `require_skills=False` : âge, visites
et parties terminées suffisent. Le modèle pur conserve l’option d’exiger des compétences pour un futur câblage.
La modulation du bras applique un écart à la position de repos de 32 mm, borné entre 32 et 48 mm ; une fin de
séquence au repos reste à 32 mm. Seuls les échecs réels d’accostage pénalisent l’humeur de retour au chargeur.

## Modèle

Le modèle d'émotions de PyCozmo (`pycozmo.emotions` : `EmotionType`, `EmotionEvent`, `Mood` ; spécification
`docs/specs/mood.md` de PyCozmo) est réutilisé tel quel : valeur dans [-1, 1], décroissance qui suit un graphe à partir
du dernier renforcement, pénalité de répétition par événement. Cozmonaute définit ses propres types et événements dans
son code ; il n'a pas besoin des ressources préparées (`Mood` se construit à partir de dictionnaires).

Quatre états, chacun porté par une émotion de PyCozmo :

| État | Émotion | Ce qu'il exprime |
|------|---------|------------------|
| Confiance | `Confident` | ses actions réussissent ou échouent |
| Envie de jouer | `WantToPlay` | élan vers les jeux de cube |
| Sociabilité | `Social` | besoin de contact avec une personne |
| Calme | `Calm` | inverse de la sur-sollicitation |

Les autres émotions de PyCozmo ne sont pas utilisées en v1.

### Décroissance (valeurs initiales, à régler par la mesure)

Graphe `g` de chaque état (nœuds `{x: âge en s, y}`) ; la valeur suit `g` depuis son dernier renforcement :

| État | Graphe | Effet |
|------|--------|-------|
| Confiance | (0, 1), (600, 1), (3600, 0) | stable 10 min, revenue à 0 en 1 h |
| Envie de jouer | (0, 1), (300, 1), (1800, 0) | stable 5 min, revenue à 0 en 30 min |
| Sociabilité | (0, 1), (900, 1), (5400, 0) | stable 15 min, revenue à 0 en 1 h 30 |
| Calme | (0, 1), (60, 1), (600, 0) | stable 1 min, revenu à 0 en 10 min |

## Événements

Chaque événement ajoute à un ou plusieurs états. Les sources marquées *(à ajouter)* n'existent pas encore comme
événement explicite : `RobotSession` doit les produire.

| Événement | Source | Effet | Pénalité de répétition |
|-----------|--------|-------|------------------------|
| `cube_retrouve` | fin d'une recherche de cube, cube revu *(à ajouter)* | Confiance +0,2 | par défaut (0 → 1 en 30 s) |
| `cube_perdu` | fin d'une recherche de cube, cube non revu *(à ajouter)* | Confiance −0,15 | aucune (constante 1) |
| `recherche_visage_vaine` | fin d'une recherche de personne sans visage *(à ajouter)* | Confiance −0,05, Sociabilité +0,1 | aucune |
| `retour_chargeur_reussi` / `rate` | fin du retour au chargeur *(à ajouter)* | Confiance +0,15 / −0,2 | aucune |
| `jeu_gagne` / `jeu_perdu` | fin d'un jeu de cube | Envie de jouer +0,3 / −0,1, Confiance +0,1 / −0,05 | par défaut |
| `jeu_long` | jeu de cube de plus de 5 min | Envie de jouer −0,2 | par défaut |
| `touche` | `poked` | Calme −0,08 | aucune |
| `souleve` | début de `picked_up` | Calme −0,15 | aucune |
| `retourne` | orientation non droite | Calme −0,2 | aucune |
| `cube_manipule` | `cube_tapped` | Calme −0,03, Envie de jouer +0,05 | par défaut |
| `visage_vu` | visage après plus de 10 min sans visage | Sociabilité +0,2 | par défaut |
| `interaction_longue` | visage présent plus de 3 min de suite | Sociabilité −0,2 | par défaut |
| `repos` | sommeil sur le chargeur | Calme +0,3 | par défaut |
| `retrouvailles` | premier visage après plus de 2 jours sans connexion ([`memoire.md`](memoire.md#vie--naissance-retrouvailles-nom)) | Envie de jouer +0,5, Sociabilité +0,3 | par défaut |

La sur-sollicitation doit **s'accumuler** : les événements qui la mesurent (`touche`, `souleve`, `retourne`) n'ont
donc pas de pénalité de répétition. Ceux qui récompensent ou encouragent en ont une, pour qu'une même réussite répétée
coup sur coup ne fasse pas exploser l'état.

## Influence sur les décisions

`brain.py` reste un superviseur pur : il reçoit les valeurs des états dans `Observation` (`mood: dict`) et ne les
modifie pas lui-même. Les événements sont appliqués par `RobotSession`.

1. **Les priorités physiques ne changent pas.** Chute, soulèvement, orientation, batterie et Arrêt passent avant tout et
   ne dépendent d'aucun état. Un état ne peut jamais bloquer un arrêt ni une réaction de sécurité.
2. **Poids des variantes.** Dans les choix pondérés existants, le poids de chaque variante est multiplié par
   `1 + 0,5 × état`, puis borné à [0,1 × poids, 2 × poids] :
   - devant un visage : `play` par l'envie de jouer, `greet` par la sociabilité, `track` inchangé ;
   - visage trop près : `annoyed` par `−calme`, `scared` inchangé, `wary` par `−confiance`.
3. **Délais.** `CUBE_PLAY_COOLDOWN` (90 s) est multiplié par `1 − 0,5 × envie de jouer`, borné à [45, 180] s ; le repos
   entre deux explorations est multiplié par `1 − 0,3 × confiance`, borné à [0,7, 1,5] fois sa valeur.
4. **Hésitation.** Quand la confiance est sous −0,3, une activité avec les roues décidée par le compagnon
   (`look_for_cube`, `play_cube`, `explore`) est précédée d'une réaction d'hésitation ; sous −0,6, elle est remplacée
   par
   cette réaction et reportée de 60 s.
5. **Calme.** Quand le calme est sous −0,5 : plus d'exploration ni de recherche de personne, les réactions au toucher
   prennent les variantes agacées, jusqu'à ce que le calme remonte au-dessus de −0,2.
6. **Contact.** Quand la sociabilité dépasse 0,5 : `MAX_ATTENTION` passe de 3 à 5 (en pratique 4 appels, l'intervalle
   de 35 s n'en laissant pas plus dans la fenêtre de 150 s) et la recherche de personne revient plus tôt
   (`FACE_LOST_DELAY` ×0,7).

Toutes ces valeurs sont des constantes de `brain.py`, réglables, et testées aux bornes.

## Explication et interface

- `brain.reason` cite la cause quand un état a pesé : « J'hésite (3 recherches ratées) », « Je me repose, on m'a
  beaucoup secoué ».
- L'espace Compagnon affiche les quatre états (barres de −1 à 1, libellés en français), selon `DESIGN.md` (clavier,
  mobile, thèmes).
- Chaque événement appliqué est consigné dans le journal avec son effet.

## Personnes

Cas B1, B2, B3 et B6 ; exigences INT-01 à INT-04, INT-06, ETH-05. Implémenté dans `brain.py` (décisions) et
`robot.py` (lectures de la mémoire, prises du visage), à valider sur le robot. `RobotSession` passe dans
`Observation` le nombre de visages en vue (`faces`), le nombre de personnes enregistrées (`known_people`) et les
personnes reconnues en vue (`people` : prénom, visites passées, dernier jeu fait ensemble), la mieux connue d'abord.
Toute la reconnaissance reste locale (OpenCV LBPH) ; chaque visage du champ est comparé, et la comparaison d'un visage
inconnu est jetée aussitôt.

- **Visite** : elle commence au premier visage et finit après 60 s sans visage (`VISIT_GAP`, comme la visite de la
  mémoire). Ce que le compagnon en sait (personnes saluées, confiance accordée à un inconnu) vit en mémoire vive et
  s'oublie avec elle, ou à l'arrêt du mode compagnon.
- **Visage connu** : chaque personne reconnue est saluée une fois par visite, en se tournant vers elle, la mieux connue
  d'abord. Variantes `greet` (« Coucou Léa ! ») et `play` (« Léa ! On joue ? », ou « On rejoue au Feu vert, Léa ? »
  quand une partie a été jouée avec elle), à poids égaux, `play` multiplié par l'envie de jouer comme ailleurs et par
  1,5 au-delà de 5 visites (`FAMILIAR_VISITS`), `greet` par la sociabilité. Calme sous −0,3 : salut tranquille sans
  invitation. Une invitation qui suit des retrouvailles reste prioritaire. Ensuite, les variantes habituelles, `play`
  multiplié par 1,3. Les retrouvailles, le premier visage et l'apprentissage du visage tiennent lieu de salut.
- **Visage inconnu** (seulement quand au moins une personne est enregistrée) : 1,5 s pour le reconnaître, puis un
  regard timide toutes les 15 s, sans se tourner, sans approche, sans jeu de cube ni exploration. Chaque regard compte
  comme une rencontre calme ; après `TAME_AFTER` = **3** rencontres calmes (une de plus si la confiance est sous −0,3,
  une de plus si le calme est sous −0,3), la rencontre suivante le salue et il le traite en ami jusqu'à la fin de la
  visite. Trop près : la réaction existante, `scared` ×1,5 et `annoyed` ×0,5, et une rencontre calme en moins. Pas
  d'appel après le départ d'un inconnu non apprivoisé. Une personne connue reconnue dans les 30 dernières secondes
  (`KNOWN_HOLD`) fait prendre un visage non reconnu pour elle.
- **Faire connaissance** : en mode compagnon, regard attentif pendant trois prises du visage espacées de 0,6 s, la tête
  bougeant de ±3° autour de son angle entre deux prises (pas près d'un bord, ni soulevé), puis joie et prénom. Hors mode
  compagnon, les trois prises sans mise en scène.
- **Plusieurs personnes** : la tête et le corps suivent le visage de la personne reconnue la mieux connue ; quand le
  compagnon choisit de regarder, il le dit (« Je regarde surtout Léa »). Regarder l'un puis l'autre reste à faire.
- **Neutre** : sans personne enregistrée ni reconnue, toutes ces règles sont inactives et les décisions sont celles
  d'avant (test).

## Tempérament

Les humeurs durent des minutes ; le **tempérament** dure des semaines. Il traduit la façon dont on s'occupe de Cozmo
(cas K4) et ne punit jamais.

| Trait | Nourri par | Effet (poids multiplié par `1 + 0,25 × trait`) |
|-------|-----------|-----------------------------------------------|
| Affectueux | tapes et félicitations, visages connus souvent vus | `greet`, rester près de la personne, cadeaux |
| Joueur | jeux joués et gagnés, invitations acceptées | `play`, caprices de jeu, délai de jeu |
| Curieux | nouveautés vues (objets, visages, lieux), découvertes | exploration, examen d'un cube, attention au mouvement |
| Prudent | soulèvements, secousses, retournements, sursauts | variantes méfiantes, recul devant une main, hésitation |

- Chaque trait est une **moyenne glissante sur 14 jours** des événements qui le nourrissent, normalisée dans [0, 1] et
  rapportée à la moyenne des quatre (un trait n'est fort que relativement aux autres).
- Les traits évoluent d'au plus 0,05 par jour : un changement de façon de faire se voit en une à deux semaines.
- Effet deux fois plus faible que les humeurs ; à traits égaux, aucun effet.
- L'interface montre les traits et ce qui les a nourris ; aucun libellé négatif.
- Les traits ne décroissent pas pendant une absence ni pendant le mode vacances.

## Persistance

Valeur et âge de chaque humeur, valeur de chaque trait et niveau de chaque besoin sont enregistrés dans la mémoire du
robot (table `etats`, voir [`memoire.md`](memoire.md)) à l'arrêt du compagnon, à la fermeture et toutes les 60 s. Au
démarrage, ils sont restaurés et le temps écoulé hors ligne (horloge murale) est ajouté à l'âge des humeurs, donc la
décroissance s'applique. Après plus de 24 h d'absence, les humeurs repartent de zéro et les besoins d'un niveau moyen ;
le tempérament ne change pas. En mode vacances, tout est figé jusqu'au retour.

## Tests hors robot

- États à zéro : mêmes décisions que le compagnon actuel sur les traces et tests existants.
- Trois `cube_perdu` de suite → hésitation avant la recherche suivante ; `jeu_gagne` → délai de jeu raccourci.
- Huit `touche`/`souleve` en 2 min → plus d'exploration, variantes agacées ; retour à la normale après décroissance.
- Bornes : aucun poids nul, aucun délai hors bornes, quelles que soient les valeurs.
- Persistance : restauration avec décroissance ; remise à zéro après 24 h ; fichier absent ou invalide → états à zéro.

## Points ouverts

- Toutes les valeurs numériques sont initiales et seront réglées par l'essai.
- Afficher une humeur simple (content, triste) dérivée des états ?
- Besoins : taux et signes perceptibles du modèle `besoins.py` à mesurer sur le robot (PERS-04).
- Tempérament : effet perçu à évaluer avec la personne après quelques semaines (étude
  [`personnage.md`](../faisabilite/personnage.md)).
