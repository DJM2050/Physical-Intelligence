# Security and Governance

## Implemented prototype controls

- API-key authentication is required for every `/v1` endpoint; no built-in credential is provided.
- Observation and detector payloads have bounded schemas, identifier lengths, numeric ranges and timezone-aware timestamps.
- Exact-content observation retries are idempotently acknowledged; reusing an event ID with changed content is rejected by the database/API.
- MQTT envelopes enforce topic/domain/source consistency, schema version, payload size and process-local duplicate suppression.
- Observation ingestion is idempotent only when the event ID and normalized content match; changed-content reuse returns HTTP 409. Batch ingestion rejects the entire batch on a conflict.
- The optional local SQLite outbox stores event payloads at rest, enforces a configurable row cap and exposes aggregate queue metrics without event IDs. Operators must restrict file permissions, protect the directory and WAL/SHM files, apply host disk encryption where required, define retention/byte-level disk limits and supervise retries/dead letters. Dead-letter deletion requires explicit operator review and external evidence retention.
- The optional Paho subscriber enforces TLS CA validation, optional mTLS, paired username/password credentials, a stable client ID and manual acknowledgement. It acknowledges QoS 1/2 only after durable local enqueue; QoS 0 remains best-effort. Broker ACLs, session expiry, publisher QoS, network segmentation, credential rotation and broker-side quotas must be configured by the operator.
- The optional OPC UA edge collector requires a client certificate/private key, an explicitly trusted server certificate, and a configured client application URI that exactly matches the certificate URI SAN. It configures `Basic256Sha256` with `SignAndEncrypt`, reads only reviewed Variable NodeIds and never browses, writes or calls server methods. Node mappings are bounded and may include a canonical asset UUID. This client-side read-only behavior does not prove server-side authorization; the site must grant and verify read-only ACLs, manage certificate expiry/rotation/revocation, isolate the OT network and approve the exact node list. Live endpoint and PKI acceptance are not part of hosted CI.
- Asset domain/site/tag fields provide catalogue grouping, not authorization. The current shared API key does not enforce site-level RBAC. Asset IDs only link telemetry metadata; matching an asset tag does not authenticate the publisher or establish device identity. Asset metadata must not contain credentials or secrets.
- Asset create/update/retire operations append change events in the same database transaction. The history endpoint is read-only at the API layer, but this is not tamper-proof evidence and does not identify the human actor because authentication remains a shared prototype API key.
- The MQTT HTTP sink requires HTTPS except for loopback development and sends the API key in a header.
- Consequential simulated actions fail closed unless the supplied approval envelope matches the exact action and target and has not expired.
- Decision, simulated execution, robot mission and inspection records are persisted for review.
- The API exposes no physical-device or vendor-control route.
- ROS 2 missions are explicitly stored as `simulation_only=true`, bounded to the `map` frame, expire quickly and are atomically claimed by one worker.
- The ROS 2 worker's simulation environment and simulated-time checks are configuration guards, not safety-rated interlocks. Isolate its ROS domain/network so a physical robot or production Nav2 action server cannot be discovered.

These controls protect a reference implementation; they are not a complete enterprise security architecture.

## Security baseline before controlled deployment

- Unique workload/device identity; no shared device credentials.
- Mutual TLS and certificate rotation for device-to-gateway links.
- Zero-trust service authorization, least-privilege RBAC and tenant/site isolation.
- Broker-side TLS/mTLS, per-device topic ACLs and explicit QoS, retry, reconnect and dead-letter policies before live MQTT integration.
- Signed software/model artifacts, model provenance and controlled deployment promotion.
- Secrets supplied at runtime through an approved secret manager; never committed.
- Network segmentation between IT, OT, robotics, facility controls and management planes.
- Input validation, schema versioning, replay protection, payload bounds and rate limits.
- Centralized, structured security logging with sensitive telemetry minimization.
- SBOM generation, dependency scanning, vulnerability triage and reproducible builds.
- Tested database backup/restore, retention, disaster recovery and key rotation.

## Governance controls and limitations

- Human accountability for consequential operational decisions.
- The current API's `approved_by` field is caller-supplied data. The prototype does not authenticate the named approver, validate a signed approval token or connect to an enterprise approval authority.
- The prototype API key is a single shared secret, not per-user identity, enterprise RBAC or device identity.
- Exact action/target matching and expiry are demonstration policy checks, not production authorization evidence.
- Current database audit rows are application-level records, not cryptographically immutable or tamper-proof. Retention, access separation and independent audit export are not implemented.
- A production approval path requires a trusted BARI ApprovalVerifier integrated with identity, authenticated human approval, signed and replay-protected evidence, policy versioning and independent audit.
- The vision API records model ID/version supplied by the caller; it does not verify model signatures or attest the inference runtime.
- The preferred optional ONNX Runtime provider accepts local `.onnx` files and local images only, supports a full expected SHA-256 pin, and has no automatic model download. The runtime is MIT-licensed by its upstream repository, but every model, training framework, dataset and label asset requires independent license/provenance review. A digest pin does not prove publisher authenticity or model quality.
- The optional YOLO adapter loads only a local `.pt` or `.onnx` path and does not download weights. Local `.pt` checkpoints must be treated as trusted executable artifacts. The adapter hashes weight bytes for identification but does not verify signatures, provenance, training quality or runtime attestation.
- The optional Ultralytics integration is not commercially cleared by this repository. The vendor identifies AGPL-3.0 whole-project compliance or an applicable Enterprise License as the routes for private/commercial use, and current Enterprise terms distinguish development from production activation. Do not use it in proprietary BARI work until legal review and any required written license/production scope are confirmed.
- Confidence thresholds and digital-twin limits require representative validation, calibration and approval by domain owners.
- Data classification, retention, residency and customer tenancy controls must be defined before real customer data is used.
- Change management and documented operational ownership are mandatory.

## Statistical analytics controls

- The anomaly-review endpoint uses deterministic median/MAD and interquartile-range calculations over persisted observations; it is not an opaque model or an authorization service.
- Time-series export requires API-key authentication, a timezone-aware range no longer than 31 days, a 20,000-row query cap and a 5,000-point response cap; it groups by domain/source/metric/unit and applies a minimum quality filter.
- Prometheus exposition reports only aggregate counts and bounded domain/risk/status labels. Asset, source, image-frame, robot, worker and mission identifiers are intentionally excluded to reduce cardinality and operational data disclosure.
- The query is authenticated, applies filter and sample-count bounds, excludes low-quality and future-dated readings, isolates each domain/source/metric/unit series and reports when the fixed 20,000-row ingestion window truncates its input.
- A zero-dispersion baseline does not produce a fabricated z-score. Findings are advisory and include an explanation; they do not create work orders, dispatch missions, change digital-twin state or trigger control actions.
- Sensitivity, baseline length and minimum sample count affect results. Domain owners must validate data sufficiency and calibrate interpretation before any operational use.

## AI-specific controls

- Treat model outputs, images, sensor observations and external agent messages as untrusted.
- Ground recommendations in source observations and expose uncertainty.
- Evaluate precision, recall, false-positive/false-negative rates and drift by domain, asset, camera and operating condition.
- Prohibit model-only authorization of physical actions.
- Test adversarial scenarios including prompt injection, sensor spoofing, image manipulation and data poisoning.
- Preserve human override and escalation paths.

## Physical safety boundary

Emergency stops, safety PLCs, certified motion controllers, protected zones and hardware interlocks must remain independent from AI, API, network and cloud availability.

This document defines prototype controls and a target baseline, not a claim of completed certification or deployed enterprise controls.

## Asset-scoped pose telemetry credentials

The ROS 2/Nav2 simulation worker may use two separate credentials: the administrative API key for mission queue/claim/status operations and a dedicated `BARI_PI_DEVICE_POSE_TOKEN` for the robot asset's pose endpoint. Do not reuse an administrative API key as a device token or a device token across multiple robot assets.

Provision the device token through the management API and deliver it through the approved simulation-host secret manager or protected service environment. Never commit it to launch files, ROS parameters, logs, mission payloads or source control. Rotate the credential using the management endpoint and update the host secret store; the old token is revoked immediately.

The pose API stores the credential ID associated with each sample, never the bearer token. This is application-level attribution, not proof of physical sensor identity or a tamper-proof audit record. Protect the database and export audit evidence to an independently controlled system where required.
