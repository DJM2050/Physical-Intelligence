# Roadmap

## Foundation — implemented

- Shared domain observation and action contracts.
- FastAPI service with API-key enforcement and SQLAlchemy persistence.
- Alembic migrations for observations, audits, robot missions, inspection evaluations, ROS 2 mission queue and Nav2 feedback telemetry.
- Synthetic robotics, telecom and facilities telemetry.
- Rules-based digital-twin state projection and baseline/degraded/critical scenarios.
- A* grid-world robot navigation with obstacle and estimated battery-reserve checks.
- MQTT topic/payload validation and authenticated HTTPS forwarding adapter.
- Exact-content idempotent single observation writes and atomic 1–250 event batch ingestion.
- Durable local SQLite edge outbox with bounded exponential retries and dead-letter recovery; scheduler and broker lifecycle remain external.
- Vendor-neutral vision detector-result contract and domain-specific finding evaluator.
- Optional local Ultralytics YOLO inference adapter with local-weight enforcement, normalized boxes, model-file hash identity and fake-model unit tests; trained domain weights and validation data remain external.
- Docker/Compose local hybrid reference stack, non-root API container and deployment runbook.
- ROS 2 Lyrical/Nav2 `NavigateToPose` mission worker package, Gazebo TurtleBot launch profile and repeatable waypoint scenario runner.
- API queue/claim/status lifecycle, bounded map goals, expiry and worker-bound status transitions.
- Ordered, idempotent Nav2 telemetry persistence for progress, pose, timing, distance, recovery count and tracking-error feedback.
- Read-only per-mission analytics endpoint with progress delta, telemetry span, latest pose and aggregate tracking-error metrics.
- Filtered fleet analytics with per-robot breakdowns and paginated, historical read-only telemetry replay.
- Bounded, authenticated observation anomaly review using per-asset median/MAD statistics, quality filtering, minimum-baseline safeguards and explainable findings; no control actions.
- Bounded, quality-filtered observation time-series aggregation with UTC buckets, descriptive statistics, a 31-day query window and explicit result truncation.
- Historical digital-twin state replay in observation-time order with a bounded date window and explicit truncation.
- Consolidated asset digital-twin snapshot for registered assets: canonical identity, quality-filtered per-metric min/max/mean/latest values, deterministic rules-based risk, stale/future-dated telemetry classification and linked inspection summary; read-only and bounded.
- Site spatial scene API for canonical assets with validated site-frame XYZ/quaternion poses, paginated placement classification and explicit frame matching; latest device-authenticated pose samples take precedence over static registration poses, with bounded chronological pose history and no inferred transforms.
- Optional ROS 2/Nav2 worker integration projects `current_pose` feedback into the registered robot asset through a separate asset-scoped device token; mission queue administration continues to use its own API key. The adapter preserves the reported frame and never infers a transform.
- Bounded pose-stream quality review for sampling gaps, same-frame movement speed, quaternion angular-rate, quality coverage and frame transitions; descriptive telemetry only, not localization accuracy or a safety alarm.
- Local read-only asset intelligence console with same-origin API calls, in-memory key handling, paginated domain/lifecycle filters, asset selection, metric risk/freshness cards, child hierarchy, lifecycle history and recent linked telemetry; CSP/security-header and browser-storage regression tests.
- Offline computer-vision evaluation CLI for versioned labeled detector exports, one-to-one confidence-ranked IoU matching, class-wise precision/recall/F1/AP, micro/macro summaries, model artifact hash provenance and bounded manifests.
- Optional fail-closed vision qualification gates with global micro precision/recall/macro AP, per-class precision/recall/F1/AP/support thresholds, embedded gate evidence and exit code 3 on failure; sample gates are synthetic CI thresholds, not production policy.
- Per-asset robust telemetry anomaly analysis using a separate historical baseline, MAD/IQR scale, zero-variance rule, minimum sample count and bounded query windows; site- and asset-specific threshold calibration remains required.
- Automated unit/API tests, ROS-independent ROS2 adapter tests, migration checks, Compose validation and CI.

## Simulation and digital-twin expansion

- Runtime-verify the current ROS 2 Lyrical/Nav2/Gazebo Jetty pairing on an isolated simulation host; hosted CI only runs ROS-independent tests.
- Evaluate NVIDIA Isaac Sim integration; it is not currently connected.
- Full transform-tree modeling, 3D renderer and visualization of historical replay/digital-twin state evolution remain future work; the current spatial API stores absolute site-frame poses and never infers transforms.
- Expand validated, reproducible scenario packs for robot navigation, tower inspection and data-center environmental conditions; the current Gazebo waypoint smoke set is simulation-only.
- Hardware-in-the-loop testing using an isolated test rig only after safety review.

## Edge and platform integration

- Optional asynchronous OPC UA read-only collector using an explicit NodeId allowlist (namespace-URI identifiers preferred, numeric namespace supported), Basic256Sha256 SignAndEncrypt, explicit client application URI, client certificate and pinned server certificate, Good-status/source-timestamp validation, engineering-range gates, canonical asset links and durable local outbox. A loopback secure-server integration test is included; live site endpoint/PKI/ACL acceptance remains pending.
- OPC UA subscriptions, server-side ACL verification, device certificate lifecycle/rotation and production identity binding remain future work.
- Optional Paho MQTT 3.1.1 TLS subscriber, persistent session, QoS 1/2 manual acknowledgement after durable local enqueue, reconnect resubscription and supervised outbox flusher are implemented; validate against an approved site broker and provision mTLS/device identities, ACLs, session expiry, QoS and operational monitoring.
- Canonical asset registry with site-scoped identity, parent-child hierarchy, soft retirement, append-only application-level lifecycle history, and optional observation/inspection links is implemented; site-level authorization, external tamper-evident audit export and asset reconciliation remain future work.
- Scoped device bearer credentials are implemented for one active asset per token, including one-time issuance, SHA-256 storage, expiry, conditional/atomic same-scope rotation, bounded metadata inventory, revocation, append-only application issue/revoke events, and single/atomic-batch telemetry ingestion; mTLS/device certificates, remote gateway re-provisioning, rate limits and site RBAC remain future work.
- Enterprise identity, scoped RBAC, signed approval tokens and trusted BARI ApprovalVerifier integration.
- OpenTelemetry traces, metrics, structured logs and alerting.
- Tenant isolation, schema evolution, backup/restore, service HA and tested disaster recovery.

## Intelligence and analytics

- Train or source domain-specific detector weights under approved model/data licenses, with representative labeled datasets.
- Calibrate confidence thresholds and evaluate precision/recall by asset class, camera, lighting and environmental conditions; the optional Ultralytics adapter is not commercially cleared by this repository.
- Extend the deterministic baseline anomaly review into validated predictive-maintenance models with model registry, offline evaluation, drift controls and human review; current statistics are advisory only.
- Add thermal image ingestion and calibrated thermal-camera integrations.
- Add model provenance, signed artifacts and human-reviewed recommendations.

## Controlled pilots

- Domain-specific hazard analysis, cyber-physical threat modeling and independent safety review.
- Site-approved thresholds, work procedures and qualified operational ownership.
- Hardware integration only after hardware interlocks, independent verification, safety-case approval and formal customer/site acceptance.

All phases are subject to validation. The roadmap is not a production-readiness claim or a delivery commitment.
