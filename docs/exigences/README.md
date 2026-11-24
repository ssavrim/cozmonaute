# Exigences

*Ce que Cozmonaute doit faire pour couvrir les [cas d'utilisation](../use_cases/README.md), sous une forme
vérifiable. Un cas peut être couvert par plusieurs exigences, et une exigence servir plusieurs cas. Rien n'est
implémenté au-delà de ce qui est marqué « existe ». État au 24 novembre 2026.*

## Forme d'une exigence

```
### PERS-03 — Titre court
Énoncé : « Cozmonaute doit … », une seule chose vérifiable.
- Cas : … · Priorité : … · Vérification : … · Faisabilité : … · Spec : …
```

| Champ | Valeurs |
|-------|---------|
| Priorité | **P1** indispensable (sécurité, boucle de continuité, principes) · **P2** important · **P3** souhaitable ou exploratoire |
| Vérification | **T** test hors robot (traces, robot simulé) · **R** essai sur robot · **M** mesure selon [`protocoles-evaluation.md`](../specs/protocoles-evaluation.md) · **I** relecture ou inspection |
| Faisabilité | **F**, **C**, **M**, **N** (voir [`../faisabilite/README.md`](../faisabilite/README.md)), avec l'étude qui fonde le verdict |

## Domaines

| Fichier | Préfixe | Contenu |
|---------|---------|---------|
| [`securite.md`](securite.md) | SEC | protection commune, arrêt, bords, batterie |
| [`perception.md`](perception.md) | PER | visages, mains, gestes, objets, couleurs, signaux des cubes, écoute du nom |
| [`regard.md`](regard.md) | REG | yeux, tête et corps qui suivent, attention |
| [`animation-son.md`](animation-son.md) | ANI | animations et sons propres : format, courbes, couches, variation, voix sans mots |
| [`personnage.md`](personnage.md) | PERS | humeurs, tempérament, besoins, caprices, félicitations, habituation |
| [`cycle-de-vie.md`](cycle-de-vie.md) | VIE | naissance, âge et stades, parole, rythme, anniversaires, absence, vacances |
| [`interactions.md`](interactions.md) | INT | personnes, mains, toucher, cadeaux, nom, autre Cozmo |
| [`cubes.md`](cubes.md) | CUB | réactions, lumières, manipulation, poussée, empilement |
| [`jeux.md`](jeux.md) | JEU | jeux existants et nouveaux |
| [`monde.md`](monde.md) | MON | objets vus, connus, déplacés ; repère |
| [`memoire.md`](memoire.md) | MEM | mémoire par robot, journal de vie, assistant, effacement |
| [`interface.md`](interface.md) | IHM | affichage des états, explications, réglages, progrès |
| [`ethique-vie-privee.md`](ethique-vie-privee.md) | ETH | principes, données personnelles |
| [`performance.md`](performance.md) | NF | latences, calcul, hors ligne, non-régression |

La [traçabilité](tracabilite.md) relie chaque cas à ses exigences et donne le bilan des verdicts.
