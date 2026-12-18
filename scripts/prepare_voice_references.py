#!/usr/bin/env python3
"""Extract the selected performances without changing pitch, pace, or dynamics."""
import argparse
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('source', type=Path, help='Original MP3 or WAV compilation')
    args = parser.parse_args()
    if not args.source.is_file():
        parser.error(f'Audio source does not exist: {args.source}')
    output = ROOT / 'assets/voice_clips'
    output.mkdir(exist_ok=True, parents=True)
    selections = json.loads((ROOT / 'assets/reference_segments.json').read_text())
    for clip in selections['clips']:
        name = clip['filename']
        assert Path(name).name == name and name.endswith('.wav')
        subprocess.run(['ffmpeg', '-nostdin', '-hide_banner', '-loglevel', 'error',
                        '-y', '-i', str(args.source), '-ss', str(clip['start']),
                        '-t', str(clip['end'] - clip['start']),
                        '-ac', '1', '-ar', '24000', '-c:a', 'pcm_s16le',
                        str(output / name)], check=True)
        print(f"Extracted {name}: {clip['start']:.2f}–{clip['end']:.2f}s")


if __name__ == '__main__':
    main()
