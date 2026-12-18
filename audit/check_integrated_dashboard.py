"""Offscreen Qt + real Gazebo test of the GUI's executive control bridge."""
import json
import os
from pathlib import Path
import signal
import subprocess
import threading
import time

import rclpy
from rclpy.executors import MultiThreadedExecutor
from jerry_interfaces.msg import TaskState,NavigationState
from std_srvs.srv import SetBool

ROOT=Path(__file__).resolve().parents[1]
OUTPUT=ROOT/'audit/postfix_2026_11_11'


def main():
    OUTPUT.mkdir(parents=True,exist_ok=True)
    report={'passed':False,'domain':os.environ['ROS_DOMAIN_ID'],'qt_platform':'offscreen'}
    env={**os.environ,'QT_QPA_PLATFORM':'offscreen','JERRY_MEMORY_DB':'/tmp/jerry-dashboard-audit-memory.sqlite3'}
    stream=(OUTPUT/'dashboard-runtime.log').open('w')
    process=subprocess.Popen(['bash','simulation/run_jerry.sh','--headless','--dashboard','--no-console','--no-speak'],
        cwd=ROOT,env=env,stdout=stream,stderr=subprocess.STDOUT,start_new_session=True)
    rclpy.init();node=rclpy.create_node('audit_dashboard_controls')
    latest={}
    for key,kind,topic in [('task',TaskState,'/jerry/tasks/state'),('motion',TaskState,'/jerry/motion/state'),
                           ('navigation',NavigationState,'/jerry/navigation/state')]:
        node.create_subscription(kind,topic,lambda message,k=key:latest.__setitem__(k,message),1)
    client=node.create_client(SetBool,'/perception/set_avoidance')
    def wait(predicate,seconds):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            if predicate():return
            if process.poll() is not None:raise RuntimeError('Dashboard runtime exited: '+str(process.returncode))
            rclpy.spin_once(node,timeout_sec=.02)
        raise TimeoutError('Dashboard integration condition timed out')
    try:
        wait(lambda:client.service_is_ready() and latest.get('navigation') is not None
             and latest['navigation'].ready and latest.get('task') is not None,90.)
        report['startup_disarmed']=latest['motion'].status=='STOPPED'
        assert report['startup_disarmed']
        # This service invokes Navigation.arm, exactly as the Qt Start button.
        request=SetBool.Request(data=True);future=client.call_async(request)
        wait(future.done,5.)
        wait(lambda:latest['task'].status=='RUNNING',10.)
        report['task_id']=latest['task'].task_id
        wait(lambda:latest['motion'].motion_enabled,20.)
        report['authorized_motion']=True
        future=client.call_async(SetBool.Request(data=False));wait(future.done,5.)
        wait(lambda:latest['task'].status in ('CANCELLED','FAILED') and not latest['motion'].motion_enabled,5.)
        until=time.monotonic()+1.
        while time.monotonic()<until:
            rclpy.spin_once(node,timeout_sec=.02)
            assert not latest['motion'].motion_enabled
        report['terminal']=latest['task'].status
        report['stop_no_restart']=True;report['passed']=True
    except Exception as exc:
        report['error']=type(exc).__name__+': '+str(exc)
    finally:
        node.destroy_node();rclpy.shutdown()
        if process.poll() is None:
            os.killpg(process.pid,signal.SIGINT)
            try:process.wait(timeout=20.)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid,signal.SIGTERM);process.wait(timeout=5.)
        stream.close()
        (OUTPUT/'dashboard-integration.json').write_text(json.dumps(report,indent=2))
        print(json.dumps(report,indent=2),flush=True)
    raise SystemExit(0 if report['passed'] else 1)


if __name__=='__main__':main()
