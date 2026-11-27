# Protocoles d'évaluation

*Spécification des essais de la [feuille de route](../ROADMAP-REALISME.md). Les seuils ci-dessous sont des
propositions : ils sont relus, puis figés **avant** les essais. Un seuil changé après avoir vu les résultats fait un
nouveau protocole, avec une nouvelle série d'essais.*

*État au 27 novembre 2026 : le banc des cubes est prêt dans l’interface (vue Cubes, mode avancé) avec son analyse
hors ligne (`python -m cozmonaute.banc_analyse`) ; aucun essai sur robot n’a encore eu lieu ; les seuils du classifieur
proposé ci-dessous restent à relire, à régler sur une séance de réglage, puis à figer. Les autres protocoles n’ont pas
encore d’outil.*

## Règles communes

- Chaque essai est consigné (date, personne, éclairage, version du code, résultat) dans un rapport séparé, sous
  `docs/mesures/` ; les traces brutes restent locales.
- On distingue toujours « testé hors ligne » (traces rejouées, robot simulé) et « vérifié sur robot ».
- Un critère porte sur des essais **nouveaux** : ni ceux qui ont servi à régler, ni ceux de l'enrôlement.
- Chaque protocole dit ce qui se passe en cas d'échec : poursuite, nouveau réglage (une fois), ou abandon du chantier.

## Latence

Le délai se mesure entre deux horodatages du PC, par voie :

| Voie | Départ | Arrivée |
|------|--------|---------|
| Radio (cube) | réception de `ObjectTapped` ou `ObjectMoved` | envoi de la première commande de la réaction (lumière, animation) |
| Toucher | détection du toucher par `RobotSession` | envoi de la première commande de la réaction |
| Caméra | date de l'image où l'objet ou le visage est détecté | envoi de la première commande de la réaction |

Le délai jusqu'au mouvement visible du robot (Wi-Fi + robot) est mesuré une fois à part, par vidéo à 60 images par
seconde, pour savoir ce qu'il ajoute.

| Voie | Objectif proposé | Mesure |
|------|------------------|--------|
| Radio | ≤ 300 ms au 95e centile | 50 essais |
| Toucher | ≤ 300 ms au 95e centile | 50 essais |
| Caméra | pas d'objectif en v1 : la surveillance des cubes tourne toutes les 1,5 s ; mesurer et décider s'il faut la changer | 50 essais |

## Banc des cubes (étape 0)

**Questions** : quels messages le robot envoie (`ObjectMoved`, `ObjectStoppedMoving`, `ObjectUpAxisChanged`,
`ObjectAccel`), à quel rythme, et quelles situations ils permettent de distinguer.

**Situations** (2 personnes × 20 essais chacune) : tapé, secoué, retourné sur une autre face, glissé sur la table sans
le lever, soulevé de 5 cm puis reposé sur la même face, lâché de 2 cm, plus 10 minutes de manipulation ordinaire autour
du robot sans geste particulier.

**Mesures** : débit de chaque message ; matrice de confusion du classifieur proposé ; déclenchements intempestifs
pendant la manipulation ordinaire.

**Critère d'utilisation** d'une situation : rappel ≥ 0,9, précision ≥ 0,9, au plus 1 déclenchement intempestif par
10 minutes. « Soulevé » n'est gardé que s'il se distingue de « glissé » à ces seuils ; sinon il est abandonné (et non
remplacé par une détection approximative).

**Outil** : le banc de la vue Cubes (mode avancé) enregistre, essai par essai, tous les messages radio des cubes
(`ObjectMoved`, `ObjectStoppedMoving`, `ObjectUpAxisChanged`, `ObjectAccel`, `ObjectTapped`, `ObjectTapFiltered`,
`ObjectConnectionState`) avec tous leurs champs, l’horodatage du robot et l’heure monotone du PC à la distribution par
PyCozmo. L’accéléromètre brut n’arrive qu’après `StreamObjectAccel`, que le banc envoie au début de l’essai et annule à
la fin. Un essai commence et finit cube immobile (une seconde avant et après le geste) ; on fait aussi quelques essais
« immobile » de référence. `python -m cozmonaute.banc_analyse` lit la séance exportée et donne les mesures et le
critère ci-dessus.

**Déroulement** : une séance de réglage (une personne, 10 essais par situation) sert à régler les seuils ci-dessous ;
ils sont alors figés dans un fichier JSON daté, versionné avec ce document. La séance de test (2 personnes × 20 essais,
10 minutes de manipulation ordinaire, un autre jour) est analysée avec ce fichier (`--parametres`), sans retouche.

**Classifieur proposé**, en deux variantes comparées sur les mêmes essais :

- *événements* : seulement ce que calcule le robot. Tapé : un `ObjectTapped` ; retourné : un `ObjectUpAxisChanged`
  vers une autre face que la dernière connue (celle du premier `ObjectMoved`, `axis_of_accel`, puis la dernière
  annoncée). Les autres
  situations ne sont pas reconnues.
- *accéléromètre* : le flux brut, en multiples de la gravité (norme médiane de la séance, qui donne aussi l’unité). Un
  échantillon est au repos si sa norme est à moins de 0,08 g de 1 g et que sa direction a bougé de moins de 4° ; un
  repos dure au moins 5 échantillons. Chaque mouvement entre deux repos reçoit au plus une situation, dans cet ordre :
  lâché (norme sous 0,4 g puis au-dessus de 1,8 g dans les 0,25 s), retourné (direction de la gravité changée de plus de
  60° entre le repos d’avant et celui d’après), secoué (sur 0,5 s, accélération dynamique efficace ≥ 0,5 g et au moins
  4 changements de sens au-delà de ±0,2 g sur son axe principal), puis soulevé ou glissé (pic vertical de
  l’accélération dynamique au moins 1,5 fois le pic horizontal, sinon glissé ; rien sous 0,15 g). Tapé vient de
  `ObjectTapped`, sauf pendant un mouvement reconnu plus fort. Deux tapes ou deux changements de face à moins d’une
  seconde comptent pour un.
- Un essai reçoit la situation la plus spécifique détectée (lâché, retourné, secoué, tapé, soulevé, glissé), sinon
  « indéterminé » s’il a bougé, sinon « immobile ». Pendant la manipulation ordinaire, chaque détection est un
  déclenchement intempestif.

**Mesures complémentaires** : débit moyen de chaque message par geste, intervalle médian et 95e centile entre deux
mesures de l’accéléromètre (attendu : 30 ms), pas de l’horodatage du robot, pic d’accélération, délai entre « bougé »
et « arrêté ».

**En cas d’échec** : une situation non retenue n’a pas de réaction propre (le cube reste « manipulé », comme
aujourd’hui). Un seul nouveau réglage est permis, suivi d’une nouvelle séance de test ; la variante *événements*
suffit si elle passe le critère. Résultat « non conclu » (moins de 2 personnes ayant chacune réalisé au moins
20 essais utilisables par situation, ou moins de 10 minutes de manipulation) : compléter la séance de test, sans
régler. Le rapport détaille le nombre d’essais par personne et par situation ; les essais écartés ou interrompus ne
complètent pas ce minimum.

## Gestes de la main (étapes 0 et 6)

- **Enrôlement** : séance A, la personne fait chaque geste.
- **Test** : séance B, un autre jour, 3 éclairages (jour, lampe, pénombre), distances de 30 et 60 cm.
- **Contenu** : 20 essais par geste connu ; 40 gestes non enrôlés ; 10 minutes de mouvements de main ordinaires (parler,
  boire, montrer) ; 5 minutes sans main.
- **Mesures** : reconnaissance par geste, rejet des gestes inconnus, déclenchements intempestifs par minute, comparés en
  gris et en couleur.
- **Étape 0 (faisabilité)** : go si, sur au moins 5 gestes, reconnaissance ≥ 0,85, rejet des inconnus ≥ 0,9 et au plus
  1 déclenchement intempestif par 10 minutes ; sinon le chantier est mis en attente.
- **Étape 6** : mêmes seuils, avec la version intégrée et une deuxième personne.

## Modèle du monde (étape 2)

20 scénarios sur robot : cube déplacé hors de vue, cube retiré, robot soulevé et reposé ailleurs, cube revu ailleurs,
redémarrage avec et sans chargeur connu.

**Critère** : aucune réponse qui affirme comme actuelle une position non observée (0 sur 20) ; état et validité du
repère justes dans au moins 19 scénarios sur 20.

## Mémoire (étape 3)

- Chaque portée d'effacement : aucune trace restante (requête directe sur le fichier, index compris).
- Par MCP : 20 questions sur des événements connus ; l'événement attendu figure dans les 5 premiers résultats au moins
  18 fois ; chaque résultat porte source, nature, confiance et date.
- Aucune interprétation renvoyée avec la nature `observation` (0 cas).

## Piles (étape 5)

- 20 piles de 2 cubes, à différentes distances et orientations.
- 20 essais de chaque contre-exemple : cubes alignés dans l'image mais éloignés en profondeur ; cube tenu à la main
  au-dessus d'un autre ; cubes côte à côte ; cube posé sur un autre objet.
- **Critère** : au moins 18 piles détectées sur 20, au plus 1 faux positif sur les 80 contre-exemples.

## Poussée courte (étape 7)

- Le déplacement **du cube** est mesuré par la caméra, avant et après (pas déduit du déplacement du robot).
- Apprentissage : au plus 30 essais ; test : 20 essais nouveaux, à des vitesses et durées non vues.
- Référence : une règle fixe (le cube avance de la distance parcourue par le robot après le contact).
- **Critère** : l'erreur médiane du modèle appris est inférieure d'au moins 20 % à celle de la règle fixe ; sinon le
  chantier s'arrête là.

## Empilement (étape 8, exploratoire)

Chaque sous-compétence a son critère sur 20 essais nouveaux avant de passer à la suivante :

| Sous-compétence | Critère proposé |
|-----------------|-----------------|
| Approche du cube | à moins de 20 mm de la position de prise, 18 fois sur 20 |
| Alignement | écart d'angle sous 5°, 18 fois sur 20 |
| Prise | cube levé et tenu, 17 fois sur 20 |
| Pose sur un autre cube | cube posé et resté en place, 15 fois sur 20 |
| Vérification | pile confirmée par la détection de l'étape 5 |

Toute chute de cube hors de la table arrête la série.

## Visages (étapes 0 et 4)

- **Personnes** : toutes celles du foyer enregistrées (séance A) ; au moins 3 personnes non enregistrées.
- **Test** (séance B, un autre jour) : 0,5, 1 et 1,5 m ; face et trois quarts ; 3 éclairages ; 20 passages par
  personne et condition.
- **Mesures** : détection par distance ; reconnaissance des personnes enregistrées ; inconnus classés « inconnu » ;
  confusions entre personnes enregistrées.
- **Critère** : détection ≥ 0,95 jusqu'à 1,5 m ; jusqu'à 1 m, reconnaissance ≥ 0,9, inconnus rejetés ≥ 0,95, confusion
  entre personnes enregistrées ≤ 0,02. En dessous, la reconnaissance est réservée à 0,5 m et INT-01 / INT-02 sont
  revus.
- **Vie privée** : aucune empreinte d'un participant non enregistré n'est conservée après l'essai (inspection du
  dossier des visages).

## Main tendue (étape 0)

Avec le protocole des gestes : 20 mains tendues qui approchent de 60 à 30 cm, 20 mains qui passent sans approcher,
20 mains fermées. **Critère** : main tendue détectée ≥ 0,9, au plus 1 détection à tort sur les 40 autres.

## Regard (étape 4)

- **Mesure** : vidéo à 60 images/s de l'écran de Cozmo et d'un doigt qui bouge devant la caméra ; retard entre le
  mouvement du doigt et celui des yeux, 30 mouvements, avec et sans le mode visage réactif.
- **Critère** : retard ≤ 250 ms au 95e centile sans son en cours, avec le mode réactif ; son toujours fluide quand un
  son démarre juste après (10 essais, aucun trou audible). Sinon, suivi des yeux réservé aux cibles lentes (REG-04).

## Écoute du nom (étape 4)

- **Mesure** : 50 appels du nom par 2 personnes, à 1 et 3 m du micro ; 1 heure de conversation ordinaire et de
  télévision sans le nom.
- **Critère** : nom reconnu ≥ 0,85 à 1 m ; au plus 1 détection à tort par heure. Aucun paquet réseau émis par la
  reconnaissance pendant l'essai (contrôle du trafic).

## Couleurs (étape 6)

5 couleurs franches (rouge, vert, bleu, jaune, blanc) sur 3 objets chacune, à 20 et 40 cm, sous 3 éclairages, 10
présentations par cas. **Critère** : ≥ 0,85 par couleur ; sinon le vocabulaire est réduit aux couleurs qui passent.

## Objet en mouvement (étape 4)

Robot immobile : 20 objets sans marqueur déplacés devant la caméra entre 20 et 60 cm ; 10 minutes sans mouvement
(lumière qui varie, personne qui passe au loin). **Critère** : objet suivi au moins 2 s dans ≥ 0,8 des essais ; au plus
2 déclenchements à tort sur les 10 minutes.

## Contact du bras (étape 6)

20 contacts d'une main ou d'un poing avec le bras qui se lève lentement, 20 levées sans contact. **Critère** : contact
détecté ≥ 0,9, au plus 1 à tort ; le bras redescend en moins de 300 ms après le contact.

## Charge de calcul (étape 0)

Sur le PC de la personne : charge d'un cœur et images traitées par seconde avec visages, main, marqueurs et suivi
actifs, 5 minutes, puis avec les points du corps et des lèvres pour les signes ; pendant ce temps, aucune connexion
réseau ne doit partir des bibliothèques de vision (contrôle du trafic, ETH-12). **Critère** : ≥ 14 images/s traitées,
cœur le plus chargé ≤ 80 %. Sinon, alternance des détecteurs (une image sur deux pour la main) puis nouvelle mesure.

## Précision des poses (étape 0)

Un cube posé à des positions connues (règle) à 20, 30, 40 et 60 cm, de face et à 45°, 10 mesures par position.
**Résultat** : erreur de position et de hauteur par distance et par angle, qui fixe les coefficients d'incertitude du
modèle du monde et la distance maximale d'approche pour empiler.

## Fréquences et débits (étape 0)

Fréquence des états du robot, débit de l'accéléromètre des cubes et délai d'arrivée des images, mesurés sur 5 minutes ;
ils servent de base aux objectifs de latence.

## Signes (étape 6)

- **Préalable** : vocabulaire et réactions choisis avec des personnes sourdes signantes (ETH-11) ; chaque participant
  donne son accord pour l'usage des points de ses signes.
- **Apprentissage** : séance A, chaque personne qui signe enregistre les signes du vocabulaire (3 à 5 démonstrations).
- **Test** : séance B, un autre jour, 3 éclairages, à 0,6, 0,8 et 1 m, personne assise face à Cozmo ; 20 occurrences de
  chaque signe, isolées ; 40 signes hors vocabulaire ; **10 minutes de conversation en LSF entre deux personnes**, à
  côté de Cozmo, sans s'adresser à lui ; 10 minutes de gestes ordinaires.
- **Mesures** : reconnaissance par signe et par distance ; rejet des signes hors vocabulaire ; réactions à tort pendant
  la conversation et les gestes ; part des cas où les mains sortent du champ.
- **Critère** : reconnaissance ≥ 0,9 et rejet ≥ 0,9 jusqu'à la distance retenue ; au plus 1 réaction à tort par
  10 minutes de conversation entre personnes ; sinon le vocabulaire est réduit aux signes qui passent, ou la distance
  ramenée à celle qui passe.
- **Avis** : les participants sourds jugent les réactions de Cozmo et les textes de l'interface (oui / à revoir).

## Lettres de l'alphabet (exploratoire)

Lettres statiques de l'alphabet de la LSF, main à 20 et 40 cm, 3 éclairages, 10 occurrences par lettre et par personne.
**Critère** : ≥ 0,9 par lettre retenue ; les lettres confondues entre elles sont signalées et le cas reste exploratoire
s'il en reste plus de 3.

## Limites des moteurs (étape 0)

Tête et bras commandés de bout en bout à vitesse croissante, 10 fois par réglage, en relevant angle ou hauteur dans les
états du robot. **Résultat** : vitesses et accélérations atteignables sans dépassement ni vibration, qui deviennent les
limites du format d'animation.

## Haut-parleur (étape 0)

Balayage de fréquences de 100 Hz à 10 kHz et sons de niveaux croissants joués par Cozmo, enregistrés à 30 cm par un
micro de téléphone. **Résultat** : bande utile (à −10 dB du maximum), niveau maximal sans distorsion audible ; ils
bornent la conception des sons.

## Fluidité (étape 4)

10 minutes de compagnon avec réactions fréquentes : trames manquantes ou en retard dans le flux, saccades visibles du
visage (vidéo à 60 images/s), son haché. **Critère** : aucune trame manquante, aucun trou audible ; une interruption se
voit dans le délai de l'avance du flux plus 100 ms.

## Lisibilité des expressions (étape 4)

12 personnes qui ne connaissent pas Cozmo voient et entendent 7 réactions (joie, curiosité, surprise, tristesse,
colère, peur, fatigue), 3 fois chacune dans un ordre aléatoire, puis choisissent une émotion dans la liste. **Critère** :
chaque émotion reconnue par au moins 70 % des réponses (le hasard est à 14 %) ; une émotion confondue est revue.
Variante : le son seul, puis l'animation seule, pour savoir ce qui porte l'émotion.

## Boucle de continuité

Pour chaque scénario de [`boucle-continuite.md`](boucle-continuite.md), 10 répétitions sur robot avec la mémoire et
les états préparés, et 10 répétitions témoins avec mémoire et états vides.

**Critère** : la décision attendue est prise au moins 9 fois sur 10, et jamais dans les répétitions témoins.

## Non-régression du compagnon

Avec des états à zéro et une mémoire vide, les décisions du compagnon sont identiques à celles d'avant (tests et
traces existants rejoués).
