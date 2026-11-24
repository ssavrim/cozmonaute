# Langue des signes

*Étude de faisabilité. Cozmo peut-il reconnaître quelques signes de LSF (M1, M2, M3) et des lettres de l'alphabet
(M4), avec sa caméra, et comment le faire de façon acceptable pour les personnes sourdes ?*

## Ce qu'est la tâche

- Une langue des signes n'est pas une suite de gestes : elle a sa grammaire, utilise l'espace, les expressions du
  visage et la posture. **Traduire** la LSF est hors de portée de ce projet, et le promettre serait trompeur.
- Ce qui est envisageable : la **reconnaissance de signes isolés**, un à la fois, dans un **petit vocabulaire** appris
  avec la personne qui signe.

## Ce que dit la recherche

| Résultat | Source |
|----------|--------|
| Signes isolés de la langue des signes brésilienne : **0,94** (20 signes, 12 personnes) et **0,91** (56 signes, 5 personnes) en évaluation sur une personne jamais vue, à partir de 80 points MediaPipe (mains, corps, lèvres) ; les 543 points complets font **moins bien** (0,70) | [Proper Body Landmark Subset… (LIBRAS)](https://arxiv.org/html/2510.24887v3) |
| Langue des signes flamande, 292 signes, 11 personnes de test : **≈ 46 %** avec les points MediaPipe, mieux que les modèles sur l'image ; normaliser les points et combler les trous compte beaucoup | [Towards the extraction of robust sign embeddings…](https://ar5iv.labs.arxiv.org/html/2306.17558) |
| Gestes personnalisés appris sur une démonstration : 90 à 94 % pour 2 à 4 gestes, avec une classe « fond » qui rejette les autres mouvements | [Vision-Based Hand Gesture Customization…](https://arxiv.org/html/2402.08420v2) |
| Lettres statiques de l'alphabet (langue des signes américaine) reconnues à plus de 99 % sur les points de la main, mais seulement sur des images du même jeu de données ; lettres en mouvement exclues ; lettres proches (A, M, N, S, T) confondues | [An Open-Source ASL Fingerspell Recognition…](https://arxiv.org/pdf/2408.09311) |
| Pour des humains qui signent, une vidéo en 320×240 reste compréhensible ; 10 images/s a même été mieux noté que 15 à bas débit ; la taille d'affichage ne change pas la compréhension, la fréquence si | [Tran et al., ASSETS 2013](https://mobileasl.cs.washington.edu/downloads/assets13-tran.pdf) |

**Données LSF** : le jeu de données francophone accessible (LSFB-ISOL, licence non commerciale) est en langue des signes
de **Belgique francophone**, pas en LSF ; les corpus LSF publics sont petits. Un modèle indépendant de la personne, en
LSF, n'est donc pas réaliste ici : la reconnaissance passe par l'**apprentissage avec la personne de la maison**.

## Contraintes propres à Cozmo

- **Cadrage** : la caméra est posée sur la table et regarde vers le haut ; l'espace de signation (du visage à la
  taille, d'une épaule à l'autre) fait ≈ 60 × 60 cm. Avec un champ de 58° × 45°, il faut ≈ 0,8 à 1 m pour tout cadrer.
- **Détail des mains** : à 1 m, une paume fait ≈ 26 px et un doigt ≈ 5 px ([`vision.md`](vision.md)) : la forme précise
  des doigts se perd ; le **mouvement**, l'**emplacement** par rapport au corps et la forme grossière de la main restent
  exploitables. D'où un vocabulaire choisi pour être distinct par ces indices.
- **15 images/s** : moitié moins que les jeux de données publiés (≈ 30) ; suffisant pour l'œil humain, à mesurer pour
  la machine.
- **Calcul** : mains + corps + lèvres à chaque image (MediaPipe Holistic ou mains + pose) ; plus lourd que les mains
  seules ([`latences.md`](latences.md), charge à mesurer).
- **Adressé ou non** : des personnes qui signent entre elles ne parlent pas à Cozmo ; ne réagir que si la personne est
  tournée vers lui (orientation du visage et du corps).

## Acceptabilité

- L'Union européenne des sourds demande des outils **co-conçus avec les personnes sourdes**, qui **complètent sans
  remplacer** les interprètes, avec un **consentement éclairé** sur les données des personnes qui signent et sans
  déformer la langue.
- Une enquête auprès de personnes sourdes et malentendantes : soutien conditionnel ; crainte d'outils imprécis, de
  projets menés sans elles, d'un remplacement des interprètes ; demande de « rien sur nous sans nous ».
- Conséquences : le vocabulaire et la mise en scène sont choisis **avec** des personnes sourdes signantes ; Cozmo
  n'est jamais présenté comme traducteur ; seuls les points (pas la vidéo) sont gardés, localement ; le signe nominal
  de Cozmo est donné par une personne sourde.

## Verdicts

| Exigence | Verdict |
|----------|---------|
| 10 à 20 signes isolés appris avec la personne (3 à 5 démonstrations), reconnus jusqu'à ≈ 1 m, avec rejet | **M** |
| Signes reconnus pour une personne qui ne les a pas enregistrés, en LSF | **N** (pas de données LSF adaptées ; hors périmètre) |
| Ne réagir qu'aux signes adressés à Cozmo | **M** |
| Cadrer la personne (tête relevée, petit recul) | **M** (angle de tête et distance à mesurer) |
| Lettres statiques de l'alphabet de près (≤ 40 cm) | **M** |
| Épeler vite ou de loin, lettres en mouvement | **N** |
| Garder seulement les points, localement, avec accord ; co-conception | **F** pour les données ; **C** pour la co-conception (trouver des personnes sourdes qui acceptent d'y participer) |
| Traduire la LSF | **N** — hors périmètre, jamais promis |

## Sources

- [Proper Body Landmark Subset Enables More Accurate and 5X Faster Recognition of Isolated Signs in LIBRAS](https://arxiv.org/html/2510.24887v3).
- [Towards the extraction of robust sign embeddings for low resource sign language recognition](https://ar5iv.labs.arxiv.org/html/2306.17558).
- [LSFB-ISOL (Hugging Face)](https://huggingface.co/datasets/ppoitier/lsfb-isol) ; [LSFB-CONT and LSFB-ISOL](https://researchportal.unamur.be/fr/publications/lsfb-cont-and-lsfb-isol-two-new-datasets-for-vision-based-sign-la) ;
  [Dicta-Sign-LSF-v2](https://www.sign-lang.uni-hamburg.de/lr/compendium/corpus/dictasignlsfv2.html).
- [An Open-Source American Sign Language Fingerspell Recognition and Semantic Pose Retrieval Interface](https://arxiv.org/pdf/2408.09311).
- [Tran et al., intelligibilité de la vidéo en langue des signes (ASSETS 2013)](https://mobileasl.cs.washington.edu/downloads/assets13-tran.pdf).
- [EUD, Ethical Framework on AI and Sign Language (2025)](https://eud.eu/wp-content/uploads/2025/07/ETHICAL-FRAMEWORK-ON-AI-AND-SIGN-LANGUAGE.pdf).
- ["Nothing about us without us": Perspectives of Global Deaf and Hard-of-hearing Community Members on Sign Language Technologies](https://arxiv.org/pdf/2512.08839).
