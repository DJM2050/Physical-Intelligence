# Architecture

For the full solution view, use the [solution overview](docs/SOLUTION_OVERVIEW.md), [high-level design](docs/HLD.md), [low-level design](docs/LLD.md) and [workflow catalogue](docs/WORKFLOWS.md). The [visual design system](docs/DESIGN_SYSTEM.md) governs diagrams, console graphics and motion. This page remains the concise implementation-oriented architecture index.

## Deployment topology

Hybrid deployment is the target architecture:

- **Edge/on-premises:** sensor gateways, camera/model inference runtimes, MQTT callback handlers, local buffering and protocol adapters. Local safety controls remain independent of the AI platform.
- **Private platform:** authenticated API ingress, validated events, PostgreSQL/SQLite persistence, digital-twin state projection, inspection evaluation, robot mission planning, policy decisions and audit records.
- **Cloud (optional):** model training, fleet analytics, registry and cross-site reporting using governed, minimized data.

The current runnable service is a single-process FastAPI/SQLAlchemy reference implementation. SQLite is the local default; PostgreSQL is available through the optional psycopg driver. Alembic manages versioned migrations for observations, inspections, assets, device credentials, append-only pose samples, robot missions and Nav2 telemetry. A separate `ament_python` package polls and claims the queue, dispatches Nav2 `NavigateToPose` goals, records results and posts bounded feedback. When separately provisioned, an asset-scoped device token can also publish the robot's reported pose into canonical asset history. No HA deployment, distributed event bus or cloud workload is connected.

## Implemented service slice

1. **API ingress:** FastAPI endpoints with explicitly configured shared API-key authentication.
2. **MQTT event bridge:** broker-independent topic/payload validation and HTTPS forwarding into the observation API.
3. **Edge durability:** optional local SQLite outbox stores validated events before forwarding, retries at least once and retains dead-letter metadata; single writes are idempotent and API batch ingestion is atomic.
3a. **Broker subscriber:** optional Paho MQTT 3.1.1 TLS client subscribes to the BARI topic filter, uses a persistent session and acknowledges QoS 1/2 messages only after local outbox commit; a separate flusher forwards to the authenticated API.
4. **Perception contract:** structured detector outputs are validated and mapped into domain-specific inspection findings; a model-neutral local ONNX Runtime provider and a separate experimental Ultralytics adapter can emit the shared normalized frame contract. Model training, weights provenance and domain validation remain external responsibilities; the Ultralytics path is license-gated.
5. **Contracts:** typed domain observations, action classes, robot mission requests, detector results and bounded input validation.
6. **Persistence:** canonical asset registry and hierarchy, append-only asset change events, observations and inspection findings, decision audits, simulated executions, robot mission records, ordered Nav2 telemetry, hashed device credentials and lifecycle events, plus append-only asset pose samples attributed to the credential version that authenticated each sample.
7. **Spatial projection:** optional absolute asset poses and bounded primitive geometry are validated in declared site frames. Device-authenticated pose samples are append-only; latest source, timestamp and reported quality flow into the bounded spatial-scene API and local console. The system never infers transforms between frames.
7. **Twin projection:** deterministic domain/metric/unit rules project telemetry into NORMAL, WARNING, CRITICAL or UNKNOWN states.
8. **Vision evaluation:** explicit domain/label/confidence rules produce explainable findings and recommendations for telecom, facilities and robotics.
9. **Robot planning:** deterministic A* grid navigation checks obstacles and an illustrative battery reserve; it does not issue movement commands.
10. **Scenario runner:** baseline, degraded and critical synthetic scenarios generate and persist events across three domains.
11. **ROS 2/Nav2 adapter:** simulation-only mission worker, bounded API mission queue, atomic claim, Nav2 `NavigateToPose` action client, persisted result lifecycle and throttled feedback telemetry.
12. **Mission analytics:** read-only per-mission summary over ordered feedback samples, with distance reduction, recovery count and absolute tracking-error aggregates.
13. **Fleet analytics and replay:** filtered fleet/per-robot aggregates and paginated historical feedback replay; replay has no ROS publisher or mission mutation path.
14. **Validation:** API/unit tests, ROS-independent mission and telemetry adapter tests, database migrations, Compose validation and CLI simulations; full Gazebo runtime validation is a local acceptance step.
15. **Observation analytics:** bounded historical-window query with per-source robust baselines, explicit quality controls, interpretable deviation scores and read-only findings.
16. **Time-series history:** quality-filtered UTC bucket aggregates over persisted observations; a bounded read-only export supports external analysis and historical twin views.
17. **Twin history replay:** reconstructs deterministic rules-based twin projections from stored observations in chronological observation-time order; the replay is read-only and bounded.
18. **Observability:** authenticated Prometheus exposition of bounded simulation-only aggregate gauges and an importable Grafana fleet dashboard; a private scrape proxy must inject the API key without exposing it to browsers.
19. **Asset twin snapshot:** one read-only endpoint combines the canonical asset record, bounded per-metric descriptive telemetry, rules-based risk, source-time freshness and linked inspection count/latest risk; canonical asset UUIDs are preserved through twin projections.
20. **Operator console:** same-origin static browser interface for paginated asset inventory, twin snapshots, anomaly review, lifecycle history, spatial pose/geometry, same-frame trajectory, pose-quality inspection and recent linked observations. The API key is held in page memory only; assets are bundled locally; the shell uses a restrictive CSP. The console is read-only and includes a restrained animated reference flow with reduced-motion support.
21. **Offline vision evaluation:** bounded, versioned detector-output manifest and deterministic one-to-one IoU matching; per-class precision/recall/F1/101-point AP plus micro/macro summaries. This scores supplied labeled splits only and does not run inference or claim model generalization.
22. **Robust asset anomaly analysis:** separate prior baseline and current lookback windows per metric/unit; median/MAD with IQR and zero-variance fallback, explicit insufficient-baseline state, bounded samples and anomaly candidates. Statistical screening only; no trained prediction, diagnosis or physical action.

## Design references and visual grammar

The expanded [solution overview](docs/SOLUTION_OVERVIEW.md), [HLD](docs/HLD.md), [LLD](docs/LLD.md) and [workflow catalogue](docs/WORKFLOWS.md) provide the design views. Use the [visual design system](docs/DESIGN_SYSTEM.md) for color, diagram grammar, motion and accessibility. The architecture illustration is available at [docs/assets/physical-intelligence-platform.svg](docs/assets/physical-intelligence-platform.svg).

## Logical flow

Observation or detector result -> schema and bounds validation -> persistence -> twin/perception evaluation -> deterministic policy -> human review/approval where applicable -> simulation record -> audit review.

## Domain separation

Robotics, telecom and facilities use shared contracts but separate rules:

- Robotics: simulated battery telemetry, restricted-zone/person detection, obstacle findings and A* grid routing.
- Telecom: cabinet temperature telemetry, corrosion/cable damage/missing hardware/antenna alignment findings.
- Facilities/data centers: rack inlet temperature telemetry, hot spot/smoke/water leak/blocked vent/door state findings.

Thresholds and confidence rules are illustrative sample policy. They must be calibrated and approved for actual asset classes, camera placement, lighting, sensor units and operating environments. Unknown metrics or unclassified detections produce UNKNOWN rather than an assumed safe state.

## Device and execution boundaries

The MQTT adapter does not connect to a broker or authenticate publishers. The operator must configure TLS/mTLS, per-device identity, topic ACLs, QoS/reconnect policy and network segmentation before live telemetry is trusted.

The A* planner remains a two-dimensional four-neighbour feasibility simulation. A separate ROS 2 Lyrical/Nav2 adapter uses the Nav2 `NavigateToPose` action in the Nav2 TurtleBot Gazebo launch profile. The package has protocol/API tests; the current hosted CI does not launch Gazebo or prove runtime navigation. The A* planner does not model localization error, kinematics, braking distance, acceleration, sensor latency, 3D geometry or physical battery behavior. Isaac Sim is not integrated.

The service does not expose physical actuator, drone, RAN, facility controller or vendor-control endpoints. The Nav2 worker is an action client and can submit goals to any discoverable `NavigateToPose` server in its ROS domain; the simulation environment flag and simulated-time requirement are configuration guards, not hardware interlocks. Run it in an isolated ROS domain/network where no physical robot or production Nav2 server is present. No external write is authorized by an AI model.

## ROS 2 deployment boundary

The ROS 2 worker is an external optional package and does not add ROS dependencies to the FastAPI service. It emits a throttled sample from Nav2 feedback (pose, distance, elapsed/estimated time, recoveries and tracking errors) to an authenticated, worker-bound API endpoint; telemetry is best-effort observability data, not a control or safety signal. A separate read-only summary endpoint derives mission analytics from persisted samples and never feeds values back to the Nav2 worker. Fleet summaries aggregate bounded simulation mission sets by robot and status. Historical replay returns stored samples in sequence order using pagination; it cannot dispatch goals, publish ROS messages or change mission state. It uses the standard Nav2 action endpoint; therefore the operator must isolate the ROS domain and ensure only the Gazebo simulation action server is available. Hosted CI verifies source syntax, the package manifest and the pure mission/API contract tests; it does not prove a Gazebo runtime navigation result.

## Non-goals of this increment

This implementation is not a full 3D digital twin, physics engine, deployed computer-vision model, live MQTT broker service, OPC UA gateway, enterprise IAM integration, tamper-proof ledger, safety-certified control system or production OT deployment. Those require separate designs and acceptance evidence.
