import unittest
from datetime import datetime, timezone

from bari_pi.core import Domain, Observation
from bari_pi.digital_twin import DigitalTwinProjector, RiskLevel
from bari_pi.scenarios import build_scenario


class DigitalTwinProjectionTests(unittest.TestCase):
    def setUp(self):
        self.projector = DigitalTwinProjector()
        self.now = datetime.now(timezone.utc)

    def test_baseline_scenario_is_normal_across_all_domains(self):
        states = [self.projector.project(event, self.now) for event in build_scenario("baseline", self.now)]
        self.assertEqual(len(states), 3)
        self.assertTrue(all(state.risk_level == RiskLevel.NORMAL for state in states))

    def test_degraded_scenario_produces_warnings(self):
        states = [self.projector.project(event, self.now) for event in build_scenario("degraded", self.now)]
        self.assertTrue(all(state.risk_level == RiskLevel.WARNING for state in states))

    def test_critical_scenario_produces_critical_states(self):
        states = [self.projector.project(event, self.now) for event in build_scenario("critical", self.now)]
        self.assertTrue(all(state.risk_level == RiskLevel.CRITICAL for state in states))

    def test_unknown_metric_does_not_assume_safe(self):
        event = Observation("e1", Domain.TELECOM, "site-1", "unknown_metric", 1, "unit", self.now)
        state = self.projector.project(event, self.now)
        self.assertEqual(state.risk_level, RiskLevel.UNKNOWN)

    def test_unit_mismatch_does_not_assume_safe(self):
        event = Observation("e1", Domain.ROBOTICS, "robot-1", "battery", 80, "celsius", self.now)
        state = self.projector.project(event, self.now)
        self.assertEqual(state.risk_level, RiskLevel.UNKNOWN)

    def test_scenario_name_is_validated(self):
        with self.assertRaises(ValueError):
            build_scenario("unregistered", self.now)


if __name__ == "__main__":
    unittest.main()
