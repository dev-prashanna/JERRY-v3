"""Temporarily pause an idle legacy simulator, validate another domain, restore it."""
import json
import os
from pathlib import Path
import subprocess
import time
import rclpy
from std_msgs.msg import String
from rosgraph_msgs.msg import Clock
from ros_gz_interfaces.srv import ControlWorld

ROOT=Path(__file__).resolve().parents[1]
OUTPUT=ROOT/'audit/postfix_2026_11_11'


def main():
    rclpy.init();node=rclpy.create_node('audit_isolate_idle_simulation')
    statuses=[];clocks=[]
    node.create_subscription(String,'/perception/avoidance_status',lambda msg:statuses.append(json.loads(msg.data)),10)
    from rclpy.qos import qos_profile_sensor_data
    node.create_subscription(Clock,'/clock',lambda msg:clocks.append(msg.clock.sec+msg.clock.nanosec*1e-9),qos_profile_sensor_data)
    client=node.create_client(ControlWorld,'/world/vbmd_lab/control')
    def control(paused):
        request=ControlWorld.Request();request.world_control.pause=paused
        future=client.call_async(request);end=time.monotonic()+5.
        while not future.done() and time.monotonic()<end:rclpy.spin_once(node,timeout_sec=.05)
        if not future.done() or not future.result().success:raise RuntimeError('Pause/resume was not acknowledged')
    end=time.monotonic()+8.
    while time.monotonic()<end:
        rclpy.spin_once(node,timeout_sec=.05)
        if statuses and len(clocks)>1 and clocks[-1]>clocks[0] and client.service_is_ready():break
    report={'legacy_domain':os.environ['ROS_DOMAIN_ID'],'paused':False,'resumed':False}
    report['legacy_state']={key:statuses[-1].get(key) for key in ('active','state','start_requested')} if statuses else None
    code=1
    try:
        assert statuses and not statuses[-1]['active'] and not statuses[-1]['start_requested'],'Legacy controller is not confirmed idle'
        assert len(clocks)>1 and clocks[-1]>clocks[0],'Existing simulation was not confirmed running'
        assert client.service_is_ready(),'World control is unavailable'
        control(True);report['paused']=True
        print('Paused confirmed-idle legacy simulator for isolated validation',flush=True)
        env={**os.environ,'ROS_DOMAIN_ID':'92','GZ_PARTITION':'jerry_postfix_isolated_92'}
        with (OUTPUT/'isolated-live.log').open('w') as log:
            result=subprocess.run(['bash','simulation/validate_jerry.sh','--exploration-wall','90','--faults'],
                cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=300.)
            code=result.returncode
        report['validation_exit_code']=code
    except Exception as exc:
        report['error']=type(exc).__name__+': '+str(exc)
    finally:
        if report['paused']:
            control(False);report['resumed']=True
            print('Resumed legacy simulator',flush=True)
        node.destroy_node();rclpy.shutdown()
        (OUTPUT/'isolation.json').write_text(json.dumps(report,indent=2))
        print(json.dumps(report,indent=2),flush=True)
    raise SystemExit(code)


if __name__=='__main__':main()
