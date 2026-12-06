# Compagnon automatique : validation supervisée du chargeur

Protocole à exécuter sur le robot avant tout usage autonome sans surveillance.
Cette livraison n’atteste aucun nouvel essai physique. Prévoir une personne prête
à retenir Cozmo, une grande surface dégagée, le chargeur éloigné du bord et un
accès permanent à Arrêt. Les seuils de batterie restent provisoires.

1. **Connexion et posture.** Relier Cozmo sur son chargeur, chargé et reposé.
   Vérifier le réveil et le démarrage sans activation, puis la caméra allumée.
   Retarder ou couper la télémétrie et l’acquittement de la protection de bord :
   aucune sortie ni recherche ne doit démarrer. Refaire tenu, couché et en chute
   simulée sans laisser tomber le robot : aucune roue. Consigner télémétrie,
   posture, acquittement et journal des mouvements.
2. **Sortie du chargeur.** Observer le départ spontané après charge et repos,
   puis le rétablissement de la protection de bord. L’exception de plateforme
   existante reste bornée : 30 mm/s, 90 mm et 6 secondes au maximum. Arrêt au
   début, au milieu et à la fin doit immobiliser et interrompre la sortie.
   Attendre, toucher un cube, envoyer une commande ordinaire puis reconnecter
   automatiquement : aucune reprise avant « Reprendre ». Vérifier ensuite une
   reprise normale. Un échec de rétablissement interdit un nouveau trajet.
   Refaire la commande manuelle « Descendre du chargeur », réussie puis échouée :
   après acquittement du rétablissement et nouvel état, le compagnon reprend
   seul. Interrompre un clip avant la sortie : son ancien délai ne doit pas
   bloquer cette reprise.
   Enregistrer le capteur avant brut à chaque état, le drapeau, les contacts,
   la pose et les commandes : un creux de plateforme (environ 150–180 pendant
   100–150 ms) ne produit ni recul ni mémoire de bord. Faire clignoter les
   contacts robot immobile : aucun recul. Sous retenue, tester un vrai vide
   brut < 100 pendant au moins 150 ms pendant la sortie : arrêt dès confirmation,
   raison dans le journal et protection rétablie. Tester aussi un brut absent
   et des états espacés de 110 ms avec un zéro persistant : arrêt conservé.
   Refaire le vide pendant les 2 s / 100 mm après perte des contacts, sortie
   terminée et compagnon repris : toutes les activités et tout recul déjà
   engagé s’arrêtent, une seule alerte apparaît, aucun bord n’est mémorisé.
3. **Bord de table.** Après confirmation du rétablissement, faire approcher
   lentement un bord, sous retenue manuelle prête à intervenir. Le capteur et
   la mémoire de sol doivent arrêter ou permettre seulement le recul protégé
   existant. Répéter Arrêt avant détection, pendant le recul et pendant le
   demi-tour : aucun mouvement ultérieur sans « Reprendre ». Refaire soulevé
   puis reposé ; le repère du chargeur ne doit pas survivre abusivement au portage.
4. **Retour.** Vérifier au journal protocole que `EnableStopOnCliff(False)`
   n’est jamais envoyé, y compris pendant recul, poussée, stabilisation, perte
   de contacts et nouvel essai. Sous retenue, le brut à zéro pendant 150 ms
   arrête aussi le retour ; la protection firmware reste activée.
   Tester séparément batterie basse, fatigue et heure de sommeil,
   sans décharger dangereusement la batterie. Vérifier annonce, approche,
   alignement, marche arrière, contact de charge et sommeil, caméra éteinte.
   Faire Arrêt pendant la recherche visuelle, l’approche et la marche arrière :
   immobilisation et verrou persistant. Masquer le chargeur ou retirer son
   repère : recherche bornée, annonce de l’échec puis arrêt de cette recherche,
   sans progression à l’aveugle. Tester aussi perte de liaison, télémétrie
   périmée, soulèvement et robot couché dans chaque phase.
   Refaire le creux de plateforme et le vrai vide pendant la marche arrière
   près de la rampe, en retour par odométrie puis par vision. Observer le
   filtrage dans l’application et le maintien de la protection firmware, aussi
   sur échec, retrait de la plateforme, Arrêt et nouvelle tentative. Hors de
   la zone de 40 mm et de la grâce post-contact bornée à 2 s et 100 mm, le
   drapeau de bord reste immédiatement protecteur.
   Après un retour manuel réussi ou échoué, vérifier la reprise automatique ;
   après Arrêt, aucune reprise avant « Reprendre ».
5. **Autres activités.** Lancer puis terminer Feu vert, Mémoire, une séquence,
   une séance d’apprentissage, un enregistrement consenti et un diagnostic des
   cubes. Le compagnon reprend seul à chaque fin. Piloter puis relâcher : arrêt
   des roues immédiat, reprise après deux secondes de calme. Arrêt dans chaque
   activité exige « Reprendre ». Une reconnexion automatique garde ce verrou.
   Refaire en atteignant le chargeur pendant le pilotage, en terminant un retour
   visuel manuel et en posant Cozmo sur le chargeur pendant une activité : reprise,
   sommeil pendant la charge, réveil puis sortie doivent rester possibles.
6. **Préférences et effacement.** Désactiver séparément caméra, détection, suivi
   et recherche ; attendre et terminer une activité : aucune réactivation
   automatique. Réactiver chaque commande ou reconnecter explicitement pour
   retrouver le comportement automatique. Après Arrêt, désactiver la caméra,
   effacer visages, gestes, signes et couleurs, changer les lumières d’un cube
   et demander une parole : le verrou reste posé, sans mouvement. Vérifier
   également que « Reprendre » conserve les préférences encore désactivées.
7. **Retournement sur le dos.** Faire cet essai au sol, sur surface dégagée,
   compagnon actif et batterie suffisamment chargée. Le risque du capteur
   incapable de protéger le bord à l’envers est accepté ; ne pas essayer près
   d’un bord de table. Enregistrer accélération, pitch, gyro et chaque commande.
   Poser sur le dos et attendre 3 s de calme complet : yeux et son court,
   puis seul le clip original `anim_reacttocliff_turtleroll_04` avec chenilles.
   Vérifier la coupure dès le troisième état consécutif où z > 7 000, mesurer
   le délai réel d’immobilisation des roues (référence observée : ≤ 0,4 s).
   La rotation propre, même violente, ne doit pas annuler le clip : aucun
   seuil gyro pendant la tentative. Les autres protections et le bail de 6 s
   restent actifs. Sur le banc, forcer `companion_wheels=False` : aide sans
   départ ; basculer ce champ pendant le clip révoque le bail. Ce contrôle
   interne ne réintroduit aucun réglage de roues dans l’interface. Tenu en main avant le départ,
   avec bruit gyro ou accélération variable :
   jamais de départ. Tester Arrêt pendant l’attente, l’annonce et le clip,
   ainsi que perte de liaison, trou d’états, chute simulée et batterie critique.
   Simuler deux tentatives sans retour à l’endroit : aide, aucun troisième
   essai même après attente ; remettre à l’endroit pour réarmer. Sans ressources
   originales : seulement la demande d’aide, aucune chenille. Ralentir le
   chargement du catalogue : les états et Arrêt restent traités, l’annonce ne
   se répète pas et les moteurs attendent sa fin. Pour les deux échecs,
   l’absence d’originaux et les roues désactivées, vérifier sur Pixel les yeux
   et le son court de demande d’aide, sans mouvement de tête, bras ou chenilles ;
   le journal seul ne suffit pas. Vérifier le rappel après 8 s et son absence
   sous Arrêt. Remettre à l’endroit après un échec de préparation, rendre les
   ressources disponibles et reposer sur le dos : nouveau chargement possible.
   Arrêt pendant le chargement interdit tout départ tardif. Le plafond de
   6 s ne doit jamais être prolongé par un état reçu ou une surveillance.

Pour chaque essai, relever date, version du code, firmware, surface, tension,
posture, phase, délai d’arrêt observé, distance parcourue et journal exporté.
Classer chaque étape réussie, échouée ou non testée ; conserver les anomalies et
interrompre le protocole à la première protection défaillante.

## Lune et retour volontaire au repos (section 20)

Avec le robot fatigué, toucher la lune une fois dans Compagnon. Vérifier
« Il rentre se reposer », l’annonce puis le trajet protégé, le repos sur le
chargeur et la reprise autonome. Refaire en recherche visuelle sans chargeur
connu, puis avec deux touchers rapides. Pendant l’annonce puis le trajet,
Arrêt doit gagner ; la lune ne doit jamais lever son verrou.

Vérifier les explications hors ligne, sous Arrêt, déjà sur le chargeur, pendant
jeu, séquence et pilotage, dans la main ou sur le côté, près d’un bord et sans
possibilité sûre de reconnaître le chargeur. Aucune de ces vérifications ne
justifie de contourner une protection. Le soleil doit rester informatif.
