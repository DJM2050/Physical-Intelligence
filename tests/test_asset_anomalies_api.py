import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from bari_pi.api import create_app


class AssetAnomalyApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = os.path.join(self.temp_dir.name, "asset-anomaly.db")
        self.app = create_app(f"sqlite:///{db_path}", "anomaly-test-key")
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.headers = {"X-API-Key": "anomaly-test-key"}
        asset = self.client.post(
            "/v1/assets",
            headers=self.headers,
            json={
                "domain": "telecom",
                "site_id": "site-tel-01",
                "asset_tag": "CABINET-009",
                "name": "Cabinet 009",
                "asset_type": "cabinet",
                "parent_asset_id": None,
                "location": {"site": "SITE-01"},
                "metadata": {},
            },
        )
        self.assertEqual(asset.status_code, 201, asset.text)
        self.asset_id = asset.json()["asset_id"]
        self.source_id = asset.json()["asset_tag"]
        self.now = datetime.now(timezone.utc)

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.temp_dir.cleanup()

    def post_sample(self, event_id, value, observed_at, quality=0.99):
        return self.client.post(
            "/v1/observations",
            headers=self.headers,
            json={
                "event_id": event_id,
                "asset_id": self.asset_id,
                "domain": "telecom",
                "source_id": self.source_id,
                "metric": "cabinet_temperature",
                "value": value,
                "unit": "celsius",
                "observed_at": observed_at.isoformat(),
                "quality": quality,
            },
        )

    def test_asset_anomaly_endpoint_scores_recent_outliers_against_prior_baseline(self):
        baseline_values = [9, 9, 10, 10, 11, 11, 10, 10, 9, 11]
        for index, value in enumerate(baseline_values):
            created = self.post_sample(
                f"baseline-{index}",
                value,
                self.now - timedelta(days=2) + timedelta(minutes=index),
            )
            self.assertEqual(created.status_code, 201, created.text)
        normal = self.post_sample("current-normal", 10, self.now - timedelta(minutes=50))
        outlier = self.post_sample("current-outlier", 35, self.now - timedelta(minutes=30))
        low_quality = self.post_sample("current-low-quality", 99, self.now - timedelta(minutes=20), quality=0.1)
        for response in (normal, outlier, low_quality):
            self.assertEqual(response.status_code, 201, response.text)

        response = self.client.get(
            f"/v1/assets/{self.asset_id}/anomalies?lookback_hours=24&baseline_hours=168&minimum_baseline_samples=10&threshold=3.5&min_quality=0.5",
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()
        self.assertEqual(report["baseline_sample_count"], 10)
        self.assertEqual(report["current_sample_count"], 2)
        self.assertEqual(report["metric_count"], 1)
        self.assertEqual(report["anomaly_count"], 1)
        metric = report["metrics"][0]
        self.assertEqual(metric["baseline_status"], "ready")
        self.assertEqual(metric["baseline_median"], 10.0)
        self.assertEqual(metric["scale_method"], "mad")
        self.assertEqual(metric["anomaly_count"], 1)
        self.assertTrue(metric["anomalies"][0]["is_anomaly"])
        self.assertEqual(metric["anomalies"][0]["direction"], "high")
        self.assertEqual(metric["anomalies"][0]["value"], 35.0)
        self.assertIn("not trained predictive-maintenance", report["interpretation"])

    def test_insufficient_baseline_is_reported_without_false_anomaly(self):
        self.post_sample("small-baseline-1", 10, self.now - timedelta(days=2))
        self.post_sample("small-baseline-2", 11, self.now - timedelta(days=2, minutes=-1))
        self.post_sample("current-large", 100, self.now - timedelta(minutes=10))
        response = self.client.get(
            f"/v1/assets/{self.asset_id}/anomalies?minimum_baseline_samples=10",
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200, response.text)
        metric = response.json()["metrics"][0]
        self.assertEqual(metric["baseline_status"], "insufficient_baseline")
        self.assertEqual(metric["anomaly_count"], 0)
        self.assertEqual(metric["anomalies"], [])

    def test_empty_asset_anomaly_result_is_valid_and_read_only(self):
        response = self.client.get(
            f"/v1/assets/{self.asset_id}/anomalies",
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["metric_count"], 0)
        self.assertEqual(response.json()["anomaly_count"], 0)
        self.assertFalse(response.json()["truncated"])

    def test_authentication_asset_scope_and_query_limits(self):
        missing_key = self.client.get(f"/v1/assets/{self.asset_id}/anomalies")
        self.assertEqual(missing_key.status_code, 401)
        unknown = self.client.get(
            "/v1/assets/00000000-0000-0000-0000-000000000000/anomalies",
            headers=self.headers,
        )
        self.assertEqual(unknown.status_code, 404)
        for query in (
            "?lookback_hours=721",
            "?baseline_hours=23",
            "?minimum_baseline_samples=2",
            "?threshold=10.5",
            "?min_quality=1.5",
        ):
            with self.subTest(query=query):
                response = self.client.get(
                    f"/v1/assets/{self.asset_id}/anomalies{query}",
                    headers=self.headers,
                )
                self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
