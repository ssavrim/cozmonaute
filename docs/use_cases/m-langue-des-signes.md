# M. Langue des signes

*Cas d'utilisation, thème M. Vue d'ensemble, statut et étape de chaque cas : [`README.md`](README.md). Cozmo apprend
quelques signes de la langue des signes française (LSF) avec la personne qui signe ; il ne traduit pas la LSF et ne
remplace jamais un interprète. Étude : [`langue-des-signes.md`](../faisabilite/langue-des-signes.md).*

## M1. Comprendre quelques signes

- **Situation** : une personne de la maison qui signe s'adresse à Cozmo en LSF, face à lui, avec un des signes qu'il a
  appris (par exemple BONJOUR, MERCI, JOUER, ENCORE, FINI, OUI, NON, VIENS, DORMIR, BRAVO).
- **Ce qu'on voit** : Cozmo la regarde signer, puis réagit au signe (il salue, propose un jeu, recommence, s'arrête, vient
  dans les limites de la table, va dormir, se réjouit). L'interface affiche le signe reconnu. S'il hésite, il penche la
  tête et l'interface demande « Tu as signé JOUER ? » ; il ne fait rien d'important sur un signe douteux.
- **Selon l'état et la mémoire** : il répond plus vite et avec plus d'entrain à une personne qu'il connaît bien ; ses
  réactions suivent ses humeurs comme pour la voix ou les gestes.
- **Ne pas confondre** : deux personnes qui signent entre elles ne s'adressent pas à Cozmo ; il ne réagit qu'aux signes
  qui lui sont adressés (personne tournée vers lui, regard vers lui).
- **Sécurité** : FINI ou STOP arrête comme le bouton Arrêt, sans lever le verrou ; VIENS reste dans les limites de la
  protection commune.
- **Existe en session, à valider avec des personnes sourdes signantes** :
  [reconnaissance personnelle, commandes et limites](../specs/mains-signes-session.md). Interface à raccorder. **Étape** : 6.
- **Faisabilité** : M — 10 à 20 signes appris avec la personne, jusqu'à environ 1 m, à mesurer ; comprendre la LSF en
  général : hors périmètre.

## M2. Lui apprendre un signe

- **Situation** : la personne veut que Cozmo connaisse un nouveau signe, ou son propre signe.
- **Ce qu'on voit** : dans l'interface, elle choisit ce que le signe doit déclencher (ou « juste le reconnaître »), puis
  le signe 3 à 5 fois devant Cozmo, qui l'observe attentivement ; Cozmo le refait « reconnaître » une fois pour vérifier,
  puis se réjouit de l'avoir appris. Un signe peut être supprimé ou réappris.
- **Signe nominal** : dans la culture sourde, un nom en signe est donné par une personne sourde ; la personne peut
  donner à Cozmo son signe nominal, et enregistrer le sien pour qu'il la salue (M1).
- **Données** : seuls les points des mains et du corps sont gardés, pas la vidéo, localement, avec l'accord de la
  personne ; effaçables.
- **Existe en session, à valider avec des personnes sourdes signantes** :
  [reconnaissance personnelle, commandes et limites](../specs/mains-signes-session.md). Interface à raccorder. **Étape** : 6.
- **Faisabilité** : M — apprentissage sur quelques démonstrations, d'après les résultats publiés pour les gestes
  personnalisés.

## M3. Il remarque qu’on lui signe

- **Situation** : quelqu'un commence à signer face à Cozmo pendant qu'il fait autre chose.
- **Ce qu'on voit** : il s'arrête, lève la tête vers la personne pour cadrer ses mains et son visage, et la regarde
  signer (yeux attentifs) ; si les mains sortent du champ, il recule un peu ou relève la tête, et l'interface le dit.
- **Accessibilité** : c'est l'équivalent de « l'appeler par son nom » (B8) pour une personne qui ne parle pas.
- **Existe en session, à valider avec des personnes sourdes signantes** : mouvement soutenu et adressé,
  caméra immobile, offres de main exclues ; si les roues roulent déjà, une main candidate adressée provoque
  d’abord une pause bornée pour confirmer le mouvement caméra immobile. Sans confirmation, la pause expire.
  Cette interruption motrice est refusée pendant une partie active ;
  [reconnaissance personnelle, commandes et limites](../specs/mains-signes-session.md). Interface à raccorder. **Étape** : 6.
- **Faisabilité** : M — cadrage par une caméra posée sur la table qui regarde vers le haut.
