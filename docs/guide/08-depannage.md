# 8. Dépannage

[← Sécurité](07-securite.md) · [Sommaire](README.md) · [Glossaire →](09-glossaire.md)

Commence par regarder **ce que l’écran dit** : le message et l’étiquette de la caméra donnent souvent la cause. Rappel : Arrêt est toujours visible et prioritaire.

## Je n’arrive pas à me connecter

![Connexion impossible : le bouton Réessayer.](img/08-erreur-connexion-mobile.png)

*« Connexion impossible ». ① Réessayer.*

1. Cozmo est-il **allumé** ? Son réseau `Cozmo_…` apparaît-il dans les réseaux Wi-Fi de ton ordinateur ?
2. Ton ordinateur est-il **sur ce réseau** ? (Réglages › Connexion › Se connecter au Wi-Fi, ou depuis les réglages du système.)
3. Le **mot de passe** est celui affiché sur l’écran de Cozmo.
4. L’adresse du robot est-elle la bonne (172.31.1.1 par défaut) ?
5. Sous Linux, la **MTU** de la connexion Wi-Fi du robot doit être 1500, sinon la liaison se fige.
6. Touche **Réessayer**.

### Le Wi-Fi de Cozmo a disparu

Quand il reste **inactif ou endormi** un moment, il peut cesser d’émettre son Wi-Fi : son réseau disparaît de la liste et la console passe à « Liaison perdue ». Il faut alors un **réveil physique** : pose-le sur son chargeur ou touche-le/soulève-le, attends que son écran s’allume et que le réseau revienne, puis reconnecte-toi. Avec l’option `--auto-connect`, la console se reconnecte dès qu’il répond.

> Ce comportement dépend de l’état du robot (batterie, veille) ; l’appli ne peut pas le réveiller à distance si le Wi-Fi n’émet plus.

## La console est inaccessible

« Console inaccessible » veut dire que la page n’arrive plus à joindre la console sur ton ordinateur :

- vérifie que `uv run cozmonaute` tourne toujours dans le terminal, puis **recharge la page** ;
- l’adresse est `http://127.0.0.1:8766` (ou le port que tu as choisi avec `--port`) ;
- depuis un téléphone, la console doit avoir été lancée avec `--host 0.0.0.0` et l’adresse est celle de ton ordinateur. Attention : cela l’ouvre sans mot de passe à tout le réseau ;
- si l’ordinateur rejoint le Wi-Fi du robot, ton téléphone peut perdre l’accès à la console.

## Pas d’image

![Pas d’image : la caméra est coupée.](img/08-sans-image-bureau.png)

*Sans image. ① Toucher active la caméra.*

- La caméra n’est pas activée par la simple navigation : touche l’étiquette ou « Toucher pour voir par ses yeux ».
- « En pause » = caméra coupée ; « Hors ligne » = pas de connexion.
- Il peut être endormi (« Endormi ») : réveille-le.
- Sous **Arrêt**, l’image est figée en gris : touche **Reprendre**.
- Si la liaison est instable, revois la MTU et le Wi-Fi.

## Il ne bouge pas

- **Arrêt** est-il actif ? Touche **Reprendre**.
- Est-il **dans tes bras**, **sur le dos**, **sur le chargeur** ou **endormi** ? L’écran l’indique.
- Une **partie, une séquence ou un jeu** est-il en cours ? Il refuse alors les autres mouvements.
- Il a pu refuser pour **ta sécurité** : bord connu, batterie basse, télémétrie ancienne. Le message donne la raison.
- Les animations avec roues demandent l’autorisation « Autoriser les roues » dans le Studio.

## La lune ou la goutte ne font rien

La lune est refusée hors ligne, sous Arrêt, pendant une activité, ou si le retour n’est pas sûr : lis le message. La goutte demande qu’il soit connecté.

## Les jeux ne démarrent pas

Vérifie qu’il est connecté, qu’Arrêt n’est pas actif, puis ouvre *Réglages › Cubes* (cubes éveillés, secoue un cube qui dort) et lance **Diagnostiquer les trois cubes**. Voir le [chapitre 3](03-jeux.md).

## Il ne parle pas

Dans *Réglages › Voix*, choisis un moteur : eSpeak NG (installe `espeak-ng`, puis recharge la page) ou Piper (télécharge d’abord une voix). Vérifie aussi le volume dans le Studio, « Réglages de la voix ». Le volume actuel du robot ne peut pas être lu : seule la dernière valeur envoyée est affichée.

## Le Studio n’affiche pas de champ de demande

Aucun moteur n’est disponible : configure-en un dans *Réglages › Moteur LLM*. Pour Claude ou Codex, la commande doit être installée et connectée à un compte dans un terminal.

## Il ne reconnaît pas mon visage

La reconnaissance est expérimentale. Active la détection (Explorer), mets-toi bien en face dans un endroit éclairé et refais **Enregistrer le visage**.

## Autre chose

*Réglages › Informations › Exporter le diagnostic* produit un rapport des versions et de l’état technique, utile pour décrire un problème.

[← Sécurité](07-securite.md) · [Sommaire](README.md) · [Glossaire →](09-glossaire.md)
