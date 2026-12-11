# Textes de licence supplémentaires

Les roues conservent leurs propres textes LICENSE/NOTICE. Ces deux copies
supplémentaires viennent de dépôts amont, sans modification. Leur origine,
commit et SHA-256 sont enregistrés dans [provenance.json](provenance.json).
Elles sont incluses dans le candidat de revue et vérifiées à la construction.

| Fichier | Origine et portée établie | Limite |
| --- | --- | --- |
| [flatbuffers.LICENSE](flatbuffers.LICENSE) | Licence du dépôt Google FlatBuffers au tag v25.12.19, commit `7e163021e59cca4f8e1e35a7c828b5c6b7915953` ; texte Apache 2.0. | La roue Python 25.12.19 est identifiée séparément par son empreinte PyPI ; l'absence de texte dans cette roue n'est pas corrigée en modifiant la roue. Le rapprochement source/binaire complet reste à effectuer. |
| [cozmo-sdk.LICENSE](cozmo-sdk.LICENSE) | Texte du dépôt Anki SDK, commit `dd29edef18748fcd816550469195323842a7872e`, comportant sa mention d'attribution et Apache 2.0. | La NOTICE PyCozmo mentionne SDK et cozmoclad ; ce texte ne suffit pas à attribuer chaque fichier hérité ni à prouver tous les droits du fork. |

Sources primaires consultées le 10 novembre 2026 :
[FlatBuffers v25.12.19](https://github.com/google/flatbuffers/blob/7e163021e59cca4f8e1e35a7c828b5c6b7915953/LICENSE),
[Anki Cozmo SDK](https://github.com/anki/cozmo-python-sdk/blob/dd29edef18748fcd816550469195323842a7872e/LICENSE.txt).
Ces copies documentent les droits des composants tiers ; la licence générale
de la console est la licence MIT du fichier [`LICENSE`](../../LICENSE) à la
racine du dépôt, qui ne couvre ni ces composants ni les ressources du robot.
