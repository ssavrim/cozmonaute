# Feuille de route : un Cozmo plus réaliste

*Document de planification, état au 23 novembre 2026. Rien ici n'est implémenté.*

## Idée directrice

Un personnage réaliste **remarque**, **se souvient**, **apprend** et **réagit avec variété**. Chaque comportement suit
*stimulus → émotion → action → délai avant de pouvoir se redéclencher*, et les yeux portent l'expression.
Le travail se fait dans Cozmonaute ; ce qui devient stable est ensuite extrait vers PyCozmo.

## Décisions prises

1. **Gestes de la main** : par la caméra de Cozmo (pas de webcam). Petit vocabulaire, appris sur la personne ; pas de promesse de
   « comprendre une langue des signes ».
2. **Mémoire** : état de l'art d'abord ; un assistant LLM peut la **consulter** (lecture seule via MCP), Cozmonaute reste seul à écrire.
3. **Apprendre ses outils** (roues, tête, bras, cubes) comme un enfant : essais sûrs, observation des effets, progrès mesuré.
4. **Apprentissage par observation** : observer le monde d'abord ; imitation limitée à reproduire un *objectif* (état final), pas un geste.
5. **Périmètre** : Cozmonaute d'abord, généralisation vers PyCozmo ensuite.
6. **Vision qui se développe** : de gris vers la couleur par stades (voir étape 5), déclenchée par l'expérience.

## Chantiers

- **Cubes** : détecter secoué, retourné, soulevé, lâché (accéléromètre du cube, environ 27 mesures par seconde) ; détecter une pile
  (deux marqueurs superposés, écart de hauteur d'environ 44 mm) ; plus tard, empiler soi-même (risqué).
- **Modèle du monde** (`world`) : objets avec confiance et date de dernière observation, relations (« sur », « porté »),
  carte légère de l'espace libre réutilisant `pycozmo.edges`. Cas d'usage : « où est mon cube ? », surprise quand un objet a été
  déplacé, retour au chargeur, contexte pour l'assistant MCP.
- **Mémoire** : SQLite local, trois tables (événements, faits, compétences) ; outils MCP `memory_search` et `memory_recent` en lecture ;
  oubli par âge et importance ; données de personnes locales, effaçables, visibles dans l'interface.
- **Gestes** : 5 à 8 gestes statiques, classifieur léger sur points de la main, enrôlement personnalisé, seuil de rejet.
- **Apprendre son corps** : babillage moteur borné, choix des actions au plus grand progrès d'apprentissage, apprentissage de ce que
  chaque objet permet. Tout essai passe par l'enveloppe de sécurité (`pycozmo.edges`, limites MCP) et est journalisé.
- **Personnalité** : variantes, délais de répétition, réaction en moins de 300 ms, traces enregistrées pour tester sans robot.

## Étapes

| # | Étape | Sortie vérifiable |
|---|-------|-------------------|
| 0 | Mesures : faisabilité des gestes sur la caméra du robot (gris et couleur), banc d'essai des signaux du cube | rapport de mesures, décision go/no-go |
| 1 | Gestes du cube + réactions avec variantes et délais | secouer, retourner, soulever déclenchent des réactions distinctes |
| 2 | Modèle du monde v1 | « où est mon cube ? » répond juste, y compris cube hors de vue |
| 3 | Mémoire v1 + outil MCP de lecture | l'assistant retrouve un événement ; effacement vérifié |
| 4 | Réaction aux piles, observation de « sur » | pile de 2 détectée sans faux positif sur une série de tests |
| 5 | Gestes statiques personnalisés ; stades de vision (gris, une couleur, couleur complète) | taux de reconnaissance mesuré sur la personne enrôlée |
| 6 | Babillage sûr et apprentissage de la poussée du cube | distance de poussée prédite en fonction de la vitesse |
| 7 | Empilement actif par objectif ; mode « montre-moi » | cube posé sur un autre, avec arrêt sûr en cas d'échec |
| 8 | Mémoire épisodique riche, réflexion du LLM ; extraction vers PyCozmo | modules stables déplacés avec tests |

Les étapes 1 à 3 sont visibles vite et sans risque ; 7 est la plus risquée (précision de pose, chute de cubes).

## Vision en stades

La caméra sait envoyer de la couleur (320×240, environ 15 images par seconde, chrominance à demi-résolution horizontale).
Stades : gris seul, puis une couleur apprise à la fois (marqueurs de cube, peau), puis couleur complète. Passage d'un stade à l'autre
selon l'expérience (interactions, compétences réussies), état conservé en mémoire, réglage pour forcer un stade. Le stade gris est une
règle de perception côté PC, pas un mode matériel. À mesurer avant de s'engager : coût CPU et bande passante, effet sur les marqueurs
et sur les gestes.

## Ce que l'on ne sait pas

- Les scores de reconnaissance de gestes publiés sont mesurés sur des signeurs déjà vus à l'entraînement ; aucun chiffre fiable
  pour une personne nouvelle, ni pour une caméra de 320×240 en gris. D'où l'étape 0.
- Aucune loi publiée pour faire décroître la confiance d'un objet non revu : à régler par la mesure.
- Pas de résultat fiable pour l'imitation avec un robot de cette classe ; l'imitation se limite à un objectif.
- Aucune garantie de convergence de l'apprentissage avec 15 images par seconde et une odométrie qui dérive : compétences étroites.
- Les preuves que la mémoire renforce la relation viennent surtout d'études sur des enfants et de préprints qualitatifs.

## Références

- [Mémoire, de l'humain à l'IA (revue)](https://arxiv.org/html/2504.15965)
- [AI Meets Brain, mémoire des agents](https://arxiv.org/html/2512.23343v1)
- [Mémoire des agents fondation (revue)](https://arxiv.org/pdf/2602.06052)
- [Generative Agents](https://arxiv.org/pdf/2304.03442)
- [Motivation intrinsèque (Oudeyer et al.)](https://adapt.informatik.hu-berlin.de/pub/papers/ims.pdf)
- [Goal babbling](https://arxiv.org/html/1301.4862)
- [Apprendre en regardant (revue)](https://arxiv.org/html/2402.07127v3)
- [Imitation en un essai](https://arxiv.org/pdf/1802.01557)
- [Suivi de la main MediaPipe](https://research.google/blog/on-device-real-time-hand-tracking-with-mediapipe/)
- [Filtre de permanence des objets](https://arxiv.org/abs/2403.08231)
