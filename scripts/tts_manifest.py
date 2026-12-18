"""Validate the same manifest locally and in the Kaggle notebook."""
import math
import wave
from pathlib import Path


def validate_manifest(entries, source):
    source = Path(source)
    if not isinstance(entries, list) or not entries:
        raise ValueError('scripts.json must be a nonempty JSON array')
    outputs = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError('Each script entry must be an object')
        entry.setdefault('spk_audio', 'base_voice.wav')
        entry.setdefault('emo_text', 'confident, warm, energetic and heroic')
        entry.setdefault('emo_alpha', 0.85)
        entry.setdefault('duration_factor', 0.95)
        if not isinstance(entry.get('text'), str) or not entry['text'].strip():
            raise ValueError('Every entry requires nonempty text')
        for key in ['spk_audio', 'emo_audio', 'output_filename']:
            if key not in entry and key == 'emo_audio':
                continue
            name = entry.get(key)
            if not isinstance(name, str) or Path(name).name != name or not name.endswith('.wav'):
                raise ValueError(f'{key} must be a plain .wav filename: {name!r}')
            if key != 'output_filename':
                with wave.open(str(source / name)) as audio:
                    if audio.getnframes() == 0:
                        raise ValueError(f'Empty reference: {name}')
        name = entry['output_filename']
        if name in outputs:
            raise ValueError(f'Duplicate output filename: {name}')
        outputs.add(name)
        for key, low, high in [('emo_alpha', 0, 1), ('duration_factor', 0.5, 2)]:
            value = entry[key]
            if not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
                raise ValueError(f'{key} must be between {low} and {high}')
        vector = entry.get('emo_vector')
        if vector is not None:
            if (not isinstance(vector, list) or len(vector) != 8 or
                any(not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 <= v <= 1 for v in vector)):
                raise ValueError('emo_vector must contain eight values between 0 and 1')
        if not isinstance(entry['emo_text'], str) or not entry['emo_text'].strip():
            raise ValueError('emo_text must be nonempty')
    return entries
