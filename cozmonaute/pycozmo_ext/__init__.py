"""What Cozmonaute adds to PyCozmo.

These modules used to be in the ssavrim fork of PyCozmo. They only use its public modules, so that the
pinned PyCozmo stays zayfod's plus a few pull requests (see docs/specs/pycozmo/README.md):

- ``motion``, ``robot_state``, ``table_edges``, ``objects``: motion checks, cube slots and cube lights,
  mixed into ``ProtocolClient``;
- ``anim_controller``, ``clips``, ``anim_library``: streaming and choice of the original animations;
- ``wwise_audio``, ``hierarchy``, ``wwise_dsp``, ``wem``: their sound, with the settings of the sound banks;
- ``resources``, ``resource_tool``, ``markers``: preparation of the original resources, and markers;
- ``decision``: mood, needs, choice of behaviors and reactions of the original application.

Unlike the rest of Cozmonaute, they keep PyCozmo's style and licence notice (NOTICE).
"""
