import json
import math
import unittest
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from bari_pi_nav2_bridge.mission_protocol import Nav2Mission


class Nav2MissionContractTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.payload = {
            "mission_id": str(uuid4()),
            "robot_id": "bari-tb3-sim-01",
            "frame_id": "map",
            "target_x": 1.25,
            "target_y": -0.5,
            "target_yaw": math.pi / 2,
            "simulation_only": True,
            "expires_at": (self.now + timedelta(minutes=5)).isoformat(),
            "status": "claimed",
        }

    def test_valid_api_mission_maps_to_nav2_contract(self):
        mission = Nav2Mission.from_api(self.payload, now=self.now)
        self.assertEqual(mission.mission_id, self.payload["mission_id"])
        self.assertEqual(mission.robot_id, "bari-tb3-sim-01")
        self.assertEqual(mission.frame_id, "map")
        self.assertEqual(mission.target_x, 1.25)
        self.assertTrue(mission.simulation_only)

    def test_non_simulation_non_map_and_unclaimed_missions_are_rejected(self):
        with self.assertRaises(ValueError):
            Nav2Mission.from_api(dict(self.payload, simulation_only=False), now=self.now)
        with self.assertRaises(ValueError):
            Nav2Mission.from_api(dict(self.payload, frame_id="odom"), now=self.now)
        with self.assertRaises(ValueError):
            Nav2Mission.from_api(dict(self.payload, status="queued"), now=self.now)

    def test_expired_and_naive_timestamp_missions_are_rejected(self):
        expired = dict(self.payload, expires_at=(self.now - timedelta(seconds=1)).isoformat())
        with self.assertRaises(ValueError):
            Nav2Mission.from_api(expired, now=self.now)
        naive = dict(self.payload, expires_at="2026-12-23T10:00:00")
        with self.assertRaises(ValueError):
            Nav2Mission.from_api(naive, now=self.now)

    def test_non_finite_and_out_of_bounds_goals_are_rejected(self):
        with self.assertRaises(ValueError):
            Nav2Mission.from_api(dict(self.payload, target_x=float("nan")), now=self.now)
        with self.assertRaises(ValueError):
            Nav2Mission.from_api(dict(self.payload, target_y=100), now=self.now)

    def test_malformed_uuid_or_missing_contract_fields_are_rejected(self):
        with self.assertRaises(ValueError):
            Nav2Mission.from_api(dict(self.payload, mission_id="not-a-uuid"), now=self.now)
        incomplete = dict(self.payload)
        del incomplete["target_yaw"]
        with self.assertRaises(ValueError):
            Nav2Mission.from_api(incomplete, now=self.now)


if __name__ == "__main__":
    unittest.main()
