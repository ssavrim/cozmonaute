# Capacités du robot

*Étude de faisabilité. Base de toutes les autres : ce que le robot perçoit et fait, d'après l'audit de PyCozmo
(`docs/robot_support_audit.md`), le code de PyCozmo et de Cozmonaute, et la documentation publique de PyCozmo.*

## Perception

| Capacité | État | Source |
|----------|------|--------|
| Caméra | 320×240 au plus (aussi 160×120, 80×60, 40×30), gris ou couleur, environ 15 images/s ; champ d'environ 58° × 45° (matrice de calibration de Cozmonaute : focale ≈ 288 px) | documentation PyCozmo ; `perception.py` |
| Marqueurs des cubes et du chargeur | reconnus, avec pose 3D (`estimate_marker_pose`) ; marqueur de cube de 25 mm | PyCozmo `markers`, vérifié dans le code |
| Visages | détection Haar et reconnaissance LBPH locales (Cozmonaute et PyCozmo) ; « pas une identité fiable » selon l'audit | audit PyCozmo |
| Mouvement dans l'image | score de pixels changés entre deux images, sensible aux mouvements du robot lui-même ; pas un suivi d'objet | audit PyCozmo |
| Accéléromètre et gyroscope du robot | dans chaque état du robot ; orientation (y compris à l'envers), soulèvement, chute | audit (vérifié sur un robot) |
| Toucher | **pas de toucher capacitif utilisable** : la valeur du capteur du dos reste à 0 ; une **tape** franche sur la tête ou le dos, robot immobile, est détectée par l'accéléromètre (6 tapes sur 6, sans fausse détection, sur un robot) ; le bouton du dos (modèles 1.5 et plus) envoie un événement | audit ; documentation PyCozmo |
| Vide | un seul capteur, **à l'avant** : rien ne surveille les côtés ni l'arrière | audit (`edges`) |
| Micro | **aucun micro utilisable sur le robot** ; l'écoute passe par le PC | documentation PyCozmo ; audit (commandes vocales = micro du PC) |
| Batterie | tension et pourcentage indicatif (courbe d'un robot) ; indisponible sur le chargeur | audit |
| Cubes | tapé, bougé, arrêté, changement de face vers le haut (calculés par le robot) ; accéléromètre brut toutes les 30 ms (≈ 33 mesures/s) sur demande ; niveau de pile ; **non validés de bout en bout** | documentation PyCozmo ; audit |

## Action

| Capacité | État | Source |
|----------|------|--------|
| Roues | vitesse par roue, rotation sur place ; odométrie (pose dans un repère qui change quand le robot est soulevé) | PyCozmo, Cozmonaute |
| Tête et bras | angle de tête, hauteur du bras ; étalonnage | télémétrie PyCozmo et modèle corporel autonome (`apprentissage.py`) |
| Écran | 128×64, mais une ligne sur deux à la fois (128×32 effectifs, contre l'usure) ; visage procédural à 30 images/s, avec clignements et saccades, paramètres de position, d'échelle et d'angle du visage et de chaque œil | documentation PyCozmo ; `procedural_face.py` |
| Son | haut-parleur, 8 bits, ≈ 22 kHz ; synthèse vocale eSpeak NG (voix de substitution) ; avance de 7 images (14 coupait les phrases) | audit (vérifié à l'écoute) |
| Lumières | 3 lumières du dos, 4 par cube, couleurs et motifs | PyCozmo |
| Liaison | Wi-Fi : le robot est le point d'accès (172.31.1.1), le PC un client | documentation PyCozmo |

## Conséquences sur les cas

| Constat | Cas touchés | Conséquence |
|---------|-------------|-------------|
| Pas de caresse détectable, seulement des tapes | C4, K2, K3, K4 | « caresse » remplacée par « tape sur la tête » ; le bouton du dos et l'interface complètent |
| Pas de micro sur le robot | B8 | écoute par le PC, explicite et locale ([`voix.md`](voix.md)) |
| Vide surveillé à l'avant seulement | D3, B7, H1, E6, E7, C1 | reculer ou tourner seulement sur le sol déjà parcouru (`edges`) ; protection commune |
| Écran à 128×32 effectifs | D1, A1 | yeux sans détail fin ; mouvements d'yeux amples plutôt que petits |
| Visage procédural envoyé avec 7 images d'avance | D1 | retard ≈ 0,25 s ([`latences.md`](latences.md), [`regard.md`](regard.md)) |
| Signaux des cubes non validés | E3, F3, F4, E4 | validation physique externe ([`cubes.md`](cubes.md)) |
| Point d'accès unique, même adresse pour chaque robot | I5 | deux interfaces Wi-Fi ou deux PC ([`multi-robots.md`](multi-robots.md)) |

## Sources

- PyCozmo, [Cozmo Functions](https://pycozmo.readthedocs.io/en/latest/external/functions.html) et
  [Capturing Cozmo Communication](https://pycozmo.readthedocs.io/en/latest/external/capturing.html).
- Audit de PyCozmo (`docs/robot_support_audit.md`, branche `master` au 24 novembre 2026).
