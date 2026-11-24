# Modèle du monde

*Étude de faisabilité de [`modele-monde.md`](../specs/modele-monde.md). Cas : D4, E4, F2, G3, E7, B7.*

## Questions

1. Peut-on dire honnêtement où est un objet qu'on ne voit pas ?
2. Les positions sont-elles assez précises pour chercher, empiler, revenir ?
3. Que devient tout cela quand le robot est soulevé ou redémarré ?

## Ce que dit la recherche

- Le **filtre de permanence des objets** (2024) part du principe que la perception sera toujours défaillante : quand un
  objet disparaît, il prédit sa position s'il bougeait, l'associe à un objet qui l'occulte s'il était immobile, et
  **augmente son incertitude** tant qu'il reste caché ; il garde plusieurs hypothèses quand deux occultants sont
  plausibles, et signale une incertitude trop forte pour que le robot change de comportement. Notre modèle à quatre
  états en est une version simple : même idée d'incertitude explicite, sans filtre particulaire.
- L'**ancrage perceptif** (relier un symbole « cube 2 » à ses observations successives) et le maintien d'un monde fiable
  en tenant compte des actions du robot sont des problèmes classiques ; pour trois cubes identifiés par leurs marqueurs
  et leur radio, l'association est triviale.

## Précision

- **Marqueurs** : 25 mm, soit 24 px à 30 cm et 12 px à 60 cm. L'erreur de pose des marqueurs croît avec la distance et
  l'angle ; une pose de face est ambiguë. Ordre de grandeur attendu : quelques millimètres à 30 cm, centimètres à
  60 cm (**M**, à mesurer à l'étape 0 avec une règle).
- **Odométrie** : dérive avec la distance parcourue et les rotations ; elle se recale sur le chargeur (marqueur).
- **Hauteur** (piles) : la pose 3D du marqueur donne une hauteur ; l'écart attendu entre deux cubes empilés est de
  44 mm, très supérieur à l'erreur probable sous 40 cm : **C** (garder la hauteur, aujourd'hui jetée).

## Verdicts

| Exigence | Verdict |
|----------|---------|
| États observé, connu, déplacé, inconnu ; réponses honnêtes | **F** |
| Invalidation au soulèvement et au changement de repère | **F** (le repère d'odométrie est connu) |
| Positions relatives au chargeur, revalidées après redémarrage | **F** si le chargeur est revu ; sinon la position reste un souvenir |
| Chercher d'abord au dernier endroit vu | **F** |
| Relation « sur » | **C** (hauteur gardée, contre-exemples du protocole) |
| Incertitude chiffrée en mm | **M** (coefficients à mesurer) |

## Sources

- [Object Permanence Filter for Robust Tracking with Interactive Robots](https://arxiv.org/abs/2403.08231).
- [Maintaining a Reliable World Model using Action-aware Perceptual Anchoring](https://arxiv.org/pdf/2107.03038).
- [Investigation of ArUco Marker Placement for Planar Indoor Localization](https://arxiv.org/html/2509.17345v3).
