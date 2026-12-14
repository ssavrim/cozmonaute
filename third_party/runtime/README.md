# Runtime licence sources

[provenance.json](provenance.json) records the upstream commit, URL, retrieval
date, size and SHA-256 of each licence text. The hashes identify these copies
only. The manifest records no decision on redistribution of the software.

- [FlatBuffers](flatbuffers.LICENSE) contains the Apache 2.0 text from
  [v25.12.19](https://github.com/google/flatbuffers/blob/7e163021e59cca4f8e1e35a7c828b5c6b7915953/LICENSE).
  The Python wheel is separately pinned in [uv.lock](../../uv.lock). The
  correspondence between the source and the wheel remains unverified.
- [Anki Cozmo SDK](cozmo-sdk.LICENSE) contains the attribution and Apache 2.0
  terms from the [SDK repository](https://github.com/anki/cozmo-python-sdk/blob/dd29edef18748fcd816550469195323842a7872e/LICENSE.txt).
  The pinned PyCozmo fork carries the SDK and cozmoclad attributions in
  `third_party/pycozmo/NOTICE`. The SDK licence alone does not establish the
  provenance or rights for every inherited file.

See the project [NOTICE](../../NOTICE). Cozmonaute's [MIT licence](../../LICENSE)
does not cover third-party components or grant rights to redistribute robot
animations, sounds or other original resources.
