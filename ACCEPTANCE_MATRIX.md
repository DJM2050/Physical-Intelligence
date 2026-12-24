# BARI Physical Intelligence — Acceptance Matrix

## Purpose

This matrix separates software implementation, automated verification, local runtime acceptance and production authorization. Passing GitHub CI proves only the checks executed by the workflows; it does not imply that ROS 2/Gazebo, a real detector, an MQTT broker, customer infrastructure or physical hardware has been exercised.

## Capability status

| Capability | Software state | Automated evidence | Remaining verification |
|---|---|---|---|
| Domain contracts, FastAPI, persistence and migrations | Implemented | API/unit tests, migration checks and container build in CI | Performance, backup/restore and operational hardening on target infrastructure |
| Canonical asset registry and asset digital-twin snapshot | Implemented | Uniqueness, hierarchy, parent/domain/site validation, cycle/depth guards, metadata bounds, soft retirement, append-only application history, canonical telemetry/inspection links, per-asset metric aggregates, rules-based risk, freshness and linked inspection summary tests | Site-level RBAC, catalogue reconciliation, device identity binding, external audit retention and target database acceptance |
| Rules-based digital twin and synthetic scenarios | Implemented | Normal/warning/critical and unknown/unit-mismatch tests | Site-specific calibration is intentionally not included |
| A* grid navigation | Implemented | Deterministic planner tests and persisted simulation API tests | Not a physical navigation planner; no kinematics/safety proof |
| ROS 2/Nav2 mission queue, worker and feedback telemetry | Implemented | ROS-independent protocol/client/telemetry tests and explicit launch-gate tests | Build and run against the documented ROS 2 Lyrical/Nav2/Gazebo Jetty environment |
| Gazebo TurtleBot simulation | Launch profile and waypoint smoke scenarios implemented | Hosted CI checks ROS-independent code only | Local runtime smoke test, mission completion and telemetry capture remain pending |
| Digital-twin historical replay and UTC time-series API | Implemented | API tests for chronology, filters, bounds, time ranges and aggregation | Validate query latency/retention at target data volumes |
| Robust baseline anomaly review | Implemented as deterministic descriptive statistics | Tests for MAD/IQR behavior, quality filtering, zero dispersion, insufficient baselines and truncation | Domain validation and sensitivity calibration; not predictive maintenance |
| Vision finding rules | Implemented | API and rules tests | Calibrate domain/camera-specific thresholds before operational review |
| Offline detector evaluation and release-quality gates | Implemented as versioned JSON CLI, pure-Python metrics engine, model hash provenance and optional global/per-class fail-closed gate | Tests cover IoU, one-to-one matching, class mismatch, confidence filtering, no-ground-truth cases, AP, manifest validation, passing/failing thresholds, missing-class fail-closed behavior and CLI exit codes 0/2/3; CI runs the installed entrypoint against synthetic manifests | Approved real labeled dataset, site/time/asset-separated holdout, annotation adjudication, model artifact verification and class-wise thresholds; no production weights/data are supplied |
| Pose-stream quality review | Implemented as bounded read-only summary of source-time intervals, same-frame speed, quaternion angular-rate, quality coverage and frame transitions | Tests cover same-frame speed, interval gaps, frame changes, quality filtering, empty histories, authentication and query limits | Calibration, clock synchronization, expected-motion envelopes and field acceptance remain outstanding |
| Device-authenticated spatial pose telemetry | Implemented as append-only, asset-scoped device pose events with source timestamps, frame identity, normalized quaternion, exact credential-version attribution and bounded chronological history | Tests cover token scope, unauthenticated rejection, event idempotency/conflict, frame filters, timestamp order, retired asset rejection and latest-pose scene precedence | Sensor calibration, localization quality validation, trusted clock synchronization, target-site frame surveys and live field acceptance remain outstanding |
| Pose telemetry observability | Implemented as authenticated Prometheus global aggregates for pose sample count, assets with pose samples and mean reported quality, with no entity/frame labels | API test validates count/asset/mean metrics and confirms device/asset identifiers are absent | Export to managed monitoring, alert calibration and data-retention/aggregation policy remain deployment work |
| ROS 2/Nav2 to asset spatial-pose projection | Implemented as an optional feedback adapter and separate device-token HTTP client; mission administration continues to use the management API key | ROS-independent tests cover frame preservation, quaternion normalization, invalid payload rejection, device-token-only header and HTTPS policy; worker best-effort path is isolated from action execution | Runtime verification with ROS 2/Nav2/Gazebo, registered robot asset, provisioned device secret and map-frame alignment remains pending |
| Site spatial scene and canonical asset poses | Implemented as a read-only bounded API with strict site-frame XYZ/quaternion validation, frame-equality classification, latest-pose/static-pose provenance and reported pose quality, plus local isometric canvas view | Spatial parser tests cover shape, finite/bounded coordinates, normalized orientation, optional pose and box/cylinder/sphere primitive bounds; API tests cover geometry persistence, placed/unplaced/different-frame, static/latest pose precedence, source timestamp/quality, hierarchy metadata, retired assets, pagination, authentication and invalid pose/geometry writes; console tests verify spatial viewer selectors and local-only assets | Multi-frame transforms, surveyed coordinate calibration, mesh/full 3D rendering, robotics map alignment and target-site pose validation remain future work |
| Asset telemetry anomaly screening | Implemented as bounded per-asset API using prior-window median/MAD, IQR and zero-variance fallback | Tests cover high/low deviations, constant baselines, robust-scale fallback, insufficient baseline, invalid inputs, asset scope, quality filtering, authentication and parameter limits | Representative site baseline, seasonality/operating-mode segmentation, asset-class threshold calibration and human investigation protocol; not a diagnosis or safety alarm |
| Model-neutral ONNX inference provider | Implemented with normalized output contract and full SHA-256 digest pinning | Fake-session tests cover local paths, normalized outputs, checksum enforcement and inspection-rule integration | Real approved model weights/datasets, target hardware evaluation and class-wise validation |
| Experimental Ultralytics inference provider | Isolated optional adapter; not commercially cleared | Fake-model tests exercise local file validation, output mapping and rules boundary | Legal approval for AGPL compliance or applicable Enterprise/production rights before proprietary BARI use |
| Single/batch event ingestion and durable edge outbox | Implemented | Idempotency, atomic batch, retry, persistence, dead-letter, capacity and metrics tests | Byte-level storage quotas, retention and site backup/restore acceptance |
| Paho MQTT broker subscriber | Implemented as optional TLS service with administrative API-key or asset-scoped device-token forwarding | Fake-client tests cover TLS setup, persistent sessions, resubscribe and manual ACK after durable enqueue; HTTP sink tests cover both auth modes and canonical asset linking | Validate with an approved broker, trusted CA, mTLS/ACLs, QoS 1/2 publishers, reconnect and broker session-expiry settings |
| Prometheus exposition and Grafana dashboard | Implemented as aggregate exporter and importable dashboard artifact, including asset inventory | API metric contract, cardinality, dashboard JSON and panel-expression tests | Live scrape proxy, Prometheus target and Grafana rendering/alert validation |
| Local asset intelligence console | Implemented as same-origin read-only HTML/CSS/JS asset browser with isometric spatial scene, per-asset pose quality summary, same-frame XY trajectory plot and recent history inspector | CSP/security header, local asset path, no browser storage/cookie/inline HTML execution, spatial DOM selector/API integration tests, animated signal-flow and reduced-motion CSS assertions, frame-filtered trajectory hooks and unauthenticated API rejection tests; wheel includes console package data | Browser rendering/usability validation on target operator workstation; enterprise SSO/RBAC and managed session lifecycle are separate future scope |
| Docker/Compose reference deployment | Implemented | Configuration and image build checks | Target-host backup/restore, secrets, patching, network policy and resilience acceptance |
| Scoped device credential lifecycle and machine telemetry identity | Implemented for one active asset per credential: one-time token disclosure, SHA-256-only persistence, expiry, revocation, conditional atomic same-scope rotation, bounded metadata-only inventory for active/expired/revoked status, append-only application lifecycle events, exact site/domain/source/asset binding and atomic 1–250 event batch ingestion | API tests cover hashed storage, one-time disclosure, unauthenticated rejection, scope violations, idempotent ingestion, expiry validation, rotation race guard, immediate old-token revocation, inventory filters and secret redaction | Secret delivery/storage, remote gateway re-provisioning, rotation scheduling, rate limiting, site RBAC, device certificate binding and production PKI remain deployment/security work |
| Enterprise identity, trusted approvals, tamper-proof audit and multi-tenancy | Not implemented | Prototype policy tests only | Requires separate architecture and security approval |
| OPC UA read-only edge collector | Implemented as optional `asyncua` client with explicit allowlist, Basic256Sha256 SignAndEncrypt, pinned server certificate, URI-SAN-bound client application identity, Good-status/source-timestamp/range checks, canonical asset link, durable outbox and asset-scoped device-token forwarding with startup single-asset scope checks | Fake-client tests cover no write/method calls, Good StatusCode enforcement, allowlist, invalid data, idempotency, asset links and per-token mapping scope; real asyncua NodeId parser tests; CI loopback server test generates temporary client/server certificates, enforces a trusted-client store and signed/encrypted endpoint, resolves namespace URI, reads the explicitly assigned string NodeId and persists to outbox | Live site endpoint, site PKI, server-side read-only ACL verification, certificate rotation, network allowlist and authorized node mapping |
| OPC UA subscriptions, authenticated device lifecycle, Isaac Sim, physical robots and facility/telecom controllers | Not connected | None for physical integration | Requires separately approved interfaces, identity, subscriptions or HIL scope, hazard analysis, independent test facilities and site authorization |

## Local simulation acceptance sequence

Run these steps on an isolated Ubuntu 26.04 host with the documented ROS 2 Lyrical, Nav2 and Gazebo Jetty binary-supported pairing:

1. Install ROS 2 Desktop and dependencies using `scripts/install_ros2_lyrical_jetty_deps.sh`.
2. Build and run ROS-independent package tests using `scripts/build_ros2_nav2_workspace.sh`.
3. Start the BARI PI API and verify `/health` and authenticated mission-list access.
4. Select a dedicated ROS domain ID and isolate DDS discovery/network routing from all physical and production ROS systems.
5. Explicitly set `BARI_PI_SIMULATION_ONLY=1` and `ROS_DOMAIN_ID` in the supported range; run `scripts/preflight_bari_pi_nav2_simulation.sh` before bringing up Gazebo.
6. Confirm the preflight sees no existing `NavigateToPose` action server, then start `scripts/launch_bari_nav2_simulation.sh`.
7. Verify Gazebo, AMCL and Nav2 lifecycle readiness in the simulation, set the initial pose, and run `scripts/run_bari_nav2_scenarios.sh`.
8. Confirm each scenario mission reaches `succeeded`, feedback samples are persisted, summaries return values, historical replay is ordered/read-only, and no external ROS domain is visible.
9. Save sanitized run logs, software versions, scenario outcomes and any failures as the local runtime acceptance evidence.

The preflight discovery check is not a safety interlock and cannot prove that a ROS domain is physically isolated. Network isolation and absence of physical/production action servers remain operator responsibilities.

## OPC UA lab acceptance sequence

1. Install the optional `edge-opcua` extra and create a dedicated least-privilege OPC UA client application identity.
2. Obtain client certificate/private key and trusted server certificate from the site PKI owner; confirm certificate validity, trust chain, revocation and rotation procedure.
3. Configure a lab-only endpoint and reviewed allowlist of numeric Variable NodeIds. Link each mapping to a canonical BARI asset UUID when the registry is available; verify domain and source tag match the asset catalogue.
4. Confirm the server ACL grants only the necessary read access and denies writes, method calls and configuration changes. The adapter's lack of write code is not a substitute for server-side ACL enforcement.
5. Verify source timestamps, units, configured engineering ranges and outbox behavior with known test values. Exercise duplicate source timestamp, changed payload, invalid status/type, disconnect and API outage behavior.
6. Confirm forwarded observations appear in the intended asset history and that an API outage leaves them durably queued for retry.
7. Retain sanitized logs, endpoint/certificate fingerprints, node-map version, software versions, test values and the server-side permission evidence.

The automated collector tests use fakes and do not authenticate to a real OPC UA server. Production connectivity remains disabled until the site owner approves the identity, trust material, read-only server permissions, egress route and exact node allowlist.

## Vision acceptance sequence

1. Complete the legal/license decision for the optional Ultralytics provider before proprietary or commercial use. The repository does not include an Enterprise license or a statement that the entire BARI project is released under AGPL-3.0.
2. Supply locally provisioned, provenance-tracked model artifacts and representative labeled datasets for each target asset class/camera.
3. Validate precision, recall, class-wise confusion matrices, calibration, false-negative consequences, environmental robustness and drift.
4. Review data handling, image retention, inference isolation, model rollback and human review.
5. Only then enable a domain-specific inspection pilot. A model hash is an identifier, not proof of provenance or model quality.

## Definition of completion

The **simulation-first software foundation** is considered implemented when the API, canonical asset registry and telemetry links, digital-twin analytics, edge buffering, dashboard assets, ROS 2 adapter and safety gates are present; project documentation is aligned; and both CI workflows pass on the same branch head.

The **local simulation integration** is complete only after the Lyrical/Jetty/Nav2 acceptance sequence above has been run and evidence retained. The **vision capability** is complete only after a license-cleared provider, approved weights and domain evaluation exist. A **physical pilot** is a separate gated project requiring a safety case, device identity, trusted authorization, independent safety controls, site approval and formal acceptance.

Do not report the overall product as production-ready or safety-certified while any of those gates remain open.
