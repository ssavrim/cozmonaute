# 1. Démarrage

[← Sommaire](README.md) · [Chapitre suivant : le Compagnon →](02-compagnon.md)

## Ce qu’il te faut

- Un **Cozmo** chargé, avec son chargeur.
- Un **ordinateur** capable de rejoindre le Wi-Fi du robot. La commande de connexion automatique au Wi-Fi s’appuie sur NetworkManager (Linux) ; ailleurs, tu rejoins le réseau toi-même depuis les réglages du système.
- **uv**, l’outil qui installe Python et les dépendances ([installation d’uv](https://docs.astral.sh/uv/getting-started/installation/)).
- Un navigateur récent.
- Pour qu’il parle : une voix **Piper** (à télécharger une fois, 60 à 80 Mo) ou **eSpeak NG** (`sudo apt install espeak-ng`).
- Facultatif : les **trois cubes** pour les jeux.

> **Astuce.** Pose Cozmo sur une table dégagée, loin des bords, près de son chargeur, pour les premiers essais.

## Installer

```bash
git clone --recursive https://github.com/ssavrim/cozmonaute.git
cd cozmonaute
uv sync
```

`uv sync` crée l’environnement avec les versions testées avec le robot. Après une mise à jour du dépôt, relance-le.

## Lancer la console

1. **Allume Cozmo** et attends qu’il affiche son réseau Wi-Fi.
2. **Rejoins son Wi-Fi** depuis ton ordinateur : le réseau s’appelle `Cozmo_` suivi de six caractères. Le mot de passe s’affiche sur l’écran du robot.
3. Lance la console :

   ```bash
   uv run cozmonaute
   ```

4. Ouvre <http://127.0.0.1:8766> dans ton navigateur.

> **Attention.** Sous Linux, fixe la MTU de la connexion Wi-Fi du robot à 1500, sinon la liaison se fige après quelques secondes : `nmcli con mod <connexion> 802-11-wireless.mtu 1500`. Le profil créé par Cozmonaute le fait déjà.

Options utiles (à ajouter après `uv run cozmonaute`) :

| Option | Effet |
| --- | --- |
| `--auto-connect` | Se connecte dès que le robot répond, et après une perte de liaison. |
| `--port`, `--robot-ip` | Port de la console (8766) et adresse du robot (172.31.1.1). |
| `--host 0.0.0.0` | Ouvre la console au réseau local. **Sans authentification** : toute personne du réseau pourrait piloter le robot. Ne l’expose jamais sur Internet. |

## Rejoindre le Wi-Fi du robot depuis l’appli

Tu peux aussi laisser l’appli s’en charger : ouvre **Réglages** (la clé dans l’en-tête, ou l’adresse `/settings`), onglet **Connexion**.

![Réglages, onglet Connexion : adresse du robot, réseau Wi-Fi, mot de passe, boutons d’enregistrement et de connexion.](img/01-demarrage-reglages-connexion-bureau.png)

*Réglages › Connexion. ① Adresse du robot (172.31.1.1 par défaut). ② Réseau Wi-Fi du robot : les réseaux `Cozmo_…` connus de ton système sont proposés. ③ Mot de passe Wi-Fi, affiché sur l’écran du robot. ④ Enregistrer la connexion. ⑤ Se connecter au Wi-Fi.*

1. Choisis ou saisis le réseau ② ; saisis le mot de passe ③ (laisse vide pour garder celui déjà enregistré).
2. **Enregistrer la connexion** ④ : cela ne change pas de réseau.
3. **Se connecter au Wi-Fi** ⑤ : ton ordinateur rejoint le Wi-Fi de Cozmo.

> **Attention.** Si tu utilises la console depuis un téléphone, changer de réseau sur l’ordinateur peut couper ton accès à la console. Fais-le depuis l’ordinateur lui-même.

Le mot de passe n’est jamais renvoyé au navigateur. Les réglages sont gardés dans un fichier réservé à ton compte utilisateur.

## Se connecter à Cozmo

Quand tu ouvres la console avant la connexion, l’écran Compagnon l’indique.

![Compagnon hors ligne sur téléphone : le bouton de connexion et la clé des réglages.](img/01-demarrage-hors-ligne-mobile.png)

*Compagnon hors ligne. ① Le bouton « Relier » (le nom du robot y figure). ② Réglages.*

Touche ① : la connexion prend quelques secondes (« Connexion à… »). Si elle échoue, le bouton devient **Réessayer** ; si elle se coupe, l’écran dit « Liaison perdue » : vérifie alors le Wi-Fi du robot (voir le [dépannage](08-depannage.md)).

La connexion initialise le robot et peut recalibrer sa tête et son bras : ne le tiens pas.

## Le premier réveil

À la toute première connexion, Cozmo **naît** : l’écran dit « … vient au monde… ». Il ouvre les yeux, découvre sa tête puis son bras, sans rouler. **Arrêt** l’interrompt ; il revivra cette naissance plus tard.

Quand il dort, l’écran propose **Le réveiller**.

![Compagnon quand le robot dort : bouton Le réveiller.](img/01-demarrage-reveil-mobile.png)

*Il dort. ① Le réveiller. Il se réveille aussi si tu le soulèves, ou, sur son chargeur, quand sa batterie est pleine.*

## Lui donner un nom

Après sa naissance, l’appli te propose de lui donner un nom et de faire connaissance. Le bouton principal de l’écran affiche **Lui donner un nom** ; il t’emmène dans **Lui apprendre**.

![Invitation : champ du nom, bouton Donner ce nom, bouton Faire connaissance.](img/01-demarrage-nommer-mobile.png)

*« Il vient de naître ». ① Son nom (24 caractères au plus). ② Donner ce nom. ③ Faire connaissance : il enregistre ton visage, voir le [chapitre 2](02-compagnon.md#lui-apprendre).*

Son nom est gardé dans sa mémoire, sur ton ordinateur ; tu pourras le changer plus tard dans [Réglages › Mémoire](06-reglages-memoire.md).

[← Sommaire](README.md) · [Chapitre suivant : le Compagnon →](02-compagnon.md)
