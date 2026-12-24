# BARI Physical Intelligence Changelog

## 0.14.0 — Asset anomaly intelligence and vision qualification gates

### Added
- Configurable, fail-closed vision evaluation gates for global micro precision, micro recall, macro AP, class support and per-class precision/recall/F1/AP.
- Gate evidence is embedded in the JSON evaluation report; exit code 3 indicates threshold failure after the report is written.
- Synthetic sample gate configuration and CI coverage for passing and failing gate outcomes.
- Mandatory model artifact SHA-256 provenance field in evaluation manifests and reports; optional local binary verification streams the actual model file and rejects a digest mismatch.
- Robust per-asset telemetry anomaly screening using historical median/MAD with IQR and zero-variance fallbacks, minimum baseline samples and bounded API queries.
- Operator console anomaly view with configurable prior-baseline window and modified-Z threshold.

### Existing capabilities included in this increment
- Deterministic object-detector evaluation using confidence-ranked one-to-one IoU matching, class metrics and 101-point AP.
- Secure read-only OPC UA edge collector with explicit NodeId allowlist, Basic256Sha256 SignAndEncrypt, certificate identity, source-quality/timestamp/range checks and durable outbox; local loopback protocol integration coverage.
- Canonical asset-linked observations, consolidated digital-twin snapshots, paginated read-only asset console, hierarchy/history/telemetry drill-down and bounded Prometheus/Grafana observability.

### Validation boundary
- Synthetic CI data and local secure-server tests validate software contracts only.
- Live site OPC UA/PKI/ACL acceptance, approved representative vision dataset/model validation, isolated ROS 2/Nav2/Gazebo runtime acceptance, and production hazard/safety review remain external acceptance requirements.
- No physical control or safety-certified capability is claimed.
