"""Test helpers shared by several test files (first written for test_original_media)."""
import csv
import json
from pycozmo import anim_encoder as enc


EYE = [0.0] * 4 + [1.0] * 2 + [0.0] * 13

def build_catalog(root):
    """Synthetic catalog laid out like a local resources folder (no original data)."""
    anims = root / 'obb/assets/cozmo_resources/assets/animations'
    anims.mkdir(parents=True)
    sounds = root / 'obb/assets/cozmo_resources/sound'
    sounds.mkdir(parents=True)
    for media_id in ('11', '12'):
        (sounds / f'{media_id}.wem').write_bytes(b'RIFF')
    face = lambda at: enc.AnimProceduralFace(trigger_time_ms=at, left_eye=EYE, right_eye=EYE)
    clips = enc.AnimClips([
        enc.AnimClip('anim_gotosleep_getin_01', [
            face(0), face(50), enc.AnimHeadAngle(trigger_time_ms=10, duration_ms=100, angle_deg=-10),
            enc.AnimBodyMotion(trigger_time_ms=0, duration_ms=100, radius_mm='STRAIGHT', speed=20),
            enc.AnimRobotAudio(trigger_time_ms=66, audio_event_ids=[1001], probabilities=[1.0]),
            enc.AnimRobotAudio(trigger_time_ms=99, audio_event_ids=[1002], probabilities=[1.0])]),
        enc.AnimClip('anim_energy_wakeup_01', [face(0), enc.AnimRobotAudio(trigger_time_ms=0, audio_event_ids=[1001], probabilities=[1.0])]),
    ])
    clips.to_fb_file(str(anims / 'test.bin'))
    with (root / 'audio-index.csv').open('w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['media_id', 'nom_source', 'langue', 'fichier_wem'])
        w.writerow(['11', 'Robot_VO__Fall_Asleep_01.wav', 'English(US)', 'obb/assets/cozmo_resources/sound/11.wem'])
        w.writerow(['12', 'Robot_SFX__Sad_01.wav', 'SFX', 'obb/assets/cozmo_resources/sound/12.wem'])
    events = {'1001': [{'source_ids': [11, 999]}], '1002': [{'source_ids': [12]}]}
    (root / 'wwiser-candidate-media.json').write_text(json.dumps({'events': events}))
