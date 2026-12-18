# PROJECT JERRY — repairs and repeated audit

This follows [the original deep scan](DEEP_SCAN_REPORT_2026-11-11.md) of checkout `af960cc5443010469a1355862a13803b19465653`. Changes are in the working tree; the original findings and baseline evidence are preserved.

## Result

**749 tests pass, zero fail, and one is skipped** in the application suites. The skip is the CPU-only CUDA-rejection test on a CUDA-capable machine. The original pipeline shutdown failure is resolved. New tests cover cancellation during routing and speech synthesis, late database writes, queue shutdown, bounded tool workers, short recovery travel, concurrent checkpoints, calibration checking, undistortion, stale live VQA, map-cache invalidation, firmware parsing, and GUI mission controls.

The actual offscreen Qt dashboard also passed a real Gazebo control check: disarmed startup → executive mission admission → authorized motion → cancellation → no restart after Stop. The default dashboard now uses the same executive/supervisor path as MCP.

**This is not an all-clear for autonomous exploration.** Shared-machine live runs at 90 and 150 wall seconds did not confirm a frontier arrival. Both stopped correctly; their localization and route errors were within the existing lab thresholds while measured, but camera/depth freshness holds and later tracking loss prevented useful completion. The isolated follow-up and independent fault checks are recorded in the live evidence files described below. These failures have not been hidden by changing freshness thresholds, arrival tolerance, localization thresholds, or motion limits.

## Defect disposition

| Original ID | Change | Verification / limits |
|---|---|---|
| B01 | Complete UDP packets and numeric PWM values are validated before changing state. Only valid movement/Stop commands refresh the movement deadline; PWM traffic cannot keep an old motion alive. Invalid traffic still reaches the watchdog. | Real firmware compiled against inert Arduino/UDP stubs; malformed, trailing, out-of-range and speed-only packet cases pass. Firmware has not been flashed or tested on physical hardware. |
| B02 | `MeasuredTravel` counts recovery translation and retains its anchor across short phase changes, rejects repeated acquisition stamps, and breaks continuity on coordinate revisions/untrusted poses. | The same synthetic 0.39 m trajectory now reports 0.37 m for EXPLORE and GAIN_CLEARANCE; previously recovery reported zero. Remaining estimator lag/deadband is explicit. |
| B03 | A request cancellation scope now reaches routing, tool dispatch, response generation, synthesis/playback and turn completion. Cancelled requests stop before subsequent stages and do not queue new speech. | Routing-block and synthesis-block regressions pass; cancellation also reaches child tool scopes and queued memory work. An already executing opaque model call is not forcibly interrupted. |
| B04 | Tool workers are bounded to four; child scopes have deadlines, expired results are discarded, SQLite writes and commits are guarded, and uncertain side effects are explicitly reported as UNKNOWN. | Late store writes are rejected and cancelled transactions roll back. **Arbitrary non-cooperative third-party handlers can still execute after timeout**; Python threads are not falsely reported as killed. Their external side effects require an equivalent commit guard or process isolation. This is a deliberate remaining boundary, not a claim that every possible callback is cancellable. |
| B05 | Removed the incompatible priority-queue sentinel; pending jobs are cancelled/resolved, submissions cannot race shutdown, and a still-stopping worker retains ownership. | Existing scheduler ordering tests and new pending-queue shutdown test pass. Running jobs use cancellation scopes and guarded store operations. |
| B06 | Pipeline shutdown waits for owned workers by default. An explicit bounded timeout raises and retains ownership instead of claiming success. Inference results completed after cancellation are discarded. | Full original failing test passes; deterministic blocked-inference test verifies timeout, ownership and cleanup. Hard interruption of an opaque native thread still requires a process boundary. |
| B07 | Headless pipeline cleanup is in `finally`. | Forced inference error returns its error code and calls Stop. |
| B08 | Live VQA rejects nonfinite, future-invalid and over-age frame timestamps, using a configurable live-frame age limit. Explicit frozen images remain available. | New stale-live / allowed-frozen test and full VQA suite pass. |
| B09 | Enabling undistortion constructs remap tables; source-size changes rebuild them with scaled intrinsics, and depth uses matching remap geometry. | Synthetic distorted-frame and depth-alignment tests pass. |
| B10 | Imported the calibration profile loader and honored the advertised skip input. | Calibration check exercises the loader and skip path without a camera/model. |
| B11 | Each checkpoint writer owns a unique temporary archive and publishes by atomic replacement. Domain/world defaults separate independent map stores. | Synchronized concurrent writers publish a complete readable archive with no collision or temporary-file residue. Default-domain filenames remain compatible with existing maps. |
| B12 | Added core and optional desktop dependency manifests and updated installation instructions. Optional missing camera dependencies produce a typed camera error instead of crashing the text CLI. | Core manifest installed in a fresh venv with system site packages disabled; `pip check` and an offline text greeting pass. The full desktop/model stack was tested in the existing project environment, not freshly downloaded into that venv. |

Protocol scope for B01: the existing single-letter PC/firmware protocol remains compatible. Sender authentication and replay-resistant network sessions would require a coordinated firmware/driver migration; they are not provided by this packet-validation repair.

## Integration and algorithm changes

- **Shared GUI authority:** `simulation/run_robot.sh` opens the integrated SLAM dashboard in domain 87, disarmed. Start submits a 120-active-second / 300-wall-second / 10 m executive mission. Stop dispatches supervisor revocation and executive cancellation independently of admission/model callbacks. Admission has a deadline and late replies cannot restart a stopped GUI request. The old domain-86 controller remains explicitly available with `--legacy`; it does not acquire integrated authority.
- **Fresh detector health:** exploration readiness now requires a healthy recent detector result while detection is enabled. Historical successful frames no longer keep readiness true forever after detector failure. Depth/range freshness requirements remain enforced.
- **Truthful task motion:** RUNNING task messages incorporate matching fresh supervisor motion state instead of always leaving `motion_enabled` false by default. Supervisor status remains the authoritative source when assessing current authority.
- **Fast no-frontier decision:** a map with no candidates and no need for a corner escape no longer triggers a full Dijkstra traversal. Existing corner-recovery and committed-route behavior remain covered by their tests.
- **Cached clearance:** path following reuses inflation/distance-transform results while cell contents and resolution are identical. Cell-content comparison invalidates the cache even if a grid array is changed in place without a loop-correction revision.
- **Progress and arrivals:** changing a goal ID only establishes a baseline; it no longer proves progress. Monitor observations do not increment autonomous arrivals, and a new navigation mission cannot treat a restored lifetime completion count as an arrival achieved by that mission.
- **Checkpoint visibility:** startup copies only the planner history it needs, and checkpoint-copy time is now recorded. Full history copying/compression and scan replay still have scaling costs.
- **Capacity visibility:** SLAM snapshots expose remaining keyframe capacity. The conservative capacity stop remains in force.

### Repeated synthetic measurements

The same probe inputs used in the original audit now yield:

| Case | Original median | Repeated median |
|---|---:|---:|
| No-frontier planning, 80 × 80 | 119.4 ms | 1.07 ms |
| No-frontier planning, 160 × 160 | 462.0 ms | 1.93 ms |
| No-frontier planning, 240 × 240 | 1,069.7 ms | **5.21 ms** |
| Repeated path follower on unchanged 240 × 240 grid | 2.57 ms | **0.234 ms** |

The 240 × 240 no-frontier scenario is about 205× faster in these runs; cached following is about 11× faster. These are synthetic shared-machine measurements, not a guaranteed end-to-end robot speedup or a matched-hardware performance certification.

## Tests and evidence

| Suite | Pass | Skip |
|---|---:|---:|
| Jerry control + firmware stub compilation | 49 | 0 |
| Depth / SLAM / dashboard | 191 | 1 |
| AURA | 409 | 0 |
| Live VQA | 89 | 0 |
| ESP32 camera receiver | 4 | 0 |
| Adapter watchdog | 2 | 0 |
| Isolated MuJoCo physics | 5 | 0 |
| Total | **749** | **1** |

All listed suites have zero failures. Results and full logs are in [postfix_2026_11_11](postfix_2026_11_11/):

- `results.json`: suite results and source/config parsing checks.
- `algorithm_probes.json`: travel accounting, checkpoint concurrency, progress/arrival probes and synthetic timing.
- `depth_probes.json`: cleanup, precision, stationary-turn and undistortion rechecks.
- `dashboard-integration.json`: actual Qt/Gazebo mission-control result.
- `dashboard-runtime.log`: its separate runtime log; that test uses domain 91 and leaves the user's dashboard separate.
- `clean_core_smoke.log`: clean-venv offline greeting and dependency check.
- `live-validation.json`: consolidated live reports, including failed attempts and independent safety-check results.
- `isolated-live.log` / `isolation.json`: isolated follow-up and confirmation that the temporarily paused idle legacy simulator was resumed.

The audit runner initially omitted ROS setup for the depth/watchdog suites; those invocations failed to import `rclpy`. The runner was corrected and the complete suites were rerun successfully. No import failure or skip-only run was counted as a passing suite. The new tests also exposed an accidental planner-default change during implementation; that change was corrected before the complete passing run. The original failed audit evidence remains separate from the post-fix evidence.

The live-validation harness now records usefulness failures before continuing independent stop/expiry/freeze checks. It retains the original success thresholds and returns a failed overall result if usefulness criteria fail. It does not convert a failed exploration run into a pass merely because Stop works.

## Remaining limits and follow-up work

1. **Longer autonomous exploration is not yet a passed acceptance gate.** Freshness holds, sparse floor texture and visual relocalization can prevent arrival. The observed live failures require further camera/scheduling and localization work. Do not infer general autonomous capability from the unit-test count or one authorized-motion test.
2. **Opaque callbacks/native calls are cooperative cancellation boundaries.** Guarded application commits and later stages are revoked; arbitrary external side effects inside non-cooperative handlers cannot safely be undone by killing a Python thread. Such handlers must implement cancellation/commit guards or run behind an explicit process boundary. Timeout reports acknowledge uncertainty.
3. **Loop optimization remains dense and replays saved scans.** It runs in a separate process, but worst-history solve/replay latency has not been established. A sparse/incremental redesign needs route and correction validation; it was not substituted without evidence.
4. **Keyframe/scan/map capacities remain finite.** Redundant-view culling must preserve graph constraints before that limit can be raised or removed. The capacity guard remains a stop condition.
5. **Localization is still the supported flat-floor camera/compass prototype.** Floor assumptions, camera height/calibration and magnetic disturbances limit its accuracy and recovery basin. Physical closed-loop operation and authenticated motor transport remain separate work.

## Repeat

From the project root:

```bash
.venv-jerry/bin/python audit/run_postfix_audit.py
.venv-jerry/bin/python audit/deep_scan_probes_2026_11_11.py audit/postfix_2026_11_11/algorithm_probes.json
source /opt/ros/jazzy/setup.bash
source simulation/ros2_ws/install/setup.bash
.venv-jerry/bin/python audit/depth_regression_probes_2026_11_11.py audit/postfix_2026_11_11/depth_probes.json
ROS_DOMAIN_ID=91 GZ_PARTITION=jerry_dashboard_audit_91 .venv-jerry/bin/python audit/check_integrated_dashboard.py
```

Use an otherwise unused ROS domain/partition for motion-producing validation. Existing checkpoints in a reused domain affect initial map coverage; they must be accounted for when comparing autonomous trials. The original `audit/reproduce_findings.py` intentionally asserts historical faulty behavior and is not the post-fix regression runner.
