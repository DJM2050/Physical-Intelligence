import unittest

from bari_pi.spatial import parse_spatial_pose


class SpatialPoseTests(unittest.TestCase):
    def setUp(self):
        self.pose = {
            "frame_id": "site-map",
            "position": {"x": 1.25, "y": -2.5, "z": 3.0},
            "orientation": {"x": 0.0, "y": 0.0, "z": 0.0, "w": 1.0},
        }

    def test_missing_pose_is_unplaced(self):
        self.assertIsNone(parse_spatial_pose({"building": "DC-01"}))

    def test_valid_pose_is_normalized_and_serializable(self):
        parsed = parse_spatial_pose({"spatial_pose": {
            **self.pose,
            "orientation": {"x": 0.0, "y": 0.0, "z": 0.0, "w": 0.999},
        }})
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.frame_id, "site-map")
        self.assertAlmostEqual(parsed.x, 1.25)
        self.assertAlmostEqual(parsed.qw, 1.0)
        self.assertAlmostEqual(
            parsed.qx**2 + parsed.qy**2 + parsed.qz**2 + parsed.qw**2,
            1.0,
        )
        self.assertEqual(parsed.as_dict()["position"]["z"], 3.0)

    def test_rejects_unknown_shape_and_unbounded_coordinates(self):
        cases = [
            {"spatial_pose": {**self.pose, "unexpected": True}},
            {"spatial_pose": {"frame_id": "site-map", "position": {"x": 1, "y": 2}, "orientation": self.pose["orientation"]}},
            {"spatial_pose": {"frame_id": "site-map", "position": {"x": True, "y": 0, "z": 0}, "orientation": self.pose["orientation"]}},
            {"spatial_pose": {"frame_id": "site-map", "position": {"x": float("inf"), "y": 0, "z": 0}, "orientation": self.pose["orientation"]}},
            {"spatial_pose": {"frame_id": "site-map", "position": {"x": 10_000_001, "y": 0, "z": 0}, "orientation": self.pose["orientation"]}},
            {"spatial_pose": {"frame_id": "site-map", "position": self.pose["position"], "orientation": {"x": 0, "y": 0, "z": 0, "w": 0}}},
            {"spatial_pose": {"frame_id": "site-map", "position": self.pose["position"], "orientation": {"x": 0, "y": 0, "z": 0, "w": 2}}},
            {"spatial_pose": {"frame_id": " " , "position": self.pose["position"], "orientation": self.pose["orientation"]}},
        ]
        for value in cases:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    parse_spatial_pose(value)

    def test_rejects_non_object_location_or_pose(self):
        with self.assertRaises(ValueError):
            parse_spatial_pose([])
        with self.assertRaises(ValueError):
            parse_spatial_pose({"spatial_pose": "site-map"})


if __name__ == "__main__":
    unittest.main()
