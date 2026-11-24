# B. Personnes

*Cas d'utilisation, thème B. Vue d'ensemble, statut et étape de chaque cas : [`README.md`](README.md).*

## B1. Un visage connu : curieux et enjoué

- **Situation** : un visage enregistré entre dans le champ.
- **Ce qu'on voit** : les yeux s'agrandissent, il se tourne vers la personne, la salue (par son nom si la voix est
  disponible), l'invite à jouer.
- **Selon l'état et la mémoire** : plus enjoué si l'envie de jouer est haute ; rappelle le dernier jeu fait ensemble
  (I1) ; plus réservé si le calme est bas.
- **Existe** : reconnaissance locale des visages enregistrés, salut, suivi, invitation (variantes, jamais deux fois la
  même). **À faire** : réaction différente pour un visage connu et un inconnu, mémoire par personne.
- **Étape** : 4.
- **Faisabilité** : M — reconnaissance fiable jusqu'à 1 m à mesurer (protocole « Visages ») ; LBPH actuel à comparer à
  un descripteur appris ([`vision.md`](../faisabilite/vision.md)).

## B2. Un visage inconnu : méfiant et timide, puis apprivoisé

- **Situation** : un visage non enregistré.
- **Ce qu'on voit** : Cozmo garde ses distances, regarde par en dessous, détourne les yeux puis revient, recule un peu
  si
  la personne approche vite. Après quelques rencontres calmes dans la même séance, il s'enhardit.
- **Selon l'état** : plus méfiant si la confiance ou le calme sont bas.
- **Vie privée** : un visage inconnu n'est pas enregistré ; la mémoire garde seulement « une personne inconnue, à telle
  heure », sans image ni signature du visage.
- **À faire** : variantes timides, apprivoisement dans la séance. **Étape** : 4.
- **Faisabilité** : M pour la reconnaissance, F pour la vie privée : l'empreinte d'un inconnu est jetée aussitôt,
  l'apprivoisement ne vaut que pendant sa présence ([`vie-privee.md`](../faisabilite/vie-privee.md)).

## B3. Faire connaissance

- **Situation** : la personne demande, dans l'interface, que Cozmo apprenne son visage.
- **Ce qu'on voit** : Cozmo la regarde attentivement, fait quelques petits mouvements de tête, puis montre qu'il a
  retenu (joie, nom prononcé).
- **Existe** : enregistrement local d'un visage avec un nom, à la demande. **À faire** : mise en scène, lien avec la
  naissance (A1). **Étape** : 4.

## B4. Quelqu'un de trop près

- **Existe** : un visage très proche ou qui arrive vite rend Cozmo effrayé (il recule), méfiant ou agacé.
- **À faire** : choix pondéré par les états (agacé si le calme est bas). **Étape** : 1.

## B5. Quelqu'un qui s'en va

- **Existe** : après un départ, Cozmo appelle la personne quelques fois, puis la cherche du regard.
- **À faire** : plus d'appels si la sociabilité est haute. **Étape** : 1.

## B6. Plusieurs personnes

- **Situation** : deux visages ou plus dans le champ.
- **Ce qu'on voit** : il regarde l'un puis l'autre, s'attarde sur la personne qu'il connaît le mieux, salue chacun une
  fois.
- **À faire** : attention répartie entre plusieurs visages. **Étape** : 4.

## B7. Faire un cadeau

- **Situation** : Cozmo est content d'une personne (souvent vue, félicité, jeu partagé).
- **Ce qu'on voit** : il pousse un cube jusqu'à elle, ou lui offre un petit spectacle (lumières des cubes et du dos,
  son, danse sur place), puis attend sa réaction.
- **Sécurité** : pousser un cube vers une personne est un mouvement du compagnon, sous la protection commune.
- **À faire** : tout. **Étape** : 7 pour le cube apporté (poussée apprise), 4 pour le spectacle.

## B8. L'appeler par son nom

- **Situation** : la personne dit le nom de Cozmo, ou une courte phrase connue (« viens », « on joue ? »).
- **Ce qu'on voit** : il se tourne vers la personne s'il la voit, ou la cherche du regard, et répond.
- **Contrainte** : Cozmo n'a pas de micro utilisable ; l'écoute passe par le micro du PC ou du navigateur, activée
  explicitement par la personne, et s'arrête sur demande.
- **Existe** : reconnaissance vocale du navigateur dans l'interface. **À faire** : écoute du nom, réponse. **Étape** :
  4.
- **Faisabilité** : C — écoute locale (Vosk ou reconnaissance sur l'appareil du navigateur), jamais par un service
  distant ; fausses détections à mesurer ([`voix.md`](../faisabilite/voix.md)).
