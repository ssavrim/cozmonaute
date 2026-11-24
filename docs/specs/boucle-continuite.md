# Boucle de continuité

*Spécification, non implémentée. Étape 1 de la [feuille de route](../ROADMAP-REALISME.md) : la première démonstration
de continuité. Elle utilise une version minimale des [états du personnage](etats-personnage.md), de la
[mémoire](memoire.md) et du [modèle du monde](modele-monde.md) (cubes seulement).*

## But

Montrer, avec ce que Cozmo sait déjà faire, qu'il **observe** une manipulation, **réagit selon son état**, la
**mémorise**, et qu'une expérience passée **modifie une décision ultérieure**, y compris après un redémarrage de
Cozmonaute. La boucle n'ajoute aucun mouvement nouveau : elle réutilise la recherche de cube et les réactions
existantes.

## Contenu minimal

- États : les quatre états, leurs événements et leur persistance.
- Mémoire : tables `evenements` et `etats` ; faits `dernier_endroit` des cubes (relatifs au chargeur).
- Modèle du monde : cubes seulement, avec les états `observe`, `connu`, `deplace`, `inconnu` et la validité du repère.
- Événements explicites à ajouter dans `RobotSession` : fin d'une recherche de cube (`cube_retrouve` ou `cube_perdu`).
- Interface : les quatre états, la raison du dernier choix, la liste des derniers souvenirs et l'effacement.

## Scénario A : le cube qu'on lui prend

1. Cozmo voit le cube 1 sur la table (`observe`).
2. Il détourne le regard (`connu`), puis quelqu'un déplace le cube hors de sa vue : signal radio, passage à `deplace`,
   événement `objet_deplace_hors_vue`, réaction « cube » et recherche (comme aujourd'hui).
3. Fin de la recherche : `cube_retrouve` (nouvel endroit enregistré) ou `cube_perdu` (confiance en baisse).
4. Cozmonaute est fermé puis relancé.
5. Le cube est de nouveau déplacé hors de sa vue.

**Décision qui doit changer** :

| Mémoire | Décision attendue |
|---------|-------------------|
| aucun `objet_deplace_hors_vue` sur 7 jours | comme aujourd'hui : réaction « cube », recherche en tournant |
| au moins 2 sur 7 jours | variante « encore ! » (réaction différente), et surveillance du cube resserrée pendant 10 min (coup d'œil aux cubes toutes les 6 s au lieu de 12) |
| dernier endroit retrouvé connu et repère valide | la recherche regarde d'abord vers cet endroit |

La raison affichée cite le souvenir : « On m'a déjà pris mon cube 3 fois cette semaine. »

## Scénario B : l'hésitation

1. Trois recherches de cube échouent (`cube_perdu` ×3) : la confiance passe sous −0,3.
2. Au prochain cube déplacé, Cozmo joue une réaction d'hésitation avant de chercher ; la raison l'explique.
3. Après un redémarrage dans les 10 minutes, la confiance restaurée produit encore l'hésitation ; après la décroissance
   (1 h sans nouvel échec), Cozmo cherche sans hésiter.

## Scénario C : trop sollicité

1. En 2 minutes, Cozmo est touché ou soulevé 8 fois : le calme passe sous −0,5.
2. Il n'explore plus et ne cherche plus de personne ; les réactions au toucher prennent leurs variantes agacées ; la
   raison l'explique.
3. Le calme remonte avec le temps (ou après un sommeil sur le chargeur) et le comportement normal revient.

## Critère de réussite

Défini dans [`protocoles-evaluation.md`](protocoles-evaluation.md#boucle-de-continuité) : sur 10 répétitions de chaque
scénario, sur robot, la décision attendue est prise au moins 9 fois, et jamais dans les répétitions témoins (mémoire et
états vides).

## Tests hors robot

Les trois scénarios en traces rejouées (signaux radio, observations de la caméra, horloge), avec une mémoire SQLite
temporaire et un redémarrage simulé ; décisions et raisons vérifiées ; témoin avec mémoire vide identique au compagnon
actuel.

## Hors périmètre

Gestes de la main, piles, couleurs, apprentissage moteur, interprétations d'un assistant.
