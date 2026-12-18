# Kaggle GPU execution

## Emotional speech with IndexTTS-2.5

Use `kaggle_indextts/` for TTS jobs; `kaggle_runner/` below remains the generic
GPU diagnostic. Keep these two notebook workflows separate.

- Reference PCM16 WAVs go in `assets/voice_clips/`; dialogue and delivery
  settings go in `assets/scripts.json`. Reference extraction timestamps are in
  `assets/reference_segments.json`, and `scripts/prepare_voice_references.py`
  recreates them from the source compilation. Do not substitute a test tone
  when real reference audio exists.
- `./scripts/sync_and_run_tts.sh --check` validates and stages audio, checks
  metadata, and rebuilds the self-contained notebook without network writes.
- When the user requests a synthesis run, execute
  `./scripts/sync_and_run_tts.sh`. It creates or versions the private dataset
  `prashannadeveloper/character-voice-clips`, waits for the uploaded version to
  be ready, pushes `prashannadeveloper/indextts-emotion-runner` with
  `--accelerator NvidiaTeslaT4`, polls every 15 seconds, and downloads WAVs,
  timings, and logs into `outputs/generated_audio/<run>/`.
- Keep `machine_shape: NvidiaTeslaT4`, GPU and internet enabled, and the
  notebook and dataset private. Do not pass `--public` for dataset creation.
- Edit `kaggle_indextts/worker.py` and rebuild with
  `python3 scripts/build_indextts_notebook.py`; Kaggle uploads the notebook,
  so helper code is embedded into it. Do not rely on adjacent Python files
  being uploaded automatically.
- Upstream 2.5 uses `indextts.infer_v2_5.IndexTTS2`, requires `lang`, supports
  `use_bf16` rather than `use_fp16`, and needs `use_qwen_emo=True` for text
  emotions. T4 does not support native BF16: use the supported FP32 path.
  The notebook uses pinned upstream code in its supported Python 3.11 uv
  environment because Kaggle's active Python may be too new. Do not replace
  packages beneath the live Jupyter process.
- Two independent workers each see one T4 through `CUDA_VISIBLE_DEVICES` and
  synthesize separate utterances. Inspect `timings-*.json` for physical device
  IDs and peak CUDA memory. A warmup on GPU 0 populates shared auxiliary caches
  before concurrent workers. Fewer than three dialogue entries may not keep
  both GPUs busy after warmup; never claim otherwise.
- Use `use_random=False` and deterministic generation. Emotion audio,
  vectors, and text are alternative controls, not additive. Preserve the
  performance in the reference audio and tune per-line emotion intensity and
  duration rather than maximizing every control.
- This is reference-conditioned inference, not weight training. Report output
  quality only after listening, and do not claim a completed cloud run from a
  local syntax or mocked workflow check.

For tasks that need Kaggle GPU execution, write the executable notebook in
`kaggle_runner/runner.ipynb` and keep its configuration in
`kaggle_runner/kernel-metadata.json`. This workflow uses the private notebook
`prashannadeveloper/doraemon-ai-runner`.

- Always keep `machine_shape` set to `NvidiaTeslaT4`, `enable_gpu` true, and
  `is_private` true. Always push with `--accelerator NvidiaTeslaT4`; an editor
  selection is not sufficient for subsequent CLI pushes.
- Run `./scripts/run_on_kaggle.sh` from any directory. It pushes, polls every
  15 seconds, and retrieves artifacts and execution logs to a unique run
  directory under `kaggle_outputs/runs/`. It exits nonzero on execution errors
  and prints log tails so the code can be fixed and pushed again.
- Verify CUDA, exactly two GPUs, and T4 device names before substantial work.
  Use both GPUs for model workloads with `DataParallel`,
  `DistributedDataParallel`, or supported `device_map="auto"` placement.
  Inspect placement or per-device work to verify both devices are used.
  The starter diagnostic runs an explicit calculation on each GPU.
- Save checkpoints, reports, and generated files to `/kaggle/working` so the
  output command retrieves them into `kaggle_outputs/`. Only notebook code is
  uploaded by this kernel workflow; embed supporting code in the notebook or
  attach a Kaggle dataset for dependencies and data.
- Keep credentials outside the repository. The CLI reads
  `~/.kaggle/access_token` or legacy `~/.kaggle/kaggle.json`; credential files
  must have mode `600`. Never print or commit tokens.
- After a failure, inspect the downloaded logs, fix the cause, and rerun the
  script. Do not blindly resubmit an unchanged notebook or start overlapping
  runs. Ctrl-C stops local polling; it does not cancel the remote session.
