# PROJECT JERRY — deep scan report

Follow-up: [repairs and repeated audit](POSTFIX_AUDIT_2026-11-11.md). This original report and its measurements are retained as the pre-fix baseline.

Date: 2026-11-11. Reviewed checkout: `af960cc5443010469a1355862a13803b19465653`.

## Assessment

The project has functioning perception, SLAM, simulation, and bounded mission components, but several control and lifecycle guarantees still fail. This audit identifies **12 actionable defects**, separates three integration concerns from those defects, and measures two algorithmic performance costs. The highest priorities are the physical motor watchdog, incomplete mission-distance accounting, and cancellation/timeout behavior in AURA.

The SLAM dashboard and the newer Jerry MCP runtime use different control paths. Passing the newer supervisor tests does not validate the dashboard's controller. The dashboard currently open on this machine was in **MONITOR** mode throughout the 20-second telemetry sample; this report does not claim a successful autonomous exploration benchmark.

No application implementation was changed. New files under `audit/` contain this report, hardware-free probes, a passive telemetry collector, and evidence. No physical robot was contacted, firmware flashed, or cloud model called. The passive collector publishes no commands and calls no services.

## Scope and verification

Repository-wide checks covered tracked Python syntax, shell syntax, and YAML parsing. Detailed review focused on `jerry/`, `realtime_depth_app/`, Gazebo adapters/launchers, physical UDP driving, motor firmware, AURA cancellation/tool/memory paths, and live VQA freshness. CAD and firmware were inventoried; their full mechanical correctness and builds against the actual ESP32 SDK were not verified. This is a broad audit with focused reproductions, not an exhaustive proof that every possible defect has been found.

| Check | Observed result |
|---|---|
| Tracked Python syntax | 273 files parsed; zero syntax errors |
| Tracked shell syntax | 12 scripts; zero `bash -n` errors |
| YAML parsing | 21 files; zero parse errors |
| Jerry control tests, with ROS and workspace setup sourced | 43 passed |
| Depth / SLAM / dashboard suite | 182 passed, **1 failed** |
| AURA suite | 402 passed |
| Moondream live VQA suite | 80 passed, 8 skipped |
| ESP32 camera receiver suite | 4 passed |
| Gazebo adapter watchdog unit tests | 2 passed |
| Isolated MuJoCo physics tests, EGL | 5 passed |
| Total substantive test runs | **718 passed, 1 failed, 8 skipped** |

The failed test is `realtime_depth_app/tests/test_pipeline.py::test_pipeline_shutdown_is_clean`: `pipeline.inference.is_alive()` remains true after shutdown. A separate blocked-inference probe reproduced the underlying condition deterministically. The full depth suite ran in 64.48 s; AURA in 98.69 s; VQA in 215.96 s. These wall times came from a shared machine with the simulation and other audit work running; they are not controlled performance baselines.

An initial unsourced Jerry test invocation returned only one skip and exit code 5. It was not counted as a passing validation. Sourcing `/opt/ros/jazzy/setup.bash` and `simulation/ros2_ws/install/setup.bash` produced the 43-test result above. Existing tests do not, by themselves, cover the boundary conditions reproduced below.

## Prioritized defects

**P1:** repair before relying on the affected guarantee. **P2:** correctness, availability, or reproducibility defect. Reproduced defects are distinguished from findings established by source inspection.

### B01 — P1 — Invalid packets keep a physical movement command alive

Location: `esp32-motor-driver/src/main.cpp:149`. **Reproduced with compiled firmware and inert Arduino/UDP stubs.**

The firmware refreshes `lastCommandMs` before validating a packet. Unknown commands leave `lastAction` unchanged. Sending `F`, then `?` every second, leaves the last action at `F` after ten seconds despite the configured two-second failsafe. Silence subsequently stops it. This finding concerns physical motor firmware; no hardware was driven during the reproduction.

Validate the complete packet before refreshing authority, reject malformed speed payloads, and bind movement to an intended sender/session with sequence and expiry checks. Test malformed traffic while moving, reordered packets, and loss of the legitimate sender.

### B02 — P1 — Mission distance budgets omit a translating recovery state

Location: `jerry/executive.py:225`; translating recovery commands in `realtime_depth_app/src/robot_slam.py` under `GAIN_CLEARANCE`. **Reproduced by executing the unchanged `Executive.tick` method with synthetic navigation messages.**

The executive accumulates distance only in `EXPLORE` and `BACK_AWAY`. `GAIN_CLEARANCE` can request positive translation but is omitted. For the same synthetic 0.39 m trajectory, `EXPLORE` accumulated 0.305 m, while `GAIN_CLEARANCE` accumulated **0 m**. `TRACKING_BRIDGE` also accumulates zero, although the integrated proposal publisher currently suppresses bridge movement, so that state is not an additional integrated movement leak today.

The 0.305 m value includes the estimator's median-window delay and thresholds; it is not a claim of physical odometry accuracy. The decisive defect is a translating state being categorically excluded. Short travel intervals can also lose distance when the anchor and window are cleared on state changes. Wall and active-time budgets remain separate limits, so this does not imply unlimited mission duration.

Account for measured translation across all authorized translating states. Preserve continuity across ordinary state transitions, discard coordinate jumps explicitly by map/session revision, and check the distance budget using short recovery segments as well as long straight travel.

### B03 — P1 — Cancelling an AURA job does not cancel its remaining pipeline

Location: `AURA/src/orchestrator/agent.py:914`. **Reproduced.**

Cancellation sets the scheduler job token, but `_execute_job` calls `handle_text` without propagating it through the pipeline. The probe blocks routing, cancels the job, then releases routing. The cancelled request still generates a response and queues one speech chunk. The probe uses the existing fake player; it proves the post-cancellation call, not audible playback.

Pass a request cancellation token through routing, tools, generation, memory commits, and playback. Check it before each stage and side effect. AURA currently has no registered motor tool; this finding must not be interpreted as a reproduced physical motion after cancellation.

### B04 — P1 — AURA tool timeouts leave handlers executing

Location: `AURA/src/orchestrator/tool_registry.py:163`. **Reproduced.**

Timeout bounds the caller's `Event.wait`, not the daemon thread. The probe returns a timeout, releases the handler afterward, and observes its later side effect. Repeated stuck handlers can accumulate outside the bounded request queue. Persistent memory tools make this a real commit-semantics problem even without motor tools.

Use cancellation-aware handlers and guarded commits, or isolated workers that can be terminated where the operation permits it. Report uncertain side effects explicitly and prevent timed-out requests from publishing later results as current work.

### B05 — P2 — Memory scheduler shutdown can raise with queued work

Location: `AURA/src/memory/resource_scheduler.py:84`. **Reproduced.**

`PriorityQueue` contains ordered `MemoryJob` objects, but `stop` inserts `None`. With queued jobs, heap insertion raises `TypeError: '<' not supported between instances of 'NoneType' and 'MemoryJob'`; it can already have mutated the heap before raising.

Use a compatible ordered sentinel or an event-driven shutdown protocol. Define how pending jobs are cancelled/drained and join the worker before closing resources.

### B06 — P2 — Pipeline shutdown returns while inference remains alive

Location: `realtime_depth_app/src/pipeline.py:117`. **Existing suite failure plus deterministic reproduction.**

The two-second joins are not followed by an alive check or a shutdown-failure result. `_started` becomes false even when inference is still blocked. A fake inference call held past that deadline reproduced a live inference worker after `stop` returned.

Expose incomplete shutdown truthfully and prevent a replacement pipeline from reusing still-owned model resources. Use a process boundary if a hard termination bound is required. Keep a deterministic blocked-inference regression instead of relying only on model timing.

### B07 — P2 — Headless inference errors skip cleanup

Location: `realtime_depth_app/main.py:385`. **Reproduced.**

The error branch returns `2` inside `try`, while `finally` does nothing. The later `pipeline.stop()` is skipped. The forced-error probe confirmed return code 2 with no stop call.

Put pipeline cleanup in `finally`, including error, interruption, and exception paths. Preserve the original failure while reporting cleanup failure separately.

### B08 — P2 — Live VQA answers from indefinitely stale disconnected-camera frames

Location: `moondream-live-vqa/src/pipeline/vqa_pipeline.py:303`. **Reproduced.**

Live mode asks for the retained latest frame without checking connection status or acquisition age. A disconnected camera holding a 3,600-second-old image still accepts and completes a live question using a fake engine.

Reject stale live frames with a configured age limit. Keep intentional frozen-image questions available with explicit frozen mode and capture metadata.

### B09 — P2 — The undistortion option has no effect

Location: `realtime_depth_app/main.py:110`. **Reproduced.**

With valid nonzero distortion coefficients and `geometry.undistort=true`, initialization still leaves `self.undistorter` at `None`; frame/depth preparation therefore returns uncorrected data.

Construct the undistorter when enabled, scale intrinsics to source dimensions, and apply matching geometry to RGB and depth. Verify changed pixels and pixel/depth alignment using a synthetic distorted image.

### B10 — P2 — Calibration checking fails before loading a profile

Location: `realtime_depth_app/tools/calibrate.py:114`. **Reproduced.**

`run_check` calls `load_profile` without importing it. The CLI path raises `NameError: name 'load_profile' is not defined` before camera use. Import the loader and exercise the CLI with a saved profile and fake capture.

### B11 — P2 — Concurrent SLAM checkpoint writers collide on one temporary file

Location: `realtime_depth_app/src/robot_memory.py:22`; default path and per-domain locking in `realtime_depth_app/robot_live.py:267`. **Reproduced under synchronized concurrent writers.**

Writers use `path.with_suffix('.tmp')`, so two writes to the same checkpoint share one temporary file. The probe allows both writes to finish serialization together; one subsequently raises `FileNotFoundError` while replacing the already-renamed temporary path. Concurrent writes also risk mixed data before rename. Atomic replacement protects a single writer from partial publication; it does not serialize writers.

Dashboard singleton locks are domain-specific while the default memory filename is shared. Two dashboard domains can therefore reach this condition. Multiple integrated domains likewise share their integrated checkpoint default. The legacy and integrated defaults are different filenames, so those two defaults alone do not collide with each other.

Use a single checkpoint owner or a file lock, unique temporary filenames, and an explicit per-robot/world memory namespace. Validate that concurrent attempts cannot corrupt the published archive and report failed persistence accurately.

### B12 — P2 — Documented AURA dependency installation cannot be followed

Locations: `AURA/README.md`, root `README.md`, and `AURA/docs/SETUP.md`. **Confirmed by file inspection.**

Documentation tells users to install `AURA/requirements.txt`; that file is absent. Passing tests with this machine's preinstalled packages does not validate a fresh installation. Supply a maintained installation manifest and verify the documented path in a clean environment.

## Integration concerns requiring an explicit design decision

These are source-confirmed discrepancies or limitations, not additional reproduced hardware failures.

1. **The SLAM GUI and MCP runtime have different motion authority.** `simulation/run_robot.sh` defaults to ROS domain 86 and the legacy `/cmd_vel` adapter; `simulation/run_jerry.sh` defaults to domain 87 and protected motion. The GUI starts its own `RobotNode`, uses parameter changes to disable reactive autonomy, and publishes commands directly. It does not send GUI actions through the executive/supervisor. The legacy adapter still has a command watchdog, but it does not enforce the newer mission lease and budget chain. MCP Stop in domain 87 does not stop the independent domain-86 dashboard. Route GUI actions through the integrated executive and subscribe to its existing telemetry/map, or clearly expose distinct operating modes and their actual authority.

2. **YOLO readiness is latched after its first result.** `realtime_depth_app/robot_live.py:188` checks `detector.processed > 0` but not current detector error or result age. A detector that fails after its first result leaves this readiness predicate true. Depth/range navigation still supplies obstacle checks, so this is not proof of collision risk from absent object boxes. Decide whether detection is required; either gate on fresh healthy results or explicitly label detection optional and degraded. Do not promise ongoing live-perception readiness from one historical result.

3. **Task status does not report actual current motion consistently.** `Executive.tick` publishes RUNNING task messages without assigning `motion_enabled`, leaving its generated-message default false. The supervisor publishes actual motion authority separately, and MCP `get_task_status` returns the task message. Earlier in this session a task reported `motion_enabled=false` while supervisor status reported true. Document the separation or join fresh supervisor state into the status returned to callers; a false task field must not be interpreted as confirmed stopping.

The physical driver also remains an open-loop action/hold loop (`src/robot/driver.py::drive_scenario`) with no connected range/pose feedback or shared supervisor. Simulation control tests do not establish physical closed-loop autonomy.

## Algorithm efficiency and robustness

### A01 — Full Dijkstra search when no frontier is available

Location: `FrontierPlanner.plan`, `realtime_depth_app/src/robot_slam.py:324`.

Three fresh-planner runs at each size on fully observed free grids produced:

| Grid | Cells | Median planning time | Maximum |
|---|---:|---:|---:|
| 80 × 80 | 6,400 | 119.4 ms | 155.8 ms |
| 160 × 160 | 25,600 | 462.0 ms | 489.6 ms |
| 240 × 240 | 57,600 | **1,069.7 ms** | 1,151.9 ms |

This is a synthetic worst-case-like search scenario, not an observed 1-second stall in the sampled room. With no goal/path/frontier, the planner still traverses the reachable component, computes recovery options and per-cell Python bookkeeping, then concludes there is no frontier. A retained safe route takes a faster branch, so this cost does not occur on every normal tracking tick.

Planning requests are submitted approximately every 0.5 simulation seconds. At the largest tested size, one search exceeds that nominal interval; the latest-slot buffer prevents unbounded backlog, but work is discarded and results age. Add a fast path when no frontier or corner-recovery search is needed, separate target-directed route search from frontier selection, cache connectivity/candidate data by occupancy revision, and enforce a measured planning-time budget.

### A02 — Repeated whole-grid inflation and distance transforms in the control path

Location: `PathFollower.command`, `realtime_depth_app/src/robot_slam.py:106`.

One hundred calls using the same 240 × 240 grid took a median **2.57 ms**, maximum 5.61 ms per call. Each call recomputes dilation and a distance transform; the frontier planner and recovery route checks also build related masks. At 20 calls/s, the measured median corresponds to about 51 ms of work per second, approximately 5% of one CPU core before other control work. This conversion is a cost estimate, not a measured process CPU percentage.

Cache traversability, clearance, and inflation by occupancy revision, resolution, and footprint. Share immutable derived maps across planning and following. Retain per-command segment checks against the current authoritative map. Do not key only on `map_revision`, because ordinary occupancy changes occur without a loop-correction revision.

### A03 — Checkpoint preparation still blocks tracking, and its cost is omitted from SLAM timing

Locations: `FloorSlam.memory_state:804`, `SlamWorker.checkpoint:1180`, and `SlamWorker.run:1205`.

Compression/writing is asynchronous, but `memory_state` deep-copies keyframes, retained images, scans, arrays, and planner state synchronously on the SLAM thread before submission. `processing_ms` is published before the checkpoint call, so the dashboard's tracking-stage number omits that pause. The constructor also calls `memory_state(...)[ 'planner' ]`, deep-copying the complete restored state just to obtain planner history.

This blocking structure is confirmed by code; its duration at maximum history size was not benchmarked. Measure snapshot-copy, queue, serialization, and fsync times separately. Avoid the constructor-wide copy, use immutable/versioned history chunks for checkpoints, and report end-to-end tracking gaps as well as the inner processing stage.

### A04 — Loop correction performs a dense solve and full scan replay

Location: `solve_map_correction`, `realtime_depth_app/src/robot_slam.py:715`.

The optimizer builds a dense edge-by-keyframe matrix, calls dense least squares, then replays the saved scans to rebuild occupancy. The process boundary protects immediate tracking, but CPU and memory traffic still grow with history, and new correction submissions are ignored while a job is pending. This is a scaling concern established by code, not a measured optimizer bottleneck in this run: the live sample had zero loop closures.

Profile at representative history sizes before choosing sparse/incremental pose-graph solving or submap replay. Track correction latency, pending-job age, and whether a newer loop observation requires a subsequent solve.

### A05 — Keyframe capacity can be consumed by rotations

Locations: keyframe insertion at `robot_slam.py:1047`, capacity gate at `robot_slam.py:1091`.

A keyframe may be inserted for roughly 0.12 rad of heading change even with little translation. The fixed 300-keyframe capacity then stops exploration. At that spacing, a fully textured 360-degree turn can consume roughly 52 keyframes; repeated scans can consume capacity without covering much floor area. Actual insertion depends on usable visual features.

The stop is an intentional capacity guard, not an overflow bug. Improve keyframe selection using information gain and redundant-view culling, preserve loop constraints when compacting, and expose a remaining-capacity estimate before movement is held.

### A06 — Localization has a narrow recovery basin and calibration-sensitive scale

Locations: `Calibration.ground`, trusted-view matching, and local ORB candidates in `FloorSlam.process`.

Translation is inferred from floor-plane intersections and compass heading. Non-floor features in the lower image, uneven terrain, pitch error, and magnetic bias can invalidate those assumptions. Local candidate radii around 0.25–0.5 m and correction rejection beyond 0.25 m limit recovery after larger drift. Saved-map recognition is broader, but ordinary local recovery is constrained.

These are algorithm limits, not measured drift failures in this audit. As a geometric sensitivity estimate, a 5 mm camera-height error against the configured 72 mm height is about 6.9% scale error before other effects. Add repeatable ground-truth-only evaluation for translation error, heading error, tracking-loss duration, and relocalization success under lighting, texture, calibration, and magnetic perturbations. Keep evaluator ground truth outside navigation inputs.

### A07 — Goal churn can masquerade as progress

Location: `jerry/progress.py::MissionProgress.update`.

Changing goal identity resets best distance/heading to infinity. A stationary synthetic pose with a new goal ID every ten seconds kept the 20-second progress guard alive through 100 seconds. Normal fixed-goal planning reduces this exposure, and independent mission budgets still expire, so this is a guard weakness rather than an unlimited-running reproduction.

Require progress across goal changes as well as within a goal: measured displacement, new reliable coverage, or confirmed arrival. Account explicitly for coordinate corrections instead of treating every new identity as motion progress.

### A08 — Completion and visit metrics need authority context

`FrontierPlanner.plan` can confirm a goal within the arrival tolerance even with `movement_enabled=False`; the probe incremented `completed_goals` in monitor mode. This can be legitimate if a human manually brought the robot there, but cumulative completed-goal counts cannot then be used alone as autonomous mission success. The planner also continues to retain a route while inactive, so EXPLORING planner text does not imply an armed robot.

Record whether arrivals were autonomous, manual, or monitor observations, and report per-mission deltas separately from restored lifetime counters.

## Live telemetry findings

Source: `audit/passive_runtime_evidence_2026_11_11.json`. Duration: 20.06 wall seconds, 400 status messages, 139 camera messages. All 400 status samples were MONITOR; zero reported motion samples.

| Metric | Median | p95 | Maximum |
|---|---:|---:|---:|
| Source-frame age at depth/control observation | 153.0 ms | 298.1 ms | 398.1 ms |
| Model inference stage | 16.9 ms | 22.4 ms | 24.5 ms |
| Preprocessing stage | 7.7 ms | 12.9 ms | 15.4 ms |
| Postprocessing stage | 0.9 ms | 1.7 ms | 3.3 ms |
| SLAM inner processing | 25.4 ms | 41.2 ms | 85.5 ms |
| SLAM result age | 73.1 ms | 232.3 ms | 373.8 ms |
| Planner result age | 374.1 ms | 725.1 ms | 870.5 ms |

Camera delivery was **6.94 Hz** and control-status publication **20.00 Hz**. There were 138 distinct depth source frames. The difference between the ~17 ms inference stage and ~153 ms source-frame age shows why model timing alone does not represent control latency. It does not establish which scheduling/transport stage caused the difference. Stage percentiles above are sampled with status messages, so repeated predictions are repeated observations, not 400 independent inference measurements.

Tracking remained ready at both endpoints. The estimated observed area stayed at 9.8 m², keyframes at 81, scan records at 1,494, and loop closures at zero. The planner retained destination #3. Restored history included one completed goal and one previously stalled goal; those are not achievements or failures measured during this passive interval. No claims about true map accuracy, collision rate, exploration coverage, or destination success follow from this stationary sample.

## Changes since the November 7 audit

- Stationary ALIGN, RESCAN, and LOOK_AROUND commands now force zero translation. Current probes returned 0 m/s for all three.
- Direct BF16 conversion now preserves `torch.bfloat16`; the depth output path converts to float before NumPy export. The old FP16-substitution finding is resolved in the inspected path.
- The reactive adapter now rejects NaN/negative-infinity readings and includes basic pivot-clearance checks. The old exact invalid-reading/pivot reproductions no longer describe the current code. This is not a comprehensive validation of that controller's swept footprint.
- The old frame-skip test failure did not recur in this full run. The pipeline shutdown failure did recur and has independent deterministic evidence.
- Motor watchdog, AURA cancellation/tool timeout/memory shutdown, stale VQA, undistortion, calibration CLI, headless cleanup, pipeline shutdown, and missing AURA manifest findings remain applicable as described above.

## Repair sequence and acceptance evidence

1. Repair B01 and B02. Verify packet validation and measured travel limits across every translating state, including state transitions and map corrections.
2. Unify dashboard and MCP motion authority so the same Stop, leases, freshness checks, and budgets govern both interfaces. Validate UI control through the full executive → supervisor → adapter path.
3. Repair B03–B07 and B11. Use deterministic cancellation, pending-queue, blocked-worker, and concurrent-writer tests that check actual late side effects and resource ownership.
4. Repair B08–B10 and B12. Verify stale-camera rejection, calibration CLI behavior, changed undistortion output, and a clean installation.
5. Optimize A01 and A02 first because they have measured costs. Establish controlled before/after planner p50/p95/max, freshness-hold time, CPU use, and equal route/clearance correctness. Profile A03/A04 at history limits before changing solver architecture.
6. Run repeatable, seeded autonomous missions and fault injection in an isolated simulation session. Measure actual travel versus estimated travel, coverage gain per metre, arrivals, collisions, tracking losses, stop latency, and end-to-end sensor age. Those motion-producing integration checks were not launched against the user's open dashboard during this audit.

## Reproduce and inspect evidence

From the repository root, the new hardware-free probes are:

```bash
.venv-jerry/bin/python audit/deep_scan_probes_2026_11_11.py
.venv-jerry/bin/python audit/depth_regression_probes_2026_11_11.py
.venv-jerry/bin/python audit/reproduce_findings.py firmware
.venv-jerry/bin/python audit/reproduce_findings.py aura
.venv-jerry/bin/python audit/reproduce_findings.py vqa
```

The older script's combined/default and `navigation` modes assert defects that have since been fixed; use the individual modes listed above and the new probes. These are audit observations, not replacement production regression tests. A successful old defect probe means it reproduced faulty behavior.

The read-only runtime collector, while a dashboard is already running in domain 86, is:

```bash
source /opt/ros/jazzy/setup.bash
ROS_DOMAIN_ID=86 .venv-jerry/bin/python audit/passive_runtime_scan.py
```

Jerry unit tests need the ROS workspace environment:

```bash
source /opt/ros/jazzy/setup.bash
source simulation/ros2_ws/install/setup.bash
.venv-jerry/bin/python -m pytest tests/jerry -q -rs
```

Run the other pytest suites from their own application directories to avoid this repository's distinct `src` packages shadowing one another. Unit-test results, syntax/config results, synthetic results, and live results are recorded separately in the neighboring evidence JSON files. The legacy AURA/firmware/VQA reproduction outcomes are summarized in `test_scan_evidence_2026_11_11.json`.
