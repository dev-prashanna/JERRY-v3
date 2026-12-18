> Historical two-sensor design. The front sensor has since been removed; use [the current guide](DEPTH_ULTRASONIC_EXPLORATION.md).

# Front/rear ultrasound and depth: algorithm and real-robot procedure

This guide describes the current Gazebo controller and a procedure for reproducing it on the physical robot. It is based on the project source as inspected on 2026-12-13. Distances are metres, times are seconds, and positive yaw means turn left.

**Implementation boundary:** the simulation algorithm below is implemented. The timestamp synchronization and physical motor bridge described later are a hardware port specification, not a claim that the robot already runs this autonomous loop. The current Jerry MCP actuator supports simulation only. Do not connect its Gazebo actuator directly to physical motors.

The robot uses one forward RGB camera, Depth Anything V2, and exactly two ultrasonic sensors: **front and rear**. Exploration is local space seeking. There is no SLAM, pose estimate, remembered map, frontier planner, measured travel distance or guarantee of visiting every place. A dead end may require operator help; the controller does not reverse automatically.

## 1. What each sensor contributes

| Input | Contribution | What it cannot establish |
|---|---|---|
| Front ultrasound | Metric proximity along the front sensor beam; forward stop and turn trigger | The entire front footprint, image-wide clearance or a specific object's image depth |
| Rear ultrasound | Metric proximity behind the robot; pivot permission | Side or swept-corner clearance |
| Camera and relative depth | Compare left/center/right visible sectors; select a turn and steer toward relatively clearer space | Reliable distance in metres, clearance outside the image, or certainty that an unseen region is free |

Fusion is **decision-level arbitration**: ultrasound sets metric limits; depth chooses a visually clearer direction; freshness and motion authority can veto either. Do not average a sonar value in metres with a relative depth score. Do not scale the entire depth image using one front reading: the echo may come from a different surface than the image feature.

```mermaid
flowchart TD
    C[RGB capture: frame ID and acquisition time] --> D[Latest-frame depth worker]
    D --> R[Relative proximity: three image sectors]
    U[Alternating front/rear pings: value, validity and acquisition time] --> F[Sensor snapshot and freshness checks]
    R --> F
    F --> P[Local avoidance policy at 20 Hz]
    P --> S[Command smoothing]
    S --> G[Independent motion and range gate]
    G --> A[Actuator with expiring commands]
    A --> M[Left/right motors]
    X[Stop, sensor fault or deadline expiry] --> G
    X --> A
```

## 2. Exact simulation timing and synchronization behavior

The current simulation uses **latest available, independently age-checked readings**. It does not enforce equal timestamps or a maximum ultrasound-to-image timestamp difference. The front and rear values may come from different instants. This is asynchronous fusion, not hardware synchronization.

| Stage | Current behavior |
|---|---|
| Camera | Gazebo RGB is 640 × 480, target 10 Hz |
| Ultrasound approximation | Each internal nine-ray fan renders at 20 Hz; adapter takes the minimum valid ray |
| Ultrasound publication | Alternate front/rear every 60 ms of simulation time, about 8.3 Hz per sensor; skip source scans older than 0.30 s or more than 0.10 s in the future |
| Depth scheduling | One inference in flight; capture retains the latest frame, rather than accumulating a processing backlog |
| Depth identity | Result remains attached to its original camera packet: frame ID, source timestamp and host receipt time |
| Controller | Wall/steady timer every 0.05 s, nominally 20 Hz |
| Navigation health | Published every 0.10 s |
| Supervisor and actuator output | Nominal 0.02 s wall timer, 50 Hz |
| Mission check | Navigation checks its mission approximately every 0.20 s |

Gazebo fan publication is an approximation, not a simulation of sequential acoustic transmission. Physical sensors need actual sequential triggering and echo settling.

For a control tick, define:

```text
now_wall          = host monotonic time
now_sensor        = latest simulation clock
camera_age        = now_wall - latest_camera.receipt_time
source_depth_age  = now_sensor - depth.source_frame.acquisition_time
receipt_depth_age = now_wall - depth.source_frame.receipt_time
depth_age         = max(receipt_depth_age, max(0, source_depth_age))
sonar_wall_age    = now_wall - sonar.receipt_time
sonar_sensor_age  = now_sensor - sonar.acquisition_time
```

Inference completion is **not** the acquisition timestamp. Reusing a prediction on subsequent control ticks does not make it fresh again. Host receipt age alone also does not reveal delay that occurred before the packet reached the host.

### 2.1 Freshness and range validity gates

| Check | Local policy | Additional integrated protection |
|---|---|---|
| Camera host receipt age | <=0.65 s | Camera acquisition age between -0.10 and +0.30 s at supervisor |
| Depth source age used by policy | <=0.45 s | Depth acquisition age between -0.10 and +0.45 s |
| Each sonar receipt age | Between 0 and 0.80 s | Same range gate bounds |
| Each sonar acquisition age | Between -0.10 and +0.65 s | Same range gate bounds |
| Simulation clock receipt | <=1.0 s at local policy | Admission/readiness uses 0.30 s; clock must progress within 0.30 s or authority is revoked |
| Navigation state receipt | — | <=0.30 s, ready, correct session and active authority |
| Model failure | STOP | Navigation cannot authorize motion with a failed depth worker |

Both ultrasound readings are required for **all** autonomous movement, including advancing. A sample is finite and within its advertised bounds, or uses a recognized special value:

- Simulation nominal sensor bounds: 0.02–4.0 m.
- `NaN`: invalid; stop.
- `+infinity`: simulated no hit; the policy substitutes the advertised maximum range. This does not prove the entire beam or robot path is clear.
- `-infinity`: too close; the policy converts it to zero clearance. The independent range gate rejects it for every motion direction. A rear too-close reading therefore also prevents forward actuation in the integrated runtime.
- A finite value outside the sensor bounds is invalid; stop.

The local policy rejects nonfinite timing values and timing arguments below -0.10 s. The integrated gates independently check acquisition timestamps. The negative tolerance is for simulation clock/message ordering; it is not permission to ignore an unsynchronized physical clock.

## 3. Exact depth processing

The integrated runtime selects `depth-anything/Depth-Anything-V2-Small-hf`, processor input size **392**, one warmup iteration and no temporal depth smoothing. It uses CUDA autocast FP16 when CUDA is available and CPU FP32 otherwise. These runtime overrides differ from the general application's YAML defaults.

Use `DepthEngine` for preprocessing and inference; its output is aligned to the source image. For this checkpoint, larger raw values mean nearer relative surfaces. Do not use the visualization color image as control input.

`analyze_depth()` performs:

1. Require a nonempty 2D array and at least **95% finite pixels**.
2. Compute `lo = percentile(finite_depth, 2)` and `hi = percentile(finite_depth, 98)`.
3. Reject the image if `hi - lo <= max(1e-6, abs(hi) * 1e-6)`.
4. Normalize finite pixels: `p = clip((depth - lo) / (hi - lo), 0, 1)`.
5. If a different model declares forward-depth convention, replace finite `p` with `1 - p`. Set nonfinite pixels to proximity 1.
6. Use vertical image coordinates `[20%, 70%)` and these horizontal regions, with the integer slicing in the source:

| Sector | Horizontal interval | Score `s` | Near fraction `q` |
|---|---|---|---|
| Left | [6%, 34%) | 80th percentile of proximity | Fraction with proximity >0.72 |
| Center | [34%, 66%) | Same | Same |
| Right | [66%, 94%) | Same | Same |

The result is `(sL, sC, sR)` and `(qL, qC, qR)`. Smaller scores favor a sector. These are per-image relative measures: a low score is not a calibrated free-distance measurement. The excluded upper and lower image bands can hide obstacles; validate the regions against the real camera mount, floor, robot footprint and obstacle heights.

## 4. Exact local avoidance state machine

The following is policy pseudocode matching `AvoidancePolicy.decide()`. `STOP(reason)` returns zero linear and angular velocity; it does not by itself clear a previously chosen turn. A new mission calls `reset()`, clearing the chosen direction and timeout latch.

```python
# Persistent state, initialized/reset for a new mission:
turn = 0.0
turn_start = 0.0
exhausted = False

# Every control tick, in this order:
if any timing argument is nonfinite or below -0.10:
    return STOP("Invalid sensor timing")
if clock_age > 1.0:
    return STOP("Simulation clock paused or missing")
if camera_age > 0.65:
    return STOP("Camera stream stale or missing")
if depth_view is missing or unusable:
    return STOP("Depth unavailable or unreliable")
if depth_age > 0.45:
    return STOP("Depth prediction stale")
if front or rear reading is missing or fails its age/value checks:
    return STOP("Ultrasound stale or invalid")

f = front.clearance()
b = rear.clearance()
if f < 0.18:
    return STOP("Front emergency clearance")

blocked = (f < 0.38) or (qC > 0.22 and sC > 0.78)
if exhausted:
    return STOP("Turn timeout; inspect before restarting")

if turn != 0:
    if b < 0.20:
        return STOP("Rear clearance too small for pivot")
    if (not blocked and f > 0.46 and qC < 0.16
            and now - turn_start > 0.70):
        turn = 0.0
        exhausted = False
        # Continue below and compute forward movement on this tick.
    elif now - turn_start > 8.0:
        exhausted = True
        return STOP("Turn timeout; inspect before restarting")
    else:
        return (v=0.0, w=turn, state="TURN")

if blocked:
    if b < 0.20:
        return STOP("Rear clearance too small for pivot")
    left_cost  = sL + 0.7 * qL
    right_cost = sR + 0.7 * qR
    if min(left_cost, right_cost) > 0.95:
        return STOP("Both visible escape sectors obstructed")
    turn = +0.30 if left_cost <= right_cost else -0.30
    turn_start = now
    return (v=0.0, w=turn, state="TURN")

v = 0.06 * min(1.0, max(0.25, (f - 0.18) / 0.45))
w = clip((sR - sL) * 0.30, -0.16, +0.16)
return (v=v, w=w, state="ADVANCE")
```

Boundary details matter: the comparisons are strict `<`/`>` as shown; equal sector costs choose left. A held turn does not change direction when sector rankings fluctuate. During an existing turn the release condition is checked before the timeout, so a newly clear view may release the turn even after eight seconds. If a rear-clearance or freshness check returns STOP first, timeout evaluation waits for a later valid tick. Once set, the exhaustion latch remains until reset.

The 0.38 m entry and 0.46 m release thresholds provide hysteresis. Release also needs a clearer center band and more than 0.70 s since selecting the direction. This duration is elapsed host time, not measured rotation: no compass or odometry is used.

### 4.1 Smoothing and the independent final gate

After the policy, `CommandSmoother` applies:

- Forward acceleration limit: **0.06 m/s²**; normal deceleration: **0.12 m/s²**.
- Angular acceleration limit: **0.60 rad/s²**.
- First step `dt=0.05`; later steps clamp elapsed time to `[0, 0.10]`.
- STOP/MONITOR/WAITING reset smoothing and command zero immediately.
- TURN sets translation to zero immediately; yaw ramps toward the selected rate.

Policy targets are not necessarily the commands reaching motors. The proposal publisher additionally clamps `v` to [-0.035, 0.08] m/s and `w` to [-0.4, 0.4] rad/s, and forces TURN translation to zero. The current autonomous policy never requests negative `v`.

The supervisor independently validates front/rear values, timestamps, navigation health, authority and command expiry. For a smoothed command `(v,w)`, its range gate computes:

```text
front_limit = 0.18 + max(v,0)*0.8 + max(v,0)^2/0.4
rear_limit  = 0.12 + max(-v,0)*0.8 + max(-v,0)^2/0.4

if v > 0 and front < front_limit: command zero
if v < 0 and rear  < rear_limit:  command zero
if w != 0 and min(front,rear) < 0.18: command zero
```

These are the implemented provisional formulas; the coefficients are not a measured hardware braking model. At `v=0.06`, the forward gate is 0.237 m. The policy normally starts turning sooner, below 0.38 m.

Receiver-clock motion tokens last at most **0.15 s**, leases **0.30 s**, and forwarding preserves upstream expiry. The simulator checks a shared Linux boot/monotonic clock identity. Those absolute host deadlines cannot be copied directly to an ESP32 clock or another computer.

### 4.2 What “keeps exploring” means

With an active mission, repeat this loop: advance toward the clearer visible sector, stop/turn when blocked, reacquire a clear forward band, then advance again. There is no fixed heading or destination and no visit counter. Repetition, loops and failure to escape are possible.

The integrated mission ends after up to **120 active seconds**, **300 wall seconds**, cancellation, lost authority, or approximately **15 continuous seconds in STOP**. The eight-second turn exhaustion can lead to that blocked-mission failure. Active time currently accumulates camera acquisition-time increments, capped at 0.30 s per executive update; it is not measured motor-running time. The legacy distance request is not enforced as measured travel; `travelled_m` remains zero. A completed time budget does not mean the room was fully explored. Restart requires a new explicit mission, rather than an automatic infinite retry.

## 5. Hardware synchronization procedure — proposed port

This section adds a timestamp-consistent snapshot to the existing decision rules. It is deliberately stricter than the current Gazebo latest-reading implementation. Implement it in a separate physical sensor/motor adapter and validate it before enabling autonomous movement.

### 5.1 Acquisition records and clocks

Each camera packet needs `session_id`, increasing `frame_id`, acquisition timestamp, host receipt timestamp and image. Each sonar packet needs `session_id`, increasing per-sensor sequence, sensor ID, raw distance, validity/status, acquisition timestamp and host receipt timestamp. Advertise calibrated sensor bounds separately. A depth result carries the original camera identity and acquisition time, plus inference completion time.

Use the host's monotonic clock for control and deadlines. If sonar is timed on the ESP32, map its timer to host monotonic time using repeated timestamp exchanges and an estimated offset/drift with an uncertainty bound. Reject resets, unexplained clock jumps, duplicate/out-of-order sequences and uncertain clock mapping. ESP32 uptime and host monotonic time have unrelated origins. Handle timer wrap explicitly.

Camera exposure time is preferable to decoder arrival time. If the camera supplies no usable capture timestamp, measure and bound capture/encode/transport delay. Mark synchronization as uncertain until such a bound exists; assigning the receive timestamp cannot certify a Wi-Fi frame is recent. Do not use inference completion time as a substitute.

For ultrasound, record the actual ping/echo measurement interval; record trigger time as a conservative acquisition time for age checks. Do not relabel a median-of-three result as if all contributing echoes were just acquired.

### 5.2 Ping scheduling

Use one sensor at a time, completing or timing out the active echo before another trigger. The existing combined firmware alternates at **at least 65 ms between ping starts**, with a **30 ms echo timeout**: nominally about one measurement per sensor every 130 ms. Actual rates depend on scheduling; verify them from timestamps.

Keep echo capture and motor safety nonblocking. Do not place blocking model inference, network requests, long sleeps or serial reads in the MCU motor watchdog loop. The combined firmware uses interrupt echo capture; the older standalone `esp32-hcsr04` sketch uses blocking reads and is not the combined motor controller.

### 5.3 Build a causal sensor tuple

Maintain a short bounded history, for example one second, for each sonar. Retain only the latest camera awaiting inference and one inference in flight.

A **proposed initial pairing window** is `PAIR_MAX_AGE = 0.15 s`, slightly larger than a nominal 130 ms sensor cycle. This is not a validated Gazebo constant. Measure jitter and clock uncertainty before selecting the real limit; stop if the required limit would exceed the allowed safety age.

For each completed depth prediction with source capture time `tC`:

1. Select the newest valid front sample acquired **at or before `tC`**, and the newest valid rear sample acquired **at or before `tC`**. Do not interpolate echoes or use future readings to reconstruct the camera's past.
2. Require `0 <= tC-tFront <= 0.15` and `0 <= tC-tRear <= 0.15`. With timestamp uncertainty, require the **whole possible age interval** to fit the window. If causality cannot be established, reject the tuple.
3. Preserve that tuple's frame ID and all three acquisition timestamps. Reject it if either selected sample is invalid, the session changed or the depth prediction is unusable.
4. At every 50 ms control tick, recheck **current age**, not just pair alignment. A well-paired tuple can become stale. Require the existing depth and camera limits and use the stricter physical sonar freshness limit described below.
5. Independently inspect the **newest** sonar samples, even if newer than `tC`. A new near/invalid/stale reading must veto motion immediately; it must never wait for another image or be masked by the older paired tuple. Apply the final range gate to the minimum available valid paired/current clearance and reject any current fault.
6. On no acceptable tuple, produce zero command. Continue capture/inference while stationary. Do not wait in a blocking control callback for a matching sample.

This conservative past-sample selection introduces some age; it does not make the sensors simultaneous. For example, with `tC=10.200`, front `10.140`, rear `10.075`, pairing ages are 60 and 125 ms. If inference completes at `10.280`, their ages are already 140 and 205 ms. At `10.340`, the rear age is 265 ms, so it fails a 250 ms physical age limit even though depth is only 140 ms old. A new tuple is needed; alignment alone cannot authorize movement.

For a first physical port, stop if either the selected or newest sonar is older than **250 ms**, matching the existing MCU interlock. Use conservative age bounds including clock/transport uncertainty. Do not relax the firmware to the simulation's 650 ms sonar age to hide slow inference. Improve latency or remain stopped.

### 5.4 Physical interpretation of invalid echoes

In simulation, `+infinity` is a valid no-hit ray result. On the existing physical firmware, timeout, stuck-high, zero, missing and out-of-range readings are **faults**, not evidence of clear space. Preserve that stricter behavior. Never translate the hardware's `-1` invalid indicator into a large free distance or `+infinity`.

Use fresh raw valid measurements for the protective veto. The existing per-sensor median-of-three is telemetry and may delay an obstacle transition; it must not override a new raw near echo. For a conservative host policy, use `min(current_raw, valid_filtered)` when the filter is ready, retaining the ages of contributing samples; otherwise keep movement disabled during filter initialization. This filter handling is a hardware-port choice, not part of the simulated ray-minimum algorithm.

## 6. Physical motor/control integration

The repository already contains [combined ESP32 firmware](../esp32-robot-controller/README.md), [physical Python control](../robot_control/controller.py), and camera/depth code. They are not yet connected to this autonomous Gazebo policy as a complete hardware runtime.

### 6.1 Existing hardware interlocks and gaps

| Item | Existing physical behavior | Required treatment for this port |
|---|---|---|
| Startup/STOP | Motors disarmed | Preserve explicit arming; never rearm in every control tick |
| Any raw sensor <4 cm | Stops/disarms every direction | This is a last-resort detection threshold, not the simulation's 18 cm stop or a proven braking distance |
| Sensor recovery | Three consecutive valid readings, raw and median >=6 cm, fresh | Preserve recovery interlock; clearance recovery alone must not replay movement |
| Sonar stale | Over 250 ms stops/disarms | Use this stricter physical age in host fusion too |
| Command watchdog | Unrefreshed MOVE expires at 400 ms | Keep independent on MCU; choose a shorter deadline only after measuring transport jitter and stopping behavior |
| Serial motion | `MOVE id F/B/L/R pwmA [pwmB]` | Map calibrated signed wheel demands to supported directions; do not send uncalibrated speeds |
| Stop output | PWM disabled/coasting | Measure real coast-down; zero command does not instantly stop the chassis |
| Timing in basic serial replies | Raw/filtered distances but no per-sensor acquisition timestamps/session | Extend telemetry or use a verified timed telemetry path before claiming synchronized fusion |
| High-level `RobotController.move()` | Bounded blocking motion then STOP/disarm | Not a 20 Hz streaming adapter; implement a single-owner, nonblocking bridge |

The firmware's 4 cm local rule is substantially closer than the simulation's host thresholds. For an autonomous port, implement calibrated front-stop and pivot-clearance interlocks on the MCU or an equally independent safety endpoint as well; preserve existing invalid-reading and global emergency stops. This document does not change firmware thresholds.

Distinguish routine zero-demand **HOLD** from fault/operator **STOP/disarm** in the bridge design. The current serial MOVE protocol rejects both PWM values zero, and STOP disarms. A streaming bridge therefore needs an explicit supported hold mechanism or must end the mission when zero output requires disarming. Do not silently invent a HOLD command or automatically ARM again after every stop. Serialize all command ownership and acknowledgements; a dashboard and autonomous loop must not drive concurrently.

### 6.2 Convert body commands to wheel commands

For a differential/skid-steer approximation with measured effective wheel separation `B` and wheel radius `r`:

```text
left_linear  = v - w*B/2
right_linear = v + w*B/2
left_rad_s   = left_linear/r
right_rad_s  = right_linear/r
```

Positive yaw requires the right side to move faster than the left. The simulated nominal separation is 0.136 m and radius 0.030 m; measure the assembled robot. Four-wheel skid steering needs empirical yaw calibration because tyre scrub/slip changes the effective separation.

Use a measured speed-to-PWM lookup for each direction and side. Do not assume PWM 100 equals 0.06 m/s. Calibrate minimum moving PWM, straight-line imbalance, pivot rate and coast-down across expected battery voltage, floor and load. Wheel speed commands and integrated PWM are not measured odometry.

### 6.3 Runtime loop for the hardware port

```text
MCU independently:
    capture alternating raw echoes
    enforce local range/validity/age interlocks
    enforce command expiry and explicit arm state
    apply only accepted, current motor commands

host capture task:
    receive camera acquisition identity/time; overwrite latest-frame slot

host model task:
    infer one latest frame; preserve its identity/time
    calculate relative depth sector scores/fractions

host controller every 50 ms:
    if not explicitly armed for an active bounded mission: request zero
    else:
        validate clocks/session; assemble causal depth+front+rear tuple
        validate tuple ages AND newest sensor health
        if invalid: request zero; fault/expiry follows the chosen latch policy
        else: run Section 4 policy, then smoother
        apply fresh raw sonar veto and independent final range gate
        convert v/w through calibrated wheel/PWM mapping
        send an expiring sequenced command through the sole hardware bridge
    log acquisition ages, pairing differences, reasons, targets and acknowledgements

on operator STOP, MCU fault, connection loss or mission expiry:
    revoke motion, send STOP where possible, clear queued commands
    wait for a new explicit mission/arm; never replay the previous command
```

Do not copy `ProtectedActuator`'s shared-host absolute monotonic deadline to the MCU. Define a receiver-local expiry protocol with session/sequence protection and bounded transport delay; late delivery must not grant a stale command a new full validity window. This requires a hardware protocol design and testing, not simply replacing a ROS topic with a serial write.

## 7. Build and commissioning procedure

1. **Match the geometry.** Mount front and rear sensors outward, identify which physical channel is which, and fix the camera securely. Record beam origins, footprint, wheel radius/separation, camera height, pitch and field of view. Old saved CAD assemblies may still show removed side modules. Use the updated builder/exporter as the intended two-sensor design.
2. **Verify the electrical assembly against the actual component documentation.** Follow the combined controller's wiring guide; confirm motor polarity, power arrangement and required Echo level conversion. Do not use the older standalone motor firmware as though it had the same protocol/interlocks. Keep motors disabled during sensor bringup.
3. **Measure camera geometry and latency.** Calibrate intrinsics/distortion where needed, verify image orientation, confirm nearer objects produce larger proximity scores and check alignment of the output depth with source RGB. Record capture-to-host and capture-to-command latency, not just neural inference time.
4. **Validate both sonars while stationary.** Move a test obstacle through the intended operating distances and angles; verify front/rear identity, raw and filtered values, invalid/no-echo semantics, sampling intervals and clock mapping. Confirm source timestamps survive the host bridge.
5. **Run fusion in monitor mode.** Log tuples without arming. Check that plausible looking but stale images, old medians, clock uncertainty and missing readings all keep output zero. Check the 150 ms pairing proposal against actual jitter and inference latency; adjust only with measured evidence.
6. **Bench-test motor directions with wheels clear of the floor.** Under operator control, verify forward and left/right pivots, independent channel limits, stop, command expiry and disconnect behavior. No autonomous movement yet.
7. **Calibrate motion on a clear flat test area.** Use short supervised low-speed trials to establish PWM-to-speed, turn rate and worst observed stopping distance. Recalculate thresholds before obstacle trials. Keep emergency motor disable within reach.
8. **Introduce one obstacle at a time.** Check a central obstruction, asymmetric left/right visibility, rear obstruction during a pivot, narrow passage and dead end. Use soft test targets initially. Confirm no automatic reverse and no indefinite turn.
9. **Inject faults.** Freeze video while continuing sonar; freeze sonar while continuing depth; disconnect the host; delay/reorder packets; reset the ESP32; stall inference; issue STOP during a turn. Verify zero motor output within the measured deadline and no automatic rearm.
10. **Run bounded local exploration.** Begin with a short mission before approaching the simulation's 120 active/300 wall-second maximum. Record all stop reasons and contacts. Repeat with changed illumination, floor, battery voltage and obstacle materials. Continue only after the earlier checks pass; documented Gazebo tests do not establish physical collision performance.

For stopping threshold selection, measure a conservative delay bound `L`, speed bound `v`, deceleration lower bound `a` when applicable, sensor-to-leading-edge offset `o`, and uncertainty margin `m`:

```text
required_sensor_distance >= o + v*L + v^2/(2*a) + m
```

If braking is irregular/coasting, replace the quadratic term with a conservative measured coast-down distance. Include worst sensor age, processing, transport and actuator reaction in `L`, without counting a component twice. Choose turn-entry clearance above stop clearance with room for latency and the swept body. The simulation constants are starting values for comparison, not certified physical thresholds.

Neither the two sonar beams nor the forward camera verifies the full pivot sweep, overhanging obstacles, glass, floor holes or stairs. Keep this profile to a supervised, flat, bounded test area until additional sensing or independently validated protection covers those cases.

## 8. Acceptance cases and records

| Test input/event | Expected result |
|---|---|
| Healthy data, front 1.0 m, low center proximity | ADVANCE target up to 0.06 m/s; yaw from sector difference |
| Front 0.30 m, rear 1.0 m, clearer left sector | TURN left, zero translation |
| Healthy front 0.15 m | STOP immediately, regardless of a visually clear image |
| Blocked front, rear 0.15 m | STOP; no pivot |
| Both candidate costs >0.95 | STOP before choosing a new turn |
| Existing turn, front >0.46 m, clear center fraction <0.16, elapsed >0.70 s | Release turn and compute ADVANCE on the same tick |
| Valid but still blocked turn beyond 8 s | Exhaustion latch, then blocked mission termination if STOP persists |
| New raw near sonar while paired tuple is older and clear | Newest-sample veto; no waiting for depth |
| Missing sensor, old tuple, invalid echo or stale depth | Zero command; board faults remain disarmed until explicit recovery |
| Clock/session reset or delayed pre-STOP motor packet | Rejected; no motion resurrection |
| Mission time expires | Stop; do not claim coverage completion |

Record at least: session and frame IDs, sonar sequences, raw/filtered ranges, validity, acquisition/receipt times, clock uncertainty, tuple pairing differences, model latency, sector scores/fractions, requested and gated commands, MCU acknowledgements, arm/fault state and measured stop response. Do not log credentials.

The existing simulation check is [two_sonar_depth_check.json](../simulation/artifacts/two_sonar_depth_check.json). It recorded live depth, movement and zero final output with no map or side-sensor publishers. That is evidence for the simulation only, not completed hardware synchronization or physical avoidance validation.

## 9. Source of truth and reproduction

| Source | Responsibility |
|---|---|
| [`robot_avoidance.py`](../realtime_depth_app/src/robot_avoidance.py) | Range validity, depth analysis and exact local policy |
| [`robot_live.py`](../realtime_depth_app/robot_live.py) | Timestamp/receipt age calculation, 20 Hz loop, sensor snapshot and status |
| [`robot_depth_worker.py`](../realtime_depth_app/src/robot_depth_worker.py) | Latest-frame inference and original packet association |
| [`robot_motion.py`](../realtime_depth_app/src/robot_motion.py) | Command smoothing |
| [`runtime.py`](../jerry/runtime.py), [`navigation.py`](../jerry/navigation.py) | Integrated model configuration, mission authority and blocked timeout |
| [`authority.py`](../jerry/authority.py), [`supervisor.py`](../jerry/supervisor.py), [`adapter.py`](../jerry/adapter.py) | Independent limits, collision gate, leases and actuator expiry |
| [`gazebo_adapter.py`](../simulation/ros2_ws/src/vbmd_description/scripts/gazebo_adapter.py) | Simulated ultrasound aggregation and publication |
| [`Safety.h`](../esp32-robot-controller/src/Safety.h), [`main.cpp`](../esp32-robot-controller/src/main.cpp) | Physical echo/command interlocks and acquisition |
| [`controller.py`](../robot_control/controller.py) | Existing physical serial client; not an autonomous streaming bridge |

Reproduce the current simulation from the project root:

```bash
simulation/setup.sh
simulation/run_robot.sh
# In the dashboard: wait for healthy data, then Start exploring.
# Stop revokes authority; closing the dashboard closes its owned session.
```

Run local policy and mission regression checks without commanding hardware:

```bash
source /opt/ros/jazzy/setup.bash
source simulation/ros2_ws/install/setup.bash
.venv-jerry/bin/python -m pytest -q \
  tests/jerry \
  realtime_depth_app/tests/test_robot_avoidance.py \
  realtime_depth_app/tests/test_robot_dashboard.py \
  realtime_depth_app/tests/test_robot_navigation.py \
  realtime_depth_app/tests/test_robot_motion.py \
  realtime_depth_app/tests/test_robot_depth_worker.py \
  simulation/tests/test_adapter_watchdog.py
```

**Remaining implementation work for the real robot:** verified capture timestamps and clock mapping; causal tuple assembly and current-echo veto; calibrated raw/filtered range handling; a single-owner streaming motor bridge with hold/stop semantics; MCU-local command expiry/session protection and calibrated range thresholds; measured wheel/PWM mapping; and physical fault/stopping tests. Writing this procedure does not flash firmware, arm motors or implement those missing adapters.
