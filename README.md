# Physical Intelligence Platform

<p align="center">
  <strong>PHYSICAL AI · AUTONOMOUS SYSTEMS · INTELLIGENT INFRASTRUCTURE</strong><br>
  <sub>An independent engineering platform by BARI Technologies</sub>
</p>

<p align="center">
  <img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white">
  <img alt="API 0.23.0" src="https://img.shields.io/badge/API-0.23.0-0D9488?style=flat-square">
  <img alt="Simulation first" src="https://img.shields.io/badge/Approach-simulation--first-6D65C8?style=flat-square">
  <img alt="Read-only operations console" src="https://img.shields.io/badge/Console-read--only-2563EB?style=flat-square">
</p>

<p align="center">
  <img src="docs/assets/physical-intelligence-platform.svg" alt="BARI Physical Intelligence architecture: edge and perception, intelligence core, digital twin, and governed operations" width="100%">
</p>

<p align="center">
  <a href="docs/SOLUTION_OVERVIEW.md">Solution overview</a> ·
  <a href="docs/HLD.md">HLD</a> ·
  <a href="docs/LLD.md">LLD</a> ·
  <a href="docs/WORKFLOWS.md">Workflows</a> ·
  <a href="ACCEPTANCE_MATRIX.md">Acceptance matrix</a>
</p>

**Canonical repository:** this standalone project is the engineering home for BARI Physical Intelligence. The broader BARI portfolio retains its original migration reference; see [MIGRATION.md](MIGRATION.md).

BARI PI connects robotics and autonomous systems, telecom infrastructure, and data-center/industrial facilities through shared perception contracts, event intelligence, canonical asset identity, digital-twin state, governed workflows and operational evidence.

> **Platform promise:** turn physical-world signals into trusted asset context, explainable operational insight and reviewable workflows — without confusing simulation, prediction or telemetry with permission to control physical systems.

## Platform at a glance

| Sense | Understand | Coordinate | Prove |
|---|---|---|---|
| MQTT · OPC UA · ONNX · Nav2 | Asset twin · rules · anomalies · vision findings | Human review · simulation workflows | History · replay · audit · metrics |

**Current delivery model:** simulation-first reference implementation with optional edge adapters. Live site integration, ROS/Gazebo runtime acceptance, calibrated models and production safety authorization remain separate gates.

## Implementation status

| Capability | Status |
|---|---|
| Shared typed observation contracts and synthetic telemetry | Implemented |
| FastAPI service with API-key-protected management routes and asset-scoped device-token ingestion | Implemented |
| SQLAlchemy persistence: SQLite local / PostgreSQL option | Implemented |
| Alembic versioned migrations: observations, inspections, robot, ROS 2 missions, Nav2 telemetry, asset registry, device credentials and credential lifecycle audit | Implemented |
| Cross-domain digital-twin telemetry projection | Implemented (rules-based sample thresholds) |
| Persisted baseline/degraded/critical cross-domain scenarios | Implemented |
| A* grid-world robot navigation with obstacle and battery checks | Implemented (simulation only) |
| Persistent simulated robot mission history | Implemented |
| Scoped device identity and machine telemetry authentication | Implemented (one-time token issuance, hashed-at-rest credentials, expiry/revocation/rotation, append-only lifecycle history, exact asset/domain/site/source scope, scalar and pose telemetry; no certificate binding or site RBAC) |
| Canonical asset registry with site-scoped tags and parent-child hierarchy | Implemented (soft retirement, append-only lifecycle history and asset-scoped scalar/pose telemetry; site-level RBAC remains outstanding) |
| Asset-level digital-twin health snapshot | Implemented (bounded telemetry statistics, canonical asset identity, rules-based risk, source-time freshness and linked inspection summary) |
| Site spatial scene and 3D pose contract | Implemented (validated site-frame XYZ/quaternion poses, frame-aware placement classification, bounded read-only API and local isometric canvas viewer; no inferred transforms or mesh renderer) |
| Local asset intelligence console | Implemented (read-only, paginated inventory, asset health/anomalies, children/history/recent telemetry, animated signal-to-evidence architecture flow, frame-aware isometric spatial scene and same-frame pose trail, per-asset pose quality/history inspector, reduced-motion support, CSP and in-memory API key handling) |
| Domain-aware vision detection-result evaluation and inspection history | Implemented (rules evaluator + model-neutral local ONNX Runtime provider; domain-trained weights and validation remain pending) |
| Model-neutral local ONNX inference | Implemented (ONNX Runtime optional extra; model/data licenses and domain-specific validation remain required) |
| Offline detector evaluation and release-quality gates | Implemented (confidence-ranked one-to-one IoU matching, per-class precision/recall/F1/AP, macro/micro metrics, model hash provenance and bounded versioned CLI; configurable global/class thresholds fail closed with exit code 3; real labeled split acceptance pending) |
| Experimental Ultralytics inference | Optional only (AGPL/Enterprise licensing review required before proprietary/commercial use) |
| MQTT topic/payload validation and authenticated HTTPS API forwarding | Implemented |
| TLS Paho MQTT edge subscriber and persistent session | Implemented (optional runtime; shared API-key or asset-scoped device-token forwarding; exact domain/source subscription and asset ID required in device mode; broker acceptance pending) |
| Idempotent single-event and atomic batch observation ingestion | Implemented (exact-content replay and conflict detection) |
| Durable edge outbox | Implemented (SQLite persistence, capped queue, bounded exponential retry, dead-letter recovery and aggregate queue metrics; no built-in scheduler) |
| ROS 2/Nav2 mission queue, worker and Gazebo TurtleBot launch profile | Implemented (optional separate asset-scoped device token projects frame-preserving feedback poses into the canonical robot asset and spatial scene; ROS/Gazebo runtime validation pending) |
| Repeatable Nav2 waypoint scenario runner and worker status lifecycle | Implemented (protocol/API tests) |
| Persisted Nav2 feedback telemetry with ordered, idempotent samples | Implemented (API and adapter tests; Gazebo runtime pending) |
| Non-root container and hardened local Compose template | Included |
| Unit tests, API integration tests, secure OPC UA loopback integration, asset twin/console tests, migration checks, package-wheel verification and CI | Included |
| ROS 2 Lyrical / Nav2 / Gazebo Jetty simulation runtime | Package and launch profile present; not yet runtime-verified |
| NVIDIA Isaac Sim | Planned; not connected |
| Live broker connection | Optional Paho subscriber implemented; site broker runtime validation pending |
| Read-only OPC UA edge collector | Implemented (optional `asyncua` extra, explicit read allowlist, Basic256Sha256 SignAndEncrypt, pinned server certificate, explicit application URI, durable outbox and systemd runner; administrative API-key or asset-scoped device-token forwarding; fake-client tests plus signed/encrypted loopback server integration; live site acceptance pending) |
| Production device identity and OPC UA subscriptions | Not connected (site PKI, server ACLs, URI-based node mapping and site approval still required) |
| Physical robotics, drones and real facility integrations | Not connected |
| Production OT deployment, certification and tamper-proof audit | Not claimed |

## Quick start

Requires Python 3.11+.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[api,dev]"
export BARI_PI_API_KEY="replace-with-a-secret"
export BARI_PI_DATABASE_URL="sqlite:///./bari-pi.db"
bari-pi-api
```

For the recommended model-neutral ONNX path, install `python -m pip install -e ".[vision-onnx]"`, provide a trusted local `.onnx` model and follow [VISION_ONNX.md](VISION_ONNX.md). No model weights are packaged or downloaded automatically; each model and dataset still needs a license and provenance review. The separate experimental YOLO adapter is documented in [VISION_INFERENCE.md](VISION_INFERENCE.md) and is not cleared for proprietary/commercial use until its AGPL/Enterprise licensing position is approved. Domain-specific defect recognition requires custom weights and validation data.

The service binds to `127.0.0.1:8000` by default. OpenAPI documentation is available at `http://127.0.0.1:8000/docs`. The local asset intelligence console is available at `http://127.0.0.1:8000/console`; it is read-only and uses the same `X-API-Key` authentication for all data requests. All `/v1` routes require the `X-API-Key` header; `/health` is an unauthenticated readiness check.

For the optional read-only OPC UA collector, install `python -m pip install -e ".[api,edge-opcua]"`, provision the client key/certificate and trusted server certificate through the site PKI process, and configure an explicit node allowlist. Follow [OPC_UA_EDGE_RUNBOOK.md](OPC_UA_EDGE_RUNBOOK.md). The adapter has no write, method-call or address-space browse path; a live server, its ACLs and site authorization still require external acceptance.

For PostgreSQL, install `python -m pip install -e ".[api,postgres,dev]"` and configure `BARI_PI_DATABASE_URL` with a `postgresql+psycopg://` URL. Supply credentials through a secret manager or protected environment; do not commit secrets.

For the local containerized hybrid reference stack, copy `.env.example` to `.env`, replace all placeholders, then run:

```bash
docker compose config --quiet
docker compose up --build -d
docker compose ps
```

The Compose template keeps PostgreSQL on a private Docker network, publishes the API only on host loopback, runs the API as a non-root user, drops Linux capabilities and applies Alembic migrations before API startup. See [DEPLOYMENT_RUNBOOK.md](DEPLOYMENT_RUNBOOK.md).

Run tests and the deterministic demos:

```bash
python -m unittest discover -s tests -v
bari-pi
```

## API surface

| Endpoint | Purpose |
|---|---|
| `POST /v1/assets` | Register a canonical site-scoped asset with domain, type, hierarchy, location and bounded metadata |
| `GET /v1/assets` | Filter and page canonical assets by domain, site, type, status and parent |
| `GET /v1/assets/{asset_id}` | Retrieve a canonical asset record |
| `GET /v1/assets/{asset_id}/children` | List direct child assets |
| `GET /v1/assets/{asset_id}/history` | Retrieve append-only asset lifecycle events |
| `GET /v1/assets/{asset_id}/observations` | Retrieve bounded, metric-filterable observation history for an asset, including retired assets |
| `GET /v1/assets/{asset_id}/digital-twin` | Consolidated asset snapshot: metric statistics, rules-based risk, source-time freshness and linked inspection summary; read-only and bounded |
| `GET /v1/sites/{site_id}/spatial-scene` | Bounded site inventory using the latest persisted device pose when available, otherwise the registration pose; frame-aware and read-only |
| `POST /v1/device-poses` | Append device-authenticated, canonical asset pose telemetry with source timestamp, coordinate frame, normalized quaternion and credential-version attribution |
| `GET /v1/assets/{asset_id}/pose-history` | Read bounded chronological pose history with optional frame and time-window filters; no frame transforms |
| `GET /v1/assets/{asset_id}/pose-quality` | Summarize bounded sampling intervals, same-frame movement speed, quaternion angular rate, quality coverage and frame transitions; descriptive only |
| `GET /v1/assets/{asset_id}/anomalies` | Robust per-metric median/MAD or IQR deviation screening against a prior historical baseline; bounded, read-only and fail-closed when baseline is insufficient |
| `GET /console` | Local read-only asset intelligence web console; API key is entered by operator and retained only in page memory |
| `PATCH /v1/assets/{asset_id}` | Update descriptive fields and same-site hierarchy; identity fields are immutable |
| `POST /v1/assets/{asset_id}/retire` | Soft-retire an asset while preserving history; active children must be retired first |
| `POST /v1/observations` | Validate and persist a domain observation with optional canonical `asset_id`; exact-content retries are idempotent (HTTP 200), changed-content event ID reuse conflicts (HTTP 409) |
| `POST /v1/observations/batch` | Atomically ingest 1–250 unique observations with exact-content idempotency and optional asset links |
| `GET /v1/observations` | Filter observations by domain/source |
| `GET /v1/twin/state` | Project recent stored observations into domain-aware risk states |
| `GET /v1/twin/history` | Replay historical rules-based digital-twin states in observation-time order over a bounded date range |
| `GET /v1/analytics/anomalies` | Identify explainable deviations from per-asset historical baselines using robust statistics; read-only and bounded |
| `GET /v1/analytics/timeseries` | Return quality-filtered UTC time buckets with count, minimum, maximum, mean and latest value; read-only and bounded |
| `POST /v1/simulations/scenarios/{scenario_name}` | Run and persist baseline, degraded or critical events across three domains |
| `POST /v1/simulations/robot-navigation` | Plan and persist an A* grid route with battery reserve checks |
| `GET /v1/simulations/robot-missions` | Retrieve simulated robot mission history |
| `POST /v1/ros2/simulated-missions` | Queue a bounded, expiring `simulation_only=true` map-frame Nav2 goal |
| `GET /v1/ros2/simulated-missions` | List queued and historical ROS 2 simulation mission states |
| `GET /v1/ros2/simulated-missions/{mission_id}` | Retrieve a ROS 2 mission and result state |
| `POST /v1/ros2/simulated-missions/{mission_id}/claim` | Atomically claim a queued mission for one worker |
| `POST /v1/ros2/simulated-missions/{mission_id}/status` | Persist worker state transitions and result message |
| `POST /v1/ros2/simulated-missions/{mission_id}/telemetry` | Append authenticated, sequence-keyed Nav2 progress feedback while the mission is running |
| `GET /v1/ros2/simulated-missions/{mission_id}/telemetry` | Retrieve ordered navigation progress samples |
| `GET /v1/ros2/simulated-missions/{mission_id}/summary` | Summarize mission progress, telemetry coverage, recovery count and tracking-error trends |
| `GET /v1/ros2/fleet/summary` | Filtered fleet-wide and per-robot mission/telemetry aggregates (simulation missions only) |
| `GET /v1/ros2/simulated-missions/{mission_id}/replay` | Paginated historical feedback replay; read-only and never dispatched to Nav2 |
| `GET /metrics` | Authenticated Prometheus exposition for bounded observation, inspection and simulation-fleet aggregates; no operational entity labels |
| `POST /v1/inspections/evaluate` | Validate detector metadata, optionally link a canonical asset, and evaluate domain-specific findings |
| `GET /v1/inspections` | Retrieve stored inspection evaluations |
| `POST /v1/actions/evaluate` | Evaluate a policy decision and persist audit evidence |
| `POST /v1/simulations/actions` | Write an allowed simulation result only |
| `GET /v1/audit` | Read decision audit records |
| `GET /v1/simulations/executions` | Read simulated execution records |

## Time-series analytics and explainable anomaly review

The authenticated `GET /v1/analytics/anomalies` endpoint compares a recent evaluation window with a non-overlapping historical baseline for each domain/source/metric/unit series. It uses the median and median absolute deviation (MAD), with an interquartile-range fallback when needed. Quality filtering, minimum baseline samples, sensitivity threshold and response limit are configurable within bounded ranges. Zero-dispersion baselines produce an explicit review finding without inventing a normalized score. The query is capped at 20,000 recently ingested observations, and the response reports truncation. The companion `GET /v1/analytics/timeseries` endpoint aggregates observations into UTC buckets over a maximum 31-day range, with a 20,000-row query cap and 5,000-point response cap. Buckets include sample count, min/max/mean and latest value; the end of each range is exclusive.

These are statistical review signals, not calibrated alarms, diagnoses, predictive-maintenance decisions or safety functions. Results should be interpreted with operating context and reviewed by a qualified domain owner. No action or mission is created by this endpoint.

Historical twin state is available from `GET /v1/twin/history`. It re-evaluates each stored observation using the same deterministic domain rules and returns the sequence in observation-time order. Queries require timezone-aware boundaries, are limited to 31 days and at most 500 returned states, and report truncation. This is a historical projection, not a persisted state-event ledger or a calibrated operational alarm history.

See [ANALYTICS.md](ANALYTICS.md) for query examples, statistics, bounds and interpretation guidance.

## Pose telemetry quality review

The authenticated `GET /v1/assets/{asset_id}/pose-quality` endpoint summarizes a bounded source-time window of persisted device poses. It reports sample coverage, frame distribution and transitions, positive sampling intervals, same-frame translational speed, quaternion angular-rate estimates, quality coverage and optional speed-threshold counts. It does not calculate metrics across frame changes or non-positive time intervals. The query is capped at 5,000 rows per request.

These results are descriptive consistency checks, not localization accuracy, drift estimates, calibrated anomaly alarms, collision risk or safety evidence. They depend on the device's declared frame, source timestamps, sensor calibration and trustworthiness. A high speed or angular rate is not automatically a fault; operating context and a validated motion model are required.

## Site spatial scene and coordinate-frame contract

Assets may include an optional `location.spatial_pose` object with a declared `frame_id`, metric XYZ position and XYZW quaternion, plus an optional bounded `location.spatial_geometry` primitive (box, cylinder or sphere). Devices can append timestamped poses through `POST /v1/device-poses`; `GET /v1/assets/{asset_id}/pose-history` provides chronological history. The spatial scene uses the latest persisted device pose if present, falling back to the registration pose only when no telemetry pose exists. Quaternions must be unit length within a small rounding tolerance and are normalized on read. Coordinates are bounded and must be finite. The authenticated `GET /v1/sites/{site_id}/spatial-scene?frame_id=...` endpoint returns a bounded page of assets classified as `placed`, `unplaced`, `different_frame` or `invalid`.

The endpoint only returns coordinates when the pose frame exactly matches the requested frame. It does not calculate parent-relative transforms, convert between map/odom/world frames, or interpret arbitrary location metadata. Parent-child asset hierarchy is organizational metadata, not a transform tree. Scene placement counts apply to the returned page; `total` describes the full filtered site inventory. The console draws a local isometric projection of matching-frame asset poses and optional box/cylinder/sphere primitive geometry. Each asset row identifies pose source, latest source timestamp and reported sample quality; the inspector shows bounded pose-history, a same-frame XY trajectory plot and descriptive quality metrics. The viewer does not load meshes, provide a full 3D renderer, calculate transforms or act as a robotics localization service.

## Asset anomaly analysis

Compare recent per-asset telemetry with an immediately preceding baseline using robust median/MAD scoring and IQR fallback:

```bash
curl -H 'X-API-Key: $BARI_PI_API_KEY' 'http://127.0.0.1:8000/v1/assets/<asset-id>/anomalies?lookback_hours=24&baseline_hours=168&minimum_baseline_samples=10&threshold=3.5&min_quality=0.5'
```

Insufficient baselines remain unevaluated. Statistical deviations are investigation candidates, not trained predictive-maintenance predictions or safety alarms. See [ANOMALY_DETECTION.md](ANOMALY_DETECTION.md).

## Vision model evaluation

Run reproducible detector-output scoring with optional class-aware release-quality gates:

```bash
bari-pi-eval-vision --input examples/vision-evaluation/telecom-mini.json --iou-threshold 0.50 --minimum-confidence 0.40 --gate-config examples/vision-evaluation/telecom-mini.gate.json --output /tmp/vision-report.json
```

The offline evaluator reports per-class precision, recall, F1 and 101-point AP at one IoU threshold, plus micro and macro summaries. Its optional gate evaluates explicit minimum global and per-class thresholds, embeds gate results in the report, and returns exit code 3 after writing the report when a threshold fails. It never deploys or promotes a model. It consumes detector outputs only; it does not run inference or certify model generalization. See [VISION_EVALUATION.md](VISION_EVALUATION.md) for the strict manifest schema and site dataset protocol. The included manifest and thresholds are synthetic CI fixtures.

## Observability
The `/metrics` endpoint also exposes fixed-cardinality pose telemetry aggregates: persisted pose sample count, number of assets with pose samples and mean reported pose quality. It deliberately does not expose asset, device, source or coordinate-frame identifiers as labels. See [observability guide](observability/README.md#device-pose-telemetry-aggregates).


Prometheus-compatible metrics are available at `GET /metrics` with the same `X-API-Key` authentication as the API. The endpoint reports canonical asset totals by domain/lifecycle status, persisted observation totals by domain, inspection evaluation totals by domain/risk, simulation-only mission totals by fixed status, persisted Nav2 telemetry sample count, maximum recoveries and aggregate tracking-error statistics. It intentionally omits asset/source, frame, robot, worker and mission identifiers; domain, risk and status labels are fixed enumerations. Metrics are read-only snapshots of persisted data; they are not control signals or safety telemetry.

For deployment, configure the Prometheus scrape path or a trusted scrape proxy to send the required `X-API-Key` header from a protected secret store. Do not expose the endpoint publicly or weaken API authentication to accommodate a scraper.

A Grafana dashboard is provided at [observability/grafana/dashboards/bari-pi-simulation-fleet.json](observability/grafana/dashboards/bari-pi-simulation-fleet.json). Import it and select the Prometheus datasource. The [observability guide](observability/README.md) documents the private scrape-proxy pattern, dashboard panels and metric interpretation limits.


## Architecture

For the design-level views, see the [HLD](docs/HLD.md), [LLD](docs/LLD.md), [solution overview](docs/SOLUTION_OVERVIEW.md) and [end-to-end workflows](docs/WORKFLOWS.md). The repository's [visual design system](docs/DESIGN_SYSTEM.md) defines diagram grammar, color semantics and accessible console motion.

```mermaid
flowchart TD
  A[Robotics / Telecom / Facilities] --> B[Edge event and perception adapters]
  B --> C[Validated API contracts]
  C --> D[(PostgreSQL / SQLite)]
  D --> E[Digital-twin state and inspection findings]
  E --> F[Policy and approval boundary]
  F -->|Allowed| G[Simulation-only planner / executor]
  F -->|Denied or uncertain| H[Review and audit]
  G --> H
  B -. MQTT topic/payload contract .-> C
```

## Current engineering modules

- `src/bari_pi/core.py`: typed observations, action classes, deterministic policy and simulation executor.
- `src/bari_pi/api.py`: authenticated FastAPI service, inspection, scenario and robot mission endpoints.
- `src/bari_pi/db.py` and `migrations/`: persisted assets, append-only asset lifecycle events, optional observation/inspection asset links, observations, audits, simulated executions, robot missions and inspection results.
- `src/bari_pi/digital_twin.py` and `scenarios.py`: rules-based telemetry projection and repeatable domain scenarios.
- `GET /v1/assets/{asset_id}/digital-twin`: consolidates the active/retired asset record, bounded per-metric descriptive statistics, deterministic projection risk, source-time freshness and latest linked inspection risk; it never emits an action.
- `src/bari_pi/robotics_sim.py`: A* grid navigation with collision-free path search and estimated battery reserve.
- `src/bari_pi/vision.py`: vendor-neutral detector-result validation and domain-specific severity mapping.
- `src/bari_pi/vision_eval.py` and `vision_eval_cli.py`: offline evaluator for versioned detector exports, deterministic one-to-one IoU matching, per-class metrics and JSON reports; it never runs inference.
- `src/bari_pi/onnx_inference.py`: model-neutral ONNX Runtime provider with a normalized detector-output contract, full SHA-256 pinning and local-image-only inference.
- `src/bari_pi/vision_inference.py`: isolated experimental local Ultralytics YOLO adapter; commercial/proprietary use requires legal license approval.
- `src/bari_pi/mqtt_gateway.py`: MQTT callback contract validation, bounded local duplicate suppression and authenticated HTTPS forwarding.
- `src/bari_pi/spatial.py`: bounded site-frame pose and box/cylinder/sphere primitive validation; no inferred transforms.
- `src/bari_pi/outbox.py`: durable SQLite event buffering, capped row count, retry/backoff, dead-letter review and fixed-cardinality Prometheus gauges.
- `src/bari_pi/edge_mqtt.py` and `edge_mqtt_runner.py`: optional TLS Paho subscriber with persistent session, QoS 1/2 manual ACK after durable enqueue, reconnect resubscription and a separate supervised outbox flusher.
- `src/bari_pi/edge_opcua.py` and `edge_opcua_runner.py`: optional certificate-authenticated, SignAndEncrypt OPC UA read-only collector with explicit NodeId allowlist, Good-status/source-timestamp/range validation, optional canonical asset links and durable outbox forwarding.
- `ros2_ws/src/bari_pi_nav2_bridge/`: separate `ament_python` package with the simulation-only Nav2 worker, authenticated API client, mission contract, feedback-to-telemetry adapter and waypoint scenarios.
- `ros2_ws/src/bari_pi_nav2_bridge/bari_pi_nav2_bridge/telemetry.py`: ROS-independent conversion of Nav2 pose, time, distance, recovery and tracking feedback.
- `src/bari_pi/api.py` and `db.py`: device-authenticated pose ingestion, exact credential-version attribution, chronological pose history, frame-aware scene projection and descriptive pose-quality analytics.
- `migrations/versions/0004_ros2_missions.py` and `0005_nav2_telemetry.py`: persistent mission queue, worker lifecycle and per-mission telemetry history.

See [MQTT_EDGE_CONTRACT.md](MQTT_EDGE_CONTRACT.md) for the topic schema, [EDGE_MQTT_RUNBOOK.md](EDGE_MQTT_RUNBOOK.md) for the TLS broker service and callback/ack semantics, [EDGE_OUTBOX_RUNBOOK.md](EDGE_OUTBOX_RUNBOOK.md) for the durable edge queue lifecycle, [OPC_UA_EDGE_RUNBOOK.md](OPC_UA_EDGE_RUNBOOK.md) for the secure read-only OPC UA collector, and [ROS2_NAV2_SIMULATION.md](ROS2_NAV2_SIMULATION.md) for the Nav2/Gazebo setup.

## Design, security and safety boundaries

- Sensor observations, MQTT messages and detector results are untrusted input.
- MQTT source messages are validated against topic domain/source, a versioned schema and a bounded payload size. The adapter does not authenticate the MQTT publisher; live use requires broker TLS/mTLS, per-device identity, ACLs and a tested QoS/reconnect policy.
- The optional edge outbox persists locally with bounded retries and a dead-letter state. It is at-least-once transport; API idempotency protects duplicate event delivery. Queue retention, disk quotas, encryption and flush scheduling remain host/operator responsibilities.
- The core inspection API evaluates structured detector metadata (label, confidence and normalized bounding box). The model-neutral ONNX provider and experimental local YOLO provider can load local images and emit the same contract; the Ultralytics path is license-gated for proprietary/commercial use. Neither provider verifies model publisher signatures or training provenance, and no images are uploaded by the inference adapters.
- Vision rules and digital-twin thresholds are illustrative. They require calibration against representative sites, cameras, asset classes and operating conditions.
- The A* planner remains a grid-world feasibility simulation. A separate ROS 2 worker package now submits bounded map-frame goals to Nav2 `NavigateToPose` through the Gazebo TurtleBot simulation launch profile. The worker has not yet been runtime-verified against a running Gazebo environment.
- Consequential simulation requests fail closed unless a supplied approval matches the exact action and target and has not expired. The current API does not authenticate the named approver or verify signed approval evidence.
- API-key authentication is a shared prototype secret, not enterprise identity, per-user RBAC or device identity.
- Database audit rows are application-level records, not tamper-proof or immutable evidence.
- The ROS 2 worker's `BARI_PI_SIMULATION_ONLY=1` and `use_sim_time=true` checks are configuration guards, not safety-rated physical interlocks. Isolate its ROS domain/network and never make a physical robot or production Nav2 action server discoverable. Nav2 progress samples are simulation telemetry only; feedback persistence is best-effort and never acts as a safety signal or control input.
- No BARI API route directly controls physical devices. Emergency stops, safety PLCs, certified motion controllers and hardware interlocks remain independent.
- Simulation outputs and model detections are not proof of safe condition or operational readiness.
- Use synthetic/reference data only. Do not submit customer, employee, site-security or production telemetry to this lab.

## ROS 2 / Nav2 workspace

The standalone repository includes the `ros2_ws/` package and its simulation operations scripts under `scripts/`. Build the workspace with `bash scripts/build_ros2_nav2_workspace.sh`, run the read-only preflight with `bash scripts/preflight_bari_pi_nav2_simulation.sh`, and use `bash scripts/launch_bari_nav2_simulation.sh` only in an isolated ROS 2 simulation environment. These scripts require explicit simulation configuration and a dedicated ROS domain; they are not hardware safety interlocks. See [ROS2_NAV2_SIMULATION.md](ROS2_NAV2_SIMULATION.md).

## Engineering design library

The design pack is organized by audience and level of detail:

| Document | Focus |
|---|---|
| [Solution overview](docs/SOLUTION_OVERVIEW.md) | Product proposition, domain solutions, value chain and adoption path |
| [High-level design (HLD)](docs/HLD.md) | Logical architecture, deployment topology, trust zones, data architecture and decisions |
| [Low-level design (LLD)](docs/LLD.md) | Source map, API contracts, identity, pose pipeline, state lifecycle and failure handling |
| [Workflow catalogue](docs/WORKFLOWS.md) | Edge ingestion, OPC UA, vision, Nav2, credential rotation, operator review and CI/deployment |
| [Visual design system](docs/DESIGN_SYSTEM.md) | Brand tokens, diagrams, motion, accessibility and console component grammar |

See the [design library index](docs/README.md) for navigation and diagram conventions.

## Documentation

- [Engineering design library: solution overview, HLD, LLD, workflows and visual design](docs/README.md)
- [Canonical asset registry](ASSET_REGISTRY.md)
- [Acceptance matrix and remaining verification gates](ACCEPTANCE_MATRIX.md)

- [Operator console security and usage](OPERATOR_CONSOLE.md)
- [Architecture](ARCHITECTURE.md)
- [Recommended ONNX vision provider](VISION_ONNX.md)
- [Experimental Ultralytics vision adapter and licensing gate](VISION_INFERENCE.md)
- [Security and governance](SECURITY_AND_GOVERNANCE.md)
- [Safety case](SAFETY_CASE.md)
- [Deployment runbook](DEPLOYMENT_RUNBOOK.md)
- [MQTT edge contract](MQTT_EDGE_CONTRACT.md)
- [Read-only OPC UA edge collector](OPC_UA_EDGE_RUNBOOK.md)
- [Offline vision model evaluation](VISION_EVALUATION.md)
- [Robust asset telemetry anomaly analysis](ANOMALY_DETECTION.md)
- [ROS 2 / Nav2 / Gazebo simulation guide](ROS2_NAV2_SIMULATION.md)
- [Roadmap](ROADMAP.md)


## Device identity and authenticated telemetry

Administrators can review credential metadata using `GET /v1/device-credentials`, filtered by device, site, asset or active/expired/revoked status; the response never exposes tokens or token hashes. The administrative API can issue a device credential bound to one active canonical asset. The raw token is returned once; only its SHA-256 digest is persisted. Devices submit telemetry to `POST /v1/device-observations` using `X-Device-Token`. The token is limited to its registered asset, domain and source tag. Administrators can atomically rotate an active credential with `POST /v1/device-credentials/{credential_id}/rotate`, revoking the old token and issuing a same-scope replacement disclosed once. They can also revoke a credential with `POST /v1/device-credentials/{credential_id}/revoke`. Lifecycle evidence is available through `GET /v1/device-credentials/{credential_id}/history`. See [DEVICE_IDENTITY.md](DEVICE_IDENTITY.md) for issuance, provisioning, ingestion and revocation examples.

This is a scoped bearer-token mechanism for controlled lab/edge use, not enterprise IAM, mutual TLS, certificate lifecycle management, per-site RBAC or a substitute for network controls. Deliver tokens through an approved secret channel; never place them in source control, dashboard JSON, URLs or logs.
