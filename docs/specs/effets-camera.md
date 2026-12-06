# Effets de la caméra de Compagnon

Décision du 5 décembre 2026, audit section 20. La maquette des douze effets
remplace la limitation initiale au flou. Tout est dessiné dans le navigateur,
en CSS et DOM ; l’image reçue, les détecteurs et leurs consentements restent
inchangés. Explorer et les autres vues ne reçoivent aucun effet.

| Effet | Source réelle | Durée ou fin |
| --- | --- | --- |
| Flou et traces | `besoins.entretien.valeur` | < 0,7 : 1,5 px ; < 0,3 : 3,5 px ; sinon net |
| Paupières fatiguées | `besoins.repos.valeur` | < 0,7 ; clignement lent et rare (toutes les 16 s) |
| Paupières presque fermées et z | `besoins.repos.valeur` | < 0,3 ; centre visible |
| Couleurs atténuées | `besoins.jeu.valeur` | < 0,7 ; presque gris sous 0,3 |
| Confettis | `camera_effects.reward`, type `win` | 4 s depuis le verdict gagnant |
| Cœurs | `camera_effects.reward`, type `hearts` | 4 s depuis la caresse isolée confirmée |
| Étourdissement | `camera_effects.shaken` | Secousse ou réaction corporelle encore active |
| Cadre et prénom | `vision.boxes` | 2 s au plus depuis la capture reconnue |
| Demande d’aide (l’image reste telle que le robot la voit) | `companion.orientation` | `on_back` ou `upside_down` |
| Bords sombres et pile | tension et `companion.low_battery_voltage` | Même seuil que l’en-tête |
| Teinte chaude | `vie.phase` | `soiree` ou `nuit` |
| Image figée grise et pause | `companion.stopped` | Jusqu’à Reprendre |

Le flou garde la scène reconnaissable à 390 px, même combiné aux couleurs et
paupières ambre. Le centre de l’image reste visible dans l’état épuisé.
Le nettoyage utilise `/api/memory/maintenance` : succès, essuyage de 700 ms puis
image nette et « Nettoyé » ; échec, traces conservées avec la cause affichée.
La félicitation automatique existante confirme une caresse douce après trois
secondes d’isolement ; ses cœurs peuvent réapparaître pendant le délai entre
félicitations, sans nouveau renforcement. Les capteurs inertiels ne localisent pas tête et dos.
Feu vert gagne à partir de quatre réussites ; les autres jeux gardent leur
verdict existant. Une partie interrompue ne crée pas de récompense.

Priorité : Arrêt > dos > secousse > batterie > besoins > soir. Les quatre premiers
états suppriment les effets inférieurs, récompenses et cadres ; Arrêt supprime
tous les autres effets. Pause, aide et pile apparaissent même sans image. Les
filtres, traces, paupières et récompenses attendent le flux. Les yeux, l’étiquette,
le micro et les besoins restent nets. Toutes les couches sont inertes au toucher.
La préférence de réduction des animations donne des versions fixes, sans essuyage.

## Statut éphémère

`camera_effects` fournit `shaken` et, éventuellement, `reward` : `kind`, identifiant
incrémental et `remaining_s`. Le navigateur expire la récompense même sans nouveau
statut. Les événements et boîtes restent en mémoire, sans sauvegarde.

`vision.boxes` réutilise les détections déjà calculées et les noms déjà reconnus :
`name`, `x`, `y`, `width`, `height` sont normalisés et bornés à l’image ;
`remaining_s` expire deux secondes après la capture. Sans nom, sans caméra ou
sans détection fraîche : liste vide. Une reconnaissance lente ne prolonge pas
la fraîcheur. Aucun nouveau calcul de détection n’est lancé pour le widget.

## Retour au repos depuis la lune

`POST /api/command/return_to_charger`, corps `{"purpose":"rest"}`, utilise
`_go_home(..., keep_companion=True, purpose='rest')`. Le compagnon garde la main
après l’arrivée et reprend son cycle de repos et de réveil. Aucun nouveau parcours
de roues n’est ajouté ; toute commande reste soumise à `protection.py`.

Le serveur refuse hors ligne, sous Arrêt, pendant partie, préparation, séquence,
pilotage ou autre activité propriétaire des moteurs, ainsi qu’en posture
incompatible, avec télémétrie ancienne, protection de bord non acquittée ou
chargeur impossible à retrouver sans risque. La recherche garde ses marqueurs,
sa caméra et son contrôle de rotation ; une désactivation volontaire de caméra
est respectée. Déjà posé sur le chargeur : réponse sans mouvement.
`companion.rest_return` expose `active` (annonce comprise) et l’erreur éventuelle
d’un démarrage différé ou du trajet. L’erreur s’efface après six secondes ou dès
que le robot est sur son chargeur. Un second toucher ne remplace jamais le
contrôleur actif. Arrêt annule aussi l’annonce différée ; la lune ne lève jamais
son verrou.

## Vérification

Tests sans robot : `test_camera_effects.py`, `test_caress_praise.py`,
`test_companion_always.py` et `test_interface.js`. Les tests d’interface évaluent
le DOM simulé, les champs de style, la fraîcheur, les refus et les priorités ; ils
ne remplacent pas une inspection dans le navigateur. `scripts/screenshots.py`
prépare une capture par effet, les deux niveaux de saleté, le retour, le cumul,
les placeholders et la réduction des animations, sur le port local 41000.
Les captures et le parcours physique restent à valider par l’orchestrateur.
