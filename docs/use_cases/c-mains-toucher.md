# C. Mains et toucher

*Cas d'utilisation, thème C. Vue d'ensemble, statut et étape de chaque cas : [`README.md`](README.md).*

## C1. Une main tendue : peur ou curiosité

- **Situation** : une main ouverte s'approche, paume vers lui.
- **Ce qu'on voit** : soit il a peur et recule de quelques centimètres ; soit il est curieux, s'approche doucement et
  lève son bras pour la toucher.
- **Selon l'état et la mémoire** : curieux si la personne est connue et la confiance haute ; craintif sinon, ou si on
  l'a beaucoup secoué ; avec l'habitude, de moins en moins craintif.
- **Sécurité** : approche de quelques centimètres au plus, bras lent, arrêt si la main disparaît ou bouge brusquement.
- **À faire** : détection de la main (gestes, étape 0 puis 6). **Étape** : 6.
- **Faisabilité** : M — main détectable jusqu'à environ 60 cm avec cette caméra ; au-delà, hors périmètre
  ([`vision.md`](../faisabilite/vision.md)).

## C2. Taper dans la main avec son bras

- **Situation** : la personne présente son poing ou sa main à hauteur du bras.
- **Ce qu'on voit** : Cozmo lève le bras et vient « taper » ; il se réjouit du contact (le choc se voit dans
  l'accéléromètre du robot).
- **À faire** : geste reconnu, détection du contact, réaction. **Étape** : 6.
- **Faisabilité** : M — détection du contact par le bras à mesurer ([`cubes.md`](../faisabilite/cubes.md)).

## C3. Gestes appris : stop, viens, tourne

- **Situation** : un petit vocabulaire de gestes enregistré par la personne.
- **Ce qu'on voit** : « stop » l'arrête, « viens » le fait approcher (dans les limites de la table), « tourne » le fait
  pivoter.
- **Sécurité** : « stop » est un arrêt comme les autres ; un geste ne lève jamais le verrou d'Arrêt.
- **À faire** : tout. **Étape** : 6.
- **Faisabilité** : M — 3 à 5 gestes jusqu'à 60 cm, d'après les résultats publiés d'apprentissage sur une démonstration
  ([`vision.md`](../faisabilite/vision.md)).

## C4. Être touché

- **Situation** : on lui tapote la tête ou le dos.
- **Ce qu'on voit** : il se tourne, content si son calme est haut, agacé après des tapes répétées.
- **Contrainte** : Cozmo ne sent pas une caresse : seule une tape franche, quand il est immobile, est détectée par son
  accéléromètre (vérifié sur un robot ; son capteur de toucher du dos lit toujours 0).
- **Existe** : réaction à une tape. **À faire** : réaction selon le calme. **Étape** : 1.

## C5. Être soulevé, porté, retourné

- **Existe** : réactions à la chute, au soulèvement, au port prolongé, à chaque orientation, à la repose.
- **À faire** : ces événements font baisser le calme ([`etats-personnage.md`](../specs/etats-personnage.md)). **Étape**
  : 1.
