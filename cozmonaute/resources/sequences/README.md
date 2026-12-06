# Catalogue des séquences propres

Ce dossier contient les chorégraphies de Cozmonaute, indépendantes des ressources
Anki. `catalogue.json` indexe les fichiers, dans l’ordre de présentation, et les
alias. Chaque fichier décrit une séquence ou un signal sonore. Ils sont livrés
avec le paquet Python et restent disponibles sans `--resources`.

Le modèle s’inspire des clips des `.bin` Anki : un identifiant et des pistes de
points clés horodatés, avec une durée pour les mouvements. Les `.bin` locaux sont
des conteneurs FlatBuffers, déjà lus par PyCozmo ; ce catalogue conserve des
sources JSON éditables pour les visages propres (œil masqué, étincelle, etc.) et
les sons synthétisés. Il ne contient aucune donnée extraite des animations Anki.

## Une séquence

```json
{
  "version": 1,
  "id": "rea:exemple",
  "label": "Un regard curieux",
  "kind": "animation",
  "face_renderer": "procedural",
  "tracks": {
    "face": [
      {"at_ms": 0, "params": {}},
      {"at_ms": 300, "params": {"look": 0.7}},
      {"at_ms": 900, "params": {}}
    ],
    "head": [{"at_ms": 300, "duration_ms": 400, "angle_deg": 10}],
    "lift": [],
    "sound": [{"at_ms": 300, "tone": {"start_hz": 440, "end_hz": 660, "ms": 180}}],
    "lights": [{"at_ms": 0, "level": 2}, {"at_ms": 900, "level": 0}]
  }
}
```

- `kind: animation` expose la séquence dans le catalogue public ; `lifecycle`
  réserve son usage au cycle de vie et `companion` aux réactions de session
  (spectacle cadeau, réponse au nom), sans entrée dans le Studio. Le champ `lifecycle` relie une séquence à
  `wake`, `sleep`, `reunion` ou `birth:<variante>` ; les variantes de naissance
  sont découvertes à partir de ce champ. L’alias historique `rea:naissance`
  est déclaré dans l’index, avec la transition `birth`.
- `face_renderer: procedural` utilise les paramètres `lid`, `lower`, `droop`,
  `look`, `height`, `width`, `shift_x`, `shift_y`, les paramètres d’un œil dans
  `left`/`right`, et `dark`, `hide_left`, `hide_right`, `offset_y`, `sparks`.
  Les étincelles sont des triplets `[x, y, rayon]` sur l’image 128 × 32.
  `rectangles` conserve les anciens visages simples (`openness`, `offset`).
- Toutes les pistes sont triées par `at_ms`. La piste `face`, obligatoire,
  commence à 0 ; les autres peuvent être absentes. Chaque point donne un état
  complet du visage : les paramètres omis reprennent leur valeur neutre.
- `head` donne un angle en degrés et `lift` une hauteur en millimètres, avec
  `duration_ms`. Le mode `still` retire ces deux pistes, en gardant les yeux,
  les lumières et le son. Aucune piste de chenilles n’est acceptée.
- `tone` donne les fréquences initiale et finale et la durée `ms` ; `level`,
  `vibrato`, `noise` et `seed` sont facultatifs. La graine rend le son reproductible.
- `lights.level` conserve le niveau de bleu de la bibliothèque existante, de
  0 à 255, appliqué aux cinq lumières du dos.

Le lecteur vérifie le format, les pistes, les temps (0 à 30 s), les angles
(−25° à 44,5°), les hauteurs (32 à 92 mm), les paramètres de visage et de son
avant compilation. Les séquences procédurales utilisent la même grille de 33 ms
que précédemment ; le transport lit les animations à 30 trames/s. Les deux
visages rectangulaires conservent leurs horodatages historiques.

## Un signal sonore

Les fichiers `signal_*.json`, de type `sound`, décrivent une suite de fréquences,
le niveau, la durée d’une note, le silence entre notes et les durées d’attaque et
de relâchement. Les durées y sont données en échantillons, à la fréquence audio
du robot (22 320 Hz), pour conserver exactement les signaux historiques. Un
signal et une animation peuvent partager un identifiant : les deux catalogues
sont distincts.

## Ajouter ou modifier

1. Modifier le JSON concerné, ou créer un fichier et ajouter son nom à `files`
   dans `catalogue.json`. Aucune fonction Python de chorégraphie n’est nécessaire.
2. Relancer l’application : l’index est chargé une fois au démarrage. Le
   catalogue peut donc être inspecté sans rendre les images ni synthétiser le son.
3. Exécuter les tests du catalogue, des médias et du cycle de vie avant un essai
   sur le robot. Une erreur cite le fichier concerné.

`sequences.py` compile les pistes ; `sequence_render.py` dessine les visages et
synthétise les tons ; `sequence_catalog.py` charge et valide les ressources.
Les tests `sequences-v1-wire.json` figent les trames produites avant cette
migration (révision `f86f5c1`). Si une chorégraphie change volontairement, ses
empreintes de référence doivent être revues avec le rendu correspondant.

Ce format conserve la lecture actuelle par points clés. Les courbes, les
mélanges et la modulation décrits dans `docs/specs/animations-sons.md` restent
des évolutions distinctes.
