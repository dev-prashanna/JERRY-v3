#!/usr/bin/env python3
"""Build a self-contained Kaggle notebook; extra source files are not uploaded."""
import json
from pathlib import Path
from textwrap import dedent

ROOT = Path(__file__).resolve().parents[1]
REVISION = 'd9e41aac89fd00b3d71497fddb287b7f24613712'


def build():
    validator = (ROOT / 'scripts/tts_manifest.py').read_text()
    worker = (ROOT / 'kaggle_indextts/worker.py').read_text()
    fallback = [dict(text='Mission control, we are ready for an extraordinary adventure!',
                     output_filename='test-heroic.wav')]
    cells = [dedent('''\
        import json, os, subprocess, sys, time
        from pathlib import Path
        working = Path('/kaggle/working')
        smi = subprocess.check_output(['nvidia-smi'], text=True)
        print(smi)
        (working / 'nvidia-smi.txt').write_text(smi)
        names = subprocess.check_output(['nvidia-smi', '--query-gpu=name', '--format=csv,noheader'], text=True).splitlines()
        assert len(names) == 2 and all('T4' in name for name in names), names
        candidates = list(Path('/kaggle/input').rglob('base_voice.wav'))
        assert len(candidates) == 1, f'Expected one attached voice dataset, found {candidates}'
        source = candidates[0].parent
        print('Reference dataset:', source)
        print('WAV files:', [p.name for p in source.glob('*.wav')])
        import shutil
        print('Working disk:', shutil.disk_usage(working))
        ''') + '\n' + validator + '\n' + dedent(f'''\
        manifest_path = source / 'scripts.json'
        entries = validate_manifest(json.loads(manifest_path.read_text()) if manifest_path.exists() else {fallback!r}, source)
        (working / 'effective-scripts.json').write_text(json.dumps(entries, indent=2))
        '''), dedent(f'''\
        # Upstream requires Python <3.12; Kaggle's kernel may be Python 3.13.
        # Run the pinned project in its supported environment without replacing
        # packages underneath the already running Jupyter kernel.
        scratch = Path('/kaggle/temp/indextts-runtime')
        scratch.mkdir(parents=True, exist_ok=True)
        repo = scratch / 'index-tts'
        env = dict(os.environ, UV_NO_CACHE='1', HF_HOME=str(scratch / 'hf-cache'),
                   TOKENIZERS_PARALLELISM='false', OMP_NUM_THREADS='2')
        def run(command, **kwargs):
            print('Running:', command, flush=True)
            subprocess.run(command, check=True, env=env, **kwargs)
        run([sys.executable, '-m', 'pip', 'install', '--disable-pip-version-check', 'uv==0.9.17'])
        uv = [sys.executable, '-m', 'uv']
        if not repo.exists():
            run(['git', 'clone', '--filter=blob:none', 'https://github.com/index-tts/index-tts.git', str(repo)])
        run(['git', 'checkout', '{REVISION}'], cwd=repo)
        run(uv + ['python', 'install', '3.11'])
        run(uv + ['sync', '--locked', '--python', '3.11'], cwd=repo)
        python = str(repo / '.venv/bin/python')
        # Install only a CLI tool here; model dependencies come from uv.lock.
        run(uv + ['pip', 'install', '--python', python, 'huggingface-hub[cli]==0.36.0'])
        run([str(repo / '.venv/bin/huggingface-cli'), 'download', 'IndexTeam/IndexTTS-2.5', '--local-dir', 'checkpoints'], cwd=repo)
        assert (repo / 'checkpoints/config.yaml').is_file()
        run([python, '-c', "import torch; print(torch.__version__); assert torch.cuda.device_count()==2; assert torch.cuda.is_available()"], cwd=repo)
        '''), dedent(f'''\
        # Each subprocess loads its own IndexTTS2 and is restricted to one T4.
        # Parallel independent utterances avoid unsupported DataParallel on infer().
        worker = working / 'tts_worker.py'
        worker.write_text({worker!r})
        assignments = []
        for gpu in range(min(2, len(entries))):
            jobs = working / f'jobs-gpu-{{gpu}}.json'
            jobs.write_text(json.dumps(entries[gpu::2]))
            assignments.append((gpu, jobs))
        print('GPU assignments:', [(gpu, len(json.loads(jobs.read_text()))) for gpu, jobs in assignments])
        '''), dedent('''\
        # Warm auxiliary-model downloads sequentially before concurrent workers
        # to avoid upstream download races. This also synthesizes the first job.
        processes = []
        started = time.perf_counter()
        def launch(gpu, jobs):
            log = (working / f'gpu-{gpu}.log').open('w')
            worker_env = dict(env, CUDA_VISIBLE_DEVICES=str(gpu), PYTHONPATH=str(repo))
            process = subprocess.Popen([python, '-u', str(worker), '--jobs', str(jobs),
                '--input', str(source), '--output', str(working), '--physical-gpu', str(gpu)],
                cwd=repo, env=worker_env, stdout=log, stderr=subprocess.STDOUT)
            return gpu, process, log
        # Initialize and warm caches using a one-job subprocess on GPU 0.
        warm = working / 'warmup-jobs.json'
        warm.write_text(json.dumps(entries[:1]))
        gpu, process, log = launch(0, warm)
        result = process.wait()
        log.close()
        assert result == 0, (working / 'gpu-0.log').read_text()[-12000:]
        (working / 'gpu-0.log').rename(working / 'warmup.log')
        (working / 'timings-gpu-0.json').rename(working / 'timings-warmup.json')
        # Remaining jobs use both GPUs (the three sample lines give one each).
        remaining = entries[1:]
        for gpu in range(min(2, len(remaining))):
            jobs = working / f'jobs-gpu-{gpu}.json'
            jobs.write_text(json.dumps(remaining[gpu::2]))
            processes.append(launch(gpu, jobs))
        failures = []
        for gpu, process, log in processes:
            result = process.wait()
            log.close()
            print((working / f'gpu-{gpu}.log').read_text()[-4000:])
            if result: failures.append(gpu)
        assert not failures, f'Worker failures on physical GPUs {failures}; inspect gpu-*.log'
        import wave
        for entry in entries:
            path = working / entry['output_filename']
            with wave.open(str(path)) as wav:
                assert wav.getnframes() > 0, str(path)
                print(path.name, wav.getnframes() / wav.getframerate(), 'seconds')
        timings = []
        for report in working.glob('timings-*.json'):
            timings.extend(json.loads(report.read_text()))
        summary = dict(elapsed_seconds=time.perf_counter() - started, results=timings)
        (working / 'summary.json').write_text(json.dumps(summary, indent=2))
        print(json.dumps(summary, indent=2))
        ''')]
    notebook = dict(nbformat=4, nbformat_minor=5,
                    metadata={'kernelspec': {'display_name': 'Python 3', 'language': 'python', 'name': 'python3'},
                              'language_info': {'name': 'python'}},
                    cells=[dict(cell_type='code', id=f'indextts-{i}', metadata={},
                                execution_count=None, outputs=[], source=cell.splitlines(keepends=True))
                           for i, cell in enumerate(cells)])
    path = ROOT / 'kaggle_indextts/run_indextts.ipynb'
    path.write_text(json.dumps(notebook, indent=2) + '\n')
    print(f'Built {path}')


if __name__ == '__main__':
    build()
