# Personnage

*Étude de faisabilité. Humeurs, tempérament, besoins, caprices, félicitations, croissance, rythme de vie : quels
modèles, et quels pièges ? Cas : A1–A4, B1, B2, B4, B5, C4, C5, K1–K6, L1, L3, L4, L5.*

## Leçons des animaux virtuels

- **Tamagotchi (1996, ≈ 40 millions vendus en deux ans)** : jauges de faim, de bonheur et de discipline ; appels
  d'attention, dont des **caprices** sans besoin réel ; un appel ignoré 15 minutes compte comme un « oubli de soin » ;
  les oublis décident du **caractère adulte** (cinq profils sur certaines versions) ; mort possible en moins d'une
  demi-journée sur les premiers modèles. Critiques : écoles qui l'interdisent, vrais deuils. Les versions suivantes
  ajoutent pause et garde, puis suppriment la mort sur certains modèles (un oubli est alors annulé).
- **Furby (1998)** : remplace peu à peu sa langue inventée par des mots ; cette **impression d'apprentissage** fut la
  principale raison de son succès. En 2012, sa personnalité change selon la façon dont on le traite.
- **Cozmo (2017)** : besoins ajoutés (jouer, manger, entretien) ; PyCozmo en a une spec et un module
  (`pycozmo.needs` : énergie, réparation, jeu ; décroissance par paliers, actions, pièces cassées).
- **Effet Tamagotchi** : on s'attache à des machines qui n'ont pas d'émotions ; risques documentés de dépendance,
  surtout chez les enfants ; l'arrêt du robot Moxie (2025), quand ses serveurs ont fermé, a provoqué des détresses
  d'enfants ; recommandations : fonctionner sans serveur, transparence, pas de promesse de permanence. Les robots qui
  manipulent par l'émotion (« dark patterns ») sont un sujet de recherche actif.

## Ce qui tient dans la durée

- Dans les foyers, l'engagement social envers un robot **baisse après la nouveauté** (étude de 30 foyers sur 6 mois :
  moins de conversations avec le robot au fil des mois), puis l'appréciation peut remonter avec la familiarité (70
  robots sur 6 mois). Ce qui soutient l'usage : des effets visibles, des routines, la personnalisation, la fiabilité,
  des mouvements expressifs au début.
- Conséquence : la **croissance** (stades, mots, jeux débloqués, tempérament) et la **mémoire** sont les meilleurs
  antidotes à l'usure de la nouveauté ; ce sont des priorités, pas des bonus.

## Modèles retenus

| Besoin | Modèle | Verdict |
|--------|--------|---------|
| Humeurs courtes (minutes) | `pycozmo.emotions` ([`etats-personnage.md`](../specs/etats-personnage.md)) | **F** |
| Besoins (repos, jeu, entretien) | `pycozmo.needs`, alimenté par des faits réels (batterie, temps sans jeu, étalonnage) | **F** |
| Habituation (sursauts qui s'atténuent, nouveauté) | modèle classique de réponse qui décroît exponentiellement à chaque répétition et se rétablit avec le temps (utilisé pour la détection de nouveauté sur robot mobile) | **F** |
| Tempérament (semaines) | quatre traits lents (affectueux, joueur, curieux, prudent), moyennes glissantes sur des semaines des événements vécus, bornés, qui modulent les poids des choix comme les humeurs ; projets de « personnalité qui se développe » en recherche, sans résultat transposable chiffré | **F** techniquement, **M** sur l'effet perçu |
| Caprices | appels sans besoin, fréquence apprise de la réponse (renforcement simple), plafonnée | **F** |
| Félicitations | renforcement de la préférence pour l'action félicitée (poids d'un choix augmenté, borné, qui décroît) | **F** |
| Stades et âge | horloge depuis la naissance + jalons vécus | **F** |
| Rythme de la journée | heure locale, heure de coucher réglable | **F** |

## Garde-fous (principes des cas d'utilisation)

Pas de mort, pas de culpabilité, pas de notifications, pas de punition, réversible, honnête, local. Ces garde-fous sont
des exigences vérifiables ([`../exigences/ethique-vie-privee.md`](../exigences/ethique-vie-privee.md)).

## Sources

- [Tamagotchi (Wikipedia)](https://en.wikipedia.org/wiki/Tamagotchi) ; [Care (Tamagotchi
  Wiki)](https://tamagotchi.fandom.com/wiki/Care) ;
  [Tamagotchi Connection](https://en.wikipedia.org/wiki/Tamagotchi_Connection) ; [Tamagotchi
  effect](https://en.wikipedia.org/wiki/Tamagotchi_effect).
- [Furby (Wikipedia)](https://en.wikipedia.org/wiki/Furby).
- [Anki makes its robot way more needy (Engadget,
  2017)](https://www.engadget.com/2017/09/12/anki-cozmo-needs-global-debut/).
- [I don't Want You to Die: child-robot companionship](https://arxiv.org/html/2510.26080) ;
  [Identifying dark patterns in social robot
  behavior](https://www.deceptive.design/articles/identifying-dark-patterns-in-social-robot-behavior).
- [Sung et al., Domestic Robot Ecology (6 mois, 30 foyers)](https://faculty.cc.gatech.edu/~beki/j16.pdf) ;
  [Long-term evaluation of a social robot in real
  homes](https://research-portal.uu.nl/en/publications/long-term-evaluation-of-a-social-robot-in-real-homes/).
- [Marsland et al., Novelty Detection on a Mobile Robot Using Habituation](https://arxiv.org/pdf/cs/0006007).
- [Personality Development of Robots Through Long-Term Interaction with Users
  (Keio)](https://sr.sfc.keio.ac.jp/www/en/?p=1155).
- PyCozmo : `docs/specs/needs.md`, `docs/specs/mood.md`.
