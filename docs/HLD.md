# High-Level Design (HLD)

## 1. Purpose and scope

This HLD describes the BARI Physical Intelligence reference platform: domain-aware physical telemetry, canonical asset identity, deterministic intelligence, spatial pose history, governed simulation workflows and operator evidence.

The current runnable service is a single-process FastAPI application with SQLAlchemy persistence. SQLite supports local development; PostgreSQL is an optional deployment backend. Optional edge adapters and the ROS 2/Nav2 worker run as separate processes. This document does not describe an already-deployed high-availability or distributed event platform.

## 2. Context and actors

- **Asset owner / site operator:** defines asset identity, source mapping and operating context.
- **Edge gateway:** reads approved telemetry and forwards observations through a bounded contract.
- **Vision runtime:** emits model-neutral detection results for evaluation; inference provider and evaluator are separate concerns.
- **Robot simulation worker:** claims bounded simulation missions and reports Nav2 feedback.
- **Operator / reviewer:** inspects state and evidence, and remains accountable for consequential decisions.
- **Platform administrator:** provisions credentials, configuration and persistence.

## 3. Logical architecture

```mermaid
flowchart TB
  subgraph FIELD["Physical / laboratory domain"]
    SENSOR["Sensors & equipment"]
    CAMERA["Cameras / detector runtime"]
    BROKER["MQTT broker"]
    OPC["OPC UA server"]
    GAZEBO["Gazebo + Nav2"]
  end

  subgraph EDGE["Edge integration zone"]
    MQTT["Paho subscriber / topic validator"]
    UA["Read-only OPC UA collector"]
    OUTBOX["SQLite durable outbox"]
    VISION["ONNX / model-neutral inference"]
    WORKER["ROS 2 mission worker"]
  end

  subgraph CORE["Private BARI PI service"]
    API["FastAPI · authenticated contracts"]
    ID["Asset & device identity"]
    DATA["SQLAlchemy + Alembic"]
    TWIN["Twin & anomaly review"]
    EVAL["Vision finding evaluator"]
    POLICY["Policy & audit"]
    SPATIAL["Pose history & spatial scene"]
    MISSION["Simulation mission queue"]
  end

  subgraph OPS["Operations & evidence"]
    CONSOLE["Read-only operator console"]
    METRICS["Prometheus / Grafana"]
    HUMAN["Human review"]
  end

  SENSOR --> OPC
  SENSOR --> BROKER
  BROKER --> MQTT --> OUTBOX --> API
  OPC --> UA --> OUTBOX
  CAMERA --> VISION --> API
  WORKER <--> API
  GAZEBO <--> WORKER
  API --> ID
  API --> DATA
  DATA --> TWIN
  DATA --> EVAL
  DATA --> POLICY
  DATA --> SPATIAL
  DATA --> MISSION
  CONSOLE --> API
  METRICS --> API
  TWIN --> HUMAN
  EVAL --> HUMAN
  POLICY --> HUMAN
  SPATIAL --> HUMAN
  classDef field fill:#17344a,stroke:#55b9d4,color:#e8f7fc
  classDef edge fill:#193b50,stroke:#4d9fbc,color:#eefaff
  classDef core fill:#282b50,stroke:#9586e8,color:#f5f2ff
  classDef ops fill:#164339,stroke:#4bb58e,color:#eafff6
  class SENSOR,CAMERA,BROKER,OPC,GAZEBO field
  class MQTT,UA,OUTBOX,VISION,WORKER edge
  class API,ID,DATA,TWIN,EVAL,POLICY,SPATIAL,MISSION core
  class CONSOLE,METRICS,HUMAN ops
```

The diagram represents logical flows. It does not imply that every optional integration is connected to a live site.

## 4. Deployment topology

| Zone | Deployable elements | Network posture | Trust assumptions |
|---|---|---|---|
| Site / lab | Sensors, MQTT broker, OPC UA server, cameras, Gazebo/Nav2 | Site-defined segmentation and allowlists | Upstream identity and calibration must be verified independently |
| Edge host | MQTT/OPC UA adapters, local SQLite outbox, optional inference runtime | Outbound HTTPS to API; protocol access restricted to allowlists | Host hardening, secrets, TLS/mTLS and disk protection are operator responsibilities |
| Private application | FastAPI, database, migrations, console assets | Private network; Compose template publishes API on loopback | API key / asset-scoped device token; no enterprise SSO/RBAC yet |
| Observability | Prometheus scrape path, Grafana dashboards | Private scrape route; API key injected by protected proxy | Avoid public exposure and high-cardinality identifying labels |
| Robotics simulation | ROS 2 worker, Nav2 action server, Gazebo | Isolated ROS domain and lab network | Simulation flags are configuration gates, not safety interlocks |

### Local reference deployment

```mermaid
flowchart TB
  OP["Trusted workstation"] -->|"127.0.0.1:8000"| API["BARI PI API container"]
  API --> DB["PostgreSQL 16 container"]
  API --> MIG["Alembic migrations"]
  API -.-> CON["Bundled same-origin console"]
  PROXY["Private Prometheus scrape proxy"] -->|"API key added server-side"| API
  GRAF["Grafana"] --> PROXY
  subgraph NET["Private Docker network"]
    API
    DB
    MIG
  end
```

## 5. Main architectural components

| Component | Responsibility | Key interface / data |
|---|---|---|
| API ingress | Authentication, validation, bounded request handling | /v1/*, /health, /metrics |
| Asset registry | Canonical site-scoped identity, parent/child hierarchy and lifecycle | assets, asset lifecycle events |
| Observation pipeline | Store scalar telemetry and support replay/analytics | /v1/observations, observations |
| Device identity | Per-asset machine identity, expiry, revoke and rotate | device_credentials, credential events |
| Pose pipeline | Append authenticated pose samples and expose frame-aware views | /v1/device-poses, asset_pose_samples |
| Digital twin | Deterministic rule-based state and descriptive history | twin state/history and per-asset snapshot |
| Vision evaluation | Validate detector outputs and persist explainable findings | inspection evaluation and history |
| Robot simulation | Queue, claim, dispatch and report simulation mission progress | /v1/ros2/simulated-missions/* |
| Edge integration | Validate protocol payloads, buffer and forward | MQTT/OPC UA adapters and SQLite outbox |
| Operator console | Read-only inventory, health, anomalies, spatial scene and pose trail | Same-origin GET requests |
| Observability | Aggregate service and mission/pose metrics | authenticated Prometheus exposition, Grafana |

## 6. Data architecture

The relational model is centered on canonical assets and append-only evidence:

- **Assets:** site/domain/tag identity, descriptive fields, optional hierarchy, bounded location and metadata.
- **Observations:** normalized scalar readings, source timestamps, quality and optional canonical asset link.
- **Asset change events:** application-level lifecycle history.
- **Device credentials / events:** token hash, scope, expiry/revocation and lifecycle evidence; raw tokens are disclosed only at issuance/rotation.
- **Asset pose samples:** append-only spatial pose, frame, source/receipt timestamps, quality and credential-version attribution.
- **Inspection runs:** model-neutral detector result evaluation and findings.
- **ROS 2 mission records / Nav2 telemetry:** simulation goal lifecycle and ordered feedback.
- **Decision audit / simulated execution:** evaluated policy decision and simulation-only execution evidence.

Alembic migrations are the schema change authority. ORM models and database migrations must be updated together.

## 7. Security and trust boundaries

1. **External payload boundary:** validate type, size, domain, time, source and asset links before accepting data.
2. **Edge durability boundary:** local outbox is an at-least-once forwarding mechanism, not a tamper-proof queue; restrict its directory and retention.
3. **API management boundary:** shared API key protects administrative/read paths. It is not per-user RBAC.
4. **Device boundary:** device token binds scalar/pose writes to one active canonical asset. It does not authenticate the physical truth of a sensor reading.
5. **ROS boundary:** simulation worker can reach a standard Nav2 action server in its ROS domain. Network/domain isolation and absence of physical action servers are mandatory.
6. **Human authority boundary:** evaluation and dashboard findings are advisory; the software does not authorize consequential physical actions.

## 8. Availability and operational design

Current controls include container health checks, database health dependency, non-root API container, read-only root filesystem, dropped Linux capabilities, bounded inputs, database migrations, durable edge buffering and CI test suites.

Not yet implemented as a production service: HA API replicas, distributed locks/event bus, automated outbox scheduler, SLO/SLA, managed secrets integration, disaster recovery automation, backup/restore acceptance, active-active database, rate limiting and site-level RBAC.

## 9. Observability

- /health is an unauthenticated readiness check.
- /metrics is authenticated and returns aggregate metrics.
- Grafana dashboard covers mission/fleet telemetry and global pose aggregates.
- Per-asset pose-quality and mission summaries are descriptive APIs, not safety alarms.
- Metric labels deliberately avoid asset/device/frame identifiers to limit cardinality and exposure.

## 10. Key design decisions

| Decision | Rationale | Trade-off |
|---|---|---|
| Canonical asset UUID | Stable identity across protocol and domain payloads | Requires asset provisioning and mapping discipline |
| Separate scalar and pose contracts | Different temporal/spatial semantics | More interfaces to operate |
| Separate admin and device credentials | Least-privilege device writes | Requires provisioning and rotation operations |
| Append-only pose history | Traceable source evidence and replay | Retention and growth policy required |
| Explicit frame matching | Prevents accidental coordinate mixing | No cross-frame scene transform yet |
| Deterministic rules alongside ML outputs | Explainability and testability | Thresholds need site calibration |
| Simulation-only Nav2 workflow | Enables controlled engineering validation | Does not prove physical readiness |

## 11. Architecture decision register

- **ADR-001 — Canonical asset identity:** linked telemetry and inspection evidence references the canonical asset UUID.
- **ADR-002 — Device-scoped ingestion:** edge devices use one-asset device tokens; administrative routes retain management credentials.
- **ADR-003 — Explicit spatial frames:** store and compare frame IDs; never infer transforms from asset hierarchy.
- **ADR-004 — Observation-only pose stream:** Nav2 feedback is persisted as telemetry; it does not become a control command.
- **ADR-005 — Simulation-first robotics:** hosted workflows validate software/protocol only; Gazebo runtime remains a separate acceptance gate.

## 12. HLD exit criteria

The HLD is reviewable when owners agree on target sites, deployment zones, network paths, identity authority, data retention, RPO/RTO, privacy obligations, operations ownership and acceptance evidence. These decisions are not all settled by the current reference implementation.
