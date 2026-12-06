# 2. Le Compagnon

[← Démarrage](01-demarrage.md) · [Sommaire](README.md) · [Les jeux →](03-jeux.md)

Le Compagnon est l’écran d’accueil. Cozmo y vit sa vie tout seul (il se repose, te regarde, se promène près de son chargeur) et tu l’observes par ses yeux.

![L’espace Compagnon sur ordinateur : navigation, caméra, trois icônes de besoins, phrase d’humeur, liens Son journal et Lui apprendre.](img/02-compagnon-bureau.png)

*Compagnon sur ordinateur. ① Les quatre espaces (Compagnon, Explorer, Jeux, Studio). ② Réglages. ③ Arrêt. ④ Étiquette de la caméra. ⑤ Micro. ⑥ Repos. ⑦ Jeu. ⑧ Soins. ⑨ La phrase du moment. ⑩ Son journal. ⑪ Lui apprendre.*

Sur téléphone, l’écran garde une seule colonne : le bouton rond rouge en bas à droite est **Arrêt**, et les quatre espaces sont dans la barre du bas.

![Compagnon sur téléphone, thème clair.](img/02-compagnon-mobile.png)

*Compagnon sur téléphone. ① Étiquette de la caméra. ② Micro. ③ Repos. ④ Jeu. ⑤ Soins. ⑥ La phrase du moment.*

Le thème sombre existe aussi (Réglages › Informations › Thème) :

![Compagnon sur téléphone, thème sombre.](img/02-compagnon-mobile-sombre.png)

*Même écran en thème sombre.*

## Le widget caméra

La caméra est affichée en **4:3**, comme dans Explorer. Trois choses se superposent à l’image :

- **L’étiquette en haut à gauche** (④) donne l’état : « En direct », « En pause », « Hors ligne », « Il voit Léa »… Toucher l’étiquette **active ou coupe la caméra**.
- **Le micro** en haut à droite (⑤) ouvre les options d’écoute (voir plus bas).
- **Les trois icônes de besoins** en bas (⑥ ⑦ ⑧).

Afficher le widget n’active pas la caméra. Sans image, tu vois ses yeux et le texte « Toucher pour voir par ses yeux » : touche-les pour activer la caméra. L’état de la caméra est enregistré : la couper reste valable même si aucune image n’arrive.

![Sans image : ses yeux et l’invitation à toucher pour voir par ses yeux.](img/02-sans-image-mobile.png)

*Sans image. ① Toucher ici active la caméra.*

## Ses trois besoins

Les trois icônes n’ont pas de texte visible ; chacune porte un nom accessible (survole ou lis l’info-bulle) qui dit l’état et l’action.

| Icône | Besoin | Ce qu’elle fait |
| --- | --- | --- |
| Soleil ☀ / lune 🌙 / Zzz | **Repos** | Soleil : il est reposé, c’est une simple information. Lune ou Zzz : il est fatigué ; la toucher le fait **rentrer se reposer** sur son chargeur. |
| Manette | **Jeu** | Ouvre l’espace [Jeux](03-jeux.md). |
| Étincelles / goutte | **Soins** | Étincelles : tout propre. Goutte : il a besoin d’être nettoyé ; la toucher **déclare le nettoyage** fait. |

### Que veulent dire les couleurs ?

| Couleur | Signification |
| --- | --- |
| **Turquoise** | Besoin satisfait. |
| **Ambre**, avec un point | Intermédiaire : ça commence à compter. |
| **Corail**, avec « ! » | Bas : il en a vraiment besoin. |

Les seuils sont 0,7 (en dessous, ambre) et 0,3 (en dessous, corail). Ces besoins évoluent avec le temps et ce qu’il vit : le repos remonte quand il dort sur son chargeur, le jeu quand vous jouez, les soins quand tu déclares le nettoyage.

![Les trois icônes quand tout va bien : turquoise.](img/02-besoins-bien.png)

*Tout va bien. ① Repos (soleil, informatif). ② Jeu. ③ Soins (étincelles).*

![Les trois icônes en état intermédiaire : ambre avec un point.](img/02-besoins-moyen.png)

*Besoins intermédiaires (l’image est aussi un peu floue, voir plus bas les effets). ① Repos : la lune est cliquable. ② Jeu. ③ Soins : la goutte.*

![Les trois icônes en état bas : corail avec un point d’exclamation.](img/02-besoins-bas.png)

*Besoins bas. ① Repos (Zzz). ② Jeu. ③ Soins.*

### Toucher la lune : le renvoyer à son chargeur

La lune lui dit d’aller se reposer. Il utilise le **retour au chargeur protégé** habituel, sans te demander confirmation, et garde son cycle de repos et de réveil ensuite. L’étiquette indique « Il rentre se reposer ». Ça peut échouer, et c’est normal :

- hors ligne : « Il est hors ligne. Relie-le avant de le faire rentrer. » ;
- sous **Arrêt** : « Il est arrêté. Touche Reprendre avant de le faire rentrer. » ;
- pendant une partie, une séquence, un pilotage, ou si sa posture, sa position ou la télémétrie ne permettent pas de le faire sans risque, l’appli refuse et dit pourquoi.

S’il est déjà sur son chargeur, il ne bouge pas. **Arrêt** annule toujours ce retour.

### Toucher la goutte : nettoyer

Toucher la goutte déclare qu’il est propre : l’image redevient nette après un essuyage, l’étiquette dit **Nettoyé** et une phrase te remercie. S’il l’était déjà, tu lis seulement « Tout propre ».

![Après le nettoyage : image nette, message Nettoyé.](img/02-soins-nettoye.png)

*Après le geste. ① La goutte a été touchée. ② Le message « Nettoyé » sur l’étiquette de retour.*

## La phrase et le bouton principal

Sous la caméra, **une seule phrase** résume le moment : son humeur (« Confiant et joueur. », « Tranquille, à son rythme. »), la personne qu’il a reconnue, ou l’état qui demande ton attention (« … est dans tes bras », « … se recharge », « … est fatigué »).

Un **bouton principal** n’apparaît que si une action est utile : Relier, Réessayer, Le réveiller, Reprendre, Lui donner un nom, Faire connaissance, Retour au chargeur (batterie basse, s’il connaît son chargeur). Il n’y a volontairement pas de bouton « jouer » ici : pour jouer, touche la manette.

## Les effets sur l’image

L’image de la caméra sert aussi à montrer ce qu’il ressent. Les effets sont dessinés par ton navigateur, par-dessus l’image ; ils n’existent que dans le Compagnon (Explorer garde l’image telle quelle) et ne changent ni l’image envoyée par le robot ni ce que la détection voit. Si ton système demande de **réduire les animations**, ils deviennent fixes.

| Effet | Quand | Capture |
| --- | --- | --- |
| **Flou et traces** | Il a besoin d’être nettoyé (léger sous 0,7, net flou sous 0,3). Le nettoyage les efface. | ![Image floue : il faut le nettoyer.](img/02-effet-flou.png) |
| **Paupières fatiguées** | Il commence à être fatigué : clignement lent et rare. | ![Paupières mi-closes.](img/02-effet-fatigue.png) |
| **Paupières presque fermées et « z »** | Il est épuisé ; le centre de l’image reste visible. | ![Paupières presque fermées et lettres z.](img/02-effet-paupieres.png) |
| **Couleurs qui s’estompent** | Il s’ennuie (presque gris sous 0,3). | ![Image presque grise.](img/02-effet-couleurs.png) |
| **Confettis** | Il vient de gagner (quatre secondes). | ![Confettis sur l’image.](img/02-effet-confettis.png) |
| **Cœurs** | Une caresse douce, isolée et confirmée (quatre secondes). | ![Cœurs sur l’image.](img/02-effet-coeurs.png) |
| **Cadre et prénom** | Il vient de reconnaître un visage (deux secondes au plus). | ![Cadre autour d’un visage, avec son prénom.](img/02-effet-visage.png) |
| **Étourdi** | On vient de le secouer. | ![Image étourdie.](img/02-effet-etourdi.png) |
| **« Retourne-moi ! »** | Il est sur le dos ou à l’envers. L’image reste telle qu’il la voit. | ![Appel à l’aide : Retourne-moi.](img/02-effet-dos.png) |
| **Bords sombres et pile** | Batterie basse (même seuil que l’en-tête). | ![Bords sombres et pile faible.](img/02-effet-batterie.png) |
| **Teinte chaude** | C’est le soir ou la nuit pour lui. | ![Image à la teinte chaude.](img/02-effet-soiree.png) |
| **Image grise figée et pause** | **Arrêt** est actif, jusqu’à Reprendre. | ![Image figée grise avec un symbole de pause.](img/02-effet-arret.png) |
| **Retour au chargeur** | Il rentre se reposer après un toucher sur la lune. | ![Retour au chargeur.](img/02-effet-retour-chargeur.png) |

Plusieurs besoins peuvent se cumuler. Quand plusieurs situations coïncident, la plus importante gagne : **Arrêt** passe avant tout, puis le dos, la secousse, la batterie, les besoins, le soir. Les quatre premières suppriment les effets de rang inférieur. Les effets ne gênent jamais les touchers : les icônes, le micro et l’étiquette restent nets et utilisables.

> **Astuce.** Les captures de ce chapitre sont des états simulés. Sur ton robot, un effet n’apparaît que si l’état réel correspondant est vrai, et seulement quand l’image arrive.

![Compagnon quand Arrêt est actif : bouton Reprendre.](img/02-arret-mobile.png)

*Arrêt actif. ① Le bouton Arrêt. ② Reprendre : le robot reste immobile jusqu’à ce que tu le touches.*

## Autres états que tu verras

- **Dans tes bras** : il est soulevé ; l’écran l’indique.
- **Sur le chargeur** : « se recharge », avec le niveau de batterie.
- **Posture** : « Sur le dos », « À l’envers », « Sur le côté »… affichée sous la phrase.

![Il est soulevé dans tes bras.](img/02-robot-dans-les-bras-mobile.png)

*« … est dans tes bras ».*

![Il se recharge sur son chargeur.](img/02-chargeur-mobile.png)

*Sur son chargeur.*

## Le micro

Le micro (⑤) ouvre un petit panneau. L’écoute n’est utilisée **qu’après activation** par le bouton « Activer le micro ».

![Panneau du micro ouvert : aide, état de l’écoute, bouton Activer le micro.](img/06-micro-mobile.png)

*Le panneau du micro. ① L’icône qui l’ouvre. ② Activer le micro.*

- Dis « *le nom du robot* », « viens » ou « on joue ? » pour l’appeler ; aussi « bonjour », « cherche », « compagnon » ou « arrête ».
- L’écoute s’arrête après une phrase, ou avec « Arrêter l’écoute ».
- Pour « cherche », pose-le au sol dans un espace dégagé, loin des escaliers : la recherche dure 45 secondes au plus.
- **Vie privée :** selon ton navigateur, la transcription de la voix peut être envoyée à un service externe. Le micro utilisé est celui de ton ordinateur ou de ton téléphone, pas celui de Cozmo.

## Son journal

*Compagnon › Son journal* raconte sa vie. Tout reste sur ton ordinateur.

![Son journal sur ordinateur : âge, stade, naissance, journal de vie, épisodes, mots, compétences et activité récente.](img/02-journal-bureau.png)

*Son journal.*

- **Son histoire** : âge, stade (un stade de vie qu’il atteint avec le temps, les visites et les parties), naissance, moment de la journée, et son journal de vie : naissance, rencontres, changements de stade, anniversaires.
- **Ce qu’on a fait ensemble** : des épisodes déduits de ses souvenirs, et **Ce qu’il en pense**, des réflexions marquées comme des interprétations.
- **Tous les souvenirs** : la liste brute, repliée.
- **Sa voix, ses mots** : active ou coupe ses vocalisations émotionnelles ; vois son palier de parole et les mots qu’il peut dire. Son vocabulaire ne prouve pas qu’il comprend le langage.
- **Ce qu’il sait faire** et **Activité récente**.

## Lui apprendre

*Compagnon › Lui apprendre* sert à faire connaissance et à lui enseigner des choses. Tout est facultatif.

![Lui apprendre sur téléphone : Faire connaissance ouvert, puis gestes, signes et couleurs.](img/02-lui-apprendre-mobile.png)

*Lui apprendre.*

- **Faire connaissance** : saisis ton prénom, regarde-le bien en face et choisis **Enregistrer le visage**. Quelques images du visage et ton prénom sont gardés sur ton ordinateur ; un visage inconnu n’est jamais enregistré. **Effacer les visages** les supprime (et tout ce qu’il sait de ces personnes). La reconnaissance est expérimentale et peut se tromper. Il faut que la détection de visages soit active : réactive-la dans [Explorer](04-explorer.md#chercher-un-visage).
- **Un geste, un signe, une couleur** : quelques gestes ou signes **personnels** (pas une traduction de la langue des signes), à enregistrer en trois à cinq démonstrations après un compte à rebours de trois secondes. Seuls les **points de tes mains** sont gardés, après ton consentement explicite, sans image ni vidéo. Les couleurs sont des statistiques locales liées à ton prénom, sans image. Chaque modèle appris peut être effacé. Ce détecteur doit avoir ses modèles installés sur le PC ; sinon l’écran indique « Détecteur pas encore chargé ».


[← Démarrage](01-demarrage.md) · [Sommaire](README.md) · [Les jeux →](03-jeux.md)
