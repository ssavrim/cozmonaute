# Cas d'utilisation : un Cozmo plus réaliste

*Ce que la personne vit avec Cozmo, cas par cas, un fichier par thème. Complète la
[feuille de route](../ROADMAP-REALISME.md) ; rien ici n'est implémenté au-delà de ce qui est marqué « existe ». État du
code au 24 novembre 2026.*

## Principes

Tirés des leçons des animaux virtuels et des robots compagnons (voir
[`faisabilite/personnage.md`](../faisabilite/personnage.md)) :

1. **Pas de mort, pas de maladie, pas de perte** : négliger Cozmo le rend moins disponible, jamais en danger.
2. **Pas de culpabilité** : une absence n'est jamais punie ; aucune notification ne réclame la personne ; Cozmo
   pardonne.
3. **Pas de punition** : on félicite, on ne gronde pas ; un arrêt n'est pas une punition.
4. **Réversible** : un tempérament, un besoin, un caprice peuvent toujours évoluer dans l'autre sens.
5. **Honnête** : Cozmo ne prétend pas comprendre ce qu'il ne comprend pas ; l'interface explique ses choix.
6. **Local et durable** : tout fonctionne sans serveur ; ses données restent sur la machine et la personne peut les
   effacer.
7. **Sûr** : tout mouvement passe par la protection commune ; Arrêt reste toujours opérant.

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
| B7 | Faire un cadeau | nouveau | 4 / 7 |
| B8 | L'appeler par son nom | partiel | 4 |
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
| I5 | Rencontrer un autre Cozmo | nouveau | exploratoire |
| **J** | **[Sécurité visible](j-securite.md)** | | |
| J1 | Arrêter Cozmo à tout moment | existe | — |
| J2 | Le bord de la table | existe | — |
| J3 | Batterie faible | existe | — |
| **K** | **[Soins et besoins](k-soins-besoins.md)** | | |
| K1 | Ses besoins : se reposer, jouer, être entretenu | partiel | 4 |
| K2 | Les caprices | nouveau | 4 |
| K3 | Le féliciter | nouveau | 4 |
| K4 | Grandir selon la façon dont on s'occupe de lui | nouveau | 4 |
| K5 | Une absence sans culpabilité | nouveau | 3 |
| K6 | Partir en vacances | nouveau | 3 |
| **L** | **[Le temps qui passe](l-temps.md)** | | |
| L1 | Son âge et ses stades | nouveau | 4 |
| L2 | Apprendre à parler | partiel | 4 |
| L3 | Le rythme de la journée | nouveau | 4 |
| L4 | Anniversaires et étapes | nouveau | 4 |
| L5 | Débloquer jeux et tours | partiel | 7 |
| L6 | Son journal de vie | nouveau | 3 |
| **M** | **[Langue des signes](m-langue-des-signes.md)** | | |
| M1 | Comprendre quelques signes | nouveau | 6 |
| M2 | Lui apprendre un signe | nouveau | 6 |
| M3 | Il remarque qu'on lui signe | nouveau | 6 |
| M4 | Épeler avec l'alphabet | nouveau | exploratoire |
| **N** | **[Expression : animations et sons propres](n-expression.md)** | | |
| N1 | Vivant dès la première connexion | partiel | 1–4 |
| N2 | Jamais deux fois la même chose | nouveau | 4 |
| N3 | L'expression suit l'humeur et l'âge | nouveau | 4 |
| N4 | Sa voix sans mots | nouveau | 4 |
| N5 | Des transitions sans à-coups | nouveau | 4 |
| N6 | Il annonce ce qu'il va faire et réagit au résultat | nouveau | 4 |
| N7 | Créer ou modifier une animation ou un son | partiel | 4 |

## Exigences et faisabilité

Chaque cas est couvert par des [exigences](../exigences/README.md) vérifiables, dont la faisabilité est étudiée dans
[`../faisabilite/`](../faisabilite/README.md) ; la [traçabilité](../exigences/tracabilite.md) donne, pour chaque cas,
ses exigences et leur verdict. Les études ont résolu les points ouverts précédents :

- **Mémoire par robot** : PyCozmo reçoit le numéro de série du robot ; une mémoire par robot (MEM-01).
- **Nom de Cozmo** : proposé à la naissance, gardé dans la mémoire du robot (IHM-03).
- **Voix** : eSpeak NG sait babiller, dire des mots et des prénoms (VIE-05) ; l'écoute du nom doit rester locale
  (ETH-06).
- **Main tendue et regard** : main détectable jusqu'à environ 60 cm (à mesurer) ; les yeux ne suivront vraiment un doigt
  qu'avec un mode « visage réactif » dans PyCozmo (REG-05).

Les cas marqués « existe » ont été vérifiés dans le code, pas sur le robot dans le cadre de ce document.
