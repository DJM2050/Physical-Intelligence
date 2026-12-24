import unittest
import uuid
from datetime import datetime, timedelta, timezone

from bari_pi.core import (
    ActionClass, Approval, Domain, Observation, PolicyEngine, SimulationExecutor
)


class PhysicalIntelligenceTests(unittest.TestCase):
    def setUp(self):
        self.policy = PolicyEngine()
        self.now = datetime.now(timezone.utc)

    def test_observation_requires_timezone(self):
        event = Observation("e1", Domain.ROBOTICS, "r1", "battery", 80, "%", datetime.now())
        with self.assertRaises(ValueError):
            event.validate()

    def test_quality_range_is_validated(self):
        event = Observation("e1", Domain.ROBOTICS, "r1", "battery", 80, "%", self.now, 1.5)
        with self.assertRaises(ValueError):
            event.validate()

    def test_non_finite_observation_is_rejected(self):
        event = Observation("e1", Domain.ROBOTICS, "r1", "battery", float("nan"), "percent", self.now)
        with self.assertRaises(ValueError):
            event.validate()

    def test_observation_asset_identity_requires_a_canonical_uuid(self):
        valid_asset_id = str(uuid.uuid4())
        event = Observation(
            "asset-event", Domain.TELECOM, "CABINET-01", "temperature", 40.0,
            "celsius", self.now, asset_id=valid_asset_id,
        )
        event.validate()
        for invalid in ("not-a-uuid", "12345678-1234-1234-1234-123456789012-extra", 123):
            with self.subTest(asset_id=invalid):
                invalid_event = Observation(
                    "asset-event-invalid", Domain.TELECOM, "CABINET-01", "temperature",
                    40.0, "celsius", self.now, asset_id=invalid,
                )
                with self.assertRaises(ValueError):
                    invalid_event.validate()

    def test_naive_policy_clock_is_rejected(self):
        with self.assertRaises(ValueError):
            self.policy.decide("inspect", "asset-1", ActionClass.OBSERVE, now=datetime.now())

    def test_non_consequential_action_allowed(self):
        decision = self.policy.decide("record", "sensor-1", ActionClass.OBSERVE, now=self.now)
        self.assertTrue(decision.allowed)

    def test_consequential_action_denied_without_approval(self):
        decision = self.policy.decide("move_robot", "robot-1", ActionClass.CONSEQUENTIAL, now=self.now)
        self.assertFalse(decision.allowed)

    def test_exact_scope_approval_allows_simulated_action(self):
        approval = Approval("ap-1", "move_robot", "robot-1", "operator-1", self.now + timedelta(minutes=2))
        decision = self.policy.decide("move_robot", "robot-1", ActionClass.CONSEQUENTIAL, approval, self.now)
        self.assertTrue(decision.allowed)
        self.assertEqual(SimulationExecutor().execute(decision)["execution"], "SIMULATED")

    def test_wrong_target_approval_fails_closed(self):
        approval = Approval("ap-1", "move_robot", "robot-2", "operator-1", self.now + timedelta(minutes=2))
        decision = self.policy.decide("move_robot", "robot-1", ActionClass.CONSEQUENTIAL, approval, self.now)
        self.assertFalse(decision.allowed)

    def test_expired_approval_fails_closed(self):
        approval = Approval("ap-1", "move_robot", "robot-1", "operator-1", self.now - timedelta(seconds=1))
        decision = self.policy.decide("move_robot", "robot-1", ActionClass.CONSEQUENTIAL, approval, self.now)
        self.assertFalse(decision.allowed)

    def test_executor_rejects_denied_decision(self):
        decision = self.policy.decide("move_robot", "robot-1", ActionClass.CONSEQUENTIAL, now=self.now)
        with self.assertRaises(PermissionError):
            SimulationExecutor().execute(decision)


if __name__ == "__main__":
    unittest.main()
