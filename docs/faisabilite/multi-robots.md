# Deux Cozmo

*Étude de faisabilité du cas I5 (rencontrer un autre Cozmo).*

## Contraintes

- Chaque Cozmo est **son propre point d'accès Wi-Fi** et répond toujours à la même adresse (172.31.1.1) ; il n'accepte
  que des paquets venant de son réseau (172.31.1.0/24). Un PC rejoint un seul robot par interface Wi-Fi.
- Deux robots sur un même PC demandent deux interfaces Wi-Fi **et** une séparation réseau (même adresse des deux
  côtés : espaces de noms réseau sous Linux). Plus simple : **deux PC**, chacun avec son robot et son Cozmonaute,
  reliés par le réseau filaire ou un autre réseau.
- Un Cozmo n'a pas de marqueur : pour que l'un reconnaisse l'autre, il faut soit un **repère posé sur le robot** (un
  marqueur du jeu de Cozmo collé sur le dos), soit un **détecteur appris** (images à collecter), soit un **échange
  réseau** entre les deux Cozmonaute (chacun annonce sa position relative au chargeur commun).

## Verdict

**C** — exploratoire : deux PC (ou un PC avec deux interfaces et des espaces de noms réseau), un repère visuel sur
chaque robot, un échange entre les deux Cozmonaute. Rien de cela n'est nécessaire aux autres cas : I5 reste après
l'étape 9.

## Sources

- PyCozmo, [Capturing Cozmo Communication](https://pycozmo.readthedocs.io/en/latest/external/capturing.html) (point
  d'accès, adresses, filtrage du sous-réseau).
