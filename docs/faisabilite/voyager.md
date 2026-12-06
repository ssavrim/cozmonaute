# Voyager et apprentissage continu pour Cozmonaute

Étude du 1er décembre 2026, complétée le 2 décembre pour le mode compagnon.
Base examinée : `develop`, commit `74e7c41`.
Statut : proposition d’architecture avec prototype du noyau pur ; adaptation non validée sur robot.

## Décision proposée

Adapter à Cozmonaute la bibliothèque de compétences et la boucle de correction de Voyager pour le Studio
et le mode compagnon. Les deux modes partageraient les compétences et leurs preuves : dans le Studio,
l’utilisateur formule l’objectif ; dans le compagnon, les besoins et les perceptions motivent le choix d’une
activité. Le bénéfice recherché est de réutiliser des méthodes éprouvées, puis de les composer pour répondre
à des situations plus complexes.

Le Studio servirait de premier terrain de validation, avec des objectifs explicites. Le compagnon pourrait
ensuite mobiliser les compétences qualifiées de manière autonome ; le choix de nouveaux objectifs
d’apprentissage viendrait après la validation de cette utilisation. Ce séquencement ne limite pas
l’application de Voyager au Studio.

Le verdict est **C — sous condition** : l’architecture est applicable si chaque compétence possède des
préconditions vérifiables, un critère de réussite et un historique d’essais. La fiabilité des compétences
physiques reste **M — à mesurer**, selon les [protocoles d’évaluation](../specs/protocoles-evaluation.md).

L’adaptation conserverait les programmes structurés de Cozmonaute et ses contrôleurs locaux. Elle ne demande
pas d’installer Minecraft ni de réentraîner un LLM.

## Fonctionnement de Voyager

Voyager est un agent de recherche développé pour Minecraft. Il utilise un LLM pour produire des programmes,
les corriger et enrichir une bibliothèque de savoir-faire, sans ajuster les poids du modèle.
[Présentation des auteurs](https://voyager.minedojo.org/)

Son architecture comporte trois mécanismes :

1. **Choisir un objectif accessible.** Un curriculum automatique tient compte de l’état du monde, des ressources
   et des tâches déjà réussies ou échouées pour proposer la prochaine tâche.
2. **Retrouver des compétences.** Les programmes réussis sont indexés par une représentation vectorielle de
   leur description. Les compétences pertinentes sont récupérées pour construire un nouveau programme.
3. **Corriger les tentatives.** Les retours de l’environnement, les erreurs d’exécution et la critique d’un
   évaluateur LLM alimentent les versions suivantes. Les compétences peuvent se composer entre elles.
   [Article Voyager, méthode](https://arxiv.org/html/2305.16291v2#S2)

L’amélioration porte ici sur les programmes accumulés et leur réutilisation. Elle relève de l’apprentissage
continu de compétences ; elle ne démontre pas à elle seule une auto-amélioration récursive générale du mécanisme
d’apprentissage. Les résultats publiés concernent Minecraft et ne constituent pas une qualification pour Cozmo.

## Briques présentes dans Cozmonaute

Les éléments ci-dessous existent dans la base examinée. Leur assemblage en une boucle inspirée de Voyager
constitue le chantier proposé.

| Brique | État dans le code | Adaptation nécessaire |
| --- | --- | --- |
| [Planification LLM](../../cozmonaute/llm.py) | Traduction d’une demande en programme JSON de version 1, validation puis lancement dans `LLMRunner.run`. | Séparer proposition et lancement ; fournir des compétences pertinentes et les résultats des tentatives précédentes. |
| [Décisions du compagnon](../../cozmonaute/brain.py) | Choix à partir des observations, besoins, humeurs, stade et priorités ; découverte du corps dans des conditions limitées. | Raccorder la sélection de compétences qualifiées à cet arbitrage et enregistrer les résultats des activités autonomes. |
| [Programmes](../../cozmonaute/programs.py) | Compilation, limites d’étapes et de durée, suivi d’exécution et résultats. | Associer au programme un objectif et un évaluateur du résultat attendu. |
| [Protection des mouvements](../../cozmonaute/protection.py) | Arbitrage, limites et baux de mouvement via `MotionGate`. | Soumettre les compétences apprises aux mêmes contrôles à chaque exécution. |
| [Mémoire](../../cozmonaute/memoire.py) | Mémoire par robot, événements et faits distinguant observation, déduction et interprétation. | Ajouter un registre versionné des compétences et des preuves de leur qualification. |
| [Apprentissage moteur](../../cozmonaute/apprentissage.py) | Modèle corporel autonome de tête et de bras, sous budget. | Réutiliser les mesures qualifiées comme résultats d’expériences, sans confondre une séquence apprise et une calibration motrice. |
| [Simulateur](../simulateur.md) | Scénarios de liaison, de perception et de comportement sans robot réel. | Tester la logique des compétences ; la mécanique réelle exige des essais distincts. |

Le planificateur actuel impose un vocabulaire d’actions limité. Une compétence candidate doit rester exprimable
dans ce vocabulaire. Une nouvelle capacité matérielle demande un contrôleur et une validation propres avant
d’être proposée au LLM.

## Architecture cible

Les deux modes utiliseraient un registre commun. Une compétence déjà qualifiée pourrait être exécutée après
vérification de ses préconditions et de son admissibilité dans le mode courant. Le schéma suivant décrit la
boucle de création et de qualification des candidates, initialement éprouvée dans le Studio.

```mermaid
flowchart TD
    A[Demande dans le Studio] --> B[Vérifier le contexte et retrouver les compétences]
    K[Objectif du compagnon et séance d’apprentissage autorisée] --> B
    B --> C[Proposer un programme candidat]
    C --> D[Valider le programme et ses préconditions]
    D -->|Valide et lancement demandé| E[Exécuter avec les contrôleurs locaux]
    D -->|Invalide| G[Corriger dans le budget restant]
    E --> F[Évaluer les observations et le résultat]
    F -->|Échec et nouvelle tentative autorisée| G
    G --> C
    F -->|Réussite| H[Conserver la candidate et ses preuves]
    H --> I[Qualifier sur des situations nouvelles]
    I -->|Critères atteints| J[Compétence disponible pour réutilisation]
    J --> B
```

Le LLM décide à l’échelle de la tâche. Les contrôleurs locaux gardent la gestion des moteurs, de la télémétrie,
des délais et de l’arrêt. Le choix d’un objectif ou la récupération d’une compétence ne vaut pas autorisation
de démarrer une activité physique. Une répétition automatique devrait être explicitement bornée lors du lancement
de la séance ; l’épuisement du budget termine la tentative.

La composition doit être validée dans son ensemble : deux compétences acceptables séparément peuvent dépasser
le budget de durée lorsqu’elles sont assemblées. Pour un premier prototype, les compétences seraient développées
en programmes explicites avant compilation, sans appels récursifs entre compétences à l’exécution.

## Application au mode compagnon

Le curriculum autonome de Voyager se transpose au choix d’activités du compagnon : un objectif pourrait
émerger du besoin de jeu, d’une personne présente ou d’un moment calme favorable à la découverte du corps.
Cette adaptation est une proposition pour Cozmonaute ; les expériences publiées de Voyager restent celles
de Minecraft. Le Studio permettrait d’enseigner et d’expérimenter, tandis que le compagnon réutiliserait les
acquis dans les situations quotidiennes.

### Trois niveaux de fonctionnement

| Niveau | Rôle proposé dans le compagnon |
| --- | --- |
| Réactions immédiates locales | Traiter l’arrêt, la perte de liaison, les bords, la batterie et les interruptions avec les contrôleurs existants, sans attendre une réponse du LLM. |
| Sélection de compétences qualifiées | Choisir une activité compatible avec les besoins, le stade, les observations récentes et les ressources disponibles ; revérifier ses préconditions au lancement. |
| Apprentissage différé | Analyser les traces, proposer des variantes et les qualifier avant leur introduction dans le répertoire autonome. Les appels au LLM restent hors de la boucle de réaction immédiate. |

Les décisions du compagnon continueraient d’arbitrer les priorités. Une proposition calculée avant un changement
de contexte serait écartée ou réévaluée : personne partie, cube déconnecté, batterie devenue insuffisante ou
activité interrompue. Si le LLM est indisponible, les comportements locaux et les compétences qualifiées
exécutables sans lui resteraient disponibles.

### Utilisation et apprentissage autonomes

Une compétence qualifiée dans le Studio n’est pas automatiquement admissible dans le compagnon. Certaines
actions peuvent convenir à une demande explicite et être inadaptées à une initiative du robot. Le registre
devrait préciser les modes d’utilisation permis, les circonstances de déclenchement et les limites de répétition.

Activer le compagnon donnerait accès à son répertoire autonome qualifié. Les essais de nouvelles variantes
physiques relèveraient d’un périmètre d’apprentissage distinct et borné. Le calendrier respecterait la naissance,
le repos et les interactions en cours ; un objectif d’apprentissage pourrait être différé ou abandonné.

Le compagnon pourrait par exemple apprendre à espacer ses invitations à jouer et à sélectionner des variantes
selon les retours observés. L’absence de réponse resterait ambiguë et ne justifierait pas une insistance accrue.
Le critère viserait une interaction appropriée, avec des limites de sollicitation, plutôt que la durée maximale
d’attention obtenue. La qualité subjective demanderait toujours un retour humain.

## Registre proposé des compétences

Une compétence représente une méthode pour atteindre un objectif dans certaines conditions. Une simple
transcription de conversation ne suffit pas à la reproduire ni à la qualifier.

| Information | Usage |
| --- | --- |
| Identifiant, version et description | Retrouver la compétence et revenir à une version précédente. |
| Objectif | Définir ce que l’exécution doit obtenir. |
| Programme structuré | Reproduire les actions avec le compilateur existant. |
| Préconditions | Vérifier les ressources, la connexion et les observations nécessaires. |
| Modes et déclenchements permis | Distinguer une demande explicite dans le Studio, une initiative du compagnon et une séance d’apprentissage ; préciser les limites de répétition. |
| Évaluateur et version de ses critères | Distinguer une commande exécutée d’un objectif atteint. |
| Dépendances et versions | Revalider une composition quand une de ses briques change. |
| Essais et origine des preuves | Séparer traces rejouées, simulation et robot réel. |
| Mesures et contexte | Conserver réussites, échecs, durées et conditions d’utilisation. |
| Statut et motif | Distinguer candidate, en qualification, acquise, suspendue et rejetée. |

Une réussite ajoute une candidate ; elle ne suffit pas à déclarer une compétence acquise. Une qualification
obtenue uniquement en simulation ne rend pas la compétence disponible comme compétence physique qualifiée.
Un changement de contrôleur, de dépendance ou de préconditions peut imposer une nouvelle qualification.

La première recherche pourrait utiliser les descriptions et des filtres explicites sur les préconditions.
Une recherche vectorielle, comme celle de Voyager, serait ajoutée si la taille du catalogue et les mesures de
pertinence le justifient. Une base vectorielle distincte n’est donc pas un prérequis du prototype.

## Exemple proposé avec une personne et un cube

Objectif demandé : « Invite une personne à jouer avec un cube. » Le prototype pourrait composer les étapes
suivantes : vérifier la caméra et le cube sélectionné, chercher un visage, saluer, éclairer le cube, inviter
à le tapoter et attendre la tape.

Si aucun visage n’est détecté, le résultat est « personne non trouvée », accompagné des observations de la
tentative. Le LLM peut proposer une recherche différente dans les limites existantes. Il ne peut pas transformer
cette absence d’observation en affirmation de présence ni prolonger indéfiniment la séance.

Trois résultats doivent rester distincts :

- **Exécution terminée** : les étapes prévues se sont déroulées sans erreur.
- **Interaction observée** : un visage a été détecté, puis une tape a été reçue sur le cube attendu dans la fenêtre
  de l’essai. L’absence de tape peut aussi correspondre au choix de la personne de ne pas participer.
- **Qualité de l’interaction** : la personne juge l’invitation compréhensible et agréable. Ce retour complète les
  événements du robot ; il ne se déduit pas de leur seule présence.

Cet exemple utilise un cube connecté. Il ne dépend pas de la résolution du chantier de connexion simultanée
des trois cubes ni d’une évolution du jeu Mémoire.

Dans le compagnon, la même compétence pourrait être choisie lorsqu’une personne est observée, qu’un cube est
disponible et que le besoin de jeu motive une invitation. Son lancement dépendrait aussi de la disponibilité du
robot et des délais entre sollicitations. La bibliothèque et les résultats seraient communs aux deux modes ;
le déclenchement et l’admissibilité de l’activité changeraient.

## Évaluation du prototype

Les critères seraient définis avant l’optimisation et versionnés avec le corpus, selon les règles des
[protocoles existants](../specs/protocoles-evaluation.md). Le LLM peut analyser un échec et proposer une correction ;
les critères qui décident de la promotion restent indépendants des programmes candidats.

La proposition initiale est un corpus de 20 demandes pour développer la boucle et un lot distinct de 20 demandes
pour l’évaluation finale. Ces nombres sont un point de départ à relire avant les essais, pas une justification
statistique de fiabilité. Le lot final ne serait pas renvoyé au générateur pendant l’optimisation ; son utilisation
pour corriger une version oblige à constituer une nouvelle évaluation indépendante.

| Dimension | Mesure proposée |
| --- | --- |
| Planification | Proportion de demandes réalisables produisant un programme valide et conforme à l’objectif. |
| Limites des capacités | Proportion de demandes impossibles correctement refusées ou reformulées. |
| Réussite observable | Résultats de l’évaluateur, distincts des seuls statuts d’exécution. |
| Correction | Gain face à la première proposition et face au planificateur actuel, à budget identique. |
| Réutilisation | Pertinence des compétences récupérées et réussite sur des situations nouvelles. |
| Interruptions | Arrêt, déconnexion ou précondition perdue sans relance automatique après l’interruption. |
| Arbitrage du compagnon | Activité conforme aux besoins et au contexte ; priorités locales conservées pendant la planification et l’exécution. |
| Usage autonome | Respect des modes autorisés et des limites de sollicitation ; rejet d’une compétence réservée à une demande explicite. |
| Fonctionnement sans LLM | Réactions locales disponibles et rejet d’une proposition devenue périmée après un changement de contexte. |
| Coût et délai | Nombre d’appels, jetons consommés, temps de réponse et nombre d’essais physiques. |

Une première qualification physique viserait quelques interactions sans déplacement des roues. Elle examinerait
les sons, la tête, le bras et les événements de cube, avec une personne présente. Les déplacements et manipulations
viendraient avec leurs protocoles propres. Les scores du simulateur ne permettraient pas de conclure sur les
frottements, la précision d’une poussée ou la qualité perceptible d’un mouvement réel.

Les principales difficultés sont la qualité des observations, le coût des tentatives et la généralisation :
une méthode qui fonctionne dans une disposition peut échouer après déplacement du robot ou changement d’éclairage.
Les comparaisons devraient donc conserver le contexte et tester aussi des situations différentes.

## Étapes de réalisation proposées

1. **Tracer les demandes et les résultats dans le Studio.** Séparer proposition et lancement, enregistrer le
   programme, les observations utiles et le verdict. Établir la référence avec le planificateur actuel.
2. **Ajouter le registre et la récupération des compétences.** Conserver les candidates, leurs versions et leurs
   preuves. Vérifier la réutilisation et l’invalidation des dépendances sur des traces et en simulation.
3. **Ajouter une correction bornée.** Fournir au LLM les erreurs et observations pertinentes ; comparer les
   nouvelles propositions à budget fixé, puis qualifier quelques compétences sur robot.
4. **Raccorder le compagnon aux compétences qualifiées.** Réutiliser le registre commun avec des règles
   d’admissibilité autonome, l’arbitrage des besoins et la prise en compte des interruptions.
5. **Introduire un curriculum limité.** Proposer des objectifs compatibles avec le stade, les ressources et les
   compétences qualifiées. Le premier prototype resterait guidé par l’utilisateur ; les apprentissages autonomes
   respecteraient notamment la naissance et les périodes où le compagnon n’est pas actif.

L’interface peut rester centrée sur la demande en langage naturel, avec une proposition, un lancement et un
résultat compréhensible. Les détails d’apprentissage et les preuves appartiendraient à une consultation secondaire,
pour préserver la simplification du Studio souhaitée.

La mémoire conserverait la distinction entre faits observés et interprétations de l’assistant. Les données
envoyées au moteur LLM devraient être limitées au contexte nécessaire, en respectant les règles de
[mémoire et vie privée](memoire-assistant.md) déjà prévues pour les assistants distants.

## Périmètre de la variante courante

Cette étude est une piste de recherche hors produit. La variante courante ne fournit ni registre de compétences générées, ni exécuteur d’essais, ni prototype d’apprentissage continu. Le Studio conserve seulement les propositions validées et les créations de l’utilisateur, avec la protection commune et Arrêt.

## Place des autres méthodes

| Méthode | Place possible dans Cozmonaute |
| --- | --- |
| [Reflexion](https://arxiv.org/abs/2303.11366) | Mémoriser des leçons tirées des retours d’une tâche, en complément du registre de programmes inspiré de Voyager. |
| [GEPA](https://arxiv.org/abs/2507.19457) | Optimiser ultérieurement les instructions de planification à partir des traces, avec une évaluation indépendante. |
| [SafeOpt](https://arxiv.org/abs/1602.04450) | Étudier séparément le choix d’essais de réglage moteur, sous les hypothèses du modèle et les contraintes locales. |
| [Darwin Gödel Machine](https://arxiv.org/abs/2505.22954) | Étudier plus tard des modifications logicielles évaluées dans une branche isolée ; ce chantier dépasse le registre de compétences. |

La première étape proposée reste la boucle guidée du Studio, au service d’un moteur d’apprentissage partagé
avec le compagnon. L’utilisation autonome de compétences qualifiées, le choix de nouvelles expériences et
l’évolution du logiciel ont des critères d’acceptation distincts.

## Sources

- Wang et al., [Voyager An Open Ended Embodied Agent with Large Language Models](https://arxiv.org/abs/2305.16291),
  article de recherche et [version détaillée](https://arxiv.org/html/2305.16291v2).
- Auteurs de Voyager, [présentation du projet](https://voyager.minedojo.org/) et
  [code source MineDojo Voyager](https://github.com/MineDojo/Voyager). L’implémentation publiée cible Minecraft.
- Shinn et al., [Reflexion](https://arxiv.org/abs/2303.11366).
- Agrawal et al., [GEPA](https://arxiv.org/abs/2507.19457).
- Berkenkamp et al., [Bayesian Optimization with Safety Constraints](https://arxiv.org/abs/1602.04450).
- Zhang et al., [Darwin Gödel Machine](https://arxiv.org/abs/2505.22954).
