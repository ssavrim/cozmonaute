# World model

*Feasibility study for [`world-model.md`](../specs/world-model.md). Cases: D4, E4, F2, G3, E7, B7.*

## Questions

1. Can we honestly say where an object is when we cannot see it?
2. Are positions accurate enough to search, stack and return?
3. What happens to all this when the robot is picked up or restarted?

## Research findings

- The **object permanence filter** (2024) assumes that perception will always be imperfect: when an
  object disappears, it predicts its position if it was moving, associates it with an occluding object if it was stationary, and
  **increases its uncertainty** while it remains hidden; it keeps several hypotheses when two occluders are
  plausible, and signals excessive uncertainty so that the robot changes its behaviour. Our four-state
  model is a simple version of this: the same idea of explicit uncertainty, without a particle filter.
- **Perceptual anchoring** (linking a symbol such as "cube 2" to successive observations) and maintaining a reliable world
  while accounting for the robot's actions are classic problems; for three cubes identified by their markers
  and radio, the association is trivial.

## Accuracy

- **Markers**: 25 mm, or 24 px at 30 cm and 12 px at 60 cm. Marker pose error increases with distance and
  angle; a head-on pose is ambiguous. Expected order of magnitude: a few millimetres at 30 cm, centimetres at
  60 cm (**M**, to be measured at step 0 with a ruler).
- **Odometry**: drifts with distance travelled and rotations; it is realigned using the charger (marker).
- **Height** (stacks): the marker's 3D pose provides a height; the expected difference between two stacked cubes is
  44 mm, far greater than the likely error below 40 cm: **C** (keep the height, currently discarded).

## Verdicts

| Requirement | Verdict |
|-------------|---------|
| Observed, known, moved, unknown states; honest responses | **F** |
| Invalidation when picked up and when the reference frame changes | **F** (the odometry reference frame is known) |
| Positions relative to the charger, revalidated after restart | **F** if the charger is seen again; otherwise the position remains a memory |
| Search first at the last seen location | **F** |
| "On top of" relation | **C** (height retained, counterexamples from the protocol) |
| Uncertainty quantified in mm | **M** (coefficients to be measured) |

## Sources

- [Object Permanence Filter for Robust Tracking with Interactive Robots](https://arxiv.org/abs/2403.08231).
- [Maintaining a Reliable World Model using Action-aware Perceptual Anchoring](https://arxiv.org/pdf/2107.03038).
- [Investigation of ArUco Marker Placement for Planar Indoor Localization](https://arxiv.org/html/2509.17345v3).
