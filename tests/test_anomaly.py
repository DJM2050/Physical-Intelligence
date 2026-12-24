import unittest
from datetime import datetime, timedelta, timezone

from bari_pi.anomaly import TelemetryPoint, analyze_robust_anomalies


class RobustTelemetryAnomalyTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)

    def samples(self, values, start=0):
        return [
            TelemetryPoint(
                float(value),
                self.now - timedelta(hours=24) + timedelta(minutes=start + index),
            )
            for index, value in enumerate(values)
        ]

    def test_mad_baseline_flags_high_outlier_and_preserves_normal_sample(self):
        baseline = self.samples([9, 9, 10, 10, 11, 11, 10, 10, 9, 11])
        current = self.samples([10, 35], start=1000)
        result = analyze_robust_anomalies(baseline, current, threshold=3.5, minimum_baseline_samples=10)
        self.assertEqual(result.baseline_status, "ready")
        self.assertEqual(result.scale_method, "mad")
        self.assertEqual(result.baseline_median, 10.0)
        self.assertEqual(result.current_count, 2)
        self.assertEqual(result.anomaly_count, 1)
        self.assertFalse(result.points[0].is_anomaly)
        self.assertTrue(result.points[1].is_anomaly)
        self.assertEqual(result.points[1].direction, "high")
        self.assertGreater(abs(result.points[1].score), 3.5)
        self.assertEqual(result.points[1].reason, "robust_mad_threshold_exceeded")

    def test_low_outlier_direction_and_timestamp_order_are_deterministic(self):
        baseline = self.samples([20, 21, 20, 20, 19, 20, 21, 20, 19, 20])
        current = [
            TelemetryPoint(0.0, self.now),
            TelemetryPoint(20.0, self.now - timedelta(minutes=1)),
        ]
        result = analyze_robust_anomalies(baseline, current)
        self.assertEqual([point.observed_at for point in result.points], sorted(point.observed_at for point in result.points))
        low = next(point for point in result.points if point.value == 0.0)
        self.assertTrue(low.is_anomaly)
        self.assertEqual(low.direction, "low")

    def test_iqr_fallback_is_used_when_mad_is_zero(self):
        baseline = self.samples([0, 0, 0, 0, 1, 1, 1, 1, 1, 1])
        current = self.samples([20], start=1000)
        result = analyze_robust_anomalies(baseline, current, threshold=3.5)
        self.assertEqual(result.scale_method, "iqr")
        self.assertEqual(result.baseline_status, "ready")
        self.assertEqual(result.anomaly_count, 1)
        self.assertEqual(result.points[0].direction, "high")

    def test_constant_baseline_uses_explicit_zero_variance_semantics(self):
        baseline = self.samples([10] * 10)
        current = self.samples([10, 11, 9], start=1000)
        result = analyze_robust_anomalies(baseline, current)
        self.assertEqual(result.scale_method, "zero_variance")
        self.assertEqual(result.anomaly_count, 2)
        self.assertFalse(result.points[0].is_anomaly)
        self.assertTrue(result.points[1].is_anomaly)
        self.assertIsNone(result.points[1].score)
        self.assertEqual(result.points[1].reason, "zero_variance_baseline_deviation")

    def test_insufficient_baseline_fails_closed_and_does_not_label_outliers(self):
        result = analyze_robust_anomalies(
            self.samples([10, 11]),
            self.samples([999]),
            minimum_baseline_samples=3,
        )
        self.assertEqual(result.baseline_status, "insufficient_baseline")
        self.assertEqual(result.anomaly_count, 0)
        self.assertFalse(result.points[0].is_anomaly)
        self.assertIsNone(result.points[0].score)
        self.assertEqual(result.points[0].reason, "insufficient_baseline")

    def test_rejects_invalid_samples_thresholds_and_unbounded_inputs(self):
        with self.assertRaises(ValueError):
            TelemetryPoint(True, self.now)
        with self.assertRaises(ValueError):
            TelemetryPoint(float("nan"), self.now)
        with self.assertRaises(ValueError):
            TelemetryPoint(10, datetime(2026, 12, 24, 12, 0))
        valid = self.samples([1, 2, 3])
        for kwargs in (
            {"threshold": True},
            {"threshold": 0.5},
            {"threshold": float("inf")},
            {"minimum_baseline_samples": True},
            {"minimum_baseline_samples": 2},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                analyze_robust_anomalies(valid, [], **kwargs)
        with self.assertRaises(ValueError):
            analyze_robust_anomalies(valid * 7000, [])

if __name__ == "__main__":
    unittest.main()
