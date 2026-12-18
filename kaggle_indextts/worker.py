"""Embedded into the notebook by scripts/build_indextts_notebook.py."""
import argparse
import json
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--jobs', required=True)
    parser.add_argument('--input', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--physical-gpu', required=True, type=int)
    args = parser.parse_args()
    import numpy as np
    import soundfile as sf
    import torch
    from indextts.infer_v2_5 import IndexTTS2

    assert torch.cuda.is_available() and torch.cuda.device_count() == 1
    assert 'T4' in torch.cuda.get_device_name(0)
    torch.manual_seed(42)
    np.random.seed(42)
    # 2.5 supports BF16 rather than the old use_fp16 option. T4 lacks native
    # BF16, so use the supported FP32 path. QwenEmotion uses FP16 internally.
    tts = IndexTTS2(cfg_path='checkpoints/config.yaml', model_dir='checkpoints',
                    device='cuda:0', use_bf16=False, use_qwen_emo=True,
                    use_cuda_kernel=False, use_deepspeed=False)
    source, output = Path(args.input), Path(args.output)
    results = []
    for job in json.loads(Path(args.jobs).read_text()):
        start = time.perf_counter()
        options = dict(spk_audio_prompt=str(source / job['spk_audio']),
                       text=job['text'], lang='EN',
                       output_path=str(output / job['output_filename']),
                       emo_alpha=job['emo_alpha'],
                       duration_factor=job['duration_factor'],
                       use_random=False, do_sample=False, verbose=True)
        # These are mutually exclusive upstream. Audio mode preserves the
        # reference performance; text mode uses QwenEmotion interpretation.
        if job.get('emo_audio'):
            options['emo_audio_prompt'] = str(source / job['emo_audio'])
        elif job.get('emo_vector') is not None:
            options['emo_vector'] = job['emo_vector']
        else:
            options.update(use_emo_text=True, emo_text=job['emo_text'])
        tts.infer(**options)
        samples, rate = sf.read(options['output_path'])
        assert samples.size > 0 and np.isfinite(samples).all()
        assert float(np.max(np.abs(samples))) > 1e-5, 'Output is silent'
        torch.cuda.synchronize()
        result = dict(output_filename=job['output_filename'],
                      seconds=len(samples) / rate, sample_rate=rate,
                      synthesis_seconds=time.perf_counter() - start,
                      physical_gpu=args.physical_gpu,
                      peak_cuda_bytes=torch.cuda.max_memory_allocated(0),
                      emotion_mode='audio' if job.get('emo_audio') else
                      'vector' if job.get('emo_vector') is not None else 'text')
        results.append(result)
        (output / f'timings-gpu-{args.physical_gpu}.json').write_text(
            json.dumps(results, indent=2) + '\n')
        print(json.dumps(result), flush=True)


if __name__ == '__main__':
    main()
