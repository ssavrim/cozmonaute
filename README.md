# Cozmonaute

*Compagnon pour Cozmo.* Une appli locale, dans le navigateur, pour jouer avec le
petit robot Cozmo depuis un ordinateur relié à son Wi-Fi : le piloter, le laisser
vivre en mode compagnon, jouer avec ses cubes et créer des séquences.

*A local, browser-based companion app for the Cozmo robot (French UI), built on
[PyCozmo](https://github.com/ssavrim/pycozmo).*

> Projet non officiel, non affilié à Anki ni à Digital Dream Labs.
> « Cozmo » est une marque de son propriétaire. Aucun fichier de l'application
> d'origine n'est inclus dans ce dépôt.

![Cozmonaute : l'espace Compagnon, thème clair](assets/screenshots/compagnon-clair.png)

<p align="center">
  <img src="assets/screenshots/mobile-clair.png" width="260" alt="Accueil sur téléphone, thème clair">
  &nbsp;&nbsp;
  <img src="assets/screenshots/mobile-sombre.png" width="260" alt="Pilotage sur téléphone, thème sombre">
</p>

| Studio, thème sombre | Cubes et jeu Feu vert |
|---|---|
| ![Studio : voix, expressions et sons](assets/screenshots/studio-sombre.png) | ![Cubes : connexion et jeu Feu vert](assets/screenshots/cubes-clair.png) |

## Ce que fait l'appli

- **Accueil** : les yeux de Cozmo, son état en une phrase et l'action utile du
  moment (connecter, le réveiller, activer le mode compagnon, retour au chargeur…).
- **Compagnon** : Cozmo réagit quand on le touche, le soulève ou le retourne,
  détecte et reconnaît les visages, explore autour du chargeur et y retourne
  seul quand sa batterie baisse.
- **Explorer** : pilotage au clavier ou à l'écran, tête, bras, caméra en direct,
  descente du chargeur et retour au chargeur.
- **Cubes** : connexion des cubes, couleurs, et le jeu *Feu vert* (attends le
  vert, puis tapote le cube).
- **Studio** : faire parler Cozmo (eSpeak NG), jouer expressions et sons, et
  créer des séquences (répétitions, variables, conditions) à partager en JSON.
- Thèmes clair et sombre, mode simple ou avancé (diagnostic, JSON), utilisable
  sur téléphone et installable comme une appli.

## Installation

Le projet se gère avec [uv](https://docs.astral.sh/uv/getting-started/installation/),
qui installe aussi la bonne version de Python (3.12 ou plus). Le fork PyCozmo
est un sous-module :

```bash
git clone --recursive https://github.com/ssavrim/cozmonaute.git
cd cozmonaute
uv sync
```

`uv sync` crée l'environnement `.venv` avec les versions verrouillées dans
`uv.lock`, celles testées avec le robot. Après une mise à jour du sous-module
(`git submodule update`), relancer `uv sync`.

Pour que Cozmo parle, installer `espeak-ng` (par exemple `sudo apt install espeak-ng`).

## Démarrer

1. Allumer Cozmo et connecter l'ordinateur à son Wi-Fi (`Cozmo_XXXXXX`).
   Sous Linux, fixer la MTU de cette connexion à 1500, sinon la liaison se fige
   après quelques secondes :
   `nmcli con mod <connexion> 802-11-wireless.mtu 1500`.
2. Lancer la console :

   ```bash
   uv run cozmonaute
   ```

3. Ouvrir <http://127.0.0.1:8766> et cliquer sur **Connecter Cozmo**.

Options utiles :

| Option | Effet |
|---|---|
| `--auto-connect` | Se connecte dès que le robot répond, et après une perte de liaison. |
| `--companion` | Active le mode compagnon dès que le robot est réveillé. |
| `--host 0.0.0.0` | Ouvre la console au réseau local (téléphone, tablette). **Sans authentification** : toute personne du réseau peut piloter le robot. Ne jamais l'exposer sur Internet. |
| `--allow-host NOM` | Ajoute un nom d'hôte accepté (répétable). |
| `--resources [DOSSIER]` | Utilise les ressources d'origine préparées localement (voir plus bas). |
| `--port`, `--robot-ip` | Port de la console (8766) et adresse du robot (172.31.1.1). |

Les visages enregistrés et la progression du jeu restent sur l'ordinateur,
dans `~/.local/share/cozmo-console/`.

## Sécurité

- Le bouton **Arrêt** (en haut, ou rond rouge sur téléphone) arrête tous les
  moteurs. Les roues s'arrêtent aussi seules après 600 ms sans commande.
- Cozmo n'a pas de détection générale d'obstacles : utilisez-le au sol, dans un
  espace dégagé, loin des bords et sous surveillance, surtout en mode compagnon
  et pendant le retour au chargeur.
- La connexion initialise le robot et peut recalibrer sa tête et son bras.

## Ressources d'origine (facultatif)

L'appli fonctionne seule, avec ses propres expressions, lumières et sons. Si
vous possédez l'application Cozmo d'origine (version Android 3.4.0, APK et OBB),
Cozmonaute peut aussi jouer ses animations avec leurs sons. Ces fichiers ne
sont jamais distribués : ils sont préparés sur votre machine, dans le dossier
`resources/` (ignoré par Git), puis utilisés avec `--resources`.

Une commande de préparation automatique est en cours d'écriture. En attendant,
le dossier doit contenir :

- `obb/assets/cozmo_resources/…` : le contenu extrait de l'OBB (animations, sons) ;
- `audio-index.csv`, `wwiser-candidate-media.json` et `wwise-media-params.json` :
  les index qui relient les animations à leurs sons ;
- `marker-catalog-local.json` (facultatif) : les repères visuels du chargeur et
  des cubes ;
- et le décodeur [`vgmstream-cli`](https://github.com/vgmstream/vgmstream) dans
  le `PATH`, dans `vendor/bin/` ou désigné par `VGMSTREAM_CLI`.

## Développement

Tests :

```bash
uv run python -m unittest discover -s tests
node tests/test_interface.js
```

Pour ajouter une dépendance : `uv add <paquet>` (met à jour `pyproject.toml` et `uv.lock`).

L'interface utilise Tailwind CSS et daisyUI, compilés dans
`cozmonaute/static/style.css` (aucun CDN). Après une modification de
`frontend/styles.css` ou des classes dans `cozmonaute/static/` :

```bash
npm ci --ignore-scripts
npm run build:css
```

Les captures du README se régénèrent avec un robot simulé, sans robot ni caméra :
`uv run --with playwright python scripts/screenshots.py`.

La charte graphique et les règles d'interface sont dans [DESIGN.md](DESIGN.md).
Les licences des composants tiers sont dans [`third_party/`](third_party/).
