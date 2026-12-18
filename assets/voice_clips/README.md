# Voice references

Place a clean, single-speaker `base_voice.wav` here. Optional mood references
can also be added as WAV files and selected with `emo_audio` in
`assets/scripts.json`. Use PCM16 mono WAV; 24 kHz is used for the prepared clips.
Short, complete phrases are preferable to a compilation with abrupt changes.

The supplied Buzz Lightyear MP3 is the source for the prepared references.
`assets/reference_segments.json` records their source timestamps. Recreate them:

```bash
python3 scripts/prepare_voice_references.py "/path/to/Toy Story Racer Buzz Lightyear Voice Clips.mp3"
```

Conversion preserves pitch, pacing, and volume dynamics. It does not remove
music or effects already present in the recording. The mood labels are starting
points; listen to the extracted clips and replace them if necessary.

IndexTTS-2.5 conditions on these clips; this pipeline does not fine-tune model
weights. `base_voice.wav` sets the voice identity. Each dialogue can then use:

- `emo_text`: a delivery description interpreted by QwenEmotion.
- `emo_audio`: a reference WAV filename to borrow its emotional delivery.
- `emo_vector`: eight strengths ordered as happy, angry, sad, afraid,
  disgusted, melancholic, surprised, calm.

Audio, vector, and text emotion modes are mutually exclusive in the model.
The worker uses audio first, vector second, and text otherwise. An `emo_text`
description on an audio-mode entry is documentation, not an additional control.
`emo_alpha` scales emotion strength; increasing it does not guarantee a better
match. `duration_factor` below 1 speeds up speech, above 1 slows it down.

Validate locally with `./scripts/sync_and_run_tts.sh --check`. Run without
`--check` to upload to the private Kaggle dataset and start synthesis. Output
WAVs, per-GPU logs, and timings are downloaded into dated folders under
`outputs/generated_audio/`. No dummy tone is needed when real clips exist.
