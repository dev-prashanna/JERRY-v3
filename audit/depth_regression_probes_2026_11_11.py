"""Revalidate depth-app regressions without model downloads or camera access."""
import importlib.util
import json
from pathlib import Path
import sys
import threading
from types import SimpleNamespace as NS
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'realtime_depth_app'))
import numpy as np
import torch
from src.depth_engine import DepthEngine
from src.robot_motion import CommandSmoother
from src.robot_avoidance import Decision
from src.config import load_config
from src.geometry import CameraIntrinsics


def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec)
    sys.modules[name]=module;spec.loader.exec_module(module)
    return module


def main():
    result={}
    engine=DepthEngine.__new__(DepthEngine)
    engine.device=torch.device('cpu');engine._dtype=torch.bfloat16;engine._use_autocast=False
    result['bf16_input_dtype']=str(engine._to_device(torch.ones(1)).dtype)
    engine.cfg=NS(model=NS(sync_cuda_timing=False));engine.meta=NS()
    engine.preprocess=lambda _: torch.ones((1,3,2,2),dtype=torch.bfloat16)
    engine._forward=lambda _: torch.ones((1,2,2),dtype=torch.bfloat16)
    try:engine.infer(np.zeros((2,2,3),np.uint8))
    except Exception as exc:result['bf16_infer_output_error']=type(exc).__name__+': '+str(exc)
    result['stationary_turn_drift']={}
    for state in ['ALIGN','RESCAN','LOOK_AROUND']:
        smoother=CommandSmoother();smoother.linear=.065;smoother.last_time=1.
        result['stationary_turn_drift'][state]=smoother.apply(Decision(0.,.2,state,'probe'),1.05).linear
    calibration=load('audit_calibration_check',ROOT/'realtime_depth_app/tools/calibrate.py')
    try:calibration.run_check(NS(resolve=lambda _:Path('/tmp/unused-profile.json')),NS(out='unused'))
    except Exception as exc:result['calibration_check_error']=type(exc).__name__+': '+str(exc)
    app=load('audit_depth_main_current',ROOT/'realtime_depth_app/main.py')
    cfg=load_config()
    with tempfile.TemporaryDirectory() as directory:
        profile=Path(directory)/'intrinsics.json'
        profile.write_text(json.dumps(CameraIntrinsics(100.,100.,32.,24.,64,48,dist=[.2,0.,0.,0.,0.]).to_dict()))
        cfg.geometry.intrinsics=str(profile);cfg.geometry.undistort=True
        app.DepthEngine=lambda _:NS(device='cpu',estimation_type='relative')
        app.Pipeline=lambda *a,**kw:NS()
        instance=app.DepthApp(cfg)
        result['enabled_undistorter_created']=instance.undistorter is not None
    failed=app.DepthApp.__new__(app.DepthApp);stopped=[]
    failed.pipeline=NS(start=lambda:None,depth_slot=NS(wait_new=lambda *a,**kw:(0,None)),
        inference=NS(error='audit forced inference failure'),stop=lambda:stopped.append(True))
    result['headless_failure_return_code']=failed.run_headless(1,.1)
    result['headless_failure_called_stop']=bool(stopped)
    from src.camera import Frame,LatestSlot
    from src.pipeline import InferenceWorker,Pipeline
    from src.temporal_filter import DepthSmoother
    entered=threading.Event();release=threading.Event()
    def infer(*a,**kw):
        entered.set();release.wait(8.)
        return NS(depth=np.ones((2,2)))
    frames=LatestSlot();worker=InferenceWorker(NS(infer=infer),frames,LatestSlot(),DepthSmoother(False,.5,1))
    pipeline=Pipeline.__new__(Pipeline);pipeline.capture=NS(stop=lambda:None,is_alive=lambda:False)
    pipeline.inference=worker;pipeline.source=NS(release=lambda:None);pipeline._started=True
    worker.start()
    try:
        frames.put(Frame(1,np.zeros((2,2,3),np.uint8),0.))
        if not entered.wait(3.):raise RuntimeError('fake inference did not start')
        pipeline.stop()
        result['shutdown_returned_with_live_inference']=worker.is_alive()
        result['pipeline_reported_started_after_stop']=pipeline.started
    finally:release.set();worker.join(timeout=3.)
    target=Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/'audit/depth_regression_evidence_2026_11_11.json'
    target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(json.dumps(result,indent=2));print(json.dumps(result,indent=2))


if __name__=='__main__':main()
