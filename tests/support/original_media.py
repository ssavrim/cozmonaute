"""Test helpers shared by several test files (first written for test_original_media)."""
import os
from unittest.mock import patch

from pycozmo import anim_encoder as enc
from cozmonaute.pycozmo_ext import wem

from support.sound_banks import soundbanks_info, write_sound_dir


EYE = [0.0] * 4 + [1.0] * 2 + [0.0] * 13
#: Sound events of the synthetic banks: event id -> (media id, constant level, frames).
EVENTS = {1001: (11, 1100, 3), 1002: (12, 1200, 3)}
#: Their names in SoundbanksInfo.xml.
MEDIA = {11: 'Robot_VO__Fall_Asleep_01.wav', 12: 'Robot_SFX__Sad_01.wav'}
SOUND_EVENTS = {1001: 'Play__Robot_VO__Fall_Asleep', 1002: 'Play__Robot_SFX__Sad'}


def build_catalog(root):
    """Synthetic catalog laid out like a local resources folder (no original data).
    Sounds start on frames 2 and 3 of PyCozmo's frame timing (67 and 100 ms)."""
    anims = root / 'obb/assets/cozmo_resources/assets/animations'
    anims.mkdir(parents=True)
    sounds = root / 'obb/assets/cozmo_resources/sound/AudioAssets'
    write_sound_dir(sounds, EVENTS)
    face = lambda at: enc.AnimProceduralFace(trigger_time_ms=at, left_eye=EYE, right_eye=EYE)
    clips = enc.AnimClips([
        enc.AnimClip('anim_gotosleep_getin_01', [
            face(0), face(50), enc.AnimHeadAngle(trigger_time_ms=10, duration_ms=100, angle_deg=-10),
            enc.AnimBodyMotion(trigger_time_ms=0, duration_ms=100, radius_mm='STRAIGHT', speed=20),
            enc.AnimRobotAudio(trigger_time_ms=67, audio_event_ids=[1001], probabilities=[1.0]),
            enc.AnimRobotAudio(trigger_time_ms=100, audio_event_ids=[1002], probabilities=[1.0])]),
        enc.AnimClip('anim_energy_wakeup_01', [face(0), enc.AnimRobotAudio(trigger_time_ms=0, audio_event_ids=[1001], probabilities=[1.0])]),
    ])
    clips.to_fb_file(str(anims / 'test.bin'))
    # The media names that PyCozmo reads from SoundbanksInfo.xml: the sound list and creation media.
    (sounds / 'SoundbanksInfo.xml').write_text(soundbanks_info(MEDIA, SOUND_EVENTS), encoding='utf-8')


def isolate_codebooks(test, root, present=True):
    """Point PyCozmo at ``root/pycozmo`` for the test, with a placeholder for the Vorbis codebooks when
    ``present``: results must not depend on the codebooks installed on the machine. The synthetic sounds
    are IMA ADPCM, which never reads them."""
    test.enterContext(patch.dict(os.environ, PYCOZMO_DIR=str(root / 'pycozmo')))
    if present:
        path = wem.codebooks_path()
        path.parent.mkdir(parents=True)
        path.write_bytes(b'placeholder')
