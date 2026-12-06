# Corps et suivi autonomes en session

Le compagnon découvre spontanément sa tête et son bras pendant les moments calmes. Il ne propose aucun essai de roues. Les limites physiques et les gains du modèle restent provisoires ; les tests logiciels ne valent pas validation sur robot.

## Découverte corporelle protégée

Les propositions du cerveau passent par `MotionGate.request('apprentissage', ...)`, dans le profil strict. Chaque essai réserve le budget avant le mouvement ; la durée réelle resserre le bail. Le renouvellement appartient à la boucle de session. La protection vérifie la réservation à chaque mise à jour ; Arrêt et l’état physique restent prioritaires pour tous les actionneurs.

Au plus 20 essais et 10 min par budget, espacés d’au moins 8 s. Une posture hors des bornes est rapprochée par petits pas protégés et comptés au budget, sans score de calibration. Tête et bras ne demandent pas de sol connu. Aucun appel de route ni commande humaine ne démarre une séance corporelle.

Le modèle conserve les observations de télémétrie ; des mouvements bloqués ou des gains invraisemblables ne deviennent jamais des acquis. Le statut `apprentissage.competences` expose seulement les noms et dates des acquis pour Son journal.

## Suivi et piles

D3 détecte l’éloignement d’un cube par sa distance caméra ou d’un visage par une baisse de largeur apparente.
La référence est la plus ancienne mesure d’une fenêtre de 1 à 3 s, avec au moins trois observations et au moins
75 % des intervalles dans le sens de l’éloignement. Il faut 15 mm d’écart pour le cube ou plus de 10 % de baisse
pour le visage ; une variation isolée ne déclenche pas le suivi.
Il demande la direction à `regard` : cible latérale ou relais tête/corps d’abord, translation quand elle est centrée.
Chaque impulsion stricte `compagnon` est bornée à 25 mm/s, 0,35 s ; plafond cumulé 100 mm par identité de cube ou de personne.
Changer de face de marqueur ou alterner les cibles conserve les plafonds individuels. Seule une perte effective
de fraîcheur (plus de 1,5 s entre observations de cette cible) permet de recommencer une fenêtre et son plafond.
La fraîcheur maximale est 1,5 s ; la perte de cible ne renouvelle jamais un bail. Autre activité, repos, roues
interdites, télémétrie ancienne, corps dangereux et bord empêchent le suivi. La taille d’un visage ne mesure pas sa
distance absolue et ne prouve pas à elle seule un déplacement physique de la personne.
Les attentes de cadeau et de prénom, le focus sur un prénom, le suivi de visage et le délai de stabilisation
après un mouvement automatique suspendent aussi les impulsions de suivi, y compris celles déjà actives.
En présence de plusieurs visages, la variation de taille est celle de la cible sélectionnée par le regard.

`CubeWorld.seen_3d` conserve les observations caméra dans leur repère commun. `CubeWorld.snapshot(now)['piles']` contient des hypothèses internes
`dessus`, `dessous`, `confiance`, `nature` et `phrase`. Fraîcheur, incertitude, orientation et mouvement radio filtrent
les supports via `piles.on_top_of`. Un nouveau support produit « Le cube 2 est sur le cube 1 » dans les changements,
puis dans la réaction D4 de ce que Cozmo remarque. Un mouvement ou une perte de repère invalide les observations ;
les relations anciennes ne sont pas restaurées comme des observations. Une main immobile exactement au contact
reste un contre-exemple indiscernable avec la seule géométrie : le protocole de piles sur robot reste nécessaire.

## Mémoire et vérification

Les faits `corps / apprentissage:NNNN` conservent atomiquement les traces du modèle corporel, dans la table existante `faits`, avec les mêmes limites de taille. Au chargement, le modèle et les critères sont recalculés. L’effacement total efface aussi ces traces ; aucun budget monotone n’est restauré depuis le disque. Les anciennes données supplémentaires sont ignorées.

Tests : `test_apprentissage.py`, `test_corps_session.py`, `test_brain.py`, `test_memoire.py`, `test_piles.py` et `test_protection_session.py`. Les tests hors robot ne valident pas la précision physique.
