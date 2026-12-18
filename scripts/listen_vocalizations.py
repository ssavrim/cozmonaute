"""Export a reproducible listening set without connecting to a robot.

Usage: .venv/bin/python scripts/listen_vocalizations.py /tmp/vocalises --variants 3
"""

import argparse
import json
from pathlib import Path
import sys
import wave

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cozmonaute.vocalizations import EMOTIONS, Personality, synthesize


def main(argv=None):
    parser = argparse.ArgumentParser(description='Export vocalizations as mono WAV files for listening.')
    parser.add_argument('folder', type=Path, help='Destination folder for WAV files.')
    parser.add_argument('--seed', type=int, default=0, help='Reproducible initial seed.')
    parser.add_argument('--variants', type=int, default=3, help='Number of takes per emotion (1 to 20).')
    parser.add_argument('--intensity', type=float, default=.6, help='Intensity from 0 to 1.')
    parser.add_argument('--pitch', type=float, default=430, help='Base pitch, from 260 to 650 Hz.')
    parser.add_argument('--timbre', type=float, default=1, help='Timbre from .75 to 1.35.')
    parser.add_argument('--stage', choices=('bebe', 'enfant', 'adulte'), default='bebe')
    args = parser.parse_args(argv)
    if not 1 <= args.variants <= 20:
        parser.error('The number of takes must be between 1 and 20.')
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
    print(f'{len(clips)} WAV files and their timing markers written to {args.folder}.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
