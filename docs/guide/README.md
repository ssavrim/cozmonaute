# Guide d’utilisation de Cozmonaute

Bienvenue ! Ce guide t’accompagne pas à pas : brancher Cozmo, le réveiller, vivre avec lui, jouer, le piloter et garder la main sur tout ce qu’il fait.

Cozmonaute est une appli locale : elle tourne sur ton ordinateur, s’ouvre dans ton navigateur et parle à Cozmo par son Wi-Fi. Rien n’est installé sur le robot.

> **Projet non officiel.** Cozmonaute n’est pas affilié à Anki ni à Digital Dream Labs. « Cozmo » est une marque de son propriétaire.

## Sommaire

| Chapitre | Pour quoi faire ? |
| --- | --- |
| [1. Démarrage](01-demarrage.md) | Ce qu’il te faut, installer, lancer, rejoindre le Wi-Fi du robot, le réveiller et lui donner un nom. |
| [2. Le Compagnon](02-compagnon.md) | L’écran principal : sa caméra, ses trois besoins, les effets sur l’image, son journal, lui apprendre des choses. |
| [3. Les jeux](03-jeux.md) | Feu vert et Mémoire, difficulté, cubes. |
| [4. Explorer](04-explorer.md) | Le conduire toi-même, régler la vitesse, bouger sa tête et son bras. |
| [5. Le Studio](05-studio.md) | Lui demander une petite séquence en français et retrouver tes créations. |
| [6. Réglages et mémoire](06-reglages-memoire.md) | Connexion, voix, moteur du Studio, sa mémoire, ta vie privée. |
| [7. Sécurité](07-securite.md) | Arrêt, bords, chargeur, soulèvement, retournement, batterie. |
| [8. Dépannage](08-depannage.md) | Les problèmes courants et leurs remèdes. |
| [9. Glossaire](09-glossaire.md) | Les mots de l’appli en quelques lignes. |

## Comment lire ce guide

- **Première fois ?** Lis les chapitres 1 et 2, puis le 7 : c’est l’essentiel pour commencer en confiance.
- **Une question précise ?** Va directement au chapitre 8 ou au glossaire.
- **Les pastilles numérotées** sur les captures (un rond turquoise avec un chiffre) correspondent aux numéros cités dans la légende et dans le texte qui suit l’image.
- **Les encadrés** : les citations marquées « Astuce » donnent un conseil, « Attention » signale ce qui peut faire tomber ou bloquer le robot.
- **Les captures** viennent d’un robot simulé qui s’appelle Pixel. Chez toi, il porte le nom que tu lui donneras, et l’écran dépend de l’état réel de Cozmo : on le précise chaque fois que c’est le cas.

## Les captures sont reproductibles

Toutes les images de `img/` sont produites par un script, sans robot ni caméra :

```bash
CHROME=/chemin/vers/chrome uv run --frozen --extra mcp --with playwright \
    python scripts/guide_screenshots.py
```

Le prénom, la date et l’heure sont fixés, les animations sont figées : relancer le script redonne des fichiers identiques.

## Ce que fait (et ne fait pas) ce guide

Il décrit les parcours disponibles : Compagnon, Lui apprendre, Jeux, Explorer, Studio et Réglages. Les essais sur le robot restent distincts des captures de démonstration.
