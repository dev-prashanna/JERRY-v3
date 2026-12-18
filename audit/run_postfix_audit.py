"""Repeatable post-fix source checks and application suites, with saved logs."""
import argparse
import ast
import json
import os
from pathlib import Path
import re
import subprocess
import time

ROOT=Path(__file__).resolve().parents[1]
OUTPUT=ROOT/'audit/postfix_2026_11_11'
PYTHON=str(ROOT/'.venv-jerry/bin/python')
SUITES={
    'jerry_firmware':(ROOT,['bash','-c',
        'source /opt/ros/jazzy/setup.bash\nsource simulation/ros2_ws/install/setup.bash\n'
        'exec .venv-jerry/bin/python -m pytest tests/jerry tests/firmware -q -rs']),
    'depth_slam':(ROOT/'realtime_depth_app',['bash','-c',
        'source /opt/ros/jazzy/setup.bash\nsource ../simulation/ros2_ws/install/setup.bash\n'
        'exec "$JERRY_AUDIT_PYTHON" -m pytest tests -q -rs']),
    'aura':(ROOT/'AURA',[PYTHON,'-m','pytest','tests','-q','-rs']),
    'vqa':(ROOT/'moondream-live-vqa',[PYTHON,'-m','pytest','tests','-q','-rs']),
    'camera_receiver':(ROOT/'esp32-cam-streamer',[PYTHON,'-m','pytest','tests','-q','-rs']),
    'watchdog':(ROOT,['bash','-c','source /opt/ros/jazzy/setup.bash\n'
        'exec "$JERRY_AUDIT_PYTHON" -m pytest simulation/tests/test_adapter_watchdog.py -q -rs']),
    'physics':(ROOT,[str(ROOT/'.venv-vbmd-sim/bin/python'),'-m','unittest','discover',
        '-s','simulation/tests','-p','test_physics.py','-v']),
}


def source_checks():
    import yaml
    names=subprocess.check_output(['git','ls-files','--cached','--others','--exclude-standard','-z'],cwd=ROOT).decode().split('\0')
    counts={'python':0,'shell':0,'yaml':0};errors=[]
    for name in names:
        path=ROOT/name
        if not path.is_file():continue
        try:
            if path.suffix=='.py':
                counts['python']+=1;ast.parse(path.read_bytes(),filename=name)
            elif path.suffix=='.sh':
                counts['shell']+=1
                result=subprocess.run(['bash','-n',str(path)],capture_output=True,text=True)
                if result.returncode:errors.append([name,result.stderr])
            elif path.suffix in ('.yaml','.yml'):
                counts['yaml']+=1;list(yaml.safe_load_all(path.read_text()))
        except Exception as exc:errors.append([name,str(exc)])
    return {'counts':counts,'errors':errors}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--suite',action='append',choices=list(SUITES))
    args=parser.parse_args()
    OUTPUT.mkdir(parents=True,exist_ok=True)
    path=OUTPUT/'results.json'
    report=json.loads(path.read_text()) if path.exists() else {'suites':{}}
    report['source_checks']=source_checks()
    report['checkout']=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    env={**os.environ,'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1',
         'QT_QPA_PLATFORM':'offscreen','MUJOCO_GL':'egl','PYTHONPATH':str(ROOT),
         'JERRY_AUDIT_PYTHON':PYTHON}
    for name in args.suite or SUITES:
        folder,command=SUITES[name]
        print('Running '+name,flush=True);started=time.monotonic()
        try:
            run=subprocess.run(command,cwd=folder,env=env,capture_output=True,text=True,timeout=600.)
            log=run.stdout+'\n'+run.stderr
            result={'exit_code':run.returncode,'duration_s':round(time.monotonic()-started,3)}
            for key in ('passed','failed','skipped','error'):
                matches=re.findall(r'(\d+) '+key+r'\b',log)
                if matches:result[key]=int(matches[-1])
            if name=='physics' and run.returncode==0:
                result['passed']=int(re.search(r'Ran (\d+) tests',log).group(1))
        except subprocess.TimeoutExpired as exc:
            log=str(exc);result={'exit_code':124,'timeout_s':600}
        (OUTPUT/(name+'.log')).write_text(log)
        if path.exists():report=json.loads(path.read_text())
        report['suites'][name]=result
        report['totals']={key:sum(s.get(key,0) for s in report['suites'].values()) for key in ('passed','failed','skipped','error')}
        report['passed']=not report['source_checks']['errors'] and all(s['exit_code']==0 for s in report['suites'].values())
        path.write_text(json.dumps(report,indent=2))
        print(name+': '+json.dumps(result),flush=True)
    print(json.dumps(report,indent=2),flush=True)
    raise SystemExit(0 if report['passed'] else 1)


if __name__=='__main__':main()
