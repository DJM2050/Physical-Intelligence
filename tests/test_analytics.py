import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from bari_pi.analytics import aggregate_observation_timeseries, detect_observation_anomalies


class RobustObservationAnalyticsTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)

    def observation(self, event_id, hours_ago, value, *, quality=1.0, source="asset-01"):
        return SimpleNamespace(
            event_id=event_id,
            domain="telecom",
            source_id=source,
            metric="cabinet_temperature",
            unit="celsius",
            value=value,
            quality=quality,
            observed_at=self.now - timedelta(hours=hours_ago),
        )

    def test_detects_high_deviation_against_prior_robust_baseline(self):
        rows = [
            self.observation(f"base-{index}", 48 + index, value)
            for index, value in enumerate((9.0, 9.5, 10.0, 10.5, 11.0))
        ]
        rows.append(self.observation("recent-spike", 1, 18.0))

        result = detect_observation_anomalies(
            rows, now=self.now, window_hours=24, baseline_hours=168, min_samples=5
        )

        self.assertEqual(result["series_evaluated"], 1)
        self.assertEqual(result["anomaly_count"], 1)
        finding = result["anomalies"][0]
        self.assertEqual(finding["event_id"], "recent-spike")
        self.assertEqual(finding["direction"], "above_baseline")
        self.assertEqual(finding["severity"], "high")
        self.assertGreater(finding["robust_z_score"], 7.0)
        self.assertIn("historical median", finding["explanation"])
        self.assertIn("no control action", finding["action"])

    def test_zero_dispersion_baseline_returns_review_without_fake_score(self):
        rows = [self.observation(f"flat-{index}", 48 + index, 42.0) for index in range(5)]
        rows.append(self.observation("step-change", 1, 50.0))
        result = detect_observation_anomalies(rows, now=self.now)

        self.assertEqual(result["anomaly_count"], 1)
        finding = result["anomalies"][0]
        self.assertEqual(finding["severity"], "review")
        self.assertIsNone(finding["robust_z_score"])
        self.assertEqual(finding["baseline_robust_scale"], 0.0)

    def test_insufficient_baseline_and_low_quality_samples_are_skipped(self):
        rows = [
            self.observation("b1", 48, 9.0),
            self.observation("b2", 49, 10.0),
            self.observation("b3-low-quality", 50, 11.0, quality=0.1),
            self.observation("candidate", 1, 50.0),
        ]
        result = detect_observation_anomalies(
            rows, now=self.now, min_samples=3, min_quality=0.5
        )
        self.assertEqual(result["series_evaluated"], 0)
        self.assertEqual(result["series_skipped_insufficient_baseline"], 1)
        self.assertEqual(result["baseline_observations_considered"], 2)
        self.assertEqual(result["anomaly_count"], 0)

    def test_series_are_isolated_by_source_and_unit(self):
        rows = [
            self.observation(f"a-{index}", 48 + index, value, source="asset-a")
            for index, value in enumerate((9.0, 9.5, 10.0, 10.5, 11.0))
        ]
        rows.extend([
            self.observation(f"b-{index}", 48 + index, value, source="asset-b")
            for index, value in enumerate((100.0, 100.5, 101.0, 101.5, 102.0))
        ])
        rows.append(self.observation("a-spike", 1, 18.0, source="asset-a"))
        rows.append(self.observation("b-normal", 1, 101.0, source="asset-b"))

        result = detect_observation_anomalies(rows, now=self.now)
        self.assertEqual(result["series_evaluated"], 2)
        self.assertEqual([item["event_id"] for item in result["anomalies"]], ["a-spike"])

    def test_out_of_window_and_future_observations_are_excluded(self):
        rows = [
            self.observation(f"base-{index}", 48 + index, value)
            for index, value in enumerate((9.0, 9.5, 10.0, 10.5, 11.0))
        ]
        rows.append(self.observation("too-old", 300, 99.0))
        rows.append(self.observation("outside-evaluation-window", 30, 99.0))
        future = self.observation("future", -1, 99.0)
        rows.append(future)

        result = detect_observation_anomalies(rows, now=self.now)
        self.assertEqual(result["anomaly_count"], 0)
        self.assertEqual(result["evaluation_observations_considered"], 0)

    def test_timeseries_buckets_aggregate_each_asset_metric_and_quality(self):
        start = self.now - timedelta(hours=6)
        rows = [
            self.observation("sample-1", 5, 10.0, source="asset-a"),
            self.observation("sample-2", 5, 14.0, source="asset-a"),
            self.observation("sample-3", 4, 12.0, source="asset-a"),
            self.observation("sample-low", 5, 900.0, quality=0.1, source="asset-a"),
            self.observation("sample-other", 5, 100.0, source="asset-b"),
        ]
        result = aggregate_observation_timeseries(
            rows, start=start, end=self.now, bucket_minutes=60, min_quality=0.5
        )
        self.assertEqual(result["series_count"], 2)
        self.assertEqual(result["point_count"], 3)
        asset_a = [point for point in result["points"] if point["source_id"] == "asset-a"]
        self.assertEqual(asset_a[0]["sample_count"], 2)
        self.assertEqual(asset_a[0]["minimum"], 10.0)
        self.assertEqual(asset_a[0]["maximum"], 14.0)
        self.assertEqual(asset_a[0]["mean"], 12.0)
        self.assertEqual(result["observations_considered"], 4)

    def test_timeseries_uses_start_inclusive_end_exclusive_and_bounds_output(self):
        start = self.now - timedelta(hours=5)
        rows = [
            self.observation("at-start", 5, 1.0),
            self.observation("inside", 4, 2.0),
            self.observation("at-end", 0, 3.0),
        ]
        result = aggregate_observation_timeseries(
            rows, start=start, end=self.now, bucket_minutes=60, limit=1
        )
        self.assertEqual(result["observations_considered"], 2)
        self.assertEqual(result["point_count"], 2)
        self.assertEqual(result["returned_count"], 1)
        self.assertTrue(result["truncated"])

    def test_timeseries_rejects_reversed_time_range(self):
        with self.assertRaises(ValueError):
            aggregate_observation_timeseries(
                [], start=self.now, end=self.now - timedelta(minutes=1)
            )

    def test_analytics_parameters_are_validated_outside_the_api(self):
        with self.assertRaises(ValueError):
            detect_observation_anomalies([], now=self.now, threshold=float("nan"))
        with self.assertRaises(ValueError):
            detect_observation_anomalies([], now=self.now, min_samples=1)
        with self.assertRaises(ValueError):
            aggregate_observation_timeseries(
                [], start=self.now - timedelta(hours=1), end=self.now, bucket_minutes=0
            )
        with self.assertRaises(ValueError):
            aggregate_observation_timeseries(
                [], start=self.now - timedelta(hours=1), end=self.now, limit=6000
            )

    def test_result_limit_is_bounded_and_reported(self):
        rows = [
            self.observation(f"base-{index}", 48 + index, value)
            for index, value in enumerate((9.0, 9.5, 10.0, 10.5, 11.0))
        ]
        rows.extend(self.observation(f"spike-{index}", index + 1, 30.0 + index) for index in range(4))
        result = detect_observation_anomalies(rows, now=self.now, limit=2)
        self.assertEqual(result["anomaly_count"], 4)
        self.assertEqual(result["returned_count"], 2)
        self.assertTrue(result["truncated"])


if __name__ == "__main__":
    unittest.main()
