# Animations et sons propres

*Spécification du moteur d’expression à venir. Cas N1–N7 ([`../use_cases/n-expression.md`](../use_cases/n-expression.md)) ; étude
[`../faisabilite/animations-sons.md`](../faisabilite/animations-sons.md). Le moteur générique ira dans PyCozmo (avec
sa spec en anglais au moment de l'implémenter) ; la bibliothèque, la modulation et l'éditeur restent dans
Cozmonaute.*

Le [catalogue embarqué](../../cozmonaute/resources/sequences/README.md) est implémenté : les séquences propres,
les quatre naissances et les signaux sont des fichiers JSON, indexés dans `catalogue.json` et compilés par un
lecteur commun. Leur modèle de pistes horodatées s’inspire des clips FlatBuffers des `.bin` Anki, avec des sources
éditables pour nos visages et nos sons synthétisés. Cette extraction conserve les trames existantes. Le format
enrichi ci-dessous (courbes, couches, variation et modulation) reste à implémenter.

## But

Que chaque réaction de Cozmo ait une animation et un son **propres**, fluides, variés, modulés par son état, conformes
aux limites du robot, pour un coût négligeable, sans dépendre des ressources de l'application.

## Format d'une animation

Un document JSON, validé avant usage (erreurs en français, comme les créations actuelles) :

```json
{
  "kind": "animation", "name": "content_petit", "label": "Content (petit)",
  "duration_ms": 1400, "motion": false,
  "tracks": {
    "face":   [{"at": 0, "expr": "neutral"}, {"at": 300, "expr": "happiness", "ease": "back_out"},
               {"at": 1200, "expr": "neutral", "ease": "in_out"}],
    "eyes":   [{"at": 400, "dx": -6, "ease": "in_out"}, {"at": 800, "dx": 6}],
    "head":   [{"at": 0, "deg": 10}, {"at": 350, "deg": 25, "ease": "back_out"}, {"at": 1200, "deg": 10}],
    "lift":   [{"at": 300, "mm": 45}, {"at": 600, "mm": 32}],
    "lights": [{"at": 0, "rgb": [0, 40, 80], "ms": 300}],
    "sound":  [{"at": 280, "voice": {"emotion": "joie", "syllables": 2}}]
  },
  "variation": {"tempo": 0.1, "amplitude": 0.15, "pitch": 0.1},
  "modulation": true
}
```

| Piste | Points clés | Limites appliquées |
|-------|-------------|--------------------|
| `face` | expression nommée (25 de PyCozmo) ou paramètres du visage, mélange de deux expressions (`mix`) | paramètres bornés |
| `eyes` | décalage du regard (`dx`, `dy` en pixels), échelle, clignement | plage visible de l'écran |
| `head` | angle en degrés | −25° à 44,5° ; vitesse et accélération mesurées |
| `lift` | hauteur en mm | 32 à 92 mm ; vitesse et accélération mesurées |
| `body` | vitesse et rayon, seulement si `motion` | protection commune (SEC-01) |
| `lights` | couleur et durée des lumières du dos (et des cubes, avec leur identifiant) | — |
| `sound` | fichier propre, voix synthétisée (`voice`) ou signal (`tone`) | bande utile mesurée, sans saturation |
| `event` | repère nommé (pour synchroniser une action du compagnon) | — |

**Courbes** (`ease`) : `linear`, `in`, `out`, `in_out` (accélération puis freinage), `back_out` (léger dépassement puis
retour), `elastic_out` (rebond amorti), `step` (changement net, pour un clignement). Par défaut : `in_out`.

## Compilation vers le flux du robot

1. **Grille de 30 trames/s** : chaque piste est échantillonnée à chaque trame avec sa courbe.
2. **Visage** : un visage procédural rendu par trame (≈ 0,2 ms), envoyé comme image du visage.
3. **Tête et bras** : la courbe échantillonnée est découpée en segments d'au moins 66 ms envoyés comme points clés de
   tête et de bras avec durée ; un segment qui dépasse la vitesse ou l'accélération mesurées est allongé et l'écart
   signalé à la validation.
4. **Son** : synthèse à 22 320 Hz, normalisation, trames de 744 échantillons en µ-law, posées sur les mêmes trames que
   le visage (synchronisation exacte).
5. **Cache** : une animation compilée est gardée en mémoire pour un jeu de paramètres donné ; la variation se tire à la
   compilation (au plus quelques ms).

## Couches et mélanges

| Couche | Contenu | Priorité |
|--------|---------|----------|
| Fond | respiration de la tête (± 1°), clignements, saccades, petits mouvements, selon l'humeur | la plus basse |
| Regard | décalage des yeux et de la tête vers la cible d'attention ([`../exigences/regard.md`](../exigences/regard.md)) | ajouté au fond |
| Réaction | animation jouée | remplace le fond sur les pistes qu'elle utilise, garde les autres |
| Arrêt | visage neutre, moteurs arrêtés | absolue |

- **Entrée et sortie** : 100 à 200 ms de mélange entre la couche de fond et le début ou la fin de la réaction.
- **Interruption** : la réaction en cours est arrêtée à la trame suivante côté envoi ; la sortie se fait par un mélange
  de 100 ms vers le fond (sauf Arrêt : immédiat). Le délai visible dépend de l'avance du flux (REG-05).

## Variation et modulation

- **Variation** : à chaque lecture, tempo, amplitude des mouvements et hauteur du son sont tirés dans les bornes du
  document (par défaut ±10 %, ±15 %, ±10 %) ; les réactions fréquentes ont au moins 3 variantes.
- **Modulation** par l'état ([`etats-personnage.md`](etats-personnage.md)) :

| Source | Tempo | Amplitude | Hauteur du son |
|--------|-------|-----------|----------------|
| Joie, envie de jouer | ×1,0 à ×1,2 | ×1,0 à ×1,2 | +0 à +2 demi-tons |
| Fatigue, besoin de repos | ×0,7 à ×1,0 | ×0,7 à ×1,0 | −2 à 0 demi-ton |
| Prudence, méfiance | ×0,9 | ×0,8 | 0 |
| Stade bébé | ×0,8 | ×0,9, plus de variation | +3 demi-tons |

Toutes les valeurs sont bornées, puis les limites des moteurs s'appliquent après modulation.

## Voix sans mots

Une vocalisation est une suite de 1 à 6 syllabes :

| Paramètre | Rôle |
|-----------|------|
| durée | 60 à 400 ms par syllabe |
| contour de hauteur | 2 à 4 points (montant, descendant, en cloche, trille) |
| timbre | proportions d'harmoniques, formant (voyelle approximative), part de bruit |
| enveloppe | attaque et chute |
| vibrato | profondeur et vitesse |

Préréglages par émotion, choisis pour être **bien distincts** (les auditeurs classent par catégories) :

| Émotion | Contour | Tempo | Registre |
|---------|---------|-------|----------|
| Joie | montées rapides, trilles | rapide | haut |
| Curiosité | montée finale (question) | moyen | moyen |
| Surprise | saut vers le haut, court | très court | haut |
| Tristesse | descente lente, vibrato | lent | bas |
| Colère | courtes saccades, bruit | rapide | moyen-bas |
| Peur | trilles serrés, tremblement | rapide | haut |
| Fatigue | longue descente, souffle | très lent | bas |

Le babillage du stade bébé ([`../exigences/cycle-de-vie.md`](../exigences/cycle-de-vie.md)) utilise la synthèse
vocale (eSpeak NG) ; les vocalisations ci-dessus sont des sons non verbaux, utilisables à tout âge.

## Bibliothèque de Cozmonaute

Une réaction propre pour chaque réaction du compagnon, des jeux, du cycle de vie et des interactions (salut, curiosité,
joie, tristesse, surprise, peur, agacement, hésitation, sommeil, réveil, naissance, victoire, défaite, anniversaire,
cadeau, fatigue, caprice, félicitation…), chacune avec ses variantes ; les ressources de l'application, si elles sont
préparées, peuvent s'y ajouter, jamais être requises.

## Éditeur (créations)

Les créations actuelles gagnent : pistes `face` et `eyes` par points clés, courbes, sons synthétisés (émotion, nombre de
syllabes, hauteur), aperçu sur le robot simulé puis sur Cozmo, et refus explicite de ce qui dépasse les limites. Le
format des créations existantes reste lu.

## Tests hors robot

Validation (bornes, durées, pistes) ; courbes (valeurs aux extrémités, monotonie de `in_out`, dépassement borné de
`back_out`) ; compilation (une image par trame, son aligné sur les trames, segments de tête et de bras dans les limites) ;
variation reproductible à graine fixe ; modulation bornée ; interruption (aucune trame de la réaction après l'arrêt côté
envoi) ; coût (compilation d'une animation de 2 s en moins de 20 ms, rendu par trame en moins de 2 ms) ; aucune
dépendance aux ressources de l'application pour les réactions de la bibliothèque.
