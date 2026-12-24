import json
import os
import tempfile
import unittest
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from bari_pi.api import create_app


class AssetRegistryApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "assets.db")
        self.app = create_app(f"sqlite:///{self.db_path}", "asset-test-secret")
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.headers = {"X-API-Key": "asset-test-secret"}

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.tmp.cleanup()

    def create_asset(self, *, tag="SITE-01-RACK-01", parent=None, domain="facilities", site="site-01", metadata=None):
        return self.client.post(
            "/v1/assets",
            json={
                "domain": domain,
                "site_id": site,
                "asset_tag": tag,
                "name": tag.replace("-", " "),
                "asset_type": "rack",
                "parent_asset_id": parent,
                "location": {"building": "DC-01", "floor": "2"},
                "metadata": metadata or {"vendor": "synthetic", "criticality": "medium"},
            },
            headers=self.headers,
        )

    def test_asset_crud_hierarchy_and_soft_retirement(self):
        root = self.create_asset(tag="SITE-01-ROOM-01")
        self.assertEqual(root.status_code, 201, root.text)
        root_data = root.json()
        self.assertEqual(root_data["status"], "active")
        self.assertIsNone(root_data["parent_asset_id"])

        child = self.create_asset(tag="SITE-01-RACK-01", parent=root_data["asset_id"])
        self.assertEqual(child.status_code, 201, child.text)
        child_id = child.json()["asset_id"]

        children = self.client.get(
            f"/v1/assets/{root_data['asset_id']}/children", headers=self.headers
        )
        self.assertEqual(children.status_code, 200, children.text)
        self.assertEqual(children.json()["total"], 1)
        self.assertEqual(children.json()["assets"][0]["asset_id"], child_id)

        changed = self.client.patch(
            f"/v1/assets/{child_id}",
            json={"name": "Core rack A", "metadata": {"owner": "Facilities"}},
            headers=self.headers,
        )
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertEqual(changed.json()["name"], "Core rack A")
        self.assertEqual(changed.json()["metadata"]["owner"], "Facilities")

        cycle = self.client.patch(
            f"/v1/assets/{root_data['asset_id']}",
            json={"parent_asset_id": child_id},
            headers=self.headers,
        )
        self.assertEqual(cycle.status_code, 409, cycle.text)

        blocked_parent_retire = self.client.post(
            f"/v1/assets/{root_data['asset_id']}/retire",
            json={"reason": "decommissioned"},
            headers=self.headers,
        )
        self.assertEqual(blocked_parent_retire.status_code, 409)

        retired_child = self.client.post(
            f"/v1/assets/{child_id}/retire",
            json={"reason": "replaced during maintenance"},
            headers=self.headers,
        )
        self.assertEqual(retired_child.status_code, 200, retired_child.text)
        self.assertEqual(retired_child.json()["status"], "retired")
        self.assertIsNotNone(retired_child.json()["retired_at"])

        retired_root = self.client.post(
            f"/v1/assets/{root_data['asset_id']}/retire",
            json={"reason": "site retired"},
            headers=self.headers,
        )
        self.assertEqual(retired_root.status_code, 200, retired_root.text)

        active_list = self.client.get("/v1/assets", headers=self.headers)
        self.assertEqual(active_list.json()["total"], 0)
        all_list = self.client.get("/v1/assets?status=retired", headers=self.headers)
        self.assertEqual(all_list.json()["total"], 2)

        no_change = self.client.patch(
            f"/v1/assets/{child_id}", json={"name": "cannot edit"}, headers=self.headers
        )
        self.assertEqual(no_change.status_code, 409)

    def test_asset_registry_rejects_duplicate_tags_cross_site_parents_and_bad_metadata(self):
        first = self.create_asset(tag="DUPLICATE-TAG", site="site-a")
        self.assertEqual(first.status_code, 201, first.text)
        duplicate = self.create_asset(tag="DUPLICATE-TAG", site="site-a")
        self.assertEqual(duplicate.status_code, 409)

        cross_site = self.create_asset(tag="CHILD-X", site="site-b", parent=first.json()["asset_id"])
        self.assertEqual(cross_site.status_code, 409)
        cross_domain = self.create_asset(tag="CHILD-Y", site="site-a", parent=first.json()["asset_id"], domain="robotics")
        self.assertEqual(cross_domain.status_code, 409)
        unknown_parent = self.create_asset(tag="CHILD-Z", parent="00000000-0000-0000-0000-000000000000")
        self.assertEqual(unknown_parent.status_code, 404)

        oversized = self.create_asset(tag="BIG-METADATA", metadata={"payload": "x" * 17000})
        self.assertEqual(oversized.status_code, 422)
        non_json_payload = {
            "domain": "facilities",
            "site_id": "site-01",
            "asset_tag": "NAN-METADATA",
            "name": "Nan metadata",
            "asset_type": "rack",
            "parent_asset_id": None,
            "location": {"building": "DC-01"},
            "metadata": {"value": float("nan")},
        }
        # Send raw JSON because HTTPX correctly refuses non-standard NaN values
        # when using its json= convenience parameter before the API is reached.
        non_json = self.client.post(
            "/v1/assets",
            content=json.dumps(non_json_payload, allow_nan=True),
            headers={**self.headers, "Content-Type": "application/json"},
        )
        self.assertEqual(non_json.status_code, 422, non_json.text)
        self.assertNotIn("nan", non_json.text.lower())
        self.assertNotIn("input", non_json.json()["detail"][0])

    def test_asset_endpoints_require_api_key_and_validate_pagination(self):
        self.assertEqual(self.client.get("/v1/assets").status_code, 401)
        self.assertEqual(self.client.post("/v1/assets", json={}).status_code, 401)
        invalid = self.client.get("/v1/assets?limit=501", headers=self.headers)
        self.assertEqual(invalid.status_code, 422)

    def test_asset_change_history_is_append_only_and_ordered(self):
        created = self.create_asset(tag="AUDIT-ASSET-01")
        self.assertEqual(created.status_code, 201, created.text)
        asset_id = created.json()["asset_id"]

        updated = self.client.patch(
            f"/v1/assets/{asset_id}",
            json={"name": "Updated audit asset", "metadata": {"owner": "Network Ops"}},
            headers=self.headers,
        )
        self.assertEqual(updated.status_code, 200, updated.text)

        retired = self.client.post(
            f"/v1/assets/{asset_id}/retire",
            json={"reason": "asset lifecycle audit test"},
            headers=self.headers,
        )
        self.assertEqual(retired.status_code, 200, retired.text)

        history = self.client.get(
            f"/v1/assets/{asset_id}/history", headers=self.headers
        )
        self.assertEqual(history.status_code, 200, history.text)
        events = history.json()
        self.assertEqual([event["event_type"] for event in events], ["created", "updated", "retired"])
        self.assertIn("snapshot", events[0]["changes"])
        self.assertEqual(
            events[0]["changes"]["snapshot"]["metadata"]["criticality"],
            "medium",
        )
        self.assertEqual(events[1]["changes"]["name"]["after"], "Updated audit asset")
        self.assertEqual(events[2]["changes"]["status"]["after"], "retired")
        self.assertIn("retired_at", events[2]["changes"])

        bounded = self.client.get(
            f"/v1/assets/{asset_id}/history?limit=1", headers=self.headers
        )
        self.assertEqual(len(bounded.json()), 1)
        self.assertEqual(bounded.json()[0]["event_type"], "created")

    def test_asset_metrics_are_aggregated_without_asset_identifiers(self):
        created = self.create_asset(tag="METRIC-ASSET-01")
        self.assertEqual(created.status_code, 201, created.text)
        metrics = self.client.get("/metrics", headers=self.headers)
        self.assertEqual(metrics.status_code, 200, metrics.text)
        self.assertIn("bari_pi_assets_total 1", metrics.text)
        self.assertIn(
            'bari_pi_assets_by_domain_and_status{domain="facilities",status="active"} 1',
            metrics.text,
        )
        self.assertNotIn("METRIC-ASSET-01", metrics.text)
        self.assertNotIn(created.json()["asset_id"], metrics.text)

    def test_observation_asset_link_requires_active_matching_asset(self):
        registered = self.create_asset(tag="CABINET-17")
        self.assertEqual(registered.status_code, 201, registered.text)
        asset_id = registered.json()["asset_id"]
        now = datetime.now(timezone.utc).isoformat()
        base = {
            "event_id": "asset-linked-event-01",
            "asset_id": asset_id,
            "domain": "facilities",
            "source_id": "CABINET-17",
            "metric": "inlet_temperature",
            "value": 24.5,
            "unit": "celsius",
            "observed_at": now,
        }
        linked = self.client.post("/v1/observations", json=base, headers=self.headers)
        self.assertEqual(linked.status_code, 201, linked.text)
        self.assertEqual(linked.json()["asset_id"], asset_id)

        wrong_source = self.client.post(
            "/v1/observations",
            json={**base, "event_id": "asset-linked-event-02", "source_id": "WRONG-SOURCE"},
            headers=self.headers,
        )
        self.assertEqual(wrong_source.status_code, 409)
        wrong_domain = self.client.post(
            "/v1/observations",
            json={**base, "event_id": "asset-linked-event-03", "domain": "robotics"},
            headers=self.headers,
        )
        self.assertEqual(wrong_domain.status_code, 409)

        batch = self.client.post(
            "/v1/observations/batch",
            json={"events": [{**base, "event_id": "asset-linked-event-04"}]},
            headers=self.headers,
        )
        self.assertEqual(batch.status_code, 201, batch.text)
        self.assertEqual(batch.json()["observations"][0]["asset_id"], asset_id)

        asset_history = self.client.get(
            f"/v1/assets/{asset_id}/observations?metric=inlet_temperature",
            headers=self.headers,
        )
        self.assertEqual(asset_history.status_code, 200, asset_history.text)
        self.assertEqual(asset_history.json()["total"], 2)
        self.assertTrue(all(item["asset_id"] == asset_id for item in asset_history.json()["observations"]))

        retired = self.client.post(
            f"/v1/assets/{asset_id}/retire",
            json={"reason": "asset replaced"},
            headers=self.headers,
        )
        self.assertEqual(retired.status_code, 200)
        identical_retry = self.client.post(
            "/v1/observations",
            json=base,
            headers=self.headers,
        )
        self.assertEqual(identical_retry.status_code, 200, identical_retry.text)
        after_retire = self.client.post(
            "/v1/observations",
            json={**base, "event_id": "asset-linked-event-05"},
            headers=self.headers,
        )
        self.assertEqual(after_retire.status_code, 409)
        retired_history = self.client.get(
            f"/v1/assets/{asset_id}/observations", headers=self.headers
        )
        self.assertEqual(retired_history.status_code, 200)
        self.assertEqual(retired_history.json()["total"], 2)

    def test_inspection_can_be_linked_to_registered_asset(self):
        registered = self.create_asset(tag="CABINET-VISION-01")
        self.assertEqual(registered.status_code, 201, registered.text)
        asset_id = registered.json()["asset_id"]
        payload = {
            "frame_id": "asset-linked-frame-01",
            "asset_id": asset_id,
            "domain": "facilities",
            "source_id": "CABINET-VISION-01",
            "captured_at": datetime.now(timezone.utc).isoformat(),
            "image_width": 640,
            "image_height": 480,
            "model_id": "synthetic-detector",
            "model_version": "synthetic-1",
            "detections": [{
                "label": "hot_spot",
                "confidence": 0.92,
                "bounding_box": {
                    "x_min": 0.1, "y_min": 0.1, "x_max": 0.4, "y_max": 0.5
                },
            }],
        }
        response = self.client.post(
            "/v1/inspections/evaluate", json=payload, headers=self.headers
        )
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["asset_id"], asset_id)

        mismatch = self.client.post(
            "/v1/inspections/evaluate",
            json={**payload, "frame_id": "asset-linked-frame-02", "source_id": "OTHER"},
            headers=self.headers,
        )
        self.assertEqual(mismatch.status_code, 409, mismatch.text)


if __name__ == "__main__":
    unittest.main()
