# BARI PI Operator Console

## Purpose

The local operator console is a read-only browser interface for the canonical asset registry and per-asset digital-twin snapshot. It allows an authorized operator to:

- Connect to the local BARI PI API using the configured API key.
- Filter the asset inventory by domain and lifecycle status.
- Select an asset and inspect its registered identity, per-metric telemetry summaries, rules-based risk, observation freshness and linked inspection summary.
- Browse direct child assets, chronological lifecycle events and a bounded list of recent linked telemetry observations.
- Compare recent readings against a prior baseline using robust median/MAD screening with IQR fallback and configurable baseline/threshold display parameters.
- Change the digital-twin lookback and stale-age display parameters.
- Refresh or disconnect the session.

## Visual overview and motion

The console begins with a reference-flow graphic showing four architectural stages: Edge & Perception, Intelligence Core, Digital Twin and Governed Operations. The flow is an explanatory product overview, not a live telemetry indicator, service-health signal or execution trace. Its motion is deliberately subtle; the same stages remain legible when animation is disabled. The visual follows the repository [design system](docs/DESIGN_SYSTEM.md), including reduced-motion support.

## Spatial asset scene

The console also exposes a read-only site spatial scene viewer. Enter a site ID and a declared coordinate frame (for example site-map) to call the authenticated site spatial-scene endpoint. The browser draws a dependency-free isometric canvas projection for assets whose declared pose frame exactly matches the selected frame. It lists unplaced assets, assets in other frames and invalid legacy pose data separately; those assets are not projected into the requested frame.

Each listed asset also shows pose source, latest source timestamp and reported sample quality, and has an **Inspect pose stream** action. It retrieves the asset's bounded pose-quality summary and recent chronological pose samples from the authenticated API. The inspector draws a small XY trajectory plot from up to 100 samples in one declared frame; frame changes are never connected into a single path. The panel reports sample intervals, same-frame speed, quaternion angular-rate estimates, quality coverage and frame counts. This is a telemetry review aid; it does not determine whether a robot is safe to move or whether its localization is accurate.

The visualization uses the stored absolute XYZ position and orientation metadata. When present, validated box, cylinder and sphere primitives are drawn as approximate outlines; their dimensions are metadata supplied by asset registration, not surveyed measurements. It is not a surveyed floor plan, mesh renderer, transform-tree engine, SLAM/localization view or live robot position display. No frame conversion is inferred from asset parentage. The API key stays in page memory and all spatial data remains behind the existing authenticated same-origin API.
The console does not create, update, retire, acknowledge or control assets, sensors, robots, telecom equipment or facilities. Statistical deviations shown in the console are investigation candidates, not trained predictions, fault diagnoses or safety alarms. All data requests use `GET` API operations. Related asset views use the existing children, lifecycle-history, asset-observation and robust anomaly endpoints; they are read-only and bounded.

## Open

Start the API using the normal [quick-start](README.md#quick-start) instructions, then open:

```text
http://127.0.0.1:8000/console
```

The default API host binds to loopback. The Docker Compose template also publishes the API only at `127.0.0.1:8000`. Do not bind the console to a public interface without a separately reviewed authentication and network architecture.

## Authentication and browser security

The console page is a static shell and does not expose asset data by itself. The data API continues to require `X-API-Key`. The operator enters the API key in the page and the JavaScript keeps it in a module-scoped variable only:

- No cookies, `localStorage`, `sessionStorage`, URL parameters, browser history or dashboard JSON contain the key.
- The input is cleared after a successful connection; the key remains only in page memory until disconnect or page close.
- All requests are same-origin HTTPS/HTTP requests to the API. The console makes no third-party requests, external CDN calls or analytics calls.
- The HTML response sets a restrictive Content Security Policy (`default-src 'none'`, self-only script/style/connect, no objects, no framing), `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` and `Cache-Control: no-store`.
- Static assets are bundled into the Python distribution and served from the same origin.

This design avoids persisting the shared API key, but it does not replace a user identity provider, per-user RBAC, session expiry, MFA or managed device posture. Anyone able to access the page and obtain the API key can use the API with that key. Use only from a trusted administrative workstation and a protected network.

## Digital-twin interpretation

The displayed risk is the current deterministic BARI PI rule projection for the latest qualifying sample in each metric/unit group. Statistics are descriptive over the selected lookback and quality threshold. Freshness is computed from the source observation timestamp and operator-selected stale threshold. The inspection section summarizes the number of linked inspections and latest linked risk; it does not display image pixels or claim that the model is validated.

No displayed state is a calibrated operational alarm, proof of equipment health, safety condition, permission to work or authorization to control a physical asset. Operators must use approved site procedures and independent control/safety systems.

## Packaging and verification

The HTML, CSS and JavaScript live under `src/bari_pi/console/` and are included in built wheels via package-data configuration. The API mounts the assets at `/console/assets` and serves the page at `/console`. Automated tests verify the response security headers, local assets, absence of browser credential persistence, spatial viewer selectors and that API data endpoints still reject unauthenticated requests.
