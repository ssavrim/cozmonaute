"""Export a reproducible listening set without connecting to a robot.

Usage: .venv/bin/python scripts/ecouter_vocalises.py /tmp/vocalises --variants 3
"""

import argparse
import json
from pathlib import Path
import sys
import wave

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cozmonaute.vocalises import EMOTIONS, Personality, synthesize


def main(argv=None):
    parser = argparse.ArgumentParser(description='Exporter les vocalises en WAV mono pour les écouter.')
    parser.add_argument('folder', type=Path, help='Dossier de destination des fichiers WAV.')
    parser.add_argument('--seed', type=int, default=0, help='Graine initiale reproductible.')
    parser.add_argument('--variants', type=int, default=3, help='Nombre de prises par émotion (1 à 20).')
    parser.add_argument('--intensity', type=float, default=.6, help='Intensité de 0 à 1.')
    parser.add_argument('--pitch', type=float, default=430, help='Hauteur de base, de 260 à 650 Hz.')
    parser.add_argument('--timbre', type=float, default=1, help='Timbre de .75 à 1.35.')
    parser.add_argument('--stage', choices=('bebe', 'enfant', 'adulte'), default='bebe')
    args = parser.parse_args(argv)
    if not 1 <= args.variants <= 20:
        parser.error('Le nombre de prises doit être entre 1 et 20.')
    # Validate the synthesis parameters before creating files or directories.
    try:
        personality = Personality(args.pitch, args.timbre)
        clips = [(emotion, take, synthesize(emotion, seed=args.seed + take,
                  personality=personality, intensity=args.intensity, stage=args.stage))
                 for emotion in (*EMOTIONS, 'babil') for take in range(args.variants)]
    except ValueError as exc:
        parser.error(str(exc))
    args.folder.mkdir(parents=True, exist_ok=True)
    metadata = []
    for emotion, take, clip in clips:
        filename = f'{emotion}_{take + 1:02d}.wav'
        with wave.open(str(args.folder / filename), 'wb') as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(clip.sample_rate)
            output.writeframes(clip.samples.astype('<i2').tobytes())
        metadata.append({'file': filename, 'seed': args.seed + take,
                         'onset_s': clip.timing.onset, 'peak_s': clip.timing.peak,
                         'end_s': clip.timing.end})
    (args.folder / 'reperes.json').write_text(json.dumps({
        'intensity': args.intensity, 'base_pitch_hz': args.pitch,
        'timbre': args.timbre, 'stage': args.stage, 'clips': metadata,
    }, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'{len(clips)} fichiers WAV et leurs repères écrits dans {args.folder}.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
