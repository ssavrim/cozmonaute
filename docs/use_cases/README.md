# Cas d'utilisation : un Cozmo plus réaliste

*Ce que la personne vit avec Cozmo, cas par cas, un fichier par thème. Complète la
[feuille de route](../ROADMAP-REALISME.md) ; rien ici n'est implémenté au-delà de ce qui est marqué « existe ». État du
code au 24 novembre 2026.*

Chaque cas indique : la **situation**, ce que **voit** la personne, ce qui change **selon l'état et la mémoire** de
Cozmo, ce qui **existe** déjà ou reste **à faire**, et l'**étape** de la feuille de route. Les règles de sécurité
s'appliquent partout : tout mouvement passe par la protection commune
([`protection-mouvements.md`](../specs/protection-mouvements.md)) et Arrêt reste toujours opérant.

## Vue d'ensemble

| # | Cas | Statut | Étape |
|---|-----|--------|-------|
| **A** | **[Naissance et vie quotidienne](a-naissance-quotidien.md)** | | |
| A1 | Premier éveil | nouveau | 4 |
| A2 | Réveil de tous les jours | partiel | 1 |
| A3 | Retrouvailles après une longue absence | nouveau | 3 |
| A4 | Fatigue et sommeil | existe | 1 |
| **B** | **[Personnes](b-personnes.md)** | | |
| B1 | Un visage connu : curieux et enjoué | partiel | 4 |
| B2 | Un visage inconnu : méfiant et timide, puis apprivoisé | nouveau | 4 |
| B3 | Faire connaissance | partiel | 4 |
| B4 | Quelqu'un de trop près | existe | 1 |
| B5 | Quelqu'un qui s'en va | existe | 1 |
| B6 | Plusieurs personnes | nouveau | 4 |
| **C** | **[Mains et toucher](c-mains-toucher.md)** | | |
| C1 | Une main tendue : peur ou curiosité | nouveau | 6 |
| C2 | Taper dans la main avec son bras | nouveau | 6 |
| C3 | Gestes appris : stop, viens, tourne | nouveau | 6 |
| C4 | Être touché | partiel | 1 |
| C5 | Être soulevé, porté, retourné | existe | 1 |
| **D** | **[Regard et attention](d-regard-attention.md)** | | |
| D1 | Les yeux suivent un objet ou un doigt | nouveau | 4 |
| D2 | La tête et le corps suivent ce qui sort du champ | partiel | 4 |
| D3 | Suivre un objet en se déplaçant | nouveau | 4 |
| D4 | Remarquer un changement | nouveau | 2 |
| **E** | **[Cubes](e-cubes.md)** | | |
| E1 | Découvrir un cube | partiel | 4 |
| E2 | Se connecter à un cube et changer sa couleur | partiel | 4 |
| E3 | Sursauter quand on tapote ou secoue un cube | partiel | 4 |
| E4 | Le cube qu'on lui prend | partiel | 1 |
| E5 | Manipuler : pousser, rouler, porter | existe | — |
| E6 | Apprendre à pousser | nouveau | 7 |
| E7 | Empiler | nouveau | 8 |
| **F** | **[Jeux](f-jeux.md)** | | |
| F1 | Réflexes au cube | existe | — |
| F2 | Cache-cache du cube | nouveau | 2 |
| F3 | Réveille-moi : secouer le cube | nouveau | 4 |
| F4 | Suite de couleurs | nouveau | 4 |
| **G** | **[Espace](g-espace.md)** | | |
| G1 | Explorer la table sans tomber | existe | — |
| G2 | Retourner à son chargeur | existe | — |
| G3 | Se retrouver après avoir été déplacé | partiel | 2 |
| **H** | **[Apprentissage et progrès](h-apprentissage.md)** | | |
| H1 | Découvrir son corps | nouveau | 4 |
| H2 | Apprendre une couleur montrée | nouveau | 6 |
| H3 | Voir ses progrès | nouveau | 7 |
| **I** | **[Mémoire et assistant](i-memoire-assistant.md)** | | |
| I1 | Se souvenir de ce qu'on a fait ensemble | nouveau | 3 |
| I2 | Interroger la mémoire de Cozmo avec un assistant | nouveau | 3 |
| I3 | Faire oublier, faire renaître | nouveau | 3 |
| I4 | Demander une séquence à l'assistant | existe | — |
| **J** | **[Sécurité visible](j-securite.md)** | | |
| J1 | Arrêter Cozmo à tout moment | existe | — |
| J2 | Le bord de la table | existe | — |
| J3 | Batterie faible | existe | — |

## Points ouverts

- **Une mémoire par robot** : la naissance (A1) se joue une fois par robot ; la mémoire doit donc être rangée par robot
  (par exemple par numéro de série), ce que [`memoire.md`](../specs/memoire.md) ne précise pas encore.
- **Nom de Cozmo** : où le garder, et qui le choisit (A1).
- **Voix** : prononcer le nom d'une personne suppose une synthèse vocale disponible et réglée.
- **Main tendue et regard** : faisabilité à mesurer à l'étape 0 (détection d'une main et latence de la voie caméra).
- Les cas marqués « existe » ont été vérifiés dans le code, pas sur le robot dans le cadre de ce document.
