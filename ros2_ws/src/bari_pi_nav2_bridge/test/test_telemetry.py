import math
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from bari_pi_nav2_bridge.telemetry import nav2_feedback_to_device_pose_payload, nav2_feedback_to_payload


def ros_duration(seconds, nanoseconds=0):
    return SimpleNamespace(sec=seconds, nanosec=nanoseconds)


class Nav2TelemetryAdapterTests(unittest.TestCase):
    def test_feedback_is_mapped_to_bounded_api_payload(self):
        feedback = SimpleNamespace(
            current_pose=SimpleNamespace(
                pose=SimpleNamespace(
                    position=SimpleNamespace(x=1.25, y=-0.5),
                    orientation=SimpleNamespace(x=0.0, y=0.0, z=math.sqrt(0.5), w=math.sqrt(0.5)),
                )
            ),
            navigation_time=ros_duration(12, 500_000_000),
            estimated_time_remaining=ros_duration(4, 250_000_000),
            number_of_recoveries=2,
            distance_remaining=3.75,
            position_tracking_error=0.12,
            heading_tracking_error=-0.08,
        )
        observed = datetime(2026, 12, 23, 15, 0, tzinfo=timezone.utc)
        result = nav2_feedback_to_payload(
            feedback,
            worker_id="nav2-worker-01",
            sequence=7,
            observed_at=observed,
        )
        self.assertEqual(result["worker_id"], "nav2-worker-01")
        self.assertEqual(result["sequence"], 7)
        self.assertEqual(result["distance_remaining_m"], 3.75)
        self.assertEqual(result["navigation_time_s"], 12.5)
        self.assertEqual(result["estimated_time_remaining_s"], 4.25)
        self.assertEqual(result["number_of_recoveries"], 2)
        self.assertAlmostEqual(result["current_x"], 1.25)
        self.assertAlmostEqual(result["current_y"], -0.5)
        self.assertAlmostEqual(result["current_yaw_rad"], math.pi / 2)

    def test_missing_optional_fields_are_allowed_when_a_measurement_exists(self):
        result = nav2_feedback_to_payload(
            SimpleNamespace(distance_remaining=0.5),
            worker_id="worker-a",
            sequence=1,
        )
        self.assertEqual(result["distance_remaining_m"], 0.5)
        self.assertIsNone(result["current_x"])

    def test_non_finite_feedback_is_rejected(self):
        with self.assertRaises(ValueError):
            nav2_feedback_to_payload(
                SimpleNamespace(distance_remaining=float("nan")),
                worker_id="worker-a",
                sequence=1,
            )

    def test_invalid_duration_recoveries_and_sequence_are_rejected(self):
        with self.assertRaises(ValueError):
            nav2_feedback_to_payload(
                SimpleNamespace(navigation_time=ros_duration(-1)),
                worker_id="worker-a",
                sequence=1,
            )
        with self.assertRaises(ValueError):
            nav2_feedback_to_payload(
                SimpleNamespace(number_of_recoveries=-1, distance_remaining=1.0),
                worker_id="worker-a",
                sequence=1,
            )
        with self.assertRaises(ValueError):
            nav2_feedback_to_payload(
                SimpleNamespace(distance_remaining=1.0),
                worker_id="worker-a",
                sequence=True,
            )

    def test_feedback_without_measurements_is_rejected(self):
        with self.assertRaises(ValueError):
            nav2_feedback_to_payload(
                SimpleNamespace(),
                worker_id="worker-a",
                sequence=1,
            )


    def test_device_pose_adapter_preserves_declared_frame_and_normalizes_quaternion(self):
        feedback = SimpleNamespace(
            current_pose=SimpleNamespace(
                header=SimpleNamespace(frame_id="map"),
                pose=SimpleNamespace(
                    position=SimpleNamespace(x=1.25, y=-0.5, z=0.2),
                    orientation=SimpleNamespace(x=0.0, y=0.0, z=0.0, w=0.999),
                ),
            )
        )
        observed = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)
        result = nav2_feedback_to_device_pose_payload(
            feedback, event_id="mission-01:3", quality=0.95, observed_at=observed,
        )
        self.assertEqual(result["event_id"], "mission-01:3")
        self.assertEqual(result["observed_at"], observed.isoformat())
        self.assertEqual(result["quality"], 0.95)
        self.assertEqual(result["spatial_pose"]["frame_id"], "map")
        self.assertAlmostEqual(result["spatial_pose"]["position"]["z"], 0.2)
        self.assertAlmostEqual(result["spatial_pose"]["orientation"]["w"], 1.0)

    def test_device_pose_adapter_rejects_missing_frame_pose_or_bad_quality(self):
        base_pose = SimpleNamespace(
            header=SimpleNamespace(frame_id="map"),
            pose=SimpleNamespace(
                position=SimpleNamespace(x=1.0, y=2.0, z=0.0),
                orientation=SimpleNamespace(x=0.0, y=0.0, z=0.0, w=1.0),
            ),
        )
        with self.assertRaises(ValueError):
            nav2_feedback_to_device_pose_payload(
                SimpleNamespace(current_pose=SimpleNamespace(pose=base_pose.pose)),
                event_id="missing-frame",
            )
        with self.assertRaises(ValueError):
            nav2_feedback_to_device_pose_payload(
                SimpleNamespace(current_pose=SimpleNamespace(header=base_pose.header, pose=None)),
                event_id="missing-pose",
            )
        for quality in (True, -0.1, 1.1, float("nan"), float("inf"), "bad"):
            with self.subTest(quality=quality):
                with self.assertRaises(ValueError):
                    nav2_feedback_to_device_pose_payload(
                        SimpleNamespace(current_pose=base_pose),
                        event_id="bad-quality",
                        quality=quality,
                    )

    def test_device_pose_adapter_rejects_invalid_quaternion_and_timestamp(self):
        invalid_pose = SimpleNamespace(
            header=SimpleNamespace(frame_id="map"),
            pose=SimpleNamespace(
                position=SimpleNamespace(x=1.0, y=2.0, z=0.0),
                orientation=SimpleNamespace(x=0.0, y=0.0, z=0.0, w=2.0),
            ),
        )
        with self.assertRaises(ValueError):
            nav2_feedback_to_device_pose_payload(
                SimpleNamespace(current_pose=invalid_pose), event_id="bad-quaternion",
            )
        valid_pose = SimpleNamespace(
            header=SimpleNamespace(frame_id="map"),
            pose=SimpleNamespace(
                position=SimpleNamespace(x=1.0, y=2.0, z=0.0),
                orientation=SimpleNamespace(x=0.0, y=0.0, z=0.0, w=1.0),
            ),
        )
        with self.assertRaises(ValueError):
            nav2_feedback_to_device_pose_payload(
                SimpleNamespace(current_pose=valid_pose),
                event_id="naive-time",
                observed_at=datetime(2026, 12, 24, 10, 0),
            )
    def test_device_pose_adapter_preserves_frame_and_normalizes_quaternion(self):
        feedback = SimpleNamespace(
            current_pose=SimpleNamespace(
                header=SimpleNamespace(frame_id="map"),
                pose=SimpleNamespace(
                    position=SimpleNamespace(x=1.25, y=-0.5, z=0.2),
                    orientation=SimpleNamespace(x=0.0, y=0.0, z=0.0, w=0.999),
                ),
            )
        )
        observed = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)
        result = nav2_feedback_to_device_pose_payload(
            feedback, event_id="mission-01:3", quality=0.95, observed_at=observed,
        )
        self.assertEqual(result["event_id"], "mission-01:3")
        self.assertEqual(result["observed_at"], observed.isoformat())
        self.assertEqual(result["quality"], 0.95)
        self.assertEqual(result["spatial_pose"]["frame_id"], "map")
        self.assertAlmostEqual(result["spatial_pose"]["position"]["z"], 0.2)
        self.assertAlmostEqual(result["spatial_pose"]["orientation"]["w"], 1.0)

    def test_device_pose_adapter_rejects_missing_frame_and_pose(self):
        pose = SimpleNamespace(
            position=SimpleNamespace(x=1.0, y=2.0, z=0.0),
            orientation=SimpleNamespace(x=0.0, y=0.0, z=0.0, w=1.0),
        )
        with self.assertRaises(ValueError):
            nav2_feedback_to_device_pose_payload(
                SimpleNamespace(current_pose=SimpleNamespace(pose=pose)),
                event_id="missing-frame",
            )
        with self.assertRaises(ValueError):
            nav2_feedback_to_device_pose_payload(
                SimpleNamespace(current_pose=SimpleNamespace(header=SimpleNamespace(frame_id="map"))),
                event_id="missing-pose",
            )

    def test_device_pose_adapter_rejects_bad_quality_quaternion_and_timestamp(self):
        valid = SimpleNamespace(
            current_pose=SimpleNamespace(
                header=SimpleNamespace(frame_id="map"),
                pose=SimpleNamespace(
                    position=SimpleNamespace(x=1.0, y=2.0, z=0.0),
                    orientation=SimpleNamespace(x=0.0, y=0.0, z=0.0, w=1.0),
                ),
            )
        )
        for quality in (True, -0.1, 1.1, float("nan"), float("inf"), "bad"):
            with self.subTest(quality=quality):
                with self.assertRaises(ValueError):
                    nav2_feedback_to_device_pose_payload(valid, event_id="bad-quality", quality=quality)
        bad_quaternion = SimpleNamespace(
            current_pose=SimpleNamespace(
                header=SimpleNamespace(frame_id="map"),
                pose=SimpleNamespace(
                    position=SimpleNamespace(x=1.0, y=2.0, z=0.0),
                    orientation=SimpleNamespace(x=0.0, y=0.0, z=0.0, w=2.0),
                ),
            )
        )
        with self.assertRaises(ValueError):
            nav2_feedback_to_device_pose_payload(bad_quaternion, event_id="bad-quaternion")
        with self.assertRaises(ValueError):
            nav2_feedback_to_device_pose_payload(
                valid, event_id="naive-time", observed_at=datetime(2026, 12, 24, 10, 0),
            )
if __name__ == "__main__":
    unittest.main()
