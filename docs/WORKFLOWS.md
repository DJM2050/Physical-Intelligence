# Workflow catalogue

This document traces important platform journeys from trigger to stored evidence, including expected failure behavior.

## Workflow 1 — Edge telemetry to asset state

```mermaid
flowchart TD
  A["Sensor / source event"] --> B["MQTT or OPC UA adapter"]
  B --> C{"Contract valid?"}
  C -- No --> X["Reject / log / dead-letter review"]
  C -- Yes --> D["Durable local outbox"]
  D --> E["HTTPS API ingress"]
  E --> F{"Identity, asset and payload valid?"}
  F -- No --> Y["Retain failure evidence"]
  F -- Yes --> G["Idempotent persistence"]
  G --> H["Twin / anomaly projections"]
  H --> I["Operator inspection"]
```

**Operational invariants:** edge QoS 1/2 acknowledgement follows durable enqueue; delivery is at least once; API idempotency prevents duplicate records for the same event content. A matching asset tag alone is not device authentication.

## Workflow 2 — OPC UA read-only acquisition

```mermaid
sequenceDiagram
  participant O as OPC UA server
  participant C as Edge collector
  participant Q as Durable outbox
  participant A as BARI API
  O-->>C: Read approved node IDs
  C->>C: Verify certificate, status, timestamp and range
  C->>Q: Enqueue normalized event
  Q-->>C: Durable commit
  Note over C,O: Collector is read-only; no write or method-call interface is exposed.
  Q->>A: HTTPS forward
  A->>A: Validate identity and persist
```

The collector uses an explicit read allowlist and secure OPC UA settings. Live endpoint connectivity, site PKI and server-side read-only ACL acceptance remain external gates.

## Workflow 3 — Vision evidence to inspection finding

```mermaid
flowchart LR
  A["Camera / image"] --> B["Optional ONNX or external detector"]
  B --> C["Normalized detections"]
  C --> D["Bounds + confidence validation"]
  D --> E["Domain / label rules"]
  E --> F["Inspection findings"]
  F --> G["Persisted inspection run"]
  G --> H["Human review"]
```

The evaluator is model-neutral and can evaluate structured detector results. Detection confidence thresholds and class rules are sample configuration until calibrated with an approved, representative dataset.

## Workflow 4 — Simulation mission to pose history

```mermaid
sequenceDiagram
  participant U as Authorized operator / client
  participant A as BARI API
  participant W as ROS 2 worker
  participant N as Nav2 / Gazebo
  participant P as Device pose API
  participant D as Database
  U->>A: Create bounded simulation mission
  A->>D: Persist queued mission
  W->>A: List and atomically claim
  A-->>W: Claimed mission + worker binding
  W->>N: NavigateToPose goal
  N-->>W: Feedback / result
  W->>A: Worker-bound mission telemetry + status
  opt Pose publishing enabled
    W->>P: Separate asset device token + current_pose
    P->>D: Append pose sample + credential ID
  end
  U->>A: Read summary / replay / spatial scene
  A->>D: Read persisted evidence
  A-->>U: Results and provenance
```

**Important:** the worker's administrative API key is used for mission operations. BARI_PI_DEVICE_POSE_TOKEN is optional and is used only for the registered robot asset's pose telemetry. The pose stream does not issue commands and does not certify localization. The ROS domain must be isolated from physical or production action servers.

## Workflow 5 — Device credential rotation

```mermaid
sequenceDiagram
  participant Admin as Platform administrator
  participant API as Credential API
  participant DB as Database
  participant Edge as Gateway / robot asset
  Admin->>API: Rotate active credential
  API->>DB: Conditional revoke + replacement + events
  DB-->>API: Commit
  API-->>Admin: New token shown once
  Admin->>Edge: Update secret using approved channel
  Edge->>API: Authenticated telemetry using new token
  API-->>Edge: Accept within same asset scope
  Note over Admin,Edge: Old credential is revoked at commit; an offline device may lose ingestion until reprovisioned.
```

Rotation does not remotely install the replacement secret. The administrator must update the device's secret store and verify successful ingestion.

## Workflow 6 — Operator review

```mermaid
flowchart TD
  A["Connect with API key"] --> B["Filter asset inventory"]
  B --> C["Select canonical asset"]
  C --> D["Review twin snapshot + freshness"]
  D --> E["Review anomalies + inspections"]
  E --> F["Open spatial scene / pose history"]
  F --> G["Review source, frame, timestamp and reported quality"]
  G --> H["Record external operational decision"]
  H -.-> I["Approved workflow outside this read-only console"]
```

The console is read-only. It does not approve or dispatch physical actions.

## Workflow 7 — Build, verify and deploy

```mermaid
flowchart TD
  A["Commit / pull request"] --> B["Static checks + unit tests"]
  B --> C["API integration + migrations"]
  C --> D["Package / wheel build"]
  D --> E["Compose configuration + image build"]
  E --> F["ROS-independent contract tests"]
  F --> G{"CI passed?"}
  G -- No --> X["Fix and re-run"]
  G -- Yes --> H["Review acceptance matrix"]
  H --> I["Target-host runtime acceptance"]
  I --> J["Security / site / safety approval"]
  J --> K["Deployment authorization"]
```

A green CI result verifies only the checks executed by CI. It does not replace Gazebo runtime, broker, OPC UA, sensor calibration, customer environment or physical safety acceptance.

## Workflow ownership

| Workflow | Technical owner | Operational owner / approval |
|---|---|---|
| Edge mapping and outbox | Edge integration engineer | Site OT/network owner |
| Device credentials | Platform/API engineer | Security administrator |
| Vision model and labels | ML/perception engineer | Domain expert / model governance |
| Asset spatial registration | Digital-twin / robotics engineer | Site survey / asset owner |
| Nav2 simulation | Robotics engineer | Lab environment owner |
| Operator interpretation | Platform product team | Accountable site/operator role |
| Production readiness | Platform engineering | Security, OT, safety and business owners |
