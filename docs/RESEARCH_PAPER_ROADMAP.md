# Research paper roadmap for PROJECT JERRY

Prepared 17 December 2026. Journal policies and fees should be checked again before submission.

## 1. Paper definition

**Working title:** *Freshness-Aware Motion Gating for Low-Cost Indoor Robot Obstacle Avoidance*

**Research question:** Can an indoor robot continue making useful progress while reliably stopping when camera or depth information becomes too old to support its next movement?

The paper should make one focused contribution: a motion gate that considers sensor age, observed clearance, commanded speed, and measured stopping delay. The rest of JERRY is the test platform.

The active Gazebo controller already stops on stale data, uses **simulated metric depth** for motion, and runs at up to **0.03 m/s** ([controller](../realtime_depth_app/src/robot_avoidance.py), [simulation guide](../simulation/README.md)). Depth Anything V2 supplies relative depth; its output cannot directly establish obstacle distance in metres ([Depth Anything V2 paper](https://arxiv.org/abs/2406.09414)). Keep these roles distinct throughout the paper.

A possible claim, **only if supported by the experiments**, is: across specified indoor layouts and camera faults, the proposed gate reduces collisions or unsafe clearance events while preserving a measured amount of forward progress compared with fixed-threshold controllers. Do not claim that the entire robot is unconditionally safe.

## 2. Research phases

| Phase | Estimate | Work | Completion check |
| --- | --- | --- | --- |
| A. Literature and protocol | 1–2 weeks | Read closely related obstacle avoidance, sensor failure, and runtime monitoring papers. Write hypotheses, baselines, scenarios, metrics, and analysis rules before testing. | Dated, version-controlled protocol and related-work table. |
| B. Measurement infrastructure | 2 weeks | Log sensor timestamps, controller decisions, commanded and actual motion, Gazebo contacts, ground-truth clearance, and fault onset. Add repeatable world, start, and seed selection. | Each trial can be rerun and produces one machine-readable record. |
| C. Baselines | 1 week | Implement a simple reactive clearance controller and freeze the current JERRY policy as a separate baseline. | All methods receive the same sensor stream and obey the same speed limits. |
| D. Proposed gate | 2 weeks | Implement the age, clearance, and stopping-delay rule. Measure stopping delay first; choose parameters using pilot runs only. | Unit checks and a small set of live Gazebo trials pass. |
| E. Pilot experiments | 1–2 weeks | Test a few layouts and faults; fix instrumentation and select safe test speeds. Freeze code and parameters afterward. | Pilot results show that the comparison is meaningful and measurable. |
| F. Main experiments | 2–3 weeks | Run the fixed trial matrix. Record every run, including failures. | Complete dataset, plots, logs, and reproducible scripts. |
| G. Physical validation, if ready | 1–2 weeks | Repeat limited low-speed trials on the ESP32 robot in a controlled area. | Report measured stop time, clearance, and failures separately from simulation. |
| H. Manuscript and submission | 3–4 weeks | Draft, review, reproduce every figure, select one journal, and submit. | A reviewer can trace every result to a trial record. |

**Estimated effort:** about 13–18 weeks of part-time work. Physical validation strengthens the paper, but its scope depends on the readiness of the actual hardware and sensors.

## 3. Technical contribution

At each control step, the proposed **permissible-speed gate** should ask whether measured free distance exceeds the distance the robot could travel during sensor delay, processing delay, command expiry, and braking, plus a fixed margin. If it does not, the gate reduces forward speed or commands zero.

Measure delays on the actual system. Retain the existing watchdog and operator Stop path beneath the new gate. Test several feasible speeds: at the current 0.03 m/s, a short camera delay may cause very little travel, leaving little room for the new rule to improve outcomes. A pilot should determine whether a modest, controlled speed increase is needed to expose the safety-versus-progress trade-off. Do not train a new model unless the experiments show it is necessary for the research question.

## 4. Experimental design

### Methods

1. Simple fixed-clearance reactive controller.
2. Current JERRY controller with its existing freshness thresholds.
3. JERRY controller plus the proposed motion gate.

### Environments

- Open room with isolated obstacles.
- Narrow passage.
- Cluttered room with turns.
- Featureless wall or visually difficult scene.

### Sensor conditions

- Normal operation.
- Delayed camera or depth frames.
- Intermittent frame drops.
- Frozen image or depth stream.

Start with five paired seeds per combination for a pilot. For the final comparison, aim for ten paired seeds: four layouts × four conditions × three methods × ten seeds = **480 trials**. Automate the runs and shorten trial duration where appropriate. If the full matrix is too costly, reduce it **before** inspecting final results and record the change in the protocol.

Use the same world, starting position, seed, and fault schedule for each method in a paired comparison. Gazebo pose and contacts may be used by the **evaluator**, but must never enter the controller.

### Outcomes

**Primary:** collision rate, minimum robot-to-obstacle clearance, distance or displacement within a fixed time, and time from fault onset to actual zero actuator output.

**Secondary:** fraction of time moving versus stopped, unnecessary stops, controller latency and compute use, and failure cause (front obstacle, unseen side during a turn, stale perception, or simulator artifact).

Report trial-level results and uncertainty intervals. Always report progress beside safety: a robot that never moves can avoid collisions while failing the practical task. Zero observed collisions does not prove zero collision risk.

## 5. Low-resource claim and limitations

Measure three kinds of cost:

- **Hardware:** camera, host computer, robot components, and any ultrasonic sensor used in physical trials.
- **Compute:** model size, CPU/GPU use, inference latency, memory, and energy if measurable.
- **Research:** no training, number and duration of trials, and whether experiments run locally.

The current simulator supplies idealized metric depth from a Gazebo depth camera. Simulation-only evidence can support a low-compute evaluation claim; it cannot establish that a single inexpensive RGB camera provides reliable metric obstacle avoidance. Physical trials with the actual sensing configuration would support a stronger low-cost robotics claim.

The [November 2026 validation report](JERRY_VALIDATION_2026-11-07.md) describes an earlier navigation and sensor profile. Treat it as historical development evidence, not experimental results for the active controller.

## 6. Manuscript and reproducibility package

Suggested manuscript sections:

1. Introduction: problem, practical setting, and exact contributions.
2. Related work: low-cost visual avoidance, sensor failures, and runtime monitoring.
3. System and assumptions: sensors, robot, controller, timing, and limits.
4. Proposed motion gate: rule, parameters, and failure handling.
5. Experimental protocol: baselines, worlds, faults, metrics, and seeds.
6. Results: safety and progress together, ablations, and failure cases.
7. Discussion: where the gate helps, where it fails, and simulation-to-hardware limits.
8. Conclusion.

Release the frozen code revision, world files, configuration, trial seeds, raw CSV/JSON records, analysis scripts, and a short reproduction guide. Include photos or a video if physical trials are completed. [Robotica's author guidance](https://www.cambridge.org/core/journals/robotica/information/author-instructions/preparing-your-materials) encourages a data availability statement.

## 7. Journal shortlist

The following scope and fee information was checked against publisher pages in December 2026. Recheck it when submitting, especially in 2027.

| Journal | Fit | Publication cost consideration |
| --- | --- | --- |
| [Robotica](https://www.cambridge.org/core/journals/robotica/information/author-instructions), Cambridge University Press | First target if the study has rigorous simulation and credible physical trials. Covers realistic robotics applications, perception, and control. | Hybrid journal. Its [fee page](https://www.cambridge.org/core/journals/robotica/information/author-instructions/fees-and-pricing) says Gold OA charges do not apply to articles published without Gold OA; check other applicable charges before submission. |
| [IEEE Robotics and Automation Letters](https://www.ieee-ras.org/publications/ra-l/ra-l-information-for-authors/) | Ambitious target if the gate is clearly novel and experiments are exceptionally strong. | Six pages included; up to two extra pages incur charges. Open access is optional and has a separate APC. |
| [Robotics](https://www.mdpi.com/journal/Robotics/about), MDPI | Applied systems and evaluation paper, especially with a clear hardware demonstration. | Fully open access; the [APC page](https://www.mdpi.com/journal/robotics/apc) lists CHF 1,800 after acceptance. |
| [Sensors](https://www.mdpi.com/journal/sensors/about), MDPI | Best if the main contribution becomes sensor quality, timing, or sensor-failure detection rather than robot control. | Fully open access; the [APC page](https://www.mdpi.com/journal/Sensors/apc) lists CHF 2,600 after acceptance. |

Choose **one journal at a time** and tailor the manuscript to its scope and instructions. A strong comparative study with physical results makes Robotica the most suitable first target. A primarily applied systems study may fit Robotics if publication funding is available. RA-L is worth considering when the contribution is both concise and notably stronger than existing approaches.

## 8. First-week deliverables

1. One-page statement of the question, claim, and scope.
2. Table of 15–25 closest papers, with each paper's method, sensors, evaluation, and gap.
3. Frozen experimental protocol with hypotheses, metrics, seeds, and analysis rules.
4. Logging specification for one complete trial record.

Implement the evaluator before modifying the controller. This makes it possible to measure whether the new gate genuinely improves JERRY and gives the eventual paper a credible foundation.
