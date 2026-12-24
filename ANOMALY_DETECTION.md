# BARI PI — Robust Asset Telemetry Anomaly Analysis

## Purpose

BARI PI's asset anomaly endpoint detects statistical deviations in recent telemetry by comparing the current lookback window with a separate, preceding baseline window for each asset, metric and engineering unit. It uses deterministic median/MAD scoring, an IQR scale fallback and explicit zero-variance semantics.

This is a statistical screening capability. It is not a trained predictive-maintenance model, fault diagnosis, calibrated alarm, remaining-useful-life model, causal explanation or safety function.

## API

```http
GET /v1/assets/{asset_id}/anomalies?lookback_hours=24&baseline_hours=168&minimum_baseline_samples=10&threshold=3.5&min_quality=0.5
X-API-Key: <secret>
```

All parameters are bounded:

| Parameter | Default | Range | Meaning |
|---|---:|---:|---|
| `lookback_hours` | 24 | 1–720 | Recent evaluation window |
| `baseline_hours` | 168 | 24–8760 | Historical window immediately before the lookback |
| `minimum_baseline_samples` | 10 | 3–1000 | Minimum number of valid historical samples per metric/unit |
| `threshold` | 3.5 | 1–10 | Absolute modified-Z threshold |
| `min_quality` | 0.5 | 0–1 | Minimum stored observation quality |

The query reads only records linked to the requested canonical asset UUID. It considers at most 20,000 baseline and 5,000 current observations, and at most 100 metric/unit groups. The result exposes truncation and invalid timestamp counts. Only anomalies (not every current point) are included in each metric's `anomalies` list, capped at 500 entries per metric. A metric with too few baseline samples is reported as `insufficient_baseline` and produces no anomaly classifications.

## Method

For each metric and unit:

1. The median of the historical baseline is the robust center.
2. The median absolute deviation (MAD) is calculated. When non-zero, the modified Z-score is:

   `0.67448975 × (current_value − median) / MAD`

3. When MAD is zero but the interquartile range is non-zero, the IQR-derived scale is used.
4. When both MAD and IQR-derived scale are effectively zero, the baseline is treated as constant. A value equal to the baseline median is not anomalous; any different value is flagged with a null numeric score and reason `zero_variance_baseline_deviation`.
5. An evaluated point is flagged when the absolute score is at least the configured threshold. High and low deviations are labeled separately.

The baseline window ends when the current lookback begins; current samples do not leak into baseline estimation. This separation reduces temporal leakage, but does not guarantee independence across correlated devices, sites or operating regimes.

## Interpretation

An anomaly means only that a sample is statistically unusual relative to the selected historical window under this method. It does not identify the cause or establish a physical defect. Seasonal load, maintenance, sensor replacement, calibration changes, weather, configuration changes and normal operating modes can all create valid deviations.

Operators should:
- verify source units, sensor quality, timestamps and asset mapping;
- compare results with work orders, operating state and independently measured evidence;
- calibrate baseline period and thresholds by asset class and operating regime;
- investigate persistent or abrupt shifts before changing an operating procedure;
- use approved human review and independent site safety procedures.

Do not use this endpoint to automatically dispatch a robot, reconfigure a network, switch power, change HVAC, isolate equipment or authorize field work. It has no control path.

## Validation

The pure-Python tests cover MAD scoring, IQR fallback, constant-baseline behavior, insufficient-sample handling, input bounds and invalid values. API tests cover asset scoping, quality filtering, baseline/current separation, authentication, empty results and parameter limits. CI validates the synthetic test cases only; representative operational datasets, threshold calibration and site acceptance remain external.
