"""Hardware-free audit probes and synthetic planner benchmarks; no motion commands."""
from pathlib import Path
import ast
import copy
import json
import math
import statistics
import sys
import tempfile
import threading
import time
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import numpy as np
from realtime_depth_app.src.robot_slam import OccupancyMap, FrontierPlanner, FloorSlam, PathFollower
from realtime_depth_app.src.robot_avoidance import Decision
from realtime_depth_app.src.robot_memory import write_memory
from jerry.progress import MissionProgress


def main():
    output = {}
    # Count actual planner arrivals while movement is explicitly disabled.
    occupancy = OccupancyMap()
    occupancy.observed[:] = True
    occupancy.logodds[:] = -3
    planner = FrontierPlanner()
    planner.goal = [.025, .025]
    planner.goal_id = 1
    for stamp in [0., .6]:
        planner.plan(occupancy, [0., 0., 0.], stamp, movement_enabled=False)
    output['arrival_while_movement_disabled'] = {
        'completed_goals': planner.completed_goals, 'planner_state': planner.state}

    # A correction resets the engine planner but PlanningWorker normally carries
    # history. The saved history remains in the old coordinates.
    engine = FloorSlam()
    engine.keyframes = [{'pose': np.zeros(3)}]
    engine.scans = [{'pose': np.zeros(3), 'ranges': {}, 'keyframe': 0}]
    engine.pose[:] = 0
    engine.apply_correction(np.array([[.2, 0.]]), OccupancyMap(), 1)
    output['correction_pose'] = engine.pose.tolist()

    progress = MissionProgress(0., timeout=20.)
    alive = []
    for now in range(0, 101, 10):
        alive.append(progress.update({'observed_m2': 1., 'completed_goals': 0,
            'pose': [0., 0., 0.], 'goal': [1., 0.], 'goal_id': now,
            'map_revision': 0, 'ready': True}, now))
    output['stationary_goal_churn_progress'] = {'alive_through_100_s': all(alive),
        'last_progress': progress.last_progress}

    # Read the unchanged Executive.tick implementation with lightweight ROS-free
    # messages. It executes the entire real tick, not a copied distance formula.
    source = ROOT/'jerry/executive.py'
    cls = next(n for n in ast.parse(source.read_text()).body if isinstance(n, ast.ClassDef) and n.name == 'Executive')
    method = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == 'tick')
    space = {'time': time, 'math': math, 'TaskState': lambda **kw: NS(**kw)}
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(source), 'exec'), space)
    distance = {}
    for phase in ['EXPLORE', 'GAIN_CLEARANCE', 'TRACKING_BRIDGE']:
        task = dict(id='audit', kind='explore', started=time.monotonic(), active=0., distance=0.,
            last_stamp=None, last_pose=None, last_motion_pose=None, distance_window=[], distance_stamp=None,
            map_revision=0, maximum_wall_s=300., maximum_active_s=120., maximum_distance_m=10.)
        fake = NS(lock=threading.RLock(), journal_future=None, journal_pending=[], outage_since=None,
            task=task, renewal=NS(done=lambda: False), session='s', epoch=0, generation=0,
            pub=NS(publish=lambda _: None), completed={})
        for step in range(40):
            fake.nav = NS(sensor_stamp=NS(sec=step//10, nanosec=(step%10)*100000000),
                ready=True, map_revision=0, x=step*.01, y=0., phase=phase)
            space['tick'](fake)
        distance[phase] = task['distance']
    output['distance_for_same_0_39_m_trajectory'] = distance

    # Deterministic concurrent-writer collision, inside a temporary directory.
    # Both supported domain-specific processes can use the same default path.
    import realtime_depth_app.src.robot_memory as memory
    original = memory.np.savez_compressed
    barrier = threading.Barrier(2)
    errors = []
    def synchronized(*args, **kwargs):
        original(*args, **kwargs)
        barrier.wait(timeout=5.)
    def writer(path, identity):
        try:write_memory(path, {'identity': identity, 'data': np.arange(10)})
        except Exception as exc:errors.append(type(exc).__name__ + ': ' + str(exc))
    with tempfile.TemporaryDirectory() as folder:
        memory.np.savez_compressed = synchronized
        try:
            threads = [threading.Thread(target=writer, args=(Path(folder)/'shared.npz', i)) for i in range(2)]
            for thread in threads:thread.start()
            for thread in threads:thread.join(timeout=10.)
        finally:memory.np.savez_compressed = original
    output['concurrent_checkpoint_errors'] = errors

    benchmarks = []
    for size in [80, 160, 240]:
        grid = OccupancyMap(size=size)
        grid.observed[:] = True; grid.logodds[:] = -3
        timings = []
        for _ in range(3):
            fresh = FrontierPlanner()
            started = time.perf_counter()
            fresh.plan(grid, [0., 0., 0.], 1.)
            timings.append((time.perf_counter()-started)*1000)
        benchmarks.append({'size': size, 'cells': size*size,
            'scenario': 'fully observed free grid; no unknown frontier',
            'median_ms': statistics.median(timings), 'max_ms': max(timings)})
    output['planner_benchmark'] = benchmarks

    grid = OccupancyMap(); grid.observed[:] = True; grid.logodds[:] = -3
    follower = PathFollower()
    snapshot = {'grid': grid.grid(), 'origin': grid.origin, 'resolution': grid.resolution}
    elapsed = []
    for _ in range(100):
        started = time.perf_counter()
        follower.command(np.array([0., 0., 0.]), [[0.,0.],[1.,0.]], [1.,0.],
            Decision(.065, 0., 'ADVANCE', 'probe'), snapshot)
        elapsed.append((time.perf_counter()-started)*1000)
    output['path_follower_repeated_same_grid'] = {'calls': 100,
        'median_ms': statistics.median(elapsed), 'max_ms': max(elapsed)}
    target = Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/'audit/deep_scan_evidence_2026_11_11.json'
    target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(json.dumps(output, indent=2))
    print(json.dumps(output, indent=2))


if __name__ == '__main__':
    main()
