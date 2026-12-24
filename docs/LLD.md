# Low-Level Design (LLD)

## 1. Implementation map

| Subsystem | Primary source |
|---|---|
| FastAPI routes and request models | src/bari_pi/api.py |
| SQLAlchemy models | src/bari_pi/db.py |
| Shared domain and telemetry contracts | src/bari_pi/core.py and domain modules |
| Spatial pose / geometry validation | src/bari_pi/spatial.py |
| Vision evaluation and model-neutral inference | src/bari_pi/vision*.py |
| MQTT parsing and HTTPS forwarding | src/bari_pi/mqtt_gateway.py |
| MQTT broker subscriber | src/bari_pi/edge_mqtt.py and edge_mqtt_runner.py |
| Durable outbox | src/bari_pi/outbox.py |
| OPC UA read-only collector | src/bari_pi/edge_opcua*.py |
| ROS 2/Nav2 worker and protocol | ros2_ws/src/bari_pi_nav2_bridge/ |
| Browser operator experience | src/bari_pi/console/ |
| Database schema evolution | migrations/versions/ |
| CI and package validation | .github/workflows/ |

## 2. Request and persistence conventions

- Public /v1 APIs are authenticated; /health is a readiness endpoint.
- Pydantic models reject unknown request fields where configured and apply explicit size/range/time bounds.
- Database operations use SQLAlchemy sessions and Alembic-managed schema.
- Event and telemetry APIs use explicit IDs and exact-content idempotency where implemented.
- Datetimes entering APIs must be timezone-aware. Source and received timestamps are distinct when the model supports both.
- Read APIs are paginated or have an explicit bounded limit.
- Raw bearer tokens are returned only at issuance/rotation and are never persisted in plaintext.

## 3. Scalar observation ingestion

```mermaid
sequenceDiagram
  participant G as Edge gateway
  participant O as Local outbox
  participant A as FastAPI
  participant V as Contract validator
  participant D as Database
  G->>V: Parse topic + payload
  V-->>G: Validated event
  G->>O: Durable enqueue
  O-->>G: Commit accepted
  G-->>G: ACK QoS 1/2 message
  O->>A: HTTPS POST /v1/observations
  A->>V: Validate bounds + schema
  V->>D: Persist normalized event
  D-->>A: Commit
  A-->>O: 200 / 201
  O->>O: Mark delivered
  Note over O,A: Retries are bounded; permanent failures enter dead-letter review.
```

The Paho subscriber acknowledges a QoS 1/2 message only after local durable enqueue. The outbox forwards independently. The API performs exact-content event idempotency. Delivery is at least once; it is not a distributed exactly-once guarantee.

## 4. Device identity and credential lifecycle

```mermaid
stateDiagram-v2
  [*] --> Active: issue / token shown once
  Active --> Active: authenticated ingestion
  Active --> Revoked: revoke
  Active --> Revoked: atomic rotate
  Revoked --> [*]
  note right of Active
    Expiry is evaluated at request time.
    Raw token is not stored.
  end note
```

- Token material is random and the database stores a SHA-256 digest.
- Credential lookup is by token digest; accepted device operations validate current expiry/revocation and canonical asset scope.
- Rotation conditionally revokes the old credential and inserts a same-scope replacement plus lifecycle events in a database transaction.
- Credential inventory returns metadata only; token hashes and raw tokens are excluded.
- Pose samples record the credential ID that authenticated them. They do not retain the bearer token.

## 5. Pose ingestion and spatial projection

```mermaid
sequenceDiagram
  participant R as Nav2 feedback
  participant W as ROS 2 worker
  participant T as Device-token client
  participant A as FastAPI
  participant D as Database
  participant C as Operator console
  R->>W: current_pose + frame_id
  W->>W: Validate XYZ / XYZW / frame
  W->>T: Device token + pose payload
  T->>A: POST /v1/device-poses
  A->>A: Resolve token scope + active asset
  A->>D: Insert append-only pose sample
  D-->>A: Commit
  A-->>T: Stored sample
  C->>A: GET spatial-scene / pose-history
  A->>D: Read latest pose and history
  D-->>A: Pose records
  A-->>C: Frame-aware scene + provenance
  Note over W,C: A frame mismatch is reported, never transformed implicitly.
```

### Pose request contract

```json
{
  "event_id": "robot-mission-uuid:sequence",
  "observed_at": "2026-12-24T12:00:00Z",
  "quality": 1.0,
  "spatial_pose": {
    "frame_id": "map",
    "position": {"x": 1.0, "y": 2.0, "z": 0.0},
    "orientation": {"x": 0.0, "y": 0.0, "z": 0.0, "w": 1.0}
  }
}
```

The token determines asset, site, domain and source; the request cannot override those identity fields. The quality value is an annotation supplied by the publishing process, not a platform-computed localization confidence.

### Coordinate and geometry rules

- XYZ positions are meters in the exact declared frame_id.
- XYZW quaternions must be finite and normalized within the accepted rounding tolerance; accepted rounding error is normalized.
- The scene endpoint only returns a pose in the requested frame when frame IDs match.
- Latest device pose takes precedence over a static registration pose. A latest pose in another frame is shown as different_frame, not replaced by stale static coordinates.
- Optional box/cylinder/sphere primitives are bounded display hints. They are not calibrated dimensions or collision-certified models.

## 6. ROS 2/Nav2 mission lifecycle

```mermaid
stateDiagram-v2
  [*] --> Queued: API creates simulation mission
  Queued --> Claimed: worker atomically claims
  Claimed --> Running: Nav2 goal accepted
  Claimed --> Failed: dispatch rejected
  Running --> Succeeded: Nav2 result success
  Running --> Failed: Nav2 result failure
  Running --> Canceled: cancellation result
  Queued --> Expired: expiry check
  Claimed --> Expired: expiry check
  Succeeded --> [*]
  Failed --> [*]
  Canceled --> [*]
  Expired --> [*]
```

- Goal requests are bounded, map-frame and marked simulation_only=true.
- A worker ID is bound during claim; subsequent status/telemetry operations are worker-bound.
- Nav2 feedback samples are throttled and sequence-keyed.
- Optional pose projection uses a separate device token and does not affect mission dispatch.
- The worker uses the standard NavigateToPose action. ROS domain/network isolation is a deployment requirement; the simulation flag is not a hardware safety interlock.

## 7. Vision evaluation path

```mermaid
flowchart LR
  FRAME["Frame / image source"] --> INFER["Optional inference provider"]
  INFER --> RESULT["Normalized detector result"]
  RESULT --> VALID["Schema + bounds validation"]
  VALID --> RULES["Domain / label / confidence rules"]
  RULES --> FIND["Explainable findings"]
  FIND --> STORE["Inspection history"]
  STORE --> REVIEW["Human inspection review"]
```

The evaluator can operate on structured detector output. The ONNX Runtime provider is optional; model weights, training, validation splits, model/data licensing and site calibration are separate concerns. The offline evaluation CLI scores supplied labeled manifests and does not run inference.

## 8. API design catalogue

| Concern | Interface family | Behavior |
|---|---|---|
| Canonical asset | /v1/assets* | Register, read, page, update descriptive fields, retire and inspect hierarchy/history |
| Device lifecycle | /v1/device-credentials* | Issue, inventory, rotate, revoke and inspect lifecycle evidence |
| Scalar telemetry | /v1/observations*, /v1/device-observations* | Validated single/batch ingestion and bounded reads |
| Pose telemetry | /v1/device-poses, /v1/assets/{id}/pose-history, pose-quality | Append device-authenticated pose, inspect history and descriptive consistency |
| Spatial scene | /v1/sites/{site_id}/spatial-scene | Bounded same-frame asset projection |
| Digital twin | /v1/twin/*, asset snapshot | Deterministic state, history and descriptive per-asset summary |
| Inspection | /v1/inspections/* | Evaluate structured detection results and retrieve persisted findings |
| ROS simulation | /v1/ros2/simulated-missions/* | Queue, claim, status, feedback, summary, fleet aggregation and replay |
| Governance | /v1/actions/evaluate, /v1/audit | Evaluate policy and inspect application-level decision records |
| Observability | /metrics, /health | Authenticated metrics and unauthenticated readiness |

## 9. Failure and retry policy

| Failure | Expected behavior | Operator action |
|---|---|---|
| Schema or bounds rejection | HTTP 422; event not accepted | Correct mapping/payload; do not retry unchanged |
| Unauthenticated/expired device token | HTTP 401 | Verify secret and credential status |
| Device scope mismatch | HTTP 403/409 as defined by route | Correct asset/domain/source mapping |
| Duplicate event ID, exact content | Existing record returned | Safe retry; preserve event ID |
| Duplicate event ID, changed content | HTTP 409 | Treat as conflict; never overwrite prior evidence |
| Transient API/network failure | Edge outbox retains and retries | Monitor queue age and dead letters |
| Permanent forwarding failure | Dead-letter record | Review evidence and correct root cause before replay |
| Pose frame mismatch | Sample remains in its declared frame; scene marks mismatch | Verify calibration/frame configuration; never guess a transform |
| Nav2/Gazebo unavailable | Worker waits/fails according to mission lifecycle | Check isolated ROS domain, simulator, Nav2 lifecycle and action server |

## 10. Security implementation notes

- Device tokens are sent only in HTTPS headers outside loopback lab development.
- The API key is retained in operator-console memory only and is not placed in browser storage or URLs.
- The same-origin console uses a restrictive CSP and local package assets.
- Outbox files, database files and secret environments require host-level permissions and encryption policies.
- Application audit events are not tamper-proof; external evidence retention remains a deployment requirement.
