# Safety Case and Operational Boundaries

## Top-level safety claim

The current BARI PI service has no physical actuator or vendor-control interface. The core API's action executor writes simulation records only. A separate ROS 2 worker can submit bounded goals to Nav2's `NavigateToPose` action for the Gazebo TurtleBot simulation. Inspection outputs and robot paths are not safety authorizations.

## Safety invariants

1. Missing, malformed, stale or out-of-range observations are rejected.
2. A recommendation or detector finding is not an executable command.
3. Consequential simulated actions fail closed unless a supplied approval matches the exact action and target and has not expired.
4. Denied actions produce an audit decision and no execution side effect.
5. Robot paths are planning candidates only; they are not motor commands or movement authorizations.
6. Vision findings are advisory detector outputs; false negatives, false positives, occlusion and domain shift remain possible.
7. Unknown metrics or unclassified detections never produce a presumed safe state.
8. Software policy is not a substitute for certified safety controls.

## Prototype limitations

- The current API approval envelope contains caller-supplied approver data. It does not authenticate the named person or verify signed approval evidence, so it must not authorize any physical action.
- The MQTT adapter validates topic and payload consistency but does not authenticate the publisher. Live telemetry requires broker authentication, TLS/mTLS, device identity, topic ACLs and network segmentation.
- The core vision evaluator consumes detector metadata; an optional local Ultralytics adapter can execute inference when explicitly installed with locally provisioned weights. That adapter is experimental and license-gated for BARI commercial use. Model confidence may be uncalibrated, and sample severity thresholds are not approved operating limits.
- The grid-world robot planner uses four-direction movement and synthetic per-cell battery drain. It does not model kinematics, localization uncertainty, dynamics, collision envelopes, sensor latency, braking distance or physical battery behavior.
- The ROS 2 worker requires an explicit `BARI_PI_SIMULATION_ONLY=1`, `ROS_DOMAIN_ID` and `use_sim_time=true`. These are configuration guards, not hardware safety interlocks. The preflight checks whether a Nav2 action is already discoverable before launch but cannot prove network isolation. Because it uses the standard Nav2 action, it could address any compatible action server discoverable in its ROS domain. Keep that domain and network isolated from physical robots and production navigation systems.
- The digital-twin projector uses illustrative sample thresholds rather than calibrated site alarms.

## Analytics and decision separation

Historical twin replay re-applies illustrative threshold rules to persisted observations; it is not an immutable event-sourced state ledger and does not prove that a state was safe at the time. Historical anomaly findings are advisory evidence for human review. They do not alter the twin projection, change mission lifecycle, generate maintenance orders or authorize robot/facility actions. Missing history, insufficient baseline, low-quality samples and zero-dispersion series are explicitly surfaced or excluded. Statistical deviation must not be interpreted as a confirmed fault or safe operating state.

## Hazard controls required before physical pilots

| Hazard | Required control before physical pilot |
|---|---|
| Unintended motion | Independent safety-rated stop, bounded speed/force, protected zones and validated controller |
| Incorrect maintenance action | Work-order validation, lockout/tagout and qualified human approval |
| Sensor spoofing | Device identity, plausibility checks, redundant sensing and anomaly detection |
| Vision false negative | Independent safety sensors, conservative operating envelope and human review |
| Network loss | Local safe state, watchdogs and deterministic fallback |
| Model error | Non-AI safety envelope, domain validation, monitoring and rollback |
| Unauthorized command | Mutual authentication, least privilege, replay protection and signed commands |

The Nav2 worker submits goals to a standard `NavigateToPose` action server. The simulation-only environment and ROS simulated-time checks do not cryptographically or physically prove the endpoint is Gazebo. ROS domain isolation and absence of physical/production action servers are mandatory deployment conditions.

## Release gate

No physical actuator, drone, robot or infrastructure-control adapter may be enabled until a domain-specific hazard analysis, safety requirements, independent verification, operational procedures, hardware interlocks, cyber-physical threat assessment and customer/site authorization have been reviewed and approved.

## Pose telemetry and spatial scene boundary

The optional ROS 2/Nav2 pose projection is an observation path only. It uses an asset-scoped device token to append the worker-reported `current_pose` to the canonical asset pose history. It does not publish velocity commands, alter a Nav2 goal, approve movement or provide an emergency-stop path.

The adapter preserves the reported frame identifier and does not infer transforms between `map`, `odom`, `base_link` or other coordinate frames. The spatial scene excludes mismatched-frame poses from a requested frame. The reported quality value is an operator-supplied annotation, not a calibrated localization confidence.

Pose history, quality summaries, Prometheus aggregates and the local spatial viewer are not safety functions. They do not establish localization accuracy, map registration, obstacle clearance, collision risk or a safe operating envelope. Physical motion requires independent, validated safety-rated hardware/software controls and formal site acceptance.
