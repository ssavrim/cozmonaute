# PyCozmo and what Cozmonaute adds to it

Cozmonaute runs on [zayfod/pycozmo](https://github.com/zayfod/pycozmo). Only what cannot live outside the library is
changed in it, one pull request per change, on the [ssavrim/pycozmo](https://github.com/ssavrim/pycozmo) fork. The
`third_party/pycozmo` submodule pins zayfod's master plus these changes:

| Change | Branch of the fork | Why it is in PyCozmo |
| --- | --- | --- |
| Messages of the original application (docking, carried cube, cube gamma, animation events...) | `feat/original-messages` | The encoder is generated from the protocol declaration |
| Reliable transport, with priority to stops | `feat/reliable-transport` | The send window and the acknowledgements are internal to the connection |

Everything else is in `cozmonaute/pycozmo_ext/`, which only uses the modules of PyCozmo and is mixed into
`ProtocolClient` (`cozmonaute/protocol_client.py`):

| Modules | Role | Contract |
| --- | --- | --- |
| `motion`, `robot_state`, `table_edges` | Limits, leases, fresh state and known edges under the motor commands. The motion gate stays the authority ([motion protection](../motion-protection.md)). | [table-edges](table-edges.md) |
| `anim_controller`, `clips` | Lead of frames on the robot, sound buffer, end of animations; keyframe filters, variability and speed limits | [animation-stream](animation-stream.md) |
| `anim_library` | Clips, groups, triggers and choice of a clip | [animation-library](animation-library.md) |
| `wwise_audio`, `wwise_dsp`, `hierarchy`, `wem` | Sound of the animations with the settings of the sound banks | [animation-audio](animation-audio.md), [wwise-banks](wwise-banks.md) |
| `objects`, `lights` | Cube slots, cube lights with their gamma, backpack side lights | |
| `resources`, `resource_tool`, `markers` | Preparation of the original resources (`cozmonaute-resources`) and marker recognition | [resources](resources.md), [markers](markers.md) |
| `decision` | Mood, needs, choice of behaviors, reactions | [mood](mood.md), [needs](needs.md), [behavior-selection](behavior-selection.md), [reaction-triggers](reaction-triggers.md) |

These modules come from the former stack of the fork (commits c270670 and 10fcc4d). The robot trials that the contracts
report were made with that fork, not with this package.

## Rules

- Do not use `pycozmo_resources`: zayfod's version of this command downloads the original application from a third
  party. Use `cozmonaute-resources`.
- PyCozmo's `Brain` and behaviors are not used. They drive the robot without the motion gate.
- To change PyCozmo, open a pull request on the fork, from zayfod's master, and move the submodule once it is merged.
- To follow zayfod, rebase the two branches on his master, then move the submodule and run all the tests.
- PyCozmo's `opencv-python` is excluded in `pyproject.toml`: faces need the contrib build, which provides `cv2` too.

The tests of the package are in `tests/pycozmo_ext/` and run with `uv run pytest tests/pycozmo_ext`.
