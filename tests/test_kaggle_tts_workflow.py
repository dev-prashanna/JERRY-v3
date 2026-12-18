"""Offline checks for manifest validation and the upload/run/download contract."""
import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('tts_manifest', ROOT / 'scripts/tts_manifest.py')
manifest = importlib.util.module_from_spec(spec)
spec.loader.exec_module(manifest)

FAKE_KAGGLE = '''#!/usr/bin/env python3
import json,os,sys,wave
from pathlib import Path
a=sys.argv[1:]
mode=os.environ['TTS_TEST_MODE']
with open('commands.jsonl','a') as f: f.write(json.dumps(a)+'\\n')
if a[:2]==['datasets','list']:
 print('Warning: example CLI version notice')
 print('No datasets found' if mode=='empty' else 'Unexpected response' if mode=='malformed' else 'ref,title')
 if mode=='version': print('prashannadeveloper/character-voice-clips,character-voice-clips')
elif a[:2]==['datasets','status']:
 p=Path('status-count'); n=int(p.read_text())+1 if p.exists() else 1; p.write_text(str(n))
 print('Warning: example CLI version notice')
 print(json.dumps({'status':'ready','current_version_number':1 if mode!='version' or n==1 else 2}))
elif a[:2] in [['datasets','create'],['datasets','version']]:
 print('Dataset creation error: denied' if mode=='denied' else 'Your private Dataset is being created.')
elif a[:2]==['kernels','push']:
 print('Kernel version 1 successfully pushed. Please check progress at https://example.com')
elif a[:2]==['kernels','status']:
 print('prashannadeveloper/indextts-emotion-runner has status "KernelWorkerStatus.'+('ERROR' if mode=='error' else 'COMPLETE')+'"')
elif a[:2]==['kernels','output']:
 p=Path(a[a.index('--path')+1]);p.mkdir(exist_ok=True)
 for entry in json.loads(Path('assets/scripts.json').read_text()):
  with wave.open(str(p/entry['output_filename']),'w') as f:
   f.setparams((1,2,24000,0,'NONE','not compressed')); f.writeframes(b'\\0\\1'*100)
elif a[:2]==['kernels','logs']:
 print('MOCK: synthesis execution log')
else:
 print('Unexpected command',a,file=sys.stderr);sys.exit(2)
'''


class WorkflowTests(unittest.TestCase):
    def test_manifest_rejects_invalid_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            with wave.open(str(Path(tmp) / 'base_voice.wav'), 'w') as audio:
                audio.setparams((1, 2, 24000, 0, 'NONE', 'not compressed'))
                audio.writeframes(b'\0\1' * 100)
            valid = manifest.validate_manifest([dict(text='hello', output_filename='ok.wav')], tmp)
            self.assertEqual(valid[0]['emo_alpha'], 0.85)
            for entry in [dict(text='hello', output_filename='../escape.wav'),
                          dict(text='', output_filename='ok.wav'),
                          dict(text='hello', output_filename='ok.wav', emo_alpha=1.5),
                          dict(text='hello', output_filename='ok.wav', duration_factor=float('nan')),
                          dict(text='hello', output_filename='ok.wav', emo_vector=[0.5])]:
                with self.assertRaises(ValueError):
                    manifest.validate_manifest([entry], tmp)

    def test_workflow_contract(self):
        for mode in ['create', 'empty', 'version', 'error', 'denied', 'malformed']:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                for directory in ['scripts', 'kaggle_indextts', 'kaggle_dataset', 'assets/voice_clips', 'bin']:
                    (root / directory).mkdir(parents=True, exist_ok=True)
                for name in ['sync_and_run_tts.sh', 'prepare_tts_dataset.py', 'tts_manifest.py', 'build_indextts_notebook.py']:
                    shutil.copy2(ROOT / 'scripts' / name, root / 'scripts' / name)
                for name in ['worker.py', 'kernel-metadata.json']:
                    shutil.copy2(ROOT / 'kaggle_indextts' / name, root / 'kaggle_indextts' / name)
                shutil.copy2(ROOT / 'kaggle_dataset/dataset-metadata.json', root / 'kaggle_dataset/dataset-metadata.json')
                # Real references are local test inputs; nothing leaves this fixture.
                for clip in (ROOT / 'assets/voice_clips').glob('*.wav'):
                    shutil.copy2(clip, root / 'assets/voice_clips' / clip.name)
                shutil.copy2(ROOT / 'assets/scripts.json', root / 'assets/scripts.json')
                fake = root / 'bin/kaggle'
                fake.write_text(FAKE_KAGGLE)
                fake.chmod(0o755)
                sleep = root / 'bin/sleep'
                sleep.write_text('#!/bin/sh\nexit 0\n')
                sleep.chmod(0o755)
                env = dict(os.environ, PATH=str(root / 'bin') + ':' + os.environ['PATH'], TTS_TEST_MODE=mode)
                result = subprocess.run(['bash', str(root / 'scripts/sync_and_run_tts.sh')],
                                        cwd=root, env=env, text=True, capture_output=True, timeout=20)
                self.assertEqual(result.returncode, 0 if mode in ['create', 'empty', 'version'] else 1,
                                 result.stdout + result.stderr)
                calls = [json.loads(line) for line in (root / 'commands.jsonl').read_text().splitlines()]
                self.assertFalse(any('--public' in call for call in calls))
                pushes = [call for call in calls if call[:2] == ['kernels', 'push']]
                if mode in ['denied', 'malformed']:
                    self.assertFalse(pushes)
                else:
                    self.assertIn('--accelerator', pushes[0])
                    self.assertEqual(pushes[0][-1], 'NvidiaTeslaT4')
                    self.assertTrue(any(call[:2] == ['kernels', 'output'] for call in calls))
                if mode == 'version':
                    self.assertTrue(any(call[:2] == ['datasets', 'version'] for call in calls))
                if mode == 'empty':
                    self.assertTrue(any(call[:2] == ['datasets', 'create'] for call in calls))
                if mode in ['denied', 'malformed']:
                    self.assertEqual(result.stderr.count('TTS workflow failed;'), 1)
                    self.assertNotIn('A remote job may still be active', result.stderr)
                if mode == 'malformed':
                    self.assertFalse(any(call[:2] == ['datasets', 'create'] for call in calls))
                if mode == 'error':
                    self.assertIn('MOCK: synthesis execution log', result.stdout)


if __name__ == '__main__':
    unittest.main()
