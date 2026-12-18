# Obstacle avoidance with depth and one back ultrasonic sensor

The current Gazebo robot uses **one forward RGB camera, Depth Anything V2 and one back/rear ultrasonic sensor**. Front, left and right ultrasonic modules, frames, collisions and beam interfaces are removed from generated models. The back ultrasonic remains required for all autonomous motion. There is no SLAM or map.

Depth detects relatively near regions ahead and chooses a clearer direction. The back ultrasonic supplies metric rear clearance and blocks unsafe pivots. Relative depth is not distance in metres: there is no longer a metric front emergency-stop measurement. Side and corner clearance remain partly unobserved, so this is a provisional low-speed simulation controller, not guaranteed collision-free navigation.

The [previous two-sensor procedure](DEPTH_ULTRASONIC_EXPLORATION_TWO_SENSOR_HISTORY.md) is historical and must not be used as the current algorithm.

## Data flow and timing

```mermaid
flowchart TD
    C[Forward RGB camera] --> D[Latest-frame relative depth inference]
    D --> S[Left / center / right proximity scores]
    B[Back ultrasound and acquisition timestamp] --> F[Freshness and rear-clearance checks]
    S --> F
    F --> P[20 Hz local obstacle avoidance]
    P --> G[Smoothing and independent motion gate]
    G --> M[Expiring motor commands]
    X[Stop / stale sensors / mission timeout] --> G
```

- Camera: 640 × 480 RGB, target 10 Hz.
- Depth: `depth-anything/Depth-Anything-V2-Small-hf`, processor input size 392, one warmup, no temporal depth smoothing. CUDA autocast FP16 when available, otherwise CPU FP32.
- Inference: one frame in flight, latest unread frame retained. Results preserve source frame identity, acquisition timestamp and host receipt time.
- Rear range publication: every 60 ms of simulation time, about 16.7 Hz when the simulator keeps pace. The internal nine-ray fan runs at 20 Hz; publication skips scans older than 0.30 s or more than 0.10 s in the future.
- Control: every 50 ms of steady/wall time. Supervisor/output: nominal 20 ms. Depth completion does not reset source age.

Current synchronization is latest-reading fusion with independent age checks, not exact timestamp pairing. A fresh rear reading and the latest valid depth result can have different acquisition times.

## Depth analysis

Use the model's aligned floating-point output, not the colored visualization. Higher inverse-depth output means nearer relative surfaces.

1. Require a nonempty 2D prediction with at least 95% finite pixels.
2. Compute the finite 2nd and 98th percentiles, `lo` and `hi`. Reject a span no larger than `max(1e-6, abs(hi)*1e-6)`.
3. Normalize `p=clip((depth-lo)/(hi-lo),0,1)`. For a model declaring forward-depth convention, invert finite `p`. Treat nonfinite pixels as proximity 1.
4. Inspect rows [20%,70%) and columns [6%,34%), [34%,66%), [66%,94%) for left, center and right respectively.
5. Each sector has score `s=percentile(p,80)` and near fraction `q=mean(p>0.72)`.

Lower scores indicate relatively clearer visible regions. They do not prove free space or measure stopping distance.

## Exact current local decision rules

Before any movement, require usable depth, camera receipt age <=0.65 s, depth source age <=0.45 s, and simulation clock receipt age <=1.0 s. Depth source age is the maximum of host age since its source frame was received and nonnegative simulation age since capture. Timing arguments must be finite and not below -0.10 s.

Rear range must be present, host receipt age between 0 and 0.80 s, acquisition age between -0.10 and +0.65 s, and value valid within its advertised 0.02–4.0 m bounds. `NaN` or invalid finite values stop. Simulation `+infinity` substitutes maximum range; `-infinity` means zero clearance and stops. No front reading is requested, substituted or inferred.

Persistent policy state is `turn=0`, `turn_start=0`, `exhausted=False`. A new explicit mission resets it.

```text
if freshness, model or rear validity checks fail:
    STOP: v=0, w=0
if back clearance <0.18 m:
    STOP

blocked = center_near_fraction >0.22 AND center_score >0.78
if exhausted:
    STOP until reset

if a turn is already selected:
    if back clearance <0.20 m: STOP
    if not blocked AND center_near_fraction <0.16
       AND elapsed since turn selection >0.70 s:
        clear selected turn; continue below
    else if elapsed >8.0 s:
        latch exhausted; STOP
    else:
        TURN with v=0 and selected w

if blocked:
    if back clearance <0.20 m: STOP
    left_cost  = left_score  +0.7*left_near_fraction
    right_cost = right_score +0.7*right_near_fraction
    if min(left_cost,right_cost)>0.95: STOP
    select w=+0.30 rad/s if left_cost<=right_cost, otherwise -0.30
    remember selection time; TURN with v=0
else:
    v=0.03*clip(1-center_near_fraction,0.25,1) m/s
    w=clip((right_score-left_score)*0.30,-0.16,+0.16) rad/s
    ADVANCE
```

Positive yaw means left. A chosen turn direction remains latched while depth scores change. During a turn, release is checked before timeout; rear/freshness failures return STOP before evaluating timeout. Local STOP does not automatically clear the selected turn or timeout latch. Automatic reverse is disabled.

## Smoothing, independent gates and missions

`CommandSmoother` limits forward acceleration to 0.06 m/s², normal deceleration to 0.12 m/s² and yaw acceleration to 0.60 rad/s². First `dt` is 0.05 s; later `dt` clamps to [0,0.10]. STOP/MONITOR/WAITING command zero immediately. TURN forces translation to zero while yaw ramps.

The supervisor independently requires fresh rear range, valid command authority and healthy camera/depth state. Navigation state receipt and camera acquisition must be within 0.30 s; depth acquisition within 0.45 s, with the existing -0.10 s acquisition tolerance. A simulation clock that stops progressing for more than 0.30 s revokes authority.

The final rear-only collision gate rejects:

- Missing, invalid, stale or too-close rear measurements.
- Any negative linear command: reverse is disabled in this profile.
- Rear clearance below 0.18 m for any command.
- Rear clearance below 0.20 m when yaw is nonzero, including curved forward motion.

This gate does **not** fabricate front clearance. Forward protection relies on fresh depth decisions. The normal policy caps forward targets at **0.03 m/s**. Motion tokens are valid for at most 0.15 s and leases 0.30 s; forwarding preserves upstream expiry.

Exploration repeatedly advances toward clearer visible space, pivots when blocked, then advances again. It does not remember places, guarantee escape from a dead end or track complete coverage. Each explicit mission has up to 120 active seconds/300 wall seconds. About 15 continuous seconds in STOP ends the mission. Travel distance is unmeasured. The sonar-only legacy autonomy mode is disabled because it has no forward obstacle measurement.

## Hardware replication and synchronization procedure

This is a specification, not a completed physical port. The existing combined ESP32 firmware still requires **both front and rear sensors** and uses its own interlocks. Removing the sensor in Gazebo does not modify or flash that firmware. Do not unplug the physical front sensor and expect the existing board to arm. Its configuration, protocol and tests need a separate rear-only adaptation before physical use.

1. Mount the forward camera and back sensor rigidly. Measure robot footprint, rear sensor offset, wheel geometry and camera orientation. Verify physical camera/depth alignment and the visibility of low/tall obstacles.
2. Keep motors disabled while validating acquisition. Give each camera frame and rear measurement a session ID, monotonic sequence, acquisition timestamp, host receipt timestamp and explicit validity. A depth result retains its original camera metadata.
3. Map ESP32 clock values to host monotonic time with a measured uncertainty/drift bound. Handle reset and wrap; do not subtract unrelated device and host clock values. Camera decoder arrival time alone cannot reveal capture/network delay.
4. For a proposed stricter fusion mode, keep a bounded rear history and choose the latest valid rear sample at or before the depth source camera capture. Initially require an acquisition difference <=0.15 s, including clock uncertainty. This pairing window is a proposed starting value, not a simulator constant or measured guarantee.
5. At every control tick recheck current ages. For a first physical port use a rear age <=250 ms, matching the existing board's freshness limit, rather than relaxing firmware to the simulation's 650 ms acquisition bound. Stop if inference/transport cannot meet the budget.
6. Independently inspect the **newest raw rear measurement**. A new near, invalid or stale echo vetoes motion immediately even if an older camera-paired reading was clear. Pairing must never delay a new obstacle stop. Do not let median filtering hide a raw near reading.
7. Treat physical no-echo/timeout as unknown and STOP, not simulated free space. Do not translate an invalid `-1` reading to infinity. Extend telemetry as needed to preserve actual acquisition times and sensor status.
8. Implement a single-owner nonblocking motor bridge with explicit mission arming, fault STOP/disarm, routine zero-demand behavior, receiver-local expiry and session/sequence rejection. The current high-level bounded `RobotController.move()` stops/disarms after a call and is not a 20 Hz streaming bridge. Never automatically ARM after every fault or replay old commands.
9. Calibrate speed and yaw against motor PWM. For measured effective separation `B` and wheel radius `r`, requested wheel rates are `(v-w*B/2)/r` and `(v+w*B/2)/r`; four-wheel skid-steer yaw needs empirical calibration. PWM and commanded motion are not measured odometry.
10. Measure stop/coast-down, capture-to-command latency and watchdog response. Perform supervised short trials on a flat clear area before soft obstacles. Verify depth blockage, clearer-side selection, rear pivot stop, stale video, invalid rear echo, host disconnect, clock reset, turn timeout and operator STOP. Record contacts and stop response. No autonomous physical operation is implemented or validated by this document.

Relative depth can misclassify a close wall as relatively far when scene normalization changes; no fixed front-distance guarantee can be derived from these thresholds. The rear beam cannot cover the pivot sweep, sides, stairs or floor holes. Keep physical experiments bounded and supervised until separately validated protection addresses those limitations.

## Sources and launch

- [`robot_avoidance.py`](../realtime_depth_app/src/robot_avoidance.py): exact depth analysis and rear-only policy.
- [`robot_live.py`](../realtime_depth_app/robot_live.py), [`robot_depth_worker.py`](../realtime_depth_app/src/robot_depth_worker.py): sensor ages, packet identity and control scheduling.
- [`robot_motion.py`](../realtime_depth_app/src/robot_motion.py): smoothing.
- [`authority.py`](../jerry/authority.py), [`supervisor.py`](../jerry/supervisor.py): independent rear and authority gates.
- [`navigation.py`](../jerry/navigation.py), [`executive.py`](../jerry/executive.py): bounded missions.
- [`combined firmware`](../esp32-robot-controller/README.md): current physical controller, still a two-sensor configuration.

```bash
simulation/setup.sh
simulation/run_robot.sh
```

Wait for live rear range and depth, then press **Start exploring**. Stop or close the dashboard to end movement. Startup is disarmed.
