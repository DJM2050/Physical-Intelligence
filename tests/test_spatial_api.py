import os
import tempfile
import unittest

from fastapi.testclient import TestClient

from bari_pi.api import create_app


class SpatialSceneApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app(
            f"sqlite:///{os.path.join(self.tmp.name, 'spatial-scene.db')}",
            "spatial-test-key",
        )
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.headers = {"X-API-Key": "spatial-test-key"}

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

    def create_asset(self, tag, *, site="site-spatial", location=None, parent=None):
        response = self.client.post(
            "/v1/assets",
            headers=self.headers,
            json={
                "domain": "facilities",
                "site_id": site,
                "asset_tag": tag,
                "name": tag,
                "asset_type": "equipment",
                "parent_asset_id": parent,
                "location": location if location is not None else {},
                "metadata": {},
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_scene_classifies_placed_unplaced_and_different_frame_assets(self):
        placed_location = {
            **self.pose("site-map", 10, 20, 1),
            "spatial_geometry": {
                "primitive": "box",
                "dimensions": {"x": 2.0, "y": 1.0, "z": 2.5},
            },
        }
        placed = self.create_asset("RACK-01", location=placed_location)
        different = self.create_asset("CAMERA-01", location=self.pose("robot-odom", 2, 3, 4))
        unplaced = self.create_asset("ROOM-01", location={"building": "DC-01"})
        self.create_asset("OTHER-SITE", site="site-other", location=self.pose("site-map"))

        response = self.client.get(
            "/v1/sites/site-spatial/spatial-scene?frame_id=site-map",
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["total"], 3)
        self.assertEqual(data["returned_count"], 3)
        self.assertEqual(data["placed_count"], 1)
        self.assertEqual(data["different_frame_count"], 1)
        self.assertEqual(data["unplaced_count"], 1)
        items = {item["asset_id"]: item for item in data["assets"]}
        self.assertEqual(items[placed["asset_id"]]["placement_status"], "placed")
        self.assertEqual(items[placed["asset_id"]]["spatial_pose"]["position"], {"x": 10.0, "y": 20.0, "z": 1.0})
        self.assertEqual(items[placed["asset_id"]]["spatial_geometry"], {
            "primitive": "box",
            "dimensions": {"x": 2.0, "y": 1.0, "z": 2.5},
        })
        self.assertEqual(items[different["asset_id"]]["placement_status"], "different_frame")
        self.assertIsNone(items[different["asset_id"]]["spatial_pose"])
        self.assertEqual(items[different["asset_id"]]["declared_frame_id"], "robot-odom")
        self.assertEqual(items[unplaced["asset_id"]]["placement_status"], "unplaced")

    def test_static_and_unplaced_pose_provenance_is_explicit(self):
        static_asset = self.create_asset("STATIC-POSE-01", location=self.pose("site-map", 4, 5, 1))
        unplaced_asset = self.create_asset("UNPLACED-POSE-01", location={"building": "DC-01"})
        response = self.client.get(
            "/v1/sites/site-spatial/spatial-scene?frame_id=site-map",
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200, response.text)
        items = {item["asset_id"]: item for item in response.json()["assets"]}
        self.assertEqual(items[static_asset["asset_id"]]["pose_source"], "asset_location")
        self.assertIsNone(items[static_asset["asset_id"]]["pose_observed_at"])
        self.assertEqual(items[unplaced_asset["asset_id"]]["pose_source"], "none")
        self.assertIsNone(items[unplaced_asset["asset_id"]]["spatial_pose"])
    def test_scene_uses_parent_hierarchy_as_metadata_without_inventing_transform(self):
        parent = self.create_asset("ROOM-02", location=self.pose("site-map", 5, 5, 0))
        child = self.create_asset(
            "RACK-02",
            location=self.pose("site-map", 7, 8, 1),
            parent=parent["asset_id"],
        )
        scene = self.client.get(
            "/v1/sites/site-spatial/spatial-scene?frame_id=site-map",
            headers=self.headers,
        )
        self.assertEqual(scene.status_code, 200, scene.text)
        items = {item["asset_id"]: item for item in scene.json()["assets"]}
        self.assertEqual(items[child["asset_id"]]["parent_asset_id"], parent["asset_id"])
        self.assertEqual(items[child["asset_id"]]["spatial_pose"]["position"]["x"], 7.0)

    def test_retired_assets_are_excluded_unless_requested(self):
        asset = self.create_asset("RETIRED-01", location=self.pose("site-map"))
        retired = self.client.post(
            f"/v1/assets/{asset['asset_id']}/retire",
            headers=self.headers,
            json={"reason": "test retirement"},
        )
        self.assertEqual(retired.status_code, 200, retired.text)

        default = self.client.get(
            "/v1/sites/site-spatial/spatial-scene?frame_id=site-map",
            headers=self.headers,
        )
        self.assertEqual(default.json()["total"], 0)
        inclusive = self.client.get(
            "/v1/sites/site-spatial/spatial-scene?frame_id=site-map&include_retired=true",
            headers=self.headers,
        )
        self.assertEqual(inclusive.status_code, 200, inclusive.text)
        self.assertEqual(inclusive.json()["total"], 1)
        self.assertEqual(inclusive.json()["assets"][0]["status"], "retired")

    def test_spatial_scene_auth_pagination_and_query_bounds(self):
        self.create_asset("RACK-A", location=self.pose("site-map"))
        self.create_asset("RACK-B", location=self.pose("site-map"))

        self.assertEqual(
            self.client.get("/v1/sites/site-spatial/spatial-scene?frame_id=site-map").status_code,
            401,
        )
        invalid_limit = self.client.get(
            "/v1/sites/site-spatial/spatial-scene?frame_id=site-map&limit=501",
            headers=self.headers,
        )
        self.assertEqual(invalid_limit.status_code, 422)
        missing_frame = self.client.get(
            "/v1/sites/site-spatial/spatial-scene",
            headers=self.headers,
        )
        self.assertEqual(missing_frame.status_code, 422)

        page = self.client.get(
            "/v1/sites/site-spatial/spatial-scene?frame_id=site-map&limit=1&offset=1",
            headers=self.headers,
        )
        self.assertEqual(page.status_code, 200, page.text)
        self.assertEqual(page.json()["total"], 2)
        self.assertEqual(page.json()["returned_count"], 1)
        self.assertEqual(page.json()["offset"], 1)

    def test_asset_write_rejects_invalid_spatial_geometry(self):
        invalid_geometries = [
            {"primitive": "mesh", "uri": "model.glb"},
            {"primitive": "box", "dimensions": {"x": 1, "y": 2, "z": 0}},
            {"primitive": "cylinder", "radius": -1, "height": 2},
        ]
        for index, geometry in enumerate(invalid_geometries):
            with self.subTest(geometry=geometry):
                response = self.client.post(
                    "/v1/assets",
                    headers=self.headers,
                    json={
                        "domain": "facilities",
                        "site_id": "site-spatial",
                        "asset_tag": "BAD-GEOMETRY-" + str(index),
                        "name": "Bad geometry",
                        "asset_type": "equipment",
                        "location": {"spatial_geometry": geometry},
                        "metadata": {},
                    },
                )
                self.assertEqual(response.status_code, 422, response.text)
    def test_asset_write_rejects_invalid_spatial_pose(self):
        invalid_location = self.pose("site-map")
        invalid_location["spatial_pose"]["orientation"] = {
            "x": 0.0, "y": 0.0, "z": 0.0, "w": 2.0,
        }
        response = self.client.post(
            "/v1/assets",
            headers=self.headers,
            json={
                "domain": "facilities",
                "site_id": "site-spatial",
                "asset_tag": "BAD-POSE",
                "name": "Bad pose",
                "asset_type": "equipment",
                "location": invalid_location,
                "metadata": {},
            },
        )
        self.assertEqual(response.status_code, 422, response.text)


if __name__ == "__main__":
    unittest.main()
