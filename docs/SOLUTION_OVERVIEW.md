# Solution overview

## The proposition

**Physical Intelligence turns fragmented physical-world signals into a governed operational picture.**

Facilities equipment, telecom infrastructure and robotic systems emit different signals, use different protocols and operate under different risk constraints. BARI Physical Intelligence provides a shared engineering platform to connect those signals to canonical assets, interpret their state, expose explainable findings and retain evidence for human-led decisions.

It is not a single AI model or a robot controller. It is the data, intelligence, orchestration and governance layer that helps physical-system owners see what is happening, understand why it matters and coordinate the next approved step.

## The operating model

```mermaid
flowchart LR
  A["Physical environment<br/>Robotics · Telecom · Facilities"] --> B["Sense & connect<br/>Sensors · MQTT · OPC UA · Vision"]
  B --> C["Validate & persist<br/>Contracts · Identity · Outbox"]
  C --> D["Understand state<br/>Digital twin · Rules · Anomalies"]
  D --> E["Review & coordinate<br/>Operator · Policy · Simulation"]
  E --> F["Evidence & improve<br/>Audit · Replay · Metrics"]
  F -.->|Human-reviewed tuning| D
  classDef source fill:#17344a,stroke:#55b9d4,color:#e8f7fc
  classDef core fill:#272b50,stroke:#9586e8,color:#f3f0ff
  classDef governed fill:#164339,stroke:#4bb58e,color:#eafff6
  class A,B source
  class C,D core
  class E,F governed
```

## Business and engineering outcomes

| Outcome | Platform contribution | Evidence available now |
|---|---|---|
| Operational visibility | Canonical asset inventory, telemetry freshness, linked inspection records and spatial pose | Asset registry, per-asset snapshot, spatial scene and read-only console |
| Faster investigation | Historical readings, robust baseline screening, pose history and mission replay | Time-series APIs, anomaly review, pose-quality summary and Nav2 replay |
| Interoperability | Shared event contracts across gateways and domains | MQTT validation, HTTPS ingestion, optional Paho subscriber and read-only OPC UA collector |
| Controlled experimentation | Deterministic scenarios and simulation-only robot missions | Scenario runner, A* planning and optional ROS 2/Nav2 worker |
| Accountability | Credential scope, lifecycle history, decision records and inspectable provenance | Credential rotation/history, pose credential attribution and application audit events |

Quantified customer ROI, field reliability, detection accuracy, localization accuracy and production service levels require customer data and runtime validation. They are not claimed here.

## Domain solutions

### Robotics and autonomous systems

Unify robot identity, bounded simulation missions, Nav2 progress feedback and reported spatial pose. Operators can inspect the last reported pose, declared frame, recent trajectory and telemetry quality indicators. The current worker targets an isolated Gazebo simulation, not an approved physical fleet controller.

### Telecom infrastructure

Normalize cabinet and site telemetry, associate events with canonical network assets, retain readings and inspect temperature or equipment findings. The platform supplies a shared data and evidence path; it does not connect to RAN, core, power or vendor control planes.

### Data centers and facilities

Link rack, room and facility assets to telemetry, inspection findings, lifecycle history and declared spatial placement. Primitive geometry helps visualize approximate asset footprints; it is not a surveyed BIM model or collision model.

## Reference solution composition

| Layer | Responsibility | Current implementation |
|---|---|---|
| Edge & perception | Protocol adapters, local inference outputs, buffering | MQTT validation, Paho TLS subscriber, OPC UA read-only collector, ONNX provider |
| Ingress & contracts | Authentication, validation, idempotency, bounded APIs | FastAPI, Pydantic and SQLAlchemy |
| Data foundation | Canonical identity, history and event persistence | SQLite local / PostgreSQL option, Alembic migrations |
| Intelligence | Rules, risk state, anomaly review and inspection evaluation | Deterministic rule engines and model-neutral inference interface |
| Spatial & robotics | Asset pose, history, simulation mission lifecycle | Spatial-scene API, device-pose API, optional ROS 2/Nav2 bridge |
| Governance & operations | Human review, audit, observability, read-only inspection | Decision audit, device lifecycle history, Prometheus, Grafana and operator console |

## What is deliberately outside scope today

- Physical actuator, drone, RAN, facility-controller or vendor-control APIs.
- Certified safety interlocks, emergency-stop systems or autonomous authorization.
- Production identity federation, per-user RBAC and site PKI deployment.
- Full 3D/BIM/physics simulation or automatic coordinate-frame transforms.
- Validated AI model weights, customer-specific detection accuracy or localization accuracy.
- HA, horizontally scaled event streaming, multi-region disaster recovery or a production SLA.

These are separate design and acceptance increments, not implied by the presence of a simulator, adapter or API contract.

## Adoption path

1. **Connect a lab:** register representative assets, use synthetic or approved lab telemetry, and validate data contracts.
2. **Establish a trusted view:** verify source identity, site/domain/asset mapping, timestamps, coordinate frames and dashboard interpretation.
3. **Run controlled workflows:** exercise deterministic scenarios and isolated simulations; document retry, failure and operator-review behavior.
4. **Prepare a field pilot:** complete site security, network, calibration, privacy, reliability and safety reviews before connecting production equipment.
5. **Scale deliberately:** after measured runtime acceptance, define service ownership, retention, resilience, support model and production authorization.
