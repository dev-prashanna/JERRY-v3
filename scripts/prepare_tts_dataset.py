#!/usr/bin/env python3
"""Validate local audio/manifest and stage only the intended dataset files."""
import json
import shutil
import sys
import wave
from pathlib import Path

from tts_manifest import validate_manifest

ROOT = Path(__file__).resolve().parents[1]


def main():
    source = ROOT / 'assets/voice_clips'
    target = ROOT / 'kaggle_dataset'
    entries = validate_manifest(json.loads((ROOT / 'assets/scripts.json').read_text()), source)
    meta = json.loads((target / 'dataset-metadata.json').read_text())
    kernel = json.loads((ROOT / 'kaggle_indextts/kernel-metadata.json').read_text())
    assert meta['isPrivate'] is True
    assert kernel['is_private'] is True and kernel['enable_gpu'] is True
    assert kernel['machine_shape'] == 'NvidiaTeslaT4'
    assert kernel['dataset_sources'] == [meta['id']]
    assert kernel['id'].split('/')[0] == meta['id'].split('/')[0]
    credential = Path.home() / '.kaggle/kaggle.json'
    if credential.exists():
        credential.chmod(0o600)
        assert json.loads(credential.read_text())['username'] == meta['id'].split('/')[0]
    elif not (Path.home() / '.kaggle/access_token').exists():
        raise ValueError('Configure Kaggle credentials before running')
    clips = list(source.glob('*.wav'))
    if not clips:
        raise ValueError('Place reference WAV files in assets/voice_clips/')
    # Remove stale staged audio so an old reference cannot be uploaded again.
    for old in target.glob('*.wav'):
        old.unlink()
    for clip in clips:
        with wave.open(str(clip)) as audio:
            assert audio.getsampwidth() == 2, f'{clip.name}: expected PCM16 WAV'
            assert audio.getnframes() > 0
            print(f'{clip.name}: {audio.getnframes()/audio.getframerate():.2f}s, '
                  f'{audio.getframerate()}Hz, {audio.getnchannels()} channel(s)')
        shutil.copy2(clip, target / clip.name)
    (target / 'scripts.json').write_text(json.dumps(entries, indent=2) + '\n')
    print(f'Validated {len(entries)} dialogue entries; staged {len(clips)} WAV files.')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, AssertionError, OSError, KeyError, wave.Error) as exc:
        sys.exit(f'TTS preflight failed: {exc}')
