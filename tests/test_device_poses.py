import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from bari_pi.api import create_app
from bari_pi.db import AssetPoseSampleRow


class DevicePoseApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app(
            f"sqlite:///{os.path.join(self.tmp.name, 'device-poses.db')}",
            "pose-admin-key",
        )
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.admin = {"X-API-Key": "pose-admin-key"}
        self.asset = self.client.post(
            "/v1/assets",
            headers=self.admin,
            json={
                "domain": "facilities",
                "site_id": "pose-site-01",
                "asset_tag": "RACK-POSE-01",
                "name": "Rack Pose 01",
                "asset_type": "rack",
                "location": {
                    "spatial_pose": self.pose("site-map", 1, 2, 0)["spatial_pose"],
                    "spatial_geometry": {
                        "primitive": "box",
                        "dimensions": {"x": 2.0, "y": 1.0, "z": 2.5},
                    },
                },
                "metadata": {},
            },
        ).json()
        issued = self.client.post(
            "/v1/device-credentials",
            headers=self.admin,
            json={
                "device_id": "gateway-rack-01",
                "site_id": "pose-site-01",
                "domain": "facilities",
                "source_id": "RACK-POSE-01",
                "asset_id": self.asset["asset_id"],
                "expires_at": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
            },
        )
        self.assertEqual(issued.status_code, 201, issued.text)
        self.credential_id = issued.json()["credential_id"]
        self.device_token = issued.json()["device_token"]
        self.device_headers = {"X-Device-Token": self.device_token}

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.tmp.cleanup()

    @staticmethod
    def pose(frame_id, x=1.0, y=2.0, z=3.0):
        return {
            "spatial_pose": {
                "frame_id": frame_id,
                "position": {"x": x, "y": y, "z": z},
                "orientation": {"x": 0.0, "y": 0.0, "z": 0.0, "w": 1.0},
            }
        }

    def pose_payload(self, event_id, *, frame="site-map", x=10.0, observed_at=None, quality=1.0):
        return {
            "event_id": event_id,
            "observed_at": (observed_at or datetime.now(timezone.utc)).isoformat(),
            "spatial_pose": self.pose(frame, x=x, y=20.0, z=2.0)["spatial_pose"],
            "quality": quality,
        }

    def submit_pose(self, payload):
        return self.client.post(
            "/v1/device-poses",
            headers=self.device_headers,
            json=payload,
        )

    def test_device_pose_is_authenticated_asset_scoped_and_idempotent(self):
        payload = self.pose_payload("rack-pose-event-001")
        unauthenticated = self.client.post("/v1/device-poses", json=payload)
        self.assertEqual(unauthenticated.status_code, 401)

        accepted = self.submit_pose(payload)
        self.assertEqual(accepted.status_code, 201, accepted.text)
        data = accepted.json()
        self.assertEqual(data["asset_id"], self.asset["asset_id"])
        self.assertEqual(data["credential_id"], self.credential_id)
        self.assertEqual(data["device_id"], "gateway-rack-01")
        self.assertEqual(data["spatial_pose"]["frame_id"], "site-map")
        self.assertEqual(data["spatial_pose"]["position"]["x"], 10.0)

        replay = self.submit_pose(payload)
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(replay.json()["event_id"], data["event_id"])

        changed = dict(payload)
        changed["spatial_pose"] = self.pose("site-map", x=11.0)["spatial_pose"]
        conflict = self.submit_pose(changed)
        self.assertEqual(conflict.status_code, 409)

        with self.app.state.session_factory() as session:
            rows = list(session.query(AssetPoseSampleRow).all())
        self.assertEqual(len(rows), 1)

    def test_pose_sample_records_exact_credential_version_after_rotation(self):
        rotated = self.client.post(
            f"/v1/device-credentials/{self.credential_id}/rotate",
            headers=self.admin,
            json={"expires_at": (datetime.now(timezone.utc) + timedelta(days=10)).isoformat()},
        )
        self.assertEqual(rotated.status_code, 200, rotated.text)
        replacement = rotated.json()
        old_sample = self.submit_pose(self.pose_payload("pose-before-rotation"))
        self.assertEqual(old_sample.status_code, 401)
        self.device_token = replacement["device_token"]
        self.device_headers = {"X-Device-Token": self.device_token}
        new_sample = self.submit_pose(self.pose_payload("pose-after-rotation"))
        self.assertEqual(new_sample.status_code, 201, new_sample.text)
        self.assertEqual(new_sample.json()["credential_id"], replacement["credential_id"])
        self.assertNotEqual(new_sample.json()["credential_id"], self.credential_id)
        with self.app.state.session_factory() as session:
            row = session.get(AssetPoseSampleRow, "pose-after-rotation")
        self.assertEqual(row.credential_id, replacement["credential_id"])
    def test_pose_history_is_chronological_filtered_and_bounded(self):
        now = datetime.now(timezone.utc)
        older = self.pose_payload("pose-history-001", x=4.0, observed_at=now - timedelta(seconds=3))
        newer = self.pose_payload("pose-history-002", x=8.0, observed_at=now - timedelta(seconds=1))
        other_frame = self.pose_payload(
            "pose-history-003",
            frame="robot-odom",
            x=12.0,
            observed_at=now - timedelta(seconds=2),
        )
        for payload in (newer, other_frame, older):
            response = self.submit_pose(payload)
            self.assertEqual(response.status_code, 201, response.text)

        history = self.client.get(
            f"/v1/assets/{self.asset['asset_id']}/pose-history",
            headers=self.admin,
        )
        self.assertEqual(history.status_code, 200, history.text)
        data = history.json()
        self.assertEqual(data["total"], 3)
        self.assertEqual(
            [pose["event_id"] for pose in data["poses"]],
            ["pose-history-001", "pose-history-003", "pose-history-002"],
        )

        site_map = self.client.get(
            f"/v1/assets/{self.asset['asset_id']}/pose-history?frame_id=site-map&limit=1&offset=1",
            headers=self.admin,
        )
        self.assertEqual(site_map.status_code, 200, site_map.text)
        self.assertEqual(site_map.json()["total"], 2)
        self.assertEqual(site_map.json()["poses"][0]["event_id"], "pose-history-002")

        start_utc = now.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        start = self.client.get(
            f"/v1/assets/{self.asset['asset_id']}/pose-history?start={start_utc}",
            headers=self.admin,
        )
        self.assertEqual(start.status_code, 200, start.text)
        self.assertEqual(start.json()["total"], 0)

        unauthenticated = self.client.get(
            f"/v1/assets/{self.asset['asset_id']}/pose-history"
        )
        self.assertEqual(unauthenticated.status_code, 401)

    def test_latest_device_pose_overrides_static_pose_and_frame_mismatch_is_not_hidden(self):
        first = self.submit_pose(self.pose_payload("pose-latest-001", frame="site-map", x=15.0))
        self.assertEqual(first.status_code, 201, first.text)

        scene = self.client.get(
            "/v1/sites/pose-site-01/spatial-scene?frame_id=site-map",
            headers=self.admin,
        )
        self.assertEqual(scene.status_code, 200, scene.text)
        asset = scene.json()["assets"][0]
        self.assertEqual(asset["pose_source"], "telemetry")
        self.assertEqual(asset["pose_quality"], 1.0)
        self.assertEqual(asset["spatial_pose"]["position"]["x"], 15.0)
        self.assertIsNotNone(asset["pose_observed_at"])

        later = self.submit_pose(self.pose_payload("pose-latest-002", frame="robot-odom", x=25.0))
        self.assertEqual(later.status_code, 201, later.text)

        old_frame = self.client.get(
            "/v1/sites/pose-site-01/spatial-scene?frame_id=site-map",
            headers=self.admin,
        ).json()["assets"][0]
        self.assertEqual(old_frame["pose_source"], "telemetry")
        self.assertEqual(old_frame["placement_status"], "different_frame")
        self.assertIsNone(old_frame["spatial_pose"])

        new_frame = self.client.get(
            "/v1/sites/pose-site-01/spatial-scene?frame_id=robot-odom",
            headers=self.admin,
        ).json()["assets"][0]
        self.assertEqual(new_frame["placement_status"], "placed")
        self.assertEqual(new_frame["spatial_pose"]["position"]["x"], 25.0)

    def test_pose_quality_rejects_boolean_non_numeric_and_out_of_range_values(self):
        for value in (True, False, -0.01, 1.01, "NaN", "Infinity", "not-a-number"):
            with self.subTest(quality=value):
                response = self.submit_pose(self.pose_payload(
                    "invalid-quality-" + str(value), quality=value,
                ))
                self.assertEqual(response.status_code, 422, response.text)
    def test_pose_quality_summarizes_same_frame_motion_and_sampling_gaps(self):
        now = datetime.now(timezone.utc)
        samples = [
            self.pose_payload("quality-001", frame="site-map", x=0.0, observed_at=now - timedelta(seconds=9), quality=1.0),
            self.pose_payload("quality-002", frame="site-map", x=4.0, observed_at=now - timedelta(seconds=7), quality=1.0),
            self.pose_payload("quality-003", frame="site-map", x=10.0, observed_at=now - timedelta(seconds=4), quality=0.9),
            self.pose_payload("quality-004", frame="robot-odom", x=100.0, observed_at=now - timedelta(seconds=2), quality=0.9),
            self.pose_payload("quality-005", frame="robot-odom", x=104.0, observed_at=now - timedelta(seconds=1), quality=0.2),
        ]
        for payload in samples:
            result = self.submit_pose(payload)
            self.assertEqual(result.status_code, 201, result.text)

        summary = self.client.get(
            f"/v1/assets/{self.asset['asset_id']}/pose-quality?min_quality=0.8&max_speed_mps=1.9",
            headers=self.admin,
        )
        self.assertEqual(summary.status_code, 200, summary.text)
        data = summary.json()
        self.assertEqual(data["sample_count"], 5)
        self.assertEqual(data["valid_timestamp_count"], 5)
        self.assertEqual(data["below_quality_threshold_count"], 1)
        self.assertEqual(data["frame_counts"], {"site-map": 3, "robot-odom": 2})
        self.assertEqual(data["frame_transition_count"], 1)
        self.assertEqual(data["interval_count"], 2)
        self.assertAlmostEqual(data["mean_interval_seconds"], 2.5)
        self.assertAlmostEqual(data["mean_speed_mps"], 2.0)
        self.assertAlmostEqual(data["max_speed_mps"], 2.0)
        self.assertEqual(data["above_speed_threshold_count"], 2)
        self.assertEqual(data["angular_rate_sample_count"], 2)
        self.assertIsNotNone(data["mean_quality"])
        metrics = self.client.get("/metrics", headers=self.admin)
        self.assertEqual(metrics.status_code, 200, metrics.text)
        self.assertIn("bari_pi_asset_pose_samples_total 5", metrics.text)
        self.assertIn("bari_pi_assets_with_pose_total 1", metrics.text)
        self.assertIn("bari_pi_asset_pose_quality_mean 0.8", metrics.text)
        self.assertNotIn("gateway-rack-01", metrics.text)
        self.assertNotIn(self.asset["asset_id"], metrics.text)

    def test_pose_quality_is_authenticated_bounded_and_empty_safe(self):
        unauthorized = self.client.get(f"/v1/assets/{self.asset['asset_id']}/pose-quality")
        self.assertEqual(unauthorized.status_code, 401)
        empty = self.client.get(
            f"/v1/assets/{self.asset['asset_id']}/pose-quality",
            headers=self.admin,
        )
        self.assertEqual(empty.status_code, 200, empty.text)
        self.assertEqual(empty.json()["sample_count"], 0)
        self.assertIsNone(empty.json()["mean_speed_mps"])
        self.assertIsNone(empty.json()["max_angular_rate_rad_s"])
        oversized = self.client.get(
            f"/v1/assets/{self.asset['asset_id']}/pose-quality?limit=5001",
            headers=self.admin,
        )
        self.assertEqual(oversized.status_code, 422)
        unknown = self.client.get(
            "/v1/assets/00000000-0000-0000-0000-000000000001/pose-quality",
            headers=self.admin,
        )
        self.assertEqual(unknown.status_code, 404)
    def test_pose_rejects_invalid_pose_and_retired_asset(self):
        invalid = self.pose_payload("pose-invalid-001")
        invalid["spatial_pose"]["orientation"] = {"x": 0.0, "y": 0.0, "z": 0.0, "w": 2.0}
        self.assertEqual(self.submit_pose(invalid).status_code, 422)

        retired = self.client.post(
            f"/v1/assets/{self.asset['asset_id']}/retire",
            headers=self.admin,
            json={"reason": "retire for pose test"},
        )
        self.assertEqual(retired.status_code, 200, retired.text)
        response = self.submit_pose(self.pose_payload("pose-retired-001"))
        self.assertEqual(response.status_code, 409)


if __name__ == "__main__":
    unittest.main()
