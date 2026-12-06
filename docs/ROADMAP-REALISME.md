# Feuille de route : un Cozmo plus réaliste

La variante courante privilégie Compagnon, Lui apprendre, Feu vert, Mémoire, Explorer et Studio. Les étapes ci-dessous décrivent des pistes de validation physique ; elles ne promettent pas des outils disponibles dans l’application. La découverte du corps reste autonome, pour la tête et le bras seulement, sous la protection commune.

## Idée directrice

*Raccordement regard et personnes du 28 novembre 2026 : D1/D2 passent par le sélecteur de regard et `ReactiveFace`
dans la session, avec priorité aux clips et au son, relais protégés et statut `regard`. B6 alterne les visages et
s’attarde sur les personnes familières sans changer les salutations. B7 offre un spectacle propre sans chenilles,
attend une réaction et le mémorise. B8 expose `called_by_name` pour la tâche navigateur ; C4 dépend du calme et des
tapes récentes. Les parties concurrentes et les changements de couleur du cube utilisé sont refusés ; la longueur
maximale de Suite de couleurs figure dans le statut. Tests synthétiques et scénario caméra simulateur ajoutés ;
latence visible, continuité sonore et seuils comportementaux restent à mesurer sur robot. D3 reste hors périmètre.
Voir le [contrat de session](specs/regard-personnes-session.md).*

*Corrections du raccordement : reconnaissance lente conservée pour les personnes, suivi demandé par le cerveau
arbitré avec les relais du regard, petites différences réservées aux yeux et repos caméra après les mouvements de
tête/bras. Les appels du nom se renouvellent, expirent et empêchent le rendormissement pendant l’attente ; les
couleurs d’un cadeau sont restaurées avant le démarrage d’un jeu. Régressions couvertes par les tests de session.*

*Complément cubes du 28 novembre 2026 : E1 découverte par type et par robot, E2 choix de couleur persistant avec
réaction joyeuse, E3 flux de reconnaissance et sursaut ; gestes supplémentaires fermés sans rapport externe de seuils validés.
F2 Cache-cache, F3 Réveille-moi et F4 Suite de couleurs reliés aux commandes et à la boucle de session : lumières,
réactions, entrées exclusives du cube de jeu, résultats mémorisés, humeurs et besoins, invitations selon le stade.
D4 reçoit les changements factuels du modèle du monde ; G3 invalide le repère après déplacement et recherche le
chargeur par regards et rotations protégées, sans accostage. Tests de session et scénarios
simulateur ajoutés. Revue de câblage : entrées filtrées par capacité et cube, priorité E4/secousse, flux brut de reconnaissance réservé à l’activité en cours, annulation silencieuse, couleurs restaurées, jeux partagés distingués des solos et relocalisation bornée
après les interactions ; mesures et validation sur robot encore nécessaires. Les seuils de secousse, d’absence et
d’incertitude restent provisoires ; la force physique de secousse n’est pas encore estimée. Détails et commandes dans
[`cubes-jeux-session.md`](specs/cubes-jeux-session.md).*

*Complément du 28 novembre 2026 : vie, besoins et expression reliés au compagnon. Migration SQLite 1/2 → 3 sur place ;
humeurs et besoins sauvegardés ensemble ; stades sans régression, premiers événements, anniversaires, rythme local,
absence et vacances persistantes ; jeux avancés autonomes verrouillés selon le stade, repos et tempérament influençant les choix.
Variantes sans répétition immédiate, modulation bornée des séquences propres, transitions du visage, anticipation
et résultat pour la recherche du cube et le retour au chargeur. Les champs `vie` et `besoins` et les méthodes de soins
sont prêts pour l’interface. Anniversaires manqués rattrapés à leur date, limite d’effacement persistée,
vacances terminées exclues de l’absence et animations bonjour/curieux conservées. Tests de session et test de reconnexion sur simulateur ajoutés ; validation physique
et interface encore à faire. Reprise de revue : sommeil nocturne sans boucle, retour de repos distinct et borné,
caprices consommés au choix effectif, fatigue cumulée sur une heure, jeux partagés terminés comptés une fois quel que soit
leur résultat (le jeu en solo satisfait le besoin de jeu sans accélérer la croissance), entretien limité à une demande douce, commandes
manuelles indépendantes du stade. Un besoin de jeu bas encourage le jeu sans bloquer l’exploration ; seul
un manque de repos limite l’activité. Soins sans mémoire ouverte refusés explicitement ; retrouvailles testées
séparément pour bébé et enfant. Compétences optionnelles pour la progression tant que leur acquisition n’est
pas reliée ; intentions annulées à l’arrêt, au retrait des roues ou à la déconnexion, bras modulé entre 32 et 48 mm.
Revues suivantes : jalons calculés depuis la mémoire persistante, rattrapage calendaire borné par l’effacement ;
calculs de vie hors du verrou du robot ; migration précédée d’un contrôle et d’une copie v1/v2, échec conservant
l’original ; sommeil nocturne aussi batterie pleine ; priorité des réactions fixes et silence des replis conservés.
La déconnexion sauvegarde humeurs et besoins avant de suspendre les écritures de vie.*

Un personnage réaliste **remarque**, **se souvient**, **apprend** et **réagit selon son histoire**. Ses réactions
dépendent d'états qui durent et de ce dont il se souvient, pas seulement de délais de répétition : après plusieurs
échecs, Cozmo hésite ; après une réussite, il recommence volontiers ; après trop de sollicitations, il se calme.
Chaque comportement suit *stimulus → mise à jour des états → choix d'une action → délai avant de pouvoir se
redéclencher*, et les yeux portent l'expression.

Le travail se fait dans Cozmonaute ; ce qui devient stable est ensuite extrait vers PyCozmo.

## Premier objectif : une petite boucle complète

Cozmo **observe** une manipulation, **réagit selon son état**, la **mémorise** et **adapte une interaction
ultérieure**, y compris après un redémarrage. Exemple : un cube est déplacé hors de sa vue ; Cozmo s'en aperçoit, le
cherche, s'en souvient, et la fois suivante il ne réagit plus de la même façon. Cette boucle teste directement
l'impression de continuité, avant les compétences de manipulation les plus incertaines.
Spécification : [`boucle-continuite.md`](specs/boucle-continuite.md).

## Cas d'utilisation

Ce que la personne vit avec Cozmo, cas par cas, est décrit dans [`use_cases/`](use_cases/README.md) : 69 cas en
quatorze thèmes, avec ce qui existe déjà, ce qui reste à faire et l'étape concernée. Ils sont couverts par 153
[exigences](exigences/README.md) vérifiables, dont la faisabilité est étudiée dans [`faisabilite/`](faisabilite/README.md)
(bilan dans la [traçabilité](exigences/tracabilite.md) : aucune exigence non faisable, 16 sous condition, 34 à
mesurer).

| Thème | Exemples |
|-------|----------|
| Naissance et vie quotidienne | premier éveil comme une naissance ; réveil de tous les jours ; retrouvailles après une absence |
| Personnes | visage connu : curieux et enjoué ; visage inconnu : méfiant et timide, puis apprivoisé ; faire connaissance |
| Mains et toucher | main tendue : peur ou curiosité ; taper dans la main avec son bras ; gestes stop, viens, tourne |
| Regard et attention | les yeux suivent un doigt à l'écran ; la tête puis le corps suivent ; suivre un objet en roulant |
| Cubes | découvrir un cube ; s'y connecter et choisir sa couleur ; sursauter quand on le tapote ou le secoue |
| Jeux | cache-cache du cube ; réveille-moi en secouant le cube ; suite de couleurs |
| Espace | explorer sans tomber ; se retrouver après avoir été déplacé |
| Apprentissage et progrès | découvrir son corps ; apprendre une couleur ; voir ses progrès |
| Mémoire et assistant | se souvenir de ce qu'on a fait ensemble ; interroger sa mémoire ; faire oublier, faire renaître |
| Sécurité visible | Arrêt, bord de table, batterie |
| Expression | vivant dès la première connexion ; jamais deux fois la même chose ; expression selon l'humeur et l'âge ; voix sans mots ; transitions sans à-coups ; créer ses animations et sons |
| Langue des signes | comprendre quelques signes de LSF ; lui apprendre un signe et son signe nominal ; il remarque qu'on lui signe ; épeler (exploratoire) |
| Soins et besoins | se reposer, jouer, être entretenu ; caprices ; le féliciter ; un tempérament qui se façonne ; absence sans culpabilité ; vacances |
| Le temps qui passe | âge et stades ; apprendre à parler ; rythme de la journée ; anniversaires ; jeux débloqués ; journal de vie |

## Décisions prises

1. **Gestes de la main et signes** : par la caméra de Cozmo (pas de webcam). Petit vocabulaire de gestes, et quelques
   signes isolés de la LSF, appris avec la personne qui signe et choisis avec des personnes sourdes ; jamais présenté
   comme une traduction de la LSF.
2. **Mémoire** : locale. Un assistant LLM peut la **consulter** (lecture seule via MCP) ; Cozmonaute reste seul à
   écrire, et ce qu'il a observé reste distinct de ce qu'il déduit ou de ce qu'un assistant interprète.
3. **États du personnage** : quelques états qui durent et s'expliquent, introduits tôt, avec la mémoire.
4. **Apprendre ses outils** (roues, tête, bras, cubes) comme un enfant : essais sûrs, observation des effets, progrès
   mesuré contre une règle fixe.
5. **Apprentissage par observation** : observer le monde d'abord ; imitation limitée à reproduire un *objectif* (état
   final), pas un geste.
6. **Couleurs** : la perception reste complète ; ce qui progresse, c'est le vocabulaire de couleurs que Cozmo apprend à
   utiliser. Restreindre volontairement la vue (gris d'abord) n'est qu'une expérience optionnelle, comparée à une
   perception en couleur dès le départ.
7. **Une seule protection pour tous les mouvements** : pilotage, compagnon, séquences, animations et apprentissage
   passent par les mêmes contrôles, avec priorité à l'arrêt.
8. **Seuils fixés d'avance** : chaque évaluation a son protocole et ses seuils de poursuite ou d'abandon, écrits avant
   les essais.
9. **Périmètre** : Cozmonaute d'abord, généralisation vers PyCozmo ensuite.
10. **Principes du personnage** : pas de mort ni de perte, pas de culpabilité ni de notifications, pas de réprimande,
    tout réversible, honnête, local (voir [`use_cases/README.md`](use_cases/README.md#principes) et les exigences ETH).

## Ce qui existe déjà

Vérifié dans le code au 24 novembre 2026 :

- **Compagnon** (`cozmonaute/brain.py`) : superviseur pur, avec délais de répétition et variantes (devant un visage :
  saluer, suivre des yeux ou inviter à jouer, jamais deux fois de suite le même). Il n'a pas d'état durable : tout est
  remis à zéro à chaque démarrage du mode compagnon.
- **Perception** (`cozmonaute/perception.py`) : une observation de marqueur garde une position au sol (x, y) dans le
  repère d'odométrie et des orientations, sans hauteur. Un seul cube est suivi (`cube_seen`), oublié quand il bouge ;
  la caméra surveille les cubes toutes les 1,5 s.
- **Signaux radio des cubes** : `ObjectTapped` et `ObjectMoved` sont utilisés. `ObjectStoppedMoving`,
  `ObjectUpAxisChanged` et `ObjectAccel` existent dans le protocole de PyCozmo mais ne sont pas utilisés ; ce que le
  robot envoie réellement, et à quel rythme, n'est pas mesuré.
- **Données locales** : journal d'événements borné en mémoire vive (40 entrées), visages enregistrés localement
  (`~/.local/share/cozmo-console/faces`), progression des jeux (`progress.json`).
- **Mouvements** : les animations sont jouées sans mouvement de roues (`motion=False` par défaut) ; chaque commande de
  roues a un bail de 0,6 s renouvelé par la boucle qui conduit.
- **PyCozmo** fournit `pycozmo.emotions` (émotions, décroissance, pénalité de répétition), `pycozmo.needs`,
  `pycozmo.edges` et la sélection de comportements ; Cozmonaute n'utilise pas encore les émotions ni les besoins.

## Chantiers

- **États du personnage** : quatre états (confiance, envie de jouer, sociabilité, calme) qui modulent les choix
  existants, persistants et visibles. [`etats-personnage.md`](specs/etats-personnage.md)
- **Modèle du monde** : distinguer position observée, dernière position connue et hypothèse ; invalider ce qui doit
  l'être quand le robot est soulevé ou que son repère change. [`modele-monde.md`](specs/modele-monde.md)
- **Mémoire** : SQLite local ; chaque fait garde sa source, sa date, sa confiance et sa nature (observation,
  déduction, interprétation) ; articulation avec le journal, les visages et la progression ; effacement de portée
  définie ; lecture par MCP. [`memoire.md`](specs/memoire.md)
- **Protection commune** : un seul contrôle pour toute action qui bouge le robot, avec arrêt prioritaire et
  interruption sur observations périmées. [`protection-mouvements.md`](specs/protection-mouvements.md)
- **Cubes** : secoué, retourné, lâché, et peut-être soulevé, si la validation physique montre que ces situations se
  distinguent. Piles : seulement après une position 3D des cubes validée, avec des contre-exemples.
- **Gestes** : 5 à 8 gestes statiques (dont la main tendue), enrôlement personnalisé, seuil de rejet. Spécification
  après l'étape 0.
- **Langue des signes** : 10 à 20 signes isolés de LSF appris avec la personne, signes adressés à Cozmo seulement,
  cadrage de la personne ; lettres de l'alphabet en exploratoire ; avec points des mains locaux via OpenCV DNN ; corps et lèvres restent à faire
  (voir [`faisabilite/langue-des-signes.md`](faisabilite/langue-des-signes.md) et
  [`faisabilite/mediapipe.md`](faisabilite/mediapipe.md)).
- **Animations et sons propres** : un moteur d'expression (format, courbes, visage par points clés, couches,
  variation, voix sans mots) dans PyCozmo, une bibliothèque de réactions propres dans Cozmonaute, pour ne plus dépendre
  des ressources de l'application ; en parallèle des étapes 1 à 4 (voir [`specs/animations-sons.md`](specs/animations-sons.md)).
- **Regard** : les yeux du visage procédural suivent un objet ou un doigt dans l'image, puis la tête et le corps
  prennent le relais ; demande une détection à chaque image et une latence mesurée.
- **Premier éveil** : une naissance jouée une fois par robot, sans roues, suivie de la découverte de son corps ; demande
  une mémoire rangée par robot.
- **Couleurs** : apprentissage progressif d'un vocabulaire (une couleur reconnue, puis retrouvée dans d'autres
  situations).
- **Découvrir son corps** : petits essais autonomes de tête et de bras, protégés et sous budget ; validation physique à poursuivre.

## Étapes

| # | Étape | Sortie vérifiable |
|---|-------|-------------------|
| 0 | Mesures : visages, main tendue et gestes sur la caméra du robot ; validation externe des signaux du cube ; latences, fréquences et débits ; charge de calcul ; précision des poses | rapport de mesures ; seuils des étapes 1 à 6 confirmés ; go/no-go gestes ; liste des signaux de cube utilisables ; coefficients d'incertitude |
| 1 | Boucle complète v1 : états du personnage, mémoire minimale, modèle du monde des cubes | après redémarrage, une expérience passée modifie une décision du compagnon (scénarios de `boucle-continuite.md`) |
| 2 | Modèle du monde v1 | « Je l'ai vu ici il y a 2 min ; il a bougé depuis ; je dois le chercher » : aucune position affirmée qui n'a pas été vue ; invalidation au soulèvement et au changement de repère |
| 3 | Mémoire v1 + outils MCP de lecture | l'assistant retrouve un événement avec sa source, sa date et sa confiance ; effacement vérifié dans sa portée ; une interprétation n'est jamais relue comme une observation |
| 4 | Réactions vivantes : signaux du cube validés à l'étape 0, visages connus et inconnus, regard qui suit (après le mode « visage réactif » de PyCozmo), premier éveil, stades, parole, besoins, caprices, tempérament, nouveaux jeux ; suivre en roulant après la protection commune | chaque signal retenu déclenche sa réaction, déclenchements intempestifs sous le seuil ; les yeux suivent un doigt avec un retard mesuré sous 250 ms |
| 5 | Piles : position 3D des cubes, puis relation « sur » | pile de 2 détectée ; contre-exemples (alignés dans l'image mais éloignés, cube tenu au-dessus d'un autre) rejetés aux seuils fixés |
| 6 | Gestes statiques personnalisés ; vocabulaire de couleurs ; quelques signes de LSF (co-conçus avec des personnes sourdes) | évaluation sur une autre séance que l'enrôlement, avec gestes inconnus, mouvements de main ordinaires et plusieurs éclairages ; signes reconnus et rejetés aux seuils, au plus 1 réaction à tort par 10 min de conversation entre personnes |
| 9 | Mémoire épisodique riche, réflexion de l'assistant (marquée comme interprétation) ; extraction vers PyCozmo | modules stables déplacés avec leurs tests |

Aucune étape n'est sans risque : dès que les roues bougent, la protection commune s'applique. Les étapes 1 à 4
ajoutent peu ou pas de mouvement nouveau ; les étapes 7 et 8 sont les plus risquées (précision de pose, chute de
cubes).

## Couleurs

La caméra sait envoyer de la couleur (320×240, environ 15 images par seconde, chrominance à demi-résolution
horizontale). La perception utilise toute l'information disponible ; ce qui se développe, c'est ce que Cozmo sait en
faire : reconnaître une couleur (marqueurs de cube, objet montré), puis la retrouver dans d'autres situations
(éclairage, distance, autre objet). L'état d'apprentissage est conservé en mémoire.

Une vision restreinte par stades (gris, puis une couleur, puis couleur complète) peut rester une **expérience**, à
condition de la comparer à une perception en couleur dès le départ : coût CPU et bande passante, effet sur les
marqueurs et sur les gestes, et effet sur l'impression laissée par le personnage.

## Ce que l'on ne sait pas

Dans les limites de ce qui a été cherché pour ce projet :

- Les scores de reconnaissance de gestes trouvés sont mesurés sur des personnes déjà vues à l'entraînement ; nous
  n'avons pas de chiffre pour une personne nouvelle, ni pour une caméra de 320×240. D'où l'étape 0.
- Nous n'avons pas trouvé de loi applicable pour faire décroître la confiance dans la position d'un objet non revu :
  le modèle du monde s'appuie donc d'abord sur des événements (mouvement signalé, absence constatée), et les durées
  seront réglées par la mesure.
- Les travaux d'imitation consultés utilisent des bras (PR2, Sawyer) avec un apprentissage préalable ; rien n'indique
  qu'ils se transposent à un robot de cette classe. L'imitation se limite à un objectif.
- Rien ne garantit la convergence d'un apprentissage avec 15 images par seconde et une odométrie qui dérive : les
  compétences restent étroites et comparées à une règle fixe.
- Le débit et la fiabilité des signaux du cube (mouvement, arrêt, axe, accéléromètre) ne sont pas mesurés, ni la
  possibilité de distinguer un cube soulevé d'un cube glissé.
- Une réaction visuelle en moins de 300 ms suppose de changer la surveillance des cubes par la caméra (1,5 s
  aujourd'hui) ; une réaction à un signal radio peut suivre une autre voie.
- Les yeux s'affichent aujourd'hui avec environ 0,23 s de retard, parce que PyCozmo garde 7 images d'avance pour que
  le son reste fluide ; un regard qui suit un doigt demande un mode « visage réactif » (voir
  [`faisabilite/latences.md`](faisabilite/latences.md)).
- Les études qui montrent que la mémoire renforce la relation portent surtout sur des enfants ou sont des préprints
  qualitatifs.

## Références

Pistes de conception ; elles ne valident pas leur transfert sur Cozmo.

- [Mémoire, de l'humain à l'IA (revue)](https://arxiv.org/html/2504.15965)
- [AI Meets Brain, mémoire des agents](https://arxiv.org/html/2512.23343v1)
- [Mémoire des agents fondation (revue)](https://arxiv.org/pdf/2602.06052)
- [Generative Agents](https://arxiv.org/abs/2304.03442) : agents dans un monde simulé ; inspiration pour la mémoire et
  la
  réflexion.
- [Motivation intrinsèque (Oudeyer et al.)](https://adapt.informatik.hu-berlin.de/pub/papers/ims.pdf)
- [Goal babbling](https://arxiv.org/html/1301.4862)
- [Apprendre en regardant (revue)](https://arxiv.org/html/2402.07127v3)
- [Imitation en un essai](https://arxiv.org/abs/1802.01557) : bras PR2 et Sawyer, avec apprentissage préalable.
- [Suivi de la main MediaPipe](https://research.google/blog/on-device-real-time-hand-tracking-with-mediapipe/)
- [Filtre de permanence des objets](https://arxiv.org/abs/2403.08231)

Suivi de vérification vague 3 : avis du monde limités aux changements récents en période éveillée, délai propre
aux avis et relocalisation bornée sans bloquer la vie au repos. Jalon premier cube unique, repli sur seuils
provisoires si le fichier est invalide et assertions mémoire/humeur ajoutées aux scénarios des trois jeux.
