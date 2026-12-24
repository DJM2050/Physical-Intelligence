import unittest
from datetime import datetime, timezone

from bari_pi.core import Domain
from bari_pi.vision import (
    BoundingBox,
    Detection,
    InspectionFrame,
    InspectionRisk,
    Severity,
    evaluate_inspection,
)


class VisionInspectionTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.box = BoundingBox(0.1, 0.1, 0.5, 0.6)

    def frame(self, domain, detections):
        return InspectionFrame(
            frame_id="frame-001",
            domain=domain,
            source_id="asset-01",
            captured_at=self.now,
            image_width=1920,
            image_height=1080,
            model_id="synthetic-detector",
            model_version="fixture-1",
            detections=tuple(detections),
        )

    def test_telecom_cable_damage_is_critical(self):
        frame = self.frame(Domain.TELECOM, [Detection("damaged_cable", 0.92, self.box)])
        result = evaluate_inspection(frame, evaluated_at=self.now)
        self.assertEqual(result.risk, InspectionRisk.CRITICAL)
        self.assertEqual(result.findings[0].severity, Severity.CRITICAL)

    def test_facility_hot_spot_is_critical(self):
        frame = self.frame(Domain.FACILITIES, [Detection("hot_spot", 0.88, self.box)])
        result = evaluate_inspection(frame, evaluated_at=self.now)
        self.assertEqual(result.risk, InspectionRisk.CRITICAL)

    def test_robot_restricted_zone_finding_is_critical(self):
        frame = self.frame(Domain.ROBOTICS, [Detection("person_in_restricted_zone", 0.81, self.box)])
        result = evaluate_inspection(frame, evaluated_at=self.now)
        self.assertEqual(result.risk, InspectionRisk.CRITICAL)

    def test_unknown_detection_is_not_assumed_safe(self):
        frame = self.frame(Domain.TELECOM, [Detection("unmapped_object", 0.95, self.box)])
        result = evaluate_inspection(frame, evaluated_at=self.now)
        self.assertEqual(result.risk, InspectionRisk.UNKNOWN)
        self.assertEqual(result.findings[0].severity, Severity.UNCLASSIFIED)

    def test_low_confidence_detection_is_filtered(self):
        frame = self.frame(Domain.TELECOM, [Detection("corrosion", 0.50, self.box)])
        result = evaluate_inspection(frame, evaluated_at=self.now)
        self.assertEqual(result.risk, InspectionRisk.NORMAL)
        self.assertEqual(result.findings, ())

    def test_unsupported_class_is_domain_specific(self):
        frame = self.frame(Domain.FACILITIES, [Detection("damaged_cable", 0.99, self.box)])
        result = evaluate_inspection(frame, evaluated_at=self.now)
        self.assertEqual(result.risk, InspectionRisk.UNKNOWN)

    def test_invalid_bounding_box_and_confidence_are_rejected(self):
        with self.assertRaises(ValueError):
            Detection("corrosion", 0.9, BoundingBox(0.8, 0.2, 0.3, 0.9)).validate()
        with self.assertRaises(ValueError):
            Detection("corrosion", float("nan"), self.box).validate()

    def test_naive_capture_timestamp_is_rejected(self):
        frame = InspectionFrame(
            frame_id="frame-002",
            domain=Domain.TELECOM,
            source_id="site-01",
            captured_at=datetime.now(),
            image_width=1920,
            image_height=1080,
            model_id="detector",
            model_version="1",
            detections=(),
        )
        with self.assertRaises(ValueError):
            evaluate_inspection(frame)


if __name__ == "__main__":
    unittest.main()
