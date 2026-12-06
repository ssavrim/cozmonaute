# Animations et sons propres

*Spécification et état au 30 novembre 2026 : vague 7 implémentée dans la session et l’interface sur `develop` ;
première série technique sur robot réussie, niveau d’essai de 30 % jugé propre par la personne.
Qualification acoustique et physique complète encore ouverte ; les extensions du moteur d’expression restent partielles.
Cas N1–N7 ([`../use_cases/n-expression.md`](../use_cases/n-expression.md)) ; étude
[`../faisabilite/animations-sons.md`](../faisabilite/animations-sons.md). Le moteur générique ira dans PyCozmo (avec
sa spec en anglais au moment de l'implémenter) ; la bibliothèque, la modulation et l'éditeur restent dans
Cozmonaute.*

Le [catalogue embarqué](../../cozmonaute/resources/sequences/README.md) est implémenté : les séquences propres,
les quatre naissances et les signaux sont des fichiers JSON, indexés dans `catalogue.json` et compilés par un
lecteur commun. Leur modèle de pistes horodatées s’inspire des clips FlatBuffers des `.bin` Anki, avec des sources
éditables pour nos visages et nos sons synthétisés. Cette extraction conserve les trames existantes, y compris
le spectacle cadeau et la réponse au nom propres au compagnon. Les timelines v2 disposent de courbes ;
la variation et la modulation des réactions sont raccordées à la session. Les couches, les mélanges entre clips
et la modulation décrite dans un document d’éditeur restent des extensions ultérieures.

## But

Que chaque réaction de Cozmo ait une animation et un son **propres**, fluides, variés, modulés par son état, conformes
aux limites du robot, pour un coût négligeable, sans dépendre des ressources de l'application.

## Format d'une animation

Format v2 implémenté, validé avant usage (erreurs en français) :

```json
{
  "version": 2, "kind": "animation", "name": "content_petit", "label": "Content (petit)",
  "duration_ms": 1400, "motion": false,
  "tracks": {
    "face": [{"at_ms": 0, "params": {}},
             {"at_ms": 300, "params": {"lid": 0.2, "look": 0.3}, "ease": "élan"},
             {"at_ms": 1200, "params": {}, "ease": "doux"}],
    "head": [{"at_ms": 0, "angle_deg": 10}, {"at_ms": 350, "angle_deg": 25},
             {"at_ms": 1200, "angle_deg": 10}],
    "lift": [{"at_ms": 300, "height_mm": 45}, {"at_ms": 600, "height_mm": 32}],
    "lights": [{"at_ms": 0, "color": [0, 40, 80]}],
    "sound": [{"at_ms": 280, "voice": {"emotion": "joie", "syllables": 2}, "volume": 0.6}]
  }
}
```

| Piste | Points clés | Limites appliquées |
|-------|-------------|--------------------|
| `face` | `params` (regard compris), ou vecteur `parameters` de 43 nombres | paramètres bornés |
| `head` | angle en degrés | −25° à 44° ; vitesse provisoire 60°/s |
| `lift` | hauteur en mm | 32 à 92 mm ; vitesse provisoire 60 mm/s |
| `lights` | couleur RGB des lumières du dos | 0 à 255 ; extinction finale |
| `sound` | vocalise `voice`, ou référence `sound` au magasin/catalogue | volume 0 à 0,8 et pic du mélange borné |

Les pistes de roues, événements, mélanges d’expressions nommées et modulation inscrite dans
un document d’éditeur restent des objectifs ultérieurs. Les recettes v1 restent compatibles.

**Courbes** (`ease`) : `linear`, `in`, `out`, `doux`, `élan`, `rebond`, `step`.
Alias acceptés : `in_out`, `back_out`, `elastic_out`, `elan`. Par défaut : `doux`.

## Compilation vers le flux du robot

1. **Grille de 30 trames/s** : chaque piste est échantillonnée à chaque trame avec sa courbe.
2. **Visage** : un visage procédural rendu par trame (≈ 0,2 ms), envoyé comme image du visage.
3. **Tête et bras** : la courbe échantillonnée est découpée en segments d'au moins 66 ms envoyés comme points clés de
   tête et de bras avec durée ; un segment qui dépasse la vitesse provisoire voit son amplitude réduite,
   sans allonger la timeline. L’écart est signalé ; l’accélération reste à mesurer.
4. **Son** : synthèse à 22 320 Hz, normalisation, trames de 744 échantillons en µ-law, posées sur les mêmes trames que
   le visage (synchronisation exacte).
5. **Compilation fraîche** : chaque lecture est compilée depuis sa pose initiale. Seules les métadonnées du
   catalogue sont mises en cache ; aucune borne de temps de compilation sur robot n’est encore validée.

## Couches et mélanges

Objectif ultérieur pour le moteur de couches ; la timeline v2 n’effectue pas ces mélanges.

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

Le babillage du stade bébé ([`../exigences/cycle-de-vie.md`](../exigences/cycle-de-vie.md)) utilise les gestes
sonores du synthétiseur de vocalises, sans texte ni moteur de parole ; les contours ci-dessus sont utilisables à tout âge.

## Bibliothèque de Cozmonaute

Une réaction propre pour chaque réaction du compagnon, des jeux, du cycle de vie et des interactions (salut, curiosité,
joie, tristesse, surprise, peur, agacement, hésitation, sommeil, réveil, naissance, victoire, défaite, anniversaire,
cadeau, fatigue, caprice, félicitation…), chacune avec ses variantes ; les ressources de l'application, si elles sont
préparées, peuvent s'y ajouter, jamais être requises.

## Éditeur (créations)

L’éditeur graphique du Studio expose les pistes visage (yeux compris), tête, bras, lumières et son des timelines v2.
Il permet d’ajouter, déplacer et effacer les points clés, de choisir une courbe et de générer une vocalise par
émotion, intensité et hauteur. Les flèches déplacent le point sélectionné de 100 ms (Maj : 10 ms) ; Suppr l’efface.
Les contrôles de formulaire restent utilisables sur téléphone.

Le générateur s’écoute dans le navigateur ; l’aperçu visuel sans robot est silencieux et affiche les visages rendus,
les jauges de tête/bras, les lumières et les limites appliquées. Il ne simule pas la réponse du haut-parleur ou
le mouvement physique des moteurs. Sauvegarde, réouverture, téléchargement, lecture protégée et Arrêt sont raccordés.
Les recettes v1 restent lisibles et téléchargeables ; leur montage passe par l’API.

Dans Compagnon, « Sa voix, ses mots » expose le réglage des vocalisations, le palier de parole, le vocabulaire daté
et la dernière expression. Le protocole de validation distingue les preuves logicielles
et la [procédure de validation physique](protocoles-evaluation.md#validation-de-la-vague-7--voix-parole-et-éditeur).

## Tests hors robot

Validation (bornes, durées, pistes) ; courbes (valeurs aux extrémités, monotonie de `in_out`, dépassement borné de
`back_out`) ; compilation (une image par trame, son aligné sur les trames, segments de tête et de bras dans les limites) ;
variation reproductible à graine fixe ; modulation bornée ; interruption (aucune trame de la réaction après l'arrêt côté
envoi) ; coût (compilation d'une animation de 2 s en moins de 20 ms, rendu par trame en moins de 2 ms) ; aucune
dépendance aux ressources de l'application pour les réactions de la bibliothèque.


## Raccordement de session — vague 7

`vocalises.py` synthétise sept émotions, avec durée maximale de 2,7 s, niveau borné,
et métadonnées début/pic/fin. Les consonnes du babil façonnent uniquement des gestes
sonores ; elles ne constituent pas un moteur phonétique. Bande utile, limites de hauteur,
compression et gain sont des constantes provisoires, à mesurer sur le haut-parleur.
La personnalité (hauteur et timbre) est dérivée du numéro du robot puis mémorisée.
Le volume matériel courant reste applicable à tous les sons ; aucune réaction ne le relève.

La session remplace l’audio d’une réaction lorsqu’une parole ou une vocalise est disponible.
Désactiver les vocalises conserve le son propre du clip et retire seulement les paquets
de vocalise du compagnon déjà en attente, sans interrompre une parole ou une création.
Le maximum de l’enveloppe vocale est aligné, à une trame près, sur un changement réel
du visage affiché à un point clé écrit dans le clip (hors images d’interpolation),
ou sur le début d’une commande de tête ou de bras proche de ce pic.
Cela ne garantit ni la position physique atteinte par les moteurs, ni un accord syllabe par syllabe.
L’audio peut attendre un accent ultérieur ; les pistes visuelles peuvent être décalées ensemble
de 100 ms au plus, sans décalage pour les réactions urgentes. Si un clip trop court n’offre
aucun accent accessible, son dernier accent est conservé et le pic peut arriver après lui.
Toutes les pistes partagent la grille à 30 Hz et le contrôleur d’animation. La synchronisation
perçue et les accents des animations d’origine restent à valider à l’écoute.
Arrêt annule le clip entier et invalide un travail encore en préparation. La nuit reste silencieuse.

Les faits de prénom ne contiennent que compteurs et dates : prénom et identifiant sont
reconstruits depuis le sujet de personne, masqué par le serveur mémoire lorsque le partage
des noms est désactivé. Les lignes vocales corrompues peuvent être remplacées sans bloquer
les écritures suivantes ; une version inconnue de l’identité vocale est conservée.
Avant la lecture d’une création, une seconde mesure refuse les changements de pose dépassant
3° de tête ou 3 mm de bras (tolérances provisoires de télémétrie).

La parole automatique utilise le planificateur pur `parole.py` : âge effectif, stade de vie
et visites/jeux/compétences déterminent le palier. Les seuls mots disponibles viennent
d’expositions factuelles ; un prénom requiert aussi une identité encore enregistrée.
Les phrases sont des modèles courts sans prétention de compréhension. Sans Piper installé,
une parole prévue devient du babil émotionnel. La synthèse manuelle conserve son choix de voix.
L’usage est enregistré après la fin prévue et la vidange de la file ; une interruption connue
annule cet enregistrement. Le vocabulaire versionné est stocké en faits atomiques ; les
prénoms suivent l’effacement de leur personne. Aucune transcription audio n’est utilisée.
Une nouvelle exposition conserve la date d’acquisition du mot ; l’effacement « avant »
supprime les mots anciens en conservant l’identité et le réglage vocal. Après un effacement
total, aucune sauvegarde vocale n’a lieu avant la connexion suivante. Un réglage choisi
hors connexion reste en attente jusqu’à sa sauvegarde effective.

### Commandes disponibles

| Commande | Données | Résultat |
|---|---|---|
| `voice_settings` | `vocalisations: bool` | état vocal, disponible sans connexion |
| `companion_settings` | `vocalisations: bool` (optionnel) | même réglage pendant la session |
| `creation_preview` | `document` v2 | trames de visage/pose/lumières, sons, messages ; sans robot |
| `creation_save` | `document` | validation, sauvegarde dans le magasin existant, document canonique |
| `creation_load` | `name`, `kind` (animation par défaut) | document validé |
| `creation_play` | `document` v2 ou `name` sauvegardé | lecture par MotionGate, origine `interface` |

Le statut `voix` contient `vocalisations`, `stade`, `vocabulaire` (mots prononçables)
et `derniere_parole` (`type`, `texte`, `emotion`). Le texte reste vide en cas de repli sonore.
L’aperçu et la sauvegarde fonctionnent hors connexion ; jouer demande une session éveillée,
une télémétrie récente et l’absence de jeu, programme ou navigation.

### Média des timelines v2

Le média reconnaît `Timeline` et compile avec un fournisseur de PCM mono à 22 320 Hz
pour les sons du magasin et du catalogue d’origine. La durée, le son et les mouvements
annoncés viennent du clip compilé ; un document invalide est ignoré au catalogue.
À la frontière de lecture, le compilateur reçoit les positions mesurées de tête et de bras,
puis limite les déplacements par segments de 66/67 ms. L’aperçu utilise la pose neutre.
La compilation se fait hors du verrou de session ; avant la lecture, la session vérifie
de nouveau la connexion, Arrêt, l’activité en cours, la télémétrie et la pose mesurée.
Les roues ne sont jamais commandées par une timeline v2.

Deux limites s’appliquent ensemble : 2 000 points clés au plus et 256 Kio de JSON.
Une grande piste de visages développés en 43 paramètres peut atteindre la limite d’octets
avant celle du nombre de points. Les poses du visage consécutives identiques sont fusionnées,
en gardant le dernier point de maintien avant un changement pour conserver la trajectoire.
Les options d’aperçu doivent être nommées ; une option inconnue est une erreur de création.

L’export WAV v2 contient le mélange PCM avec ses silences initiaux. Le `.bin` v1 reste
un FlatBuffer d’origine ; le `.bin` v2 est une archive de paquets compilés, pour conserver
les sons synthétisés que les événements Wwise ne représentent pas : signature `CZTL`,
octet de version 2, durée totale (`uint32 LE`), puis répétitions de `(instant_ms: uint32 LE, taille: uint16 LE, paquet)`.
Ce format v2 est propre à Cozmonaute et ne s’importe pas comme un clip Anki d’origine.
L’interface de montage v2 est raccordée ; l’import de cette archive binaire reste une extension ultérieure.
