# Latences

*Étude de faisabilité. Combien de temps entre un événement (une tape sur un cube, un doigt qui bouge) et la réaction
visible de Cozmo ? Les objectifs sont dans [`protocoles-evaluation.md`](../specs/protocoles-evaluation.md#latence).*

## Chaîne de la voie caméra

| Maillon | Durée | Statut |
|---------|-------|--------|
| Intervalle entre images (≈ 15 images/s) | 0 à 67 ms (attente de l'image suivante) | public |
| Exposition, compression JPEG, envoi Wi-Fi par morceaux | inconnu ; les morceaux d'image n'ont pas d'horodatage utilisable sur ce firmware | à mesurer |
| Traitement sur le PC (détection de visage, de main, suivi) | quelques ms à 20 ms par image selon le modèle | à mesurer ([`vision.md`](vision.md)) |
| Décision et commande | < 5 ms | hypothèse |
| **Affichage d’un nouveau visage, voie normale** | **≈ 230 ms** d’avance nominale : les images du visage partent dans le même flux que le son, que PyCozmo garde 7 images (à 30 images/s) en avance sur le robot ; la gigue et `LEAD_SLACK = 3` peuvent augmenter ce délai | **vérifié dans le code** (`anim_controller.LEAD_FRAMES = 7`), délai visible à mesurer |
| **Regard via `ReactiveFace`, au repos** | Dernière commande retenue au prochain tick, nouvelles images limitées à 15/s ; cible de 2 images d’avance, après vidange de l’avance précédente | implémenté sans modifier PyCozmo ; **provisoire, non mesuré sur robot** |
| Mouvement de tête ou de roues | commande directe, hors du flux d'animation | vérifié dans le code |

**Conclusion** : une réaction **par le mouvement** (tête, corps) peut viser 150 à 300 ms ; une réaction **par les yeux**
subit aujourd'hui près d'un quart de seconde de plus. Pour le regard qui suit un doigt (D1), c'est rédhibitoire tel quel.

## Ce qui peut réduire le retard des yeux

1. **Adaptateur `ReactiveFace`** : sans son ni clip, viser 2 images d’avance au lieu de 7. La sélection du regard
   se fait au tick du contrôleur, sans empiler les anciennes positions. Avant un média, remplir de silence
   l’avance normale, puis laisser PyCozmo consommer sa file intacte. Le démarrage du son peut être retardé ;
   l’adaptateur ne l’annule jamais. Le seuil de 2 images reste provisoire, à mesurer sur robot.
2. **Anticipation** : prédire la position de la cible 0,3 à 0,5 s plus loin (vitesse constante). Efficace pour un
   mouvement régulier, faux à chaque changement de direction.
3. **Laisser la tête mener** : pour un mouvement rapide, la tête (commande directe) suit et les yeux complètent.

Verdict pour D1 : **C** — faisable si le mode visage réactif (1) tient ses promesses ; sinon, regard qui suit les
mouvements lents seulement (2 et 3).

## Chemin implémenté sans modification de PyCozmo

La lecture de `client.py` et `anim_controller.py` distingue trois possibilités :

- `Client.display_image()` encode l’image puis appelle `AnimationController.display_image()`, qui l’ajoute à
  `queue.image_queue`. Ce n’est pas un affichage immédiat. En plein clip, ajouter une image seule peut aussi
  désaligner les emplacements image/son/commandes ; l’adaptateur ne le fait pas.
- `Client.play_anim_ppclip()` commence par `cancel_anim()`, vide les trois files et envoie `EndAnimation`.
  Ce chemin convient aux séquences de `robot.py`, mais interromprait un son pour chaque regard.
- `conn.send(DisplayImage(...))` contournerait les compteurs et l’ordonnancement du contrôleur. Aucun chemin
  documenté dans ce code ne garantit que ce paquet passe devant les trames déjà reçues par le robot. Ce n’est
  donc pas une voie d’affichage immédiat exploitable en parallèle du flux audio.

`cozmonaute/visage_reactif.py` utilise des points de passage **sur l’instance** du contrôleur actuel :

1. `queue.get` choisit le dernier regard au moment où PyCozmo demande sa prochaine trame. Les paramètres sont
   rendus par `sequences.procedural_image()` (visage procédural, lignes paires en 128 × 32), encodés par
   `ImageEncoder` puis retournés comme `DisplayImage`. Il n’y a jamais de regard dans les trois files de médias.
   Un seul paramétrage reste en attente ; une requête plus récente remplace l’ancienne. Un instantané du dernier
   regard rendu est répété dans le flux 30 Hz ; les **nouveaux** rendus sont limités à la fréquence caméra (15 Hz).
   La sélection se fait sous les verrous, puis le rendu et l’encodage se font hors des verrous de l’adaptateur et
   de la file. `set_gaze()` copie ses paramètres sous un verrou court ; il ne rend ni ne transmet d’image.
   Après rendu, les verrous sont repris pour vérifier à nouveau la priorité des médias, l’absence d’effacement,
   de remplacement et d’expiration. Un média arrivé pendant le rendu garde la priorité ; la commande reste en
   attente si elle est encore actuelle. Le rendu reste synchrone sur le fil du contrôleur : sa durée peut retarder
   ce tick, y compris le premier paquet d’un son arrivé entre-temps. Ce coût reste à mesurer sur le PC cible ;
   libérer les verrous ne garantit pas à lui seul une durée de tick bornée.
2. `frame_sleeps` vise `IDLE_LEAD_FRAMES = 2`, `IDLE_LEAD_SLACK = 0` uniquement lorsque le regard possède l’écran.
   Les constantes normales de PyCozmo ne changent pas. Une avance de 7 déjà présente se résorbe en attendant
   deux périodes entre certaines trames : aucun vidage du tampon du robot, donc aucun saut artificiel de son.
3. Dès qu’un média est en file, l’ordonnancement normal reprend. Si l’avance a été réduite, `queue.get` retourne
   provisoirement des trames vides (silence et dernière image), **sans retirer aucun emplacement de média**,
   jusqu’à atteindre `LEAD_FRAMES`. Ce remplissage précède même le `StartAnimation` d’un clip avec son ; le
   contrôleur conserve ensuite son rythme normal pendant le clip. Le budget d’octets et les protections audio
   de PyCozmo restent appliqués. Aucun `EndAnimation`, annulation ou commande moteur n’est ajouté par l’adaptateur.
4. Le regard attend aussi les clips silencieux, une image explicite, la désactivation du visage procédural et
   la lecture des dernières trames audio **déjà envoyées** (compteur de `AnimationState`). L’état `playing_audio`
   seul ne suffit pas : il devient faux avant la fin audible du tampon. Sans retour de compteur, l’adaptateur
   garde la cadence normale ; après un son observé, il attend un retour confirmant sa lecture.
   Sans observation fraîche depuis `GAZE_STALE_SECONDS = 0.5` seconde (**provisoire**), le regard actif et celui
   en attente expirent, et le fond reprend. `clear()` et l’annulation de file conservent une barrière d’horodatage
   qui rejette les résultats caméra antérieurs ou simultanés, et invalident aussi les rendus en cours. Le
   raccordement doit conserver la date de l’observation pour les traitements asynchrones.
5. `_send_frame_packet` observe l’envoi effectif au chemin de connexion de PyCozmo et garde au plus 300 mesures
   des premiers envois (`FaceLatencySample`). Les répétitions de la même image ne créent pas de mesures.

Au repos stabilisé, la contribution théorique de l’adaptateur est une attente de sélection de 0 à 67 ms et
environ 2 à 3 périodes de tampon (67 à 100 ms), plus le rendu, le transport et le robot. Ce calcul **n’est pas
une mesure de REG-04**. Au premier regard ou à la sortie d’un son, le tampon peut encore contenir l’avance normale.
Les images déjà parties ne sont pas remplaçables ; seules les commandes locales non sélectionnées le sont.
Le remplissage avant un son ajoute nominalement jusqu’à 5 périodes (environ 167 ms) d’attente avant sa lecture,
hors attente d’espace dans le tampon et transport. La continuité audible doit être vérifiée selon le
[protocole de validation](regard.md#validation-du-chemin-réactif-sur-robot).

Le code ne branche pas encore l’adaptateur dans `robot.py` : cette intégration appartient au raccordement du
regard. Les tests utilisent le vrai `AnimationController` avec un faux client sans socket ; ils ne prouvent
ni la latence physique ni l’absence de trous imputables au Wi-Fi ou au firmware.

## Proposition minimale d’API PyCozmo

Un mode plus court est donc possible avec le code actuel, mais demande quatre interceptions de méthodes sur
une instance et l’accès à des états internes. Pour en faire une API maintenable, sans modifier le protocole :

1. Ajouter à `AnimationController` un emplacement `latest_face` protégé par le verrou de la file et une méthode
   `set_reactive_face(DisplayImage | None)`. Une nouvelle valeur remplace la précédente ; aucune insertion dans
   `image_queue`. `cancel_anim()` doit effacer cet emplacement.
2. Dans `_run_frame()`, choisir cet emplacement après vérification de l’absence de média/clip/image explicite,
   avant `_get_face_image()`. Conserver une trame audio/silence et une image par période, ainsi que les compteurs
   existants ; notifier l’instant d’envoi avec un identifiant local de commande.
3. Dans `frame_sleeps()`, choisir une avance et une marge d’instance : 2/0 pour ce mode inactif, valeurs actuelles
   7/3 pour les médias. Avant de retirer le premier emplacement d’un média, remplir de silence jusqu’à 7, **avant
   `StartAnimation`** ; ne pas compter sur une remontée après ce paquet, puisque `streaming_animation` interdit
   alors les envois en rafale. Conserver le contrôle `BUFFER_BYTES` et l’attente de la fin audio réelle.
4. Rendre atomiques la décision de remplissage, le choix de trame et l’ajout d’un média sous le verrou de file ;
   ajouter les tests équivalents de priorité audio, remplacement et reprise. Exposer une méthode de désactivation
   qui restitue le visage procédural sans annuler les médias.

Cette proposition retire les interceptions de l’adaptateur ; elle ne promet pas de remplacer une image déjà
dans le tampon du robot. Un affichage encore plus immédiat nécessiterait une commande de firmware permettant
de remplacer uniquement les images en tampon tout en gardant le son ; cette capacité n’est pas établie ici.

## Voie radio (cube)

Les événements « tapé » et « bougé » sont calculés par le robot à partir de l'accéléromètre du cube et arrivent par
radio puis Wi-Fi. Pas de mesure publique de leur délai. La réaction (lumière, son, tête) part en commande directe, sauf
une animation qui passe par le flux (son compris) : une réaction par animation subit aussi l'avance de 7 images.

Verdict pour la voie radio ≤ 300 ms : **M** — à mesurer (étape 0), et réactions immédiates par lumières, tête ou son
court plutôt que par animation.

## Voie toucher

La tape est détectée sur les mesures de l'accéléromètre contenues dans chaque état du robot (détection vérifiée sur
un robot ; fréquence des états à mesurer). Même remarque sur les animations.
Verdict : **M**.

## Sources

- Code de PyCozmo (`anim_controller.py`, `LEAD_FRAMES`) au 26 novembre 2026. Sur un robot, ce jour-là, des phrases
  perdaient leur milieu avec 14 images d'avance et restaient entières avec 7, 4 et 2 ; un essai antérieur entendait
  un son haché avec 3 ou 8.
- PyCozmo, [Cozmo Functions](https://pycozmo.readthedocs.io/en/latest/external/functions.html) (caméra ≈ 15 images/s).
