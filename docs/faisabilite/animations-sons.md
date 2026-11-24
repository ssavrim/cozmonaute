# Animations et sons propres

*Étude de faisabilité. Cozmonaute (ou PyCozmo) peut-il créer ses propres animations et sons, réalistes et fluides,
adaptés au robot, sans coût de performance ni dépendance aux ressources de l'application Cozmo ? Cas : N1–N7, et tous
les cas qui jouent une réaction.*

## Ce qui existe (vérifié dans le code au 24 novembre 2026)

- **Cozmonaute** : 4 animations propres (yeux rectangulaires dessinés, lumières) et 3 sons propres (deux sons purs avec
  enveloppes) ; des **créations** qui assemblent des morceaux d'animations des ressources préparées, des points clés de
  tête, de bras et de lumières (sans visage ni courbes) et des sons à variantes ; tout le reste vient des ressources de
  l'application, préparées par la personne.
- **PyCozmo** :
  - format d'animation avec pistes de tête, de bras, de corps (vitesse et rayon), de visage procédural, d'images du
    visage, de lumières, de son et d'événements ; les pistes de tête et de bras ont une durée et une **variabilité** ;
  - visage procédural : position, échelle et angle du visage, paramètres de chaque œil et des paupières, 25 expressions
    toutes faites (neutre, colère, tristesse, joie, surprise, dégoût, peur, supplication…), clignements et saccades,
    **interpolation linéaire** seulement ;
  - commandes directes de tête et de bras avec vitesse maximale **et accélération** ;
  - son : trames de 744 échantillons, µ-law 8 bits, 30 trames/s (≈ 22,3 kHz), envoyées dans le même flux que le visage
    (synchronisation à la trame près), avec 14 trames d'avance ;
  - limites : tête de −25° à 44,5°, bras de 32 à 92 mm, roues jusqu'à 200 mm/s, voie de 45 mm.

## Mesures faites ici

Sur la machine de cet environnement (2 cœurs Xeon à 2,1 GHz) :

| Opération | Coût |
|-----------|------|
| Rendu d'un visage procédural (128×64) | 0,2 ms |
| Encodage d'une trame son pour le robot (744 échantillons) | 0,18 ms (budget : 33 ms par trame) |
| Synthèse d'une seconde de vocalisation (hauteur variable, 3 harmoniques, enveloppe, numpy) | 1,1 ms |

**Conclusion** : générer visage et son à chaque trame coûte moins de 1 % du temps disponible ; la performance n'est
pas un obstacle. **F**.

## La technique d'Anki, d'après les sources publiques

- Animateurs formés au cinéma d'animation, travaillant dans Maya avec un modèle du robot qui respecte la physique
  réelle (« pas de triche ») ; données d'animation et de son envoyées en flux au robot ; corrections par programme
  quand le réel l'exigeait (présentation à la GDC 2017).
- Animations **non linéaires** : des réactions choisies par des arbres de décision selon les perceptions, et les 12
  principes de l'animation (écrasement et étirement, exagération…).
- Son : la voix de Cozmo est la voix d'un concepteur sonore, échantillonnée et modifiée en hauteur ; **15 variantes**
  pour les répliques simples, parce que la répétition « casse la magie » ; un gestionnaire d'humeur à 9 émotions pilote
  comportements et sons ; bruits mécaniques liés à la vitesse des moteurs ; intergiciel audio Wwise.

Ce qu'on en retient : **contraintes physiques dans l'outil**, **variations nombreuses**, **humeur qui module**,
**son synchronisé à l'animation** ; pas les données ni les sons eux-mêmes.

## Ce que dit la recherche

- **Principes d'animation pour robots** : l'anticipation rend un robot plus attirant et ses intentions plus sûres à lire
  (+0,5 point sur 7) ; une réaction au résultat le fait paraître plus intelligent (+0,9 point) (Takayama, Dooley, Ju,
  2011, 273 personnes, vidéos d'un PR2). Une revue de 27 études relève surtout l'effet des actions secondaires (petits
  mouvements d'yeux, mouvement de repos) sur l'identification des émotions.
- **Mouvement physique** : un mouvement de robot doit être continu en accélération (C2), et sans à-coups d'accélération
  (C3) dans l'espace ; des consignes en escalier font vibrer les moteurs ; un filtre à deux paramètres de « caractère »
  (souplesse, réactivité) donne des personnalités différentes sous les mêmes limites ; couches et mélanges partiels par
  articulation ; jouer la même animation plus vite ou plus lentement change l'énergie perçue ; respiration et
  clignements au repos évitent l'air figé (Nutty, 2019).
- **Sons non verbaux** : les enfants classent les sons d'un robot en catégories nettes (joyeux, triste, en colère,
  effrayé, surpris, fatigué) et saisissent rarement les nuances : il faut des catégories **bien distinctes** (Read et
  Belpaeme).

## Contraintes propres à Cozmo

| Contrainte | Conséquence | Verdict |
|------------|-------------|---------|
| Écran 128×32 effectifs | expressions par la forme des yeux et des paupières, mouvements amples ; pas de détails fins | **F** |
| Visage et son envoyés avec 14 trames d'avance | une animation se planifie à l'avance ; une interruption ne se voit qu'après l'avance, sauf mode visage réactif | **C** ([`latences.md`](latences.md)) |
| Moteurs de tête et de bras : vitesse et accélération maximales réelles inconnues | limites à mesurer, puis appliquées par le format | **M** |
| Haut-parleur minuscule, 8 bits | bande utile et volume à mesurer ; sons conçus dans cette bande, sans saturation | **M** |
| Roues dans une animation | même protection que les autres mouvements (SEC-01) | **F** |
| Ressources de l'application facultatives | bibliothèque propre pour toutes les réactions ; effort de création important | **F** (effort) |

## Répartition proposée

- **PyCozmo** (capacité générique, spec en anglais dans `docs/specs/` lors de l'implémentation) : format d'animation
  propre et sa validation contre les limites du robot, courbes d'interpolation, visage procédural par points clés,
  couches et mélanges, synthèse de sons (vocalisations, signaux), compilation vers le flux existant.
- **Cozmonaute** (produit) : la bibliothèque de réactions et de sons, leur modulation par l'humeur, le tempérament et le
  stade, l'éditeur de créations et son aperçu.

## Verdicts

| Exigence | Verdict |
|----------|---------|
| Format propre, courbes, visage par points clés, couches, variation, modulation | **F** |
| Coût de génération négligeable | **F** (mesuré) |
| Limites des moteurs respectées | **M** (à mesurer) |
| Sons adaptés au haut-parleur | **M** (bande et volume à mesurer) |
| Émotions reconnues sans explication (animation et son) | **M** (protocole de lisibilité) |
| Interruption qui se voit vite | **C** (mode visage réactif) |
| Bibliothèque propre couvrant toutes les réactions | **F** (effort) |

## Sources

- [At GDC 2017, get engineering insights from folks who used animation to bring a toy robot to life](https://gamedeveloper.com/programming/at-gdc-2017-get-engineering-insights-from-folks-who-used-animation-to-bring-a-toy-robot-to-life).
- [Animating the Future: Meet the Cartoonists Giving Life to Anki's Adorable Robot, Vector](https://medium.com/kickstarter/animating-the-future-meet-the-cartoonists-giving-life-to-ankis-adorable-robot-vector-1def073de502).
- [Sound for Robots: an interview with Sr. Sound Designer Ben Gabaldon](https://designingsound.org/2016/11/15/sound-for-robots-an-interview-with-sr-sound-designer-ben-gabaldon/).
- [The Little Robot That Could: Wwise Interactive Audio Brings Cozmo to Life](https://blog.audiokinetic.com/en/interactive-audio-brings-cozmo-to-life).
- [Takayama, Dooley, Ju, Expressing thought: improving robot readability with animation principles](https://www.wendyju.com/publications/151r-takayama.pdf).
- [Animation Techniques in Human-Robot Interaction User Studies: a Systematic Literature Review](https://ar5iv.arxiv.org/html/1812.06784).
- [Nutty-based Robot Animation — Principles and Practices](https://arxiv.org/pdf/1904.02898).
- [Beep Boop: Teaching robots to communicate like R2-D2 (IEEE Spectrum)](https://spectrum.ieee.org/beep-boop-teaching-robots-to-communicate-like-r2d2) ;
  [People Interpret Robotic Non-linguistic Utterances Categorically](https://researchportal.plymouth.ac.uk/en/publications/people-interpret-robotic-non-linguistic-utterances-categorically/).
- Code de PyCozmo (`anim_encoder.py`, `procedural_face.py`, `audio.py`, `robot.py`, `protocol_encoder.py`) et de
  Cozmonaute (`sequences.py`, `creations.py`, `media.py`).
