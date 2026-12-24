"""Compile and play a v2 timeline through the FlatBuffers path without a MediaLibrary (no resources)."""
from cozmonaute.creation_clips import compile_timeline, play
from cozmonaute.original_media import ClipPlayer, CreationSound


def play_timeline(timeline, load_sound=None, *, still=False, initial_head_deg=0, initial_lift_mm=32, player=None):
    """(PreprocessedClip, Compiled): the timeline compiled to a FlatBuffers clip, read back by PyCozmo and played
    like an original clip, its stored sounds registered on a renderer without sound banks."""
    compiled = compile_timeline(timeline, load_sound)

    def resolve(audio_id):
        pcm = compiled.pcm.get(audio_id)
        return CreationSound(pcm=pcm) if pcm is not None else None
    clip = play(compiled, player or ClipPlayer(), resolve, still=still, initial_head_deg=initial_head_deg,
                initial_lift_mm=initial_lift_mm)
    return clip, compiled
