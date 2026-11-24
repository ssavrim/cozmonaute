# Vie privée

*Étude de faisabilité et de conformité. Visages, voix, photos, mémoire : que peut-on garder, et à quelles conditions ?
Cas : B1, B2, B3, B8, I2, I3, L6. Ceci n'est pas un avis juridique.*

## Repères

- Une empreinte de visage servant à **identifier** une personne est une donnée biométrique (catégorie particulière du
  RGPD, article 9).
- L'usage purement personnel ou domestique échappe au RGPD (« exemption domestique »), mais elle ne couvre ni les
  personnes filmées hors du foyer, ni un fournisseur qui traiterait ces données. Cozmonaute est un logiciel local, sans
  service distant pour la vision : le traitement reste celui de la personne, chez elle.
- L'analyse d'une fonction de reconnaissance de « visages familiers » d'une sonnette connectée conclut que le problème
  vient des **visages non enregistrés** : chaque visiteur est converti en empreinte sans l'avoir accepté. Solution
  proposée : reconnaissance sur l'appareil, **empreinte d'un visage non reconnu jetée immédiatement**, consentement des
  personnes enregistrées, transparence.

## Conséquences

| Exigence | Verdict |
|----------|---------|
| Reconnaissance des visages locale, empreintes stockées seulement pour les personnes enregistrées avec leur accord | **F** (existant : enregistrement explicite, stockage local) |
| Empreinte d'un visage inconnu jamais écrite sur disque, jetée dès la comparaison | **F** |
| « Apprivoiser » un inconnu (B2) seulement pendant sa présence continue, sans le reconnaître ensuite | **F** (suivi du visage dans l'image, pas d'identité) |
| Effacement d'une personne : images, modèle et mémoire | **F** |
| Écoute du nom locale, jamais d'audio vers un service distant | **C** ([`voix.md`](voix.md)) |
| Photos du journal de vie seulement avec accord au moment de la prise, locales | **F** |
| Noms masqués pour l'assistant par défaut | **F** |
| Aucune image de caméra envoyée au LLM | **F** (règle existante) |

## Sources

- [EDPB, Guidelines 3/2019 on processing of personal data through video
  devices](https://edpb.europa.eu/sites/default/files/files/file1/edpb_guidelines_201903_video_devices_en.pdf).
- [Data Protection Commission (Irlande), What is the household
  exemption?](https://dataprotection.ie/en/faqs/general/what-household-exemption).
- [Amazon Ring "Familiar Faces" is a textbook
  example](https://www.thatprivacyguy.com/blog/amazon-ring-familiar-faces-is-textbook-example-for-ecd).
