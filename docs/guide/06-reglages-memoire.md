# 6. Réglages et mémoire

[← Le Studio](05-studio.md) · [Sommaire](README.md) · [Sécurité →](07-securite.md)

Les **Réglages** s’ouvrent avec la clé de l’en-tête (ou à l’adresse `/settings`). Les onglets se parcourent au clavier.

| Onglet | Contenu |
| --- | --- |
| **Connexion** | Adresse du robot, réseau Wi-Fi, mot de passe, rejoindre le Wi-Fi (voir le [chapitre 1](01-demarrage.md)). |
| **Voix** | Moteur et voix de la parole. |
| **Moteur LLM** | Le moteur du [Studio](05-studio.md). |
| **Mémoire** | Son nom, les vacances, le partage avec un assistant, l’effacement. |
| **Informations** | Batterie, position, roues, version du logiciel du robot (firmware), diagnostic exportable et thème. |
| **Jeux**, **Cubes** | Voir le [chapitre 3](03-jeux.md). |
| **Rencontre** | Appairage volontaire de deux ordinateurs et salut entre deux Cozmo, désactivés par défaut. |

**Informations** affiche la tension de la batterie, la position, les vitesses des roues et la version annoncée par le robot. *Exporter le diagnostic* produit un rapport des versions et de l’état technique de la console.

Le **thème** (clair ou sombre) se choisit dans la section « Options d’affichage ». Ce choix reste enregistré dans ton navigateur.

**Rencontre** nécessite deux ordinateurs reliés sur un réseau local, chacun connecté à son robot. Choisis l’interface et le pair, compare les codes et confirme des deux côtés. Aucun prénom, visage, image ou souvenir personnel n’est échangé. Arrêt ou déconnexion ferme la rencontre et impose un nouvel appairage. Les essais sur deux robots restent à faire.

## La voix

Deux moteurs au choix. **eSpeak NG** est léger. **Piper** est plus naturel : les voix se téléchargent une fois (60 à 80 Mo chacune, depuis le dépôt public de Piper), puis fonctionnent sans connexion. Vérifie la licence d’une voix avant tout autre usage que le tien.

![Réglages › Voix.](img/06-reglages-voix-bureau.png)

*Réglages › Voix. ① Le moteur. ② Écouter sur le robot.*

Le choix est mémorisé. « Écouter sur Cozmo » le fait parler pour tester.

## Sa mémoire

Cozmo se souvient de ce qu’il vit : contacts, soulèvements, retournements, retours au chargeur, visites, parties et cubes déplacés hors de sa vue. Il y a **un fichier par robot**, sur ton ordinateur.

![Réglages › Mémoire.](img/06-memoire-bureau.png)

*Réglages › Mémoire. ① Son nom. ② Vacances. ③ Partage des noms avec l’assistant. ④ Oublier une personne. ⑤ Tout effacer.*

- **Son nom** : modifiable à tout moment.
- **Vacances** : pendant les vacances, le temps ne compte pas ; son âge et ses besoins restent en pause. Au retour, il reprend tranquillement, sans reproche.
- **Partager les noms avec l’assistant** : désactivé par défaut. Sans cela, un assistant ne voit que « personne 1 », « personne 2 »…
- **Effacer** : une personne, tout ce qui précède une date, ou **tout** (il renaît alors à la connexion suivante). Effacer les visages enregistrés efface aussi ce qu’il sait de ces personnes.

![Réglages › Mémoire, thème sombre sur téléphone.](img/06-memoire-mobile-sombre.png)

*La même page sur téléphone, thème sombre.*

![Son journal sur téléphone.](img/06-journal-mobile.png)

*Son journal sur téléphone.*

## Ce qui est stocké, et où

| Donnée | Où | Précisions |
| --- | --- | --- |
| Souvenirs, nom, vie | Un fichier SQLite par robot dans `~/.local/share/cozmo-console/memoire/` | Lisible par ton compte seulement. |
| Visages, progression des jeux | `~/.local/share/cozmo-console/` | Quelques images du visage et un prénom, que sur ton ordinateur. |
| Mains, couleurs appris | Dans la mémoire locale | Seulement les points des mains, jamais de vidéo ni d’image. Statistiques de couleur liées à un prénom consenti. |
| Connexion | `~/.config/cozmonaute/connection.json` | Le mot de passe n’est pas renvoyé au navigateur. |
| Moteur du Studio | `~/.config/cozmonaute/llm.json` | La clé API n’est pas renvoyée au navigateur. |
| Voix Piper | `~/.local/share/cozmonaute/voices` | Téléchargées une fois. |
| Créations | `~/.local/share/cozmo-console/creations` | Un dossier `animations/` et un `sounds/`. |

(Ces dossiers suivent `XDG_DATA_HOME` et `XDG_CONFIG_HOME` si tu les as définis.)

## Tes consentements

Rien n’est enregistré à ton insu :

- **Visages** : tu les enregistres toi-même (« Enregistrer le visage »), un visage inconnu n’est jamais gardé.
- **Gestes, signes, couleurs** : une case de consentement explicite avant chaque apprentissage ; tu peux tout effacer.
- **Micro** : activé seulement par toi, pour une phrase.
- **Partage avec un assistant** : désactivé par défaut, et les noms restent masqués tant que tu ne le permets pas.

## Vie privée en bref

- Tout reste **sur ton ordinateur** : mémoire, visages, mains, réglages.
- Deux fonctions peuvent faire sortir des données de ton ordinateur, et **seulement si tu les utilises** : le **Studio** (ta demande part vers le moteur choisi) et le **micro** (selon ton navigateur, la transcription peut passer par un service externe).
- Un assistant compatible MCP peut **lire** la mémoire (jamais l’écrire), si tu l’as branché toi-même ; il ne voit les noms que si tu le permets.
- La console n’a **pas d’authentification**. Ne l’ouvre au réseau (`--host 0.0.0.0`) que sur un réseau de confiance.

[← Le Studio](05-studio.md) · [Sommaire](README.md) · [Sécurité →](07-securite.md)
