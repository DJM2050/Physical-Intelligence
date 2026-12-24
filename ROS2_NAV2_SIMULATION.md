# BARI ROS 2 / Nav2 / Gazebo Simulation Guide

## Scope

This package connects the BARI PI API's simulation-only mission queue to the ROS 2 Nav2 `NavigateToPose` action, using the Nav2 TurtleBot simulation in Gazebo. The worker is packaged for the Gazebo TurtleBot simulation and does not publish motor commands directly. It refuses to start unless `BARI_PI_SIMULATION_ONLY=1` is present and ROS simulated time (`use_sim_time=true`) is active. These are configuration guards, not safety-rated hardware interlocks: run it in an isolated ROS domain/network with no physical robot or production Nav2 action server discoverable.

## Supported software pairing

The reference setup targets:

- **ROS 2 Lyrical Luth** (LTS; supported through May 2031).
- **Gazebo Jetty** through the `ros_gz` binary packages for Lyrical.
- **Nav2** packages for Lyrical.
- **Ubuntu 26.04** as the native Lyrical platform.

The `ros_gz` project lists Lyrical + Jetty as a binary-supported pairing. Lyrical + Harmonic is source-only in its current compatibility table. Use the documented pairing rather than mixing packages from unrelated Gazebo releases.

References:
- [ROS 2 Lyrical release](https://docs.ros.org/en/rolling/Releases/Release-Lyrical-Luth.html)
- [ros_gz compatibility matrix and packages](https://github.com/gazebosim/ros_gz)
- [Nav2 Lyrical quickstart](https://docs.nav2.org/lyrical/getting_started/quickstart/quickstart/)
- [Nav2 Gazebo setup guidance](https://docs.nav2.org/jazzy/configuration_and_development/first_time_robot_setup_guide/gazebo/)

## 1. Install the ROS and Nav2 dependencies

Install ROS 2 Lyrical Desktop and configure the official ROS apt repository using the [ROS installation guide](https://docs.ros.org/en/lyrical/Installation.html). Then run:

```bash
bash scripts/install_ros2_lyrical_jetty_deps.sh
bash scripts/build_ros2_nav2_workspace.sh
```

The dependency script installs Nav2, the Nav2 minimal TurtleBot3 simulation packages, `ros_gz` and colcon tooling. It also resolves the package dependencies.

## 2. Start the BARI API

Run the BARI PI API locally or through the existing Compose stack. The example launch defaults to the API on loopback:

```bash
export BARI_PI_API_KEY="your-local-simulation-api-key"
export BARI_PI_API_BASE_URL="http://127.0.0.1:8000"
```

The mission API requires authentication. It accepts only the `map` frame, bounded map coordinates, a short expiry and `simulation_only=true`.

## 3. Establish an isolated simulation domain and preflight

Choose a dedicated DDS domain ID for the simulation host. The ID must be isolated at the network/DDS discovery level; selecting a different integer alone does not guarantee that physical devices are unreachable. Do not bridge DDS discovery, multicast or routing between this test network and physical robot or production ROS networks.

```bash
export ROS_DOMAIN_ID=42
export BARI_PI_SIMULATION_ONLY=1
export BARI_PI_API_KEY="your-local-simulation-api-key"
export BARI_PI_API_BASE_URL="http://127.0.0.1:8000"

bash scripts/preflight_bari_pi_nav2_simulation.sh
```

The preflight verifies the API, required ROS packages and that no `NavigateToPose` action server is already visible before launching the simulation. It is a fail-closed discovery check, not proof of physical network isolation or a safety-rated interlock. Investigate and isolate any visible action server before proceeding.

## 4. Start Gazebo, Nav2 and the BARI mission worker

Only after the isolation and preflight checks pass:

```bash
bash scripts/launch_bari_nav2_simulation.sh
```

The launcher refuses to run unless `BARI_PI_SIMULATION_ONLY=1` and a dedicated numeric `ROS_DOMAIN_ID` are already set. The ROS launch description no longer sets the simulation flag implicitly; direct launches also inherit the explicit environment requirement.

The launch includes Nav2's `tb3_simulation_launch.py` and starts the BARI worker with simulated time. By default, the Gazebo and RViz interfaces are enabled. Wait for Gazebo, AMCL and Nav2 to finish starting. In RViz, set the approximate initial pose with **2D Pose Estimate**; activate Navigation through the Nav2 lifecycle startup control if it has not autostarted. Nav2's own quickstart documents this initial-pose and lifecycle readiness step.

## 5. Run repeatable scenarios

In a second terminal with the ROS workspace sourced and the same API key:

```bash
bash scripts/run_bari_nav2_scenarios.sh
```

The `smoke` scenario set submits three sequential map-frame goals:

1. Eastern inspection waypoint.
2. Northern inspection waypoint.
3. Return-to-staging waypoint.

The runner waits for the mission record to reach `succeeded`. An aborted, canceled or timed-out goal fails the scenario run. Each mission remains in the BARI API with worker identity, status and result message.

## 6. API contract

Create a simulation mission:

```bash
MISSION_ID="$(python3 -c 'import uuid; print(uuid.uuid4())')"
EXPIRES_AT="$(python3 -c 'from datetime import datetime, timedelta, timezone; print((datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat())')"

curl --fail-with-body -X POST "$BARI_PI_API_BASE_URL/v1/ros2/simulated-missions" \
  -H "X-API-Key: $BARI_PI_API_KEY" \
  -H "Content-Type: application/json" \
  -d "{
    \"mission_id\": \"$MISSION_ID\",
    \"robot_id\": \"bari-tb3-sim-01\",
    \"frame_id\": \"map\",
    \"target_x\": 0.5,
    \"target_y\": 0.0,
    \"target_yaw\": 0.0,
    \"simulation_only\": true,
    \"expires_at\": \"$EXPIRES_AT\"
  }"
```

The worker polls `GET /v1/ros2/simulated-missions?status=queued&robot_id=...`, atomically claims one mission, sends it to `NavigateToPose`, then updates the state through `POST /v1/ros2/simulated-missions/{mission_id}/status`.

Lifecycle: `queued -> claimed -> running -> succeeded | failed | canceled`. Duplicate claims, wrong-worker status changes and invalid transitions are rejected.

While the mission is `running`, the worker also posts Nav2 feedback to
`POST /v1/ros2/simulated-missions/{mission_id}/telemetry`. By default it
throttles samples to one every two seconds. The stored record includes sequence,
observation/receive timestamps, remaining distance, elapsed and estimated time,
recovery count, current map pose and tracking errors when the Nav2 version
provides those fields. The adapter tolerates absent optional feedback fields.

Retrieve the ordered samples with:

```bash
curl --fail-with-body \
  -H "X-API-Key: $BARI_PI_API_KEY" \
  "$BARI_PI_API_BASE_URL/v1/ros2/simulated-missions/$MISSION_ID/telemetry?limit=100"
```

Each mission/sequence pair is unique. Replaying an identical sample is
idempotent; reusing a sequence with different content returns HTTP 409. Only
the worker that claimed the mission can write telemetry, and new samples are
accepted only while the mission is running. Feedback persistence is
best-effort observability: a reporting failure is logged but does not alter the
Nav2 goal or imply that a safety condition has been met.

Retrieve the read-only mission summary:

```bash
curl --fail-with-body \
  -H "X-API-Key: $BARI_PI_API_KEY" \
  "$BARI_PI_API_BASE_URL/v1/ros2/simulated-missions/$MISSION_ID/summary"
```

The summary reports sample count and sequence range, observation span, initial
and latest available distance remaining, signed distance reduction, maximum
reported recoveries, latest pose, and mean/maximum absolute position and
heading tracking errors. Positive distance reduction means the reported
remaining distance decreased; a negative value means it increased between the
first and latest distance-bearing samples. Empty missions return a zero sample
count and null telemetry metrics. This is a read-only analytical projection,
not a navigation-quality guarantee or a safety threshold.

The field mapping follows the [Nav2 Lyrical `NavigateToPose` action contract](https://api.nav2.org/actions/lyrical/navigatetopose.html).

## 7. Project Nav2 feedback into the asset spatial scene

The simulation worker can optionally publish the current Nav2 pose as device-authenticated asset telemetry. This is deliberately separate from the mission-control API key:

- `BARI_PI_API_KEY` remains required for simulation mission queue, claim, status and mission telemetry operations.
- `BARI_PI_DEVICE_POSE_TOKEN` is an optional asset-scoped credential used only for `POST /v1/device-poses`.
- `BARI_PI_DEVICE_POSE_QUALITY` is an optional operator-supplied sample-quality annotation from 0 to 1; it defaults to `1.0` and is not calculated localization confidence.

Register the simulation robot as an active canonical asset first. Use `domain=robotics`, the same `site_id` used by the device credential, and an `asset_tag` that will be used as `source_id`. For the reference robot, `bari-tb3-sim-01` is a suitable asset tag. Record the returned `asset_id`:

```bash
curl --fail-with-body -X POST "$BARI_PI_API_BASE_URL/v1/assets" \
  -H "X-API-Key: $BARI_PI_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "domain": "robotics",
    "site_id": "site-lab-01",
    "asset_tag": "bari-tb3-sim-01",
    "name": "BARI TurtleBot3 simulation",
    "asset_type": "mobile_robot",
    "location": {},
    "metadata": {"simulation_only": true}
  }'
```

Issue a separate device credential for that asset using the management API key:

```bash
curl --fail-with-body -X POST "$BARI_PI_API_BASE_URL/v1/device-credentials" \
  -H "X-API-Key: $BARI_PI_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "device_id": "bari-tb3-sim-01-nav2",
    "site_id": "site-lab-01",
    "domain": "robotics",
    "source_id": "bari-tb3-sim-01",
    "asset_id": "REPLACE-WITH-REGISTERED-ASSET-UUID",
    "expires_at": "2027-01-01T00:00:00Z"
  }'
```

The UUID and expiry are placeholders; use the registered active asset and a valid future expiry. Store the returned `device_token` in the simulation host's approved secret store and export it as `BARI_PI_DEVICE_POSE_TOKEN`. Do not place it in launch files, ROS parameters, shell history, source control or mission payloads.

With the same isolated simulation environment, start the worker as usual and supply:

```bash
export BARI_PI_SIMULATION_ONLY=1
export ROS_DOMAIN_ID=42
export BARI_PI_API_BASE_URL="http://127.0.0.1:8000"
export BARI_PI_API_KEY="your-local-simulation-api-key"
export BARI_PI_DEVICE_POSE_TOKEN="read-from-approved-secret-manager"
export BARI_PI_DEVICE_POSE_QUALITY=1.0
bash scripts/launch_bari_nav2_simulation.sh
```

When a `NavigateToPose` feedback sample is received, the worker continues to write mission feedback with the admin key. Separately, it submits the reported `current_pose` with the device token. The pose adapter preserves `PoseStamped.header.frame_id` exactly, normalizes the quaternion within the accepted tolerance, and uses host UTC time because ROS simulated time is not necessarily a wall-clock timestamp. No map/odom transform is inferred. If the API is unavailable or the token is invalid, the pose report is logged as best-effort telemetry and does not change the Nav2 goal.

The spatial scene endpoint will then use the latest stored pose sample for this asset. The selected viewer frame must exactly match the Nav2 feedback frame (normally `map` in this simulation). A different frame is reported as `different_frame`; the static registration pose is only used when no device pose sample exists. The per-asset pose-history and pose-quality endpoints provide the stored observations and descriptive sample-stream statistics.

This integration reports simulation state only. It is not a calibrated localization result, does not certify pose quality, and does not issue or authorize movement. Keep the simulation network isolated and never reuse the simulation device credential for a physical robot.

## 8. Fleet analytics and historical replay

Read a bounded fleet summary across simulation missions:

```bash
curl --fail-with-body \
  -H "X-API-Key: $BARI_PI_API_KEY" \
  "$BARI_PI_API_BASE_URL/v1/ros2/fleet/summary?limit=200"
```

Optional filters are `robot_id`, `status`, `created_after` and
`created_before`. Timestamps must include a timezone offset. The maximum
mission window is 500 rows per request. Results include status counts,
distinct robots, missions with telemetry, sample totals, fleet-level tracking
error aggregates and a per-robot breakdown. This endpoint reads simulation
missions only; it does not rank or certify robot safety or performance.

Replay persisted feedback for one mission in ascending sequence order:

```bash
curl --fail-with-body \
  -H "X-API-Key: $BARI_PI_API_KEY" \
  "$BARI_PI_API_BASE_URL/v1/ros2/simulated-missions/$MISSION_ID/replay?start_sequence=1&limit=200"
```

When `has_more` is true, use `next_start_sequence` as the next
`start_sequence`. An optional `end_sequence` caps the replay range. Each
response is explicitly marked `historical_read_only` and
`read_only=true`; it contains only previously persisted Nav2 feedback
samples. Replay does not publish ROS messages, create goals, change mission
status or invoke the mission worker. It is an inspection/export interface,
not a time-stepped simulator.


## 9. Tests

The main BARI Physical Intelligence CI compiles the ROS package source and runs ROS-independent mission protocol/API-client tests. It does not install ROS, run colcon or launch Gazebo. On a Lyrical host, run:

```bash
source /opt/ros/lyrical/setup.bash
source ros2_ws/install/setup.bash
colcon test --packages-select bari_pi_nav2_bridge
colcon test-result --verbose
```

The checked-in CI does not claim to have launched Gazebo. Runtime navigation must be verified on a machine with the actual Lyrical/Jetty/Nav2 stack, GUI/display support or a configured headless simulation and a ready Nav2 lifecycle.

## 10. Operational and safety boundaries

- The worker requires an explicit environment gate: `BARI_PI_SIMULATION_ONLY=1`; the launcher and scenario runner do not silently set it.
- The worker requires `use_sim_time=true`; the included launch sets it.
- Only bounded `map`-frame goals are accepted; this is a sample simulation map, not a customer/site coordinate interface.
- The API queue has a short expiry and conditional single-worker claim.
- The worker uses Nav2's `NavigateToPose` action. It does not publish `cmd_vel` directly.
- The launcher, worker and scenario runner also require an explicit `ROS_DOMAIN_ID` in the supported range. This is namespace segmentation only; the operator must isolate DDS/network discovery and prove no physical/production action server is reachable.
- Keep this worker disconnected from physical robots, drones and production ROS domains. Do not bridge production DDS discovery into this simulation network.
- No certified safety, localization accuracy, navigation performance or physical-device integration is claimed.
