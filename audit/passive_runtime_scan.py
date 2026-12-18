"""Sample existing ROS telemetry only. Does not publish or call control services."""
import collections
import json
import statistics
import time
from pathlib import Path
import rclpy
from std_msgs.msg import String
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image


def main():
    rclpy.init()
    node = rclpy.create_node('audit_passive_runtime_scan')
    statuses = []
    camera = []
    node.create_subscription(String, '/perception/avoidance_status',
        lambda msg: statuses.append((time.monotonic(), json.loads(msg.data))), 10)
    node.create_subscription(Image, '/camera/image_raw', lambda msg: camera.append(time.monotonic()), qos_profile_sensor_data)
    started = time.monotonic()
    try:
        while time.monotonic()-started < 20.:
            rclpy.spin_once(node, timeout_sec=.05)
    finally:
        node.destroy_node();rclpy.shutdown()
    report = {'duration_wall_s': time.monotonic()-started, 'status_messages': len(statuses),
        'camera_messages': len(camera), 'states': dict(collections.Counter(s['state'] for _, s in statuses)),
        'reasons': dict(collections.Counter(s['reason'] for _, s in statuses))}
    if len(camera)>1:report['camera_hz']=(len(camera)-1)/(camera[-1]-camera[0])
    if len(statuses)>1:report['control_status_hz']=(len(statuses)-1)/(statuses[-1][0]-statuses[0][0])
    for name in ['depth_age_wall_s','depth_age_sensor_s','inference_ms','preprocess_ms','postprocess_ms']:
        values = sorted(s[name] for _, s in statuses if s.get(name) is not None)
        if values:report[name]={'median':statistics.median(values),'p95':values[int(.95*(len(values)-1))],'max':max(values)}
    for name in ['processing_ms','age_s','plan_age_s','trusted_pose_age_s']:
        values = sorted(s['slam'][name] for _, s in statuses if s.get('slam',{}).get(name) is not None)
        if values:report['slam_'+name]={'median':statistics.median(values),'p95':values[int(.95*(len(values)-1))],'max':max(values)}
    if statuses:
        report['first']=statuses[0][1]
        report['last']=statuses[-1][1]
        frames = {s['frame_id'] for _, s in statuses}
        report['distinct_depth_frames']=len(frames)
        report['motion_status_samples']=sum(bool(s['linear_m_s'] or s['yaw_rad_s']) for _, s in statuses)
    target=Path(__file__).resolve().parent/'passive_runtime_evidence_2026_11_11.json'
    target.write_text(json.dumps(report,indent=2))
    print(json.dumps({k:v for k,v in report.items() if k not in ('first','last')},indent=2))


if __name__=='__main__':main()
