# Sign language

*Feasibility study. Can Cozmo recognise a few French Sign Language (LSF) signs (M1, M2, M3) and alphabet letters
(M4) with his camera, and how can this be done acceptably for deaf people?*

## What the task involves

- A sign language is not a sequence of gestures: it has its own grammar and uses space, facial expressions
  and posture. **Translating** LSF is beyond this project's scope, and promising it would be misleading.
- What is possible: **isolated sign recognition**, one at a time, within a **small vocabulary** learned
  with the person signing.

## Research findings

| Result | Source |
|--------|--------|
| Isolated Brazilian Sign Language signs: **0.94** (20 signs, 12 people) and **0.91** (56 signs, 5 people) in evaluation on a previously unseen person, using 80 MediaPipe landmarks (hands, body, lips); the full 543 landmarks perform **worse** (0.70) | [Proper Body Landmark Subset… (LIBRAS)](https://arxiv.org/html/2510.24887v3) |
| Flemish Sign Language, 292 signs, 11 test participants: **≈ 46%** with MediaPipe landmarks, better than image-based models; normalising landmarks and filling gaps matter greatly | [Towards the extraction of robust sign embeddings…](https://ar5iv.labs.arxiv.org/html/2306.17558) |
| Custom gestures learned from one demonstration: 90 to 94% for 2 to 4 gestures, with a "background" class that rejects other movements | [Vision-Based Hand Gesture Customization…](https://arxiv.org/html/2402.08420v2) |
| Static alphabet letters (American Sign Language) recognised at over 99% using hand landmarks, but only on images from the same dataset; moving letters excluded; similar letters (A, M, N, S, T) confused | [An Open-Source ASL Fingerspell Recognition…](https://arxiv.org/pdf/2408.09311) |
| For human signers, 320×240 video remains understandable; 10 frames/s was even rated better than 15 at low bitrates; display size does not change comprehension, but frame rate does | [Tran et al., ASSETS 2013](https://mobileasl.cs.washington.edu/downloads/assets13-tran.pdf) |

**LSF data**: the accessible dataset from a French-speaking region (LSFB-ISOL, non-commercial licence) is in
**French Belgian Sign Language**, not LSF; public LSF corpora are small. A signer-independent LSF model
is therefore unrealistic here: recognition relies on **learning with the person in the household**.

## Cozmo-specific constraints

- **Framing**: the camera sits on the table and looks upwards; the signing space (from face to
  waist, shoulder to shoulder) is ≈ 60 × 60 cm. With a 58° × 45° field of view, ≈ 0.8 to 1 m is needed to fit it all in.
- **Hand detail**: at 1 m, a palm is ≈ 26 px and a finger ≈ 5 px ([`vision.md`](vision.md)): precise finger
  shapes are lost; **movement**, **location** relative to the body and coarse hand shape remain
  usable. Hence a vocabulary chosen to be distinct through these cues.
- **15 frames/s**: half the rate of published datasets (≈ 30); sufficient for human eyes, to be measured for
  machines.
- **Processing**: hands + body + lips in each frame (MediaPipe Holistic or hands + pose); heavier than hands
  alone ([`latencies.md`](latencies.md), load to be measured).
- **Addressed or not**: people signing to each other are not talking to Cozmo; react only if the person is
  facing him (face and body orientation).

## Acceptability

- The European Union of the Deaf calls for tools **co-designed with deaf people** that **complement rather than
  replace** interpreters, with **informed consent** for signers' data and without
  distorting the language.
- A survey of deaf and hard-of-hearing people: conditional support; concerns about inaccurate tools,
  projects conducted without them and replacement of interpreters; a call for "nothing about us without us".
- Implications: the vocabulary and interaction setup are chosen **with** deaf signers; Cozmo
  is never presented as a translator; only landmarks (not video) are kept, locally; Cozmo's name sign
  is given by a deaf person.

## Verdicts

| Requirement | Verdict |
|-------------|---------|
| 10 to 20 isolated signs learned with the person (3 to 5 demonstrations), recognised up to ≈ 1 m, with rejection | **M** |
| LSF signs recognised for a person who did not record them | **N** (no suitable LSF data; out of scope) |
| React only to signs addressed to Cozmo | **M** |
| Frame the person (head raised, small backward movement) | **M** (head angle and distance to be measured) |
| Static alphabet letters at close range (≤ 40 cm) | **M** |
| Fast or distant fingerspelling, moving letters | **N** |
| Keep only landmarks, locally, with consent; co-design | **F** for data; **C** for co-design (finding deaf people willing to participate) |
| Translate LSF | **N** — out of scope, never promised |

## Sources

- [Proper Body Landmark Subset Enables More Accurate and 5X Faster Recognition of Isolated Signs in LIBRAS](https://arxiv.org/html/2510.24887v3).
- [Towards the extraction of robust sign embeddings for low resource sign language recognition](https://ar5iv.labs.arxiv.org/html/2306.17558).
- [LSFB-ISOL (Hugging Face)](https://huggingface.co/datasets/ppoitier/lsfb-isol); [LSFB-CONT and LSFB-ISOL](https://researchportal.unamur.be/fr/publications/lsfb-cont-and-lsfb-isol-two-new-datasets-for-vision-based-sign-la);
  [Dicta-Sign-LSF-v2](https://www.sign-lang.uni-hamburg.de/lr/compendium/corpus/dictasignlsfv2.html).
- [An Open-Source American Sign Language Fingerspell Recognition and Semantic Pose Retrieval Interface](https://arxiv.org/pdf/2408.09311).
- [Tran et al., sign language video intelligibility (ASSETS 2013)](https://mobileasl.cs.washington.edu/downloads/assets13-tran.pdf).
- [EUD, Ethical Framework on AI and Sign Language (2025)](https://eud.eu/wp-content/uploads/2025/07/ETHICAL-FRAMEWORK-ON-AI-AND-SIGN-LANGUAGE.pdf).
- ["Nothing about us without us": Perspectives of Global Deaf and Hard-of-hearing Community Members on Sign Language Technologies](https://arxiv.org/pdf/2512.08839).
