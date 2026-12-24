# BARI PI observability

## Grafana dashboard

Import `grafana/dashboards/bari-pi-simulation-fleet.json` into Grafana and select the Prometheus datasource when prompted. The dashboard contains:

- Canonical asset totals and inventory counts by fixed domain/status labels (robotics, telecom, facilities; active/retired).
- Persisted observations overall and by fixed domain label (robotics, telecom, facilities).
- Persisted detector-result inspection evaluations overall and by fixed domain/risk combination.
- Total simulation-only ROS 2 missions.
- Persisted Nav2 telemetry sample count.
- Maximum reported recovery count.
- Mission counts by the fixed status vocabulary.
- Mean and maximum absolute position and heading tracking errors.

The dashboard is a read-only visualization. The API exports aggregate gauges from persisted simulation data; it does not export robot, worker, mission, source or frame identifiers as metric labels. Domain and risk labels use fixed enumerations; unexpected values are folded into a fixed `other` series. Missing tracking-error values are omitted from the exposition and therefore appear as no data rather than a fabricated zero.

## Secure scrape topology

The API protects `GET /metrics` with the same `X-API-Key` header as its versioned API. Prometheus scrape jobs do not natively provide an arbitrary custom header in every supported deployment, so use a private scrape proxy or an equivalent trusted collector that:

1. Is reachable only from the Prometheus network.
2. Injects `X-API-Key` from a secret manager or mounted secret file.
3. Forwards only `GET /metrics` to the BARI PI API.
4. Does not expose the API key to Grafana browsers, dashboard JSON, source control or query variables.
5. Enforces TLS where traffic crosses a host or trust boundary and restricts the proxy route by network policy.

Configure Prometheus to scrape that internal proxy endpoint. Do not remove API authentication or publish the raw metrics endpoint to the public internet to simplify scraping.

## Interpretation and limits

All exported values are gauges representing snapshots of persisted assets, observations, inspection results and simulation records. They are not counters suitable for `rate()` calculations, real-time robot state, SLA measurements, predictive maintenance evidence or safety signals. Sample values and thresholds are illustrative. Validate retention, scrape interval, database load and access controls before any shared deployment.

The dashboard does not imply that ROS 2/Nav2/Gazebo runtime navigation has been validated. The simulation-only configuration is not a safety-rated interlock.

## Device pose telemetry aggregates

The authenticated `/metrics` endpoint also exposes fixed-cardinality pose-stream aggregates:

- `bari_pi_asset_pose_samples_total`: persisted device-authenticated pose samples.
- `bari_pi_assets_with_pose_total`: canonical assets with at least one stored pose sample.
- `bari_pi_asset_pose_quality_mean`: mean reported quality across persisted pose samples when samples exist.

These metrics contain no asset, device, source or frame labels. They describe persisted volume and reported quality; they do not indicate localization accuracy, physical movement safety or device health.

