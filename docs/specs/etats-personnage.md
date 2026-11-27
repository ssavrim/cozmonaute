# États du personnage

*Spécification, non implémentée. Étape 1 de la [feuille de route](../ROADMAP-REALISME.md). Liée à
[`memoire.md`](memoire.md) (persistance) et [`boucle-continuite.md`](boucle-continuite.md) (première démonstration).*

## But

Que les réactions du compagnon dépendent de son histoire récente, de façon explicable :

- après plusieurs échecs, Cozmo **hésite** ;
- après une réussite, il **recommence volontiers** ;
- après trop de sollicitations, il **se calme** (il refuse, il s'éloigne moins, il s'agace) ;
- après une longue absence de visage, il **recherche le contact**.

Avec tous les états à zéro, le compagnon se comporte exactement comme aujourd'hui.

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
- Besoins (`pycozmo.needs` : repos, jeu, entretien) : après la v1, voir l'exigence PERS-04.
- Tempérament : effet perçu à évaluer avec la personne après quelques semaines (étude
  [`personnage.md`](../faisabilite/personnage.md)).
