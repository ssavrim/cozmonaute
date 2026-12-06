# H. Apprentissage et progrès

*Cas d'utilisation, thème H. Vue d'ensemble, statut et étape de chaque cas : [`README.md`](README.md).*

## H1. Découvrir son corps

- **Situation** : les premiers jours, dans des moments calmes.
- **Ce qu’on voit** : de petits mouvements de tête et de bras, sans roues en autonomie.
- **Sécurité** : chaque essai passe par la protection commune, avec un budget de 20 essais et 10 min, un espacement d’au moins 8 s et Arrêt prioritaire. Une posture hors des bornes est préparée par petits pas protégés et comptés, sans score de calibration.
- **Existe en session, à valider sur robot** : le cerveau propose la découverte, la télémétrie permet d’ajuster le modèle corporel local par robot. Le budget épuisé ou expiré supprime les propositions. Voir le [contrat de session](../specs/corps-session.md).

## H2. Apprendre une couleur montrée

- **Situation** : la personne montre un objet d'une couleur et la nomme dans l'interface.
- **Ce qu'on voit** : il la retrouve ensuite sur d'autres objets, et s'en réjouit ; il se trompe parfois au début.
- **Existe en session, à valider sur robot** : apprentissage consenti des statistiques en couleur, reconnaissance
  près de la main (sinon au centre), après nouvelle présentation et réaction avec délai ; [commandes et limites](../specs/mains-signes-session.md).
  Interface à raccorder. **Étape** : 6.
- **Faisabilité** : M — balance des blancs et éclairage font varier les teintes ; vocabulaire réduit aux couleurs qui
  passent le protocole.

## H3. Lire ses acquis dans Son journal

Son journal présente les acquis corporels en mots simples, avec leur date lorsqu’elle est connue. Il conserve aussi les mots et les jalons de vie. Il n’annonce aucune compétence de poussée ou d’empilement. Les couleurs et les personnes se gèrent dans « Lui apprendre ».
