# Privacy

*Feasibility and compliance study. Faces, voices, photos, memory: what can be kept, and under what conditions?
Cases: B1, B2, B3, B8, I2, I3, L6. This is not legal advice.*

## Reference points

- A face template used to **identify** a person is biometric data (a special category under the GDPR, Article 9).
- Purely personal or household use falls outside the GDPR (the "household exemption"), but it covers neither people
  filmed outside the home, nor a provider that would process this data. Cozmonaute is local software, with no remote
  service for vision: the processing stays that of the person, at home.
- The analysis of a "familiar faces" recognition feature on a connected doorbell concludes that the problem comes from
  the **unregistered faces**: each visitor is converted into a template without having agreed to it. Proposed
  solution: recognition on the device, **template of an unrecognised face discarded immediately**, consent of the
  registered people, transparency.

## Consequences

| Requirement | Verdict |
|-------------|---------|
| Local face recognition, templates stored only for people registered with their consent | **F** (existing: explicit registration, local storage) |
| Template of an unknown face never written to disk, discarded as soon as it is compared | **F** |
| "Taming" a stranger (B2) only during their continuous presence, without recognising them afterwards | **F** (face tracking in the image, no identity) |
| Deleting a person: images, model and memory | **F** |
| Local listening for the name, never audio sent to a remote service | **C** ([`voice.md`](voice.md)) |
| Journal photos only with consent at the time of capture, local | **F** |
| Names hidden from the assistant by default | **F** |
| No camera image sent to the LLM | **F** (existing rule) |

## Sources

- [EDPB, Guidelines 3/2019 on processing of personal data through video
  devices](https://edpb.europa.eu/sites/default/files/files/file1/edpb_guidelines_201903_video_devices_en.pdf).
- [Data Protection Commission (Ireland), What is the household
  exemption?](https://dataprotection.ie/en/faqs/general/what-household-exemption).
- [Amazon Ring "Familiar Faces" is a textbook
  example](https://www.thatprivacyguy.com/blog/amazon-ring-familiar-faces-is-textbook-example-for-ecd).
