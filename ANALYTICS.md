# BARI PI — Historical Analytics

This guide covers the read-only observation analytics and digital-twin history endpoints. All examples use synthetic/reference records and require the API key.

## Historical digital-twin state replay

GET /v1/twin/history reconstructs the rules-based state for each persisted observation and returns the results in observation-time order.

```bash
curl --fail-with-body \
  -H "X-API-Key: $BARI_PI_API_KEY" \
  "$BARI_PI_API_BASE_URL/v1/twin/history?domain=telecom&source_id=site-lab-01&start=2026-12-22T00:00:00Z&end=2026-12-23T00:00:00Z&limit=500"
```

The date window is timezone-aware, start-inclusive and end-exclusive, and cannot exceed 31 days. The response returns up to 500 states and indicates truncation. It reconstructs the current rules against historical observations; it does not preserve the exact historical rule version or constitute an event-sourced state ledger.

## UTC time-series aggregation

GET /v1/analytics/timeseries groups observations by domain, asset/source, metric, unit and UTC bucket. Each point contains sample count, minimum, maximum, mean and latest observed value.

```bash
curl --fail-with-body \
  -H "X-API-Key: $BARI_PI_API_KEY" \
  "$BARI_PI_API_BASE_URL/v1/analytics/timeseries?domain=facilities&source_id=rack-lab-01&metric=inlet_temperature&start=2026-12-22T00:00:00Z&end=2026-12-23T00:00:00Z&bucket_minutes=60"
```

The range is limited to 31 days. The database scan is capped at 20,000 rows and the response at 5,000 bucket points. The minimum quality defaults to 0.5. Buckets use UTC boundaries and are start-inclusive/end-exclusive.

## Explainable robust anomaly review

GET /v1/analytics/anomalies compares recent readings with a preceding, non-overlapping baseline for each domain/source/metric/unit series.

```bash
curl --fail-with-body \
  -H "X-API-Key: $BARI_PI_API_KEY" \
  "$BARI_PI_API_BASE_URL/v1/analytics/anomalies?domain=telecom&source_id=site-lab-01&metric=cabinet_temperature&window_hours=24&baseline_hours=168&min_samples=5&threshold=3.5"
```

The detector uses the historical median and median absolute deviation (MAD). An interquartile-range estimate is used as a robust scale fallback where useful. The signed score is the reading deviation from the baseline median divided by the robust scale. A positive score is above the median; a negative score is below it. The detector flags absolute scores at or above the configured threshold (default 3.5). Higher magnitude is not necessarily higher operational risk: domain-specific operating limits and the direction of harm still matter.

A zero-dispersion baseline is handled explicitly. A differing reading is returned with severity "review" and a null normalized score rather than inventing a finite z-score. A series without enough good-quality baseline points is skipped and counted. The observation scan is capped at 20,000 recently ingested rows and the response at 500 findings; truncation is reported.

## Important interpretation limits

- These endpoints require X-API-Key and must not be exposed publicly.
- The analytics are deterministic descriptive/statistical functions, not trained predictive-maintenance models.
- Median/MAD scores are not universal fault probabilities. Seasonal, mode-dependent, maintenance and load effects can invalidate a baseline.
- Unit consistency is part of the series key; different units are never combined.
- The quality cutoff does not replace device identity, calibration, plausibility validation or sensor-health checks.
- The historical state endpoint re-runs current illustrative rules and must not be read as a record of the exact rule or policy active when the observation arrived.
- No endpoint creates work orders, approves actions, changes mission states, publishes ROS messages or controls equipment.
- Findings are not alarms, diagnoses, safety states or maintenance instructions. Qualified domain owners must review data lineage and operating context.
