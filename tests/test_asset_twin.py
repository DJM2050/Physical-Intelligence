import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from bari_pi.api import create_app


class AssetDigitalTwinApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "asset-twin.db")
        self.app = create_app(f"sqlite:///{self.db_path}", "asset-twin-test-key")
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.headers = {"X-API-Key": "asset-twin-test-key"}
        asset = self.client.post(
            "/v1/assets",
            headers=self.headers,
            json={
                "domain": "facilities",
                "site_id": "site-dc-01",
                "asset_tag": "RACK-017",
                "name": "Rack 017",
                "asset_type": "rack",
                "parent_asset_id": None,
                "location": {"building": "DC-01", "room": "R2"},
                "metadata": {"criticality": "high"},
            },
        )
        self.assertEqual(asset.status_code, 201, asset.text)
        self.asset = asset.json()
        self.asset_id = self.asset["asset_id"]
        self.source_id = self.asset["asset_tag"]

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.temp_dir.cleanup()

    def post_observation(self, event_id, metric, value, observed_at, *, quality=0.99, unit="celsius"):
        return self.client.post(
            "/v1/observations",
            headers=self.headers,
            json={
                "event_id": event_id,
                "asset_id": self.asset_id,
                "domain": "facilities",
                "source_id": self.source_id,
                "metric": metric,
                "value": value,
                "unit": unit,
                "observed_at": observed_at.isoformat(),
                "quality": quality,
            },
        )

    def test_asset_digital_twin_combines_metric_history_freshness_and_inspection(self):
        now = datetime.now(timezone.utc)
        for event_id, metric, value, age, quality, unit in (
            ("rack-temp-1", "inlet_temperature", 29.0, 130, 0.99, "celsius"),
            ("rack-temp-2", "inlet_temperature", 34.0, 125, 0.95, "celsius"),
            ("rack-temp-low-quality", "inlet_temperature", 60.0, 120, 0.10, "celsius"),
            ("rack-humidity-1", "relative_humidity", 82.0, 128, 0.90, "percent"),
        ):
            created = self.post_observation(
                event_id, metric, value, now - timedelta(minutes=age),
                quality=quality, unit=unit,
            )
            self.assertEqual(created.status_code, 201, created.text)

        inspection = self.client.post(
            "/v1/inspections/evaluate",
            headers=self.headers,
            json={
                "frame_id": "frame-rack-017",
                "asset_id": self.asset_id,
                "domain": "facilities",
                "source_id": self.source_id,
                "captured_at": now.isoformat(),
                "image_width": 1920,
                "image_height": 1080,
                "model_id": "bari-inspection-ci",
                "model_version": "1.0.0",
                "minimum_confidence": 0.4,
                "detections": [{
                    "label": "hot_spot",
                    "confidence": 0.96,
                    "bounding_box": {
                        "x_min": 0.1,
                        "y_min": 0.1,
                        "x_max": 0.5,
                        "y_max": 0.5,
                    },
                }],
            },
        )
        self.assertEqual(inspection.status_code, 201, inspection.text)
        self.assertEqual(inspection.json()["asset_id"], self.asset_id)

        response = self.client.get(
            f"/v1/assets/{self.asset_id}/digital-twin?lookback_hours=24&stale_after_minutes=30",
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()
        self.assertEqual(report["asset"]["asset_id"], self.asset_id)
        self.assertEqual(report["observations_considered"], 3)
        self.assertEqual(report["metric_count"], 2)
        self.assertTrue(report["truncated"] is False)
        self.assertEqual(report["inspection_count"], 1)
        self.assertEqual(report["latest_inspection_risk"], "critical")
        by_metric = {item["metric"]: item for item in report["metrics"]}
        temperature = by_metric["inlet_temperature"]
        self.assertEqual(temperature["sample_count"], 2)
        self.assertEqual(temperature["minimum"], 29.0)
        self.assertEqual(temperature["maximum"], 34.0)
        self.assertEqual(temperature["mean"], 31.5)
        self.assertEqual(temperature["latest_value"], 34.0)
        self.assertEqual(temperature["risk_level"], "critical")
        self.assertEqual(temperature["freshness"], "stale")
        humidity = by_metric["relative_humidity"]
        self.assertEqual(humidity["risk_level"], "unknown")
        self.assertEqual(humidity["freshness"], "stale")
        self.assertEqual(report["risk_counts"]["critical"], 1)
        self.assertEqual(report["risk_counts"]["unknown"], 1)
        self.assertIn("not calibrated alarms", report["interpretation"])

        twin_state = self.client.get(
            "/v1/twin/state?domain=facilities", headers=self.headers
        )
        self.assertEqual(twin_state.status_code, 200, twin_state.text)
        linked_states = [item for item in twin_state.json() if item["asset_id"] == self.asset_id]
        self.assertEqual(len(linked_states), 4)

    def test_asset_digital_twin_is_authenticated_bounded_and_handles_empty_assets(self):
        unauthorized = self.client.get(f"/v1/assets/{self.asset_id}/digital-twin")
        self.assertEqual(unauthorized.status_code, 401)

        empty = self.client.get(
            f"/v1/assets/{self.asset_id}/digital-twin", headers=self.headers
        )
        self.assertEqual(empty.status_code, 200, empty.text)
        self.assertEqual(empty.json()["observations_considered"], 0)
        self.assertEqual(empty.json()["metric_count"], 0)
        self.assertEqual(empty.json()["inspection_count"], 0)
        self.assertEqual(empty.json()["latest_inspection_risk"], None)
        self.assertEqual(empty.json()["risk_counts"]["unknown"], 0)

        unknown = self.client.get(
            "/v1/assets/00000000-0000-0000-0000-000000000000/digital-twin",
            headers=self.headers,
        )
        self.assertEqual(unknown.status_code, 404)
        invalid_lookback = self.client.get(
            f"/v1/assets/{self.asset_id}/digital-twin?lookback_hours=721",
            headers=self.headers,
        )
        self.assertEqual(invalid_lookback.status_code, 422)
        invalid_quality = self.client.get(
            f"/v1/assets/{self.asset_id}/digital-twin?min_quality=1.5",
            headers=self.headers,
        )
        self.assertEqual(invalid_quality.status_code, 422)


if __name__ == "__main__":
    unittest.main()
