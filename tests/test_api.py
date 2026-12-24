import json
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from bari_pi.api import create_app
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


class PhysicalIntelligenceApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = os.path.join(self.temp_dir.name, "test.db")
        self.app = create_app(f"sqlite:///{db_path}", "test-secret")
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.headers = {"X-API-Key": "test-secret"}

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.temp_dir.cleanup()

    def test_health_is_public_and_reports_ready(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")

    def test_api_rejects_missing_key(self):
        response = self.client.get("/v1/observations")
        self.assertEqual(response.status_code, 401)

    def test_observation_ingest_and_query(self):
        payload = {
            "event_id": "evt-api-1",
            "domain": "telecom",
            "source_id": "site-lab-01",
            "metric": "cabinet_temperature",
            "value": 39.2,
            "unit": "celsius",
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "quality": 0.99,
        }
        created = self.client.post("/v1/observations", json=payload, headers=self.headers)
        self.assertEqual(created.status_code, 201, created.text)
        queried = self.client.get("/v1/observations?domain=telecom", headers=self.headers)
        self.assertEqual(queried.status_code, 200)
        self.assertEqual(queried.json()[0]["event_id"], "evt-api-1")

    def test_duplicate_event_id_is_idempotent_but_content_conflict_is_rejected(self):
        payload = {
            "event_id": "evt-duplicate",
            "domain": "robotics",
            "source_id": "robot-sim-01",
            "metric": "battery",
            "value": 70,
            "unit": "percent",
            "observed_at": datetime.now(timezone.utc).isoformat(),
        }
        first = self.client.post("/v1/observations", json=payload, headers=self.headers)
        second = self.client.post("/v1/observations", json=payload, headers=self.headers)
        conflicting = self.client.post(
            "/v1/observations", json={**payload, "value": 71}, headers=self.headers
        )
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.json()["event_id"], second.json()["event_id"])
        self.assertEqual(conflicting.status_code, 409)

    def test_observation_batch_create_retry_and_atomic_conflict(self):
        unauthorized = self.client.post("/v1/observations/batch", json={"events": []})
        self.assertEqual(unauthorized.status_code, 401)

        now = datetime.now(timezone.utc)
        events = [
            {
                "event_id": "batch-event-1",
                "domain": "robotics",
                "source_id": "robot-batch-01",
                "metric": "battery",
                "value": 83.0,
                "unit": "percent",
                "observed_at": now.isoformat(),
            },
            {
                "event_id": "batch-event-2",
                "domain": "telecom",
                "source_id": "site-batch-01",
                "metric": "cabinet_temperature",
                "value": 39.5,
                "unit": "celsius",
                "observed_at": now.isoformat(),
            },
        ]
        created = self.client.post(
            "/v1/observations/batch", json={"events": events}, headers=self.headers
        )
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(created.json()["received_count"], 2)
        self.assertEqual(created.json()["created_count"], 2)
        self.assertEqual(created.json()["duplicate_count"], 0)

        retried = self.client.post(
            "/v1/observations/batch", json={"events": events}, headers=self.headers
        )
        self.assertEqual(retried.status_code, 201, retried.text)
        self.assertEqual(retried.json()["created_count"], 0)
        self.assertEqual(retried.json()["duplicate_count"], 2)

        conflicting_events = [
            {**events[0], "value": 999.0},
            {
                "event_id": "batch-event-3",
                "domain": "facilities",
                "source_id": "rack-batch-01",
                "metric": "inlet_temperature",
                "value": 24.0,
                "unit": "celsius",
                "observed_at": now.isoformat(),
            },
        ]
        conflict = self.client.post(
            "/v1/observations/batch",
            json={"events": conflicting_events},
            headers=self.headers,
        )
        self.assertEqual(conflict.status_code, 409)
        lookup = self.client.get(
            "/v1/observations?domain=facilities", headers=self.headers
        )
        self.assertEqual(
            [item["event_id"] for item in lookup.json()],
            [],
        )

    def test_observation_batch_rejects_duplicate_ids_within_request(self):
        event = {
            "event_id": "batch-duplicate-id",
            "domain": "robotics",
            "source_id": "robot-batch-02",
            "metric": "battery",
            "value": 50.0,
            "unit": "percent",
            "observed_at": datetime.now(timezone.utc).isoformat(),
        }
        response = self.client.post(
            "/v1/observations/batch",
            json={"events": [event, event]},
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 422)

    def test_consequential_simulation_requires_exact_approval(self):
        rejected = self.client.post(
            "/v1/simulations/actions",
            json={"action": "dispatch_robot", "target_id": "robot-1", "action_class": "consequential"},
            headers=self.headers,
        )
        self.assertEqual(rejected.status_code, 403)
        expiry = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()
        approved = self.client.post(
            "/v1/simulations/actions",
            json={
                "action": "dispatch_robot",
                "target_id": "robot-1",
                "action_class": "consequential",
                "approval": {
                    "approval_id": "approval-1",
                    "action": "dispatch_robot",
                    "target_id": "robot-1",
                    "approved_by": "operator-1",
                    "expires_at": expiry,
                },
            },
            headers=self.headers,
        )
        self.assertEqual(approved.status_code, 201, approved.text)
        self.assertEqual(approved.json()["execution"], "SIMULATED")

    def test_non_consequential_action_is_simulated_and_audited(self):
        response = self.client.post(
            "/v1/simulations/actions",
            json={"action": "record_sensor_snapshot", "target_id": "sensor-1", "action_class": "observe"},
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 201, response.text)
        audit = self.client.get("/v1/audit", headers=self.headers)
        executions = self.client.get("/v1/simulations/executions", headers=self.headers)
        self.assertEqual(audit.status_code, 200)
        self.assertEqual(executions.status_code, 200)
        self.assertEqual(len(audit.json()), 1)
        self.assertEqual(len(executions.json()), 1)

    def test_twin_state_projects_ingested_events_for_three_domains(self):
        now = datetime.now(timezone.utc).isoformat()
        events = [
            ("evt-twin-robot", "robotics", "robot-01", "battery", 18.0, "percent"),
            ("evt-twin-telecom", "telecom", "site-01", "cabinet_temperature", 49.0, "celsius"),
            ("evt-twin-facility", "facilities", "rack-01", "inlet_temperature", 29.0, "celsius"),
        ]
        for event_id, domain, source, metric, value, unit in events:
            response = self.client.post(
                "/v1/observations",
                json={
                    "event_id": event_id,
                    "domain": domain,
                    "source_id": source,
                    "metric": metric,
                    "value": value,
                    "unit": unit,
                    "observed_at": now,
                },
                headers=self.headers,
            )
            self.assertEqual(response.status_code, 201, response.text)

        states = self.client.get("/v1/twin/state", headers=self.headers)
        self.assertEqual(states.status_code, 200, states.text)
        self.assertEqual(len(states.json()), 3)
        self.assertTrue(all(item["risk_level"] == "warning" for item in states.json()))

    def test_simulation_scenario_runs_all_three_domains_and_persists_events(self):
        response = self.client.post("/v1/simulations/scenarios/degraded", headers=self.headers)
        self.assertEqual(response.status_code, 201, response.text)
        result = response.json()
        self.assertEqual(result["generated_events"], 3)
        self.assertEqual({item["domain"] for item in result["states"]}, {"robotics", "telecom", "facilities"})
        self.assertTrue(all(item["risk_level"] == "warning" for item in result["states"]))
        stored = self.client.get("/v1/observations", headers=self.headers)
        self.assertEqual(len(stored.json()), 3)

    def test_unknown_simulation_scenario_is_not_found(self):
        response = self.client.post("/v1/simulations/scenarios/not-a-scenario", headers=self.headers)
        self.assertEqual(response.status_code, 404)

    def test_robot_navigation_api_persists_feasible_mission(self):
        response = self.client.post(
            "/v1/simulations/robot-navigation",
            json={
                "robot_id": "robot-api-01",
                "width": 6,
                "height": 6,
                "start": {"x": 0, "y": 0},
                "goal": {"x": 5, "y": 0},
                "obstacles": [
                    {"x": 1, "y": 0},
                    {"x": 1, "y": 1},
                    {"x": 1, "y": 2},
                    {"x": 1, "y": 3},
                ],
                "battery_percent": 80,
                "reserve_percent": 15,
            },
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 201, response.text)
        mission = response.json()
        self.assertEqual(mission["status"], "planned_simulated")
        self.assertEqual(mission["path"][0], {"x": 0, "y": 0})
        self.assertEqual(mission["path"][-1], {"x": 5, "y": 0})
        self.assertNotIn({"x": 1, "y": 0}, mission["path"])

        history = self.client.get(
            "/v1/simulations/robot-missions?robot_id=robot-api-01",
            headers=self.headers,
        )
        self.assertEqual(history.status_code, 200, history.text)
        self.assertEqual(len(history.json()), 1)
        self.assertEqual(history.json()[0]["mission_id"], mission["mission_id"])

    def test_robot_navigation_api_records_blocked_mission_without_path(self):
        response = self.client.post(
            "/v1/simulations/robot-navigation",
            json={
                "robot_id": "robot-api-02",
                "width": 5,
                "height": 5,
                "start": {"x": 0, "y": 2},
                "goal": {"x": 4, "y": 2},
                "obstacles": [{"x": 1, "y": y} for y in range(5)],
            },
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["status"], "blocked")
        self.assertEqual(response.json()["path"], [])

    def test_robot_navigation_api_validates_bounds_and_reserve(self):
        response = self.client.post(
            "/v1/simulations/robot-navigation",
            json={
                "robot_id": "robot-api-03",
                "width": 5,
                "height": 5,
                "start": {"x": 0, "y": 0},
                "goal": {"x": 4, "y": 4},
                "battery_percent": 10,
                "reserve_percent": 15,
            },
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["status"], "rejected")
        invalid = self.client.post(
            "/v1/simulations/robot-navigation",
            json={
                "robot_id": "robot-api-03",
                "width": 5,
                "height": 5,
                "start": {"x": 10, "y": 0},
                "goal": {"x": 4, "y": 4},
            },
            headers=self.headers,
        )
        self.assertEqual(invalid.status_code, 422)

    def test_vision_inspection_api_evaluates_and_persists_domain_finding(self):
        payload = {
            "frame_id": "tower-frame-001",
            "domain": "telecom",
            "source_id": "tower-site-01",
            "captured_at": datetime.now(timezone.utc).isoformat(),
            "image_width": 1920,
            "image_height": 1080,
            "model_id": "synthetic-detector",
            "model_version": "fixture-1",
            "detections": [
                {
                    "label": "damaged_cable",
                    "confidence": 0.94,
                    "bounding_box": {
                        "x_min": 0.1, "y_min": 0.2, "x_max": 0.5, "y_max": 0.7
                    },
                }
            ],
        }
        created = self.client.post("/v1/inspections/evaluate", json=payload, headers=self.headers)
        self.assertEqual(created.status_code, 201, created.text)
        result = created.json()
        self.assertEqual(result["risk"], "critical")
        self.assertEqual(result["findings"][0]["severity"], "critical")

        history = self.client.get(
            "/v1/inspections?domain=telecom&source_id=tower-site-01",
            headers=self.headers,
        )
        self.assertEqual(history.status_code, 200)
        self.assertEqual(len(history.json()), 1)
        self.assertEqual(history.json()[0]["inspection_id"], result["inspection_id"])

    def test_vision_inspection_api_rejects_invalid_boxes_and_naive_timestamps(self):
        payload = {
            "frame_id": "facility-frame-001",
            "domain": "facilities",
            "source_id": "dc-rack-01",
            "captured_at": datetime.now(timezone.utc).isoformat(),
            "image_width": 1280,
            "image_height": 720,
            "model_id": "synthetic-detector",
            "model_version": "fixture-1",
            "detections": [
                {
                    "label": "hot_spot",
                    "confidence": 0.9,
                    "bounding_box": {
                        "x_min": 0.8, "y_min": 0.2, "x_max": 0.3, "y_max": 0.7
                    },
                }
            ],
        }
        invalid_box = self.client.post("/v1/inspections/evaluate", json=payload, headers=self.headers)
        self.assertEqual(invalid_box.status_code, 422)
        payload["detections"] = []
        payload["captured_at"] = "2026-12-23T10:00:00"
        naive_time = self.client.post("/v1/inspections/evaluate", json=payload, headers=self.headers)
        self.assertEqual(naive_time.status_code, 422)

    def test_vision_inspection_unmapped_detection_returns_unknown(self):
        payload = {
            "frame_id": "robot-frame-unknown",
            "domain": "robotics",
            "source_id": "robot-lab-01",
            "captured_at": datetime.now(timezone.utc).isoformat(),
            "image_width": 640,
            "image_height": 480,
            "model_id": "synthetic-detector",
            "model_version": "fixture-1",
            "detections": [
                {
                    "label": "unmapped_component",
                    "confidence": 0.99,
                    "bounding_box": {
                        "x_min": 0.1, "y_min": 0.1, "x_max": 0.4, "y_max": 0.4
                    },
                }
            ],
        }
        response = self.client.post("/v1/inspections/evaluate", json=payload, headers=self.headers)
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["risk"], "unknown")

    def _create_ros2_mission(self, mission_id=None, **overrides):
        payload = {
            "mission_id": mission_id or str(uuid.uuid4()),
            "robot_id": "bari-tb3-sim-01",
            "frame_id": "map",
            "target_x": 0.5,
            "target_y": 0.0,
            "target_yaw": 0.0,
            "simulation_only": True,
            "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(),
        }
        payload.update(overrides)
        return self.client.post(
            "/v1/ros2/simulated-missions",
            json=payload,
            headers=self.headers,
        )

    def test_ros2_mission_requires_explicit_simulation_only_and_map_frame(self):
        not_simulated = self._create_ros2_mission(simulation_only=False)
        self.assertEqual(not_simulated.status_code, 422)
        string_flag = self._create_ros2_mission(simulation_only="true")
        self.assertEqual(string_flag.status_code, 422)
        wrong_frame = self._create_ros2_mission(frame_id="odom")
        self.assertEqual(wrong_frame.status_code, 422)
        outside_bounds = self._create_ros2_mission(target_x=12.0)
        self.assertEqual(outside_bounds.status_code, 422)

    def test_ros2_mission_create_claim_and_status_lifecycle(self):
        created = self._create_ros2_mission()
        self.assertEqual(created.status_code, 201, created.text)
        mission_id = created.json()["mission_id"]
        self.assertEqual(created.json()["status"], "queued")
        self.assertTrue(created.json()["simulation_only"])

        queue = self.client.get(
            "/v1/ros2/simulated-missions?status=queued&robot_id=bari-tb3-sim-01",
            headers=self.headers,
        )
        self.assertEqual(queue.status_code, 200)
        self.assertIn(mission_id, {item["mission_id"] for item in queue.json()})

        claimed = self.client.post(
            f"/v1/ros2/simulated-missions/{mission_id}/claim",
            json={"worker_id": "nav2-worker-01"},
            headers=self.headers,
        )
        self.assertEqual(claimed.status_code, 200, claimed.text)
        self.assertEqual(claimed.json()["status"], "claimed")

        running = self.client.post(
            f"/v1/ros2/simulated-missions/{mission_id}/status",
            json={"worker_id": "nav2-worker-01", "status": "running", "result_message": "Nav2 goal accepted"},
            headers=self.headers,
        )
        self.assertEqual(running.status_code, 200, running.text)
        self.assertEqual(running.json()["status"], "running")

        succeeded = self.client.post(
            f"/v1/ros2/simulated-missions/{mission_id}/status",
            json={"worker_id": "nav2-worker-01", "status": "succeeded", "result_message": "Nav2 goal reached"},
            headers=self.headers,
        )
        self.assertEqual(succeeded.status_code, 200, succeeded.text)
        self.assertEqual(succeeded.json()["status"], "succeeded")

    def test_ros2_mission_is_claimed_once_and_worker_identity_is_bound(self):
        created = self._create_ros2_mission()
        mission_id = created.json()["mission_id"]
        first = self.client.post(
            f"/v1/ros2/simulated-missions/{mission_id}/claim",
            json={"worker_id": "worker-a"},
            headers=self.headers,
        )
        second = self.client.post(
            f"/v1/ros2/simulated-missions/{mission_id}/claim",
            json={"worker_id": "worker-b"},
            headers=self.headers,
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 409)

        wrong_worker = self.client.post(
            f"/v1/ros2/simulated-missions/{mission_id}/status",
            json={"worker_id": "worker-b", "status": "failed"},
            headers=self.headers,
        )
        self.assertEqual(wrong_worker.status_code, 403)

    def test_ros2_mission_status_transition_fails_closed(self):
        created = self._create_ros2_mission()
        mission_id = created.json()["mission_id"]
        self.client.post(
            f"/v1/ros2/simulated-missions/{mission_id}/claim",
            json={"worker_id": "worker-a"},
            headers=self.headers,
        )
        terminal = self.client.post(
            f"/v1/ros2/simulated-missions/{mission_id}/status",
            json={"worker_id": "worker-a", "status": "succeeded"},
            headers=self.headers,
        )
        self.assertEqual(terminal.status_code, 409)

        invalid = self.client.post(
            f"/v1/ros2/simulated-missions/{mission_id}/status",
            json={"worker_id": "worker-a", "status": "queued"},
            headers=self.headers,
        )
        self.assertEqual(invalid.status_code, 422)

    def test_ros2_mission_status_can_be_retrieved_by_id(self):
        created = self._create_ros2_mission()
        self.assertEqual(created.status_code, 201)
        mission_id = created.json()["mission_id"]
        retrieved = self.client.get(
            f"/v1/ros2/simulated-missions/{mission_id}",
            headers=self.headers,
        )
        self.assertEqual(retrieved.status_code, 200)
        self.assertEqual(retrieved.json()["mission_id"], mission_id)
        self.assertEqual(retrieved.json()["status"], "queued")

    def test_ros2_mission_duplicate_id_conflicts(self):
        mission_id = str(uuid.uuid4())
        first = self._create_ros2_mission(mission_id=mission_id)
        second = self._create_ros2_mission(mission_id=mission_id)
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 409)

    def test_ros2_nav2_telemetry_is_persisted_ordered_and_idempotent(self):
        created = self._create_ros2_mission()
        self.assertEqual(created.status_code, 201, created.text)
        mission_id = created.json()["mission_id"]
        worker_id = "nav2-worker-telemetry"
        claimed = self.client.post(
            f"/v1/ros2/simulated-missions/{mission_id}/claim",
            json={"worker_id": worker_id},
            headers=self.headers,
        )
        self.assertEqual(claimed.status_code, 200)
        running = self.client.post(
            f"/v1/ros2/simulated-missions/{mission_id}/status",
            json={"worker_id": worker_id, "status": "running"},
            headers=self.headers,
        )
        self.assertEqual(running.status_code, 200)

        observed_at = datetime.now(timezone.utc).isoformat()
        sample = {
            "worker_id": worker_id,
            "sequence": 1,
            "observed_at": observed_at,
            "distance_remaining_m": 2.75,
            "estimated_time_remaining_s": 4.5,
            "navigation_time_s": 10.25,
            "number_of_recoveries": 1,
            "current_x": 0.75,
            "current_y": -0.25,
            "current_yaw_rad": 0.5,
            "position_tracking_error_m": 0.12,
            "heading_tracking_error_rad": -0.08,
        }
        url = f"/v1/ros2/simulated-missions/{mission_id}/telemetry"
        first = self.client.post(url, json=sample, headers=self.headers)
        self.assertEqual(first.status_code, 201, first.text)
        self.assertEqual(first.json()["sequence"], 1)
        self.assertEqual(first.json()["distance_remaining_m"], 2.75)

        replay = self.client.post(url, json=sample, headers=self.headers)
        self.assertEqual(replay.status_code, 201, replay.text)
        self.assertEqual(replay.json()["telemetry_id"], first.json()["telemetry_id"])

        conflict = dict(sample, distance_remaining_m=1.0)
        duplicate_sequence = self.client.post(url, json=conflict, headers=self.headers)
        self.assertEqual(duplicate_sequence.status_code, 409)

        history = self.client.get(url, headers=self.headers)
        self.assertEqual(history.status_code, 200, history.text)
        self.assertEqual(len(history.json()), 1)
        self.assertEqual(history.json()[0]["telemetry_id"], first.json()["telemetry_id"])

    def test_ros2_nav2_telemetry_requires_running_mission_and_claimed_worker(self):
        created = self._create_ros2_mission()
        mission_id = created.json()["mission_id"]
        url = f"/v1/ros2/simulated-missions/{mission_id}/telemetry"
        sample = {
            "worker_id": "worker-a",
            "sequence": 1,
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "distance_remaining_m": 1.0,
        }
        not_claimed = self.client.post(url, json=sample, headers=self.headers)
        self.assertEqual(not_claimed.status_code, 403)

        self.client.post(
            f"/v1/ros2/simulated-missions/{mission_id}/claim",
            json={"worker_id": "worker-a"},
            headers=self.headers,
        )
        claimed_but_not_running = self.client.post(url, json=sample, headers=self.headers)
        self.assertEqual(claimed_but_not_running.status_code, 409)

        self.client.post(
            f"/v1/ros2/simulated-missions/{mission_id}/status",
            json={"worker_id": "worker-a", "status": "running"},
            headers=self.headers,
        )
        wrong_worker = self.client.post(
            url, json=dict(sample, worker_id="worker-b", sequence=2), headers=self.headers
        )
        self.assertEqual(wrong_worker.status_code, 403)

    def test_ros2_nav2_telemetry_rejects_empty_boolean_and_non_finite_samples(self):
        created = self._create_ros2_mission()
        mission_id = created.json()["mission_id"]
        worker_id = "worker-validation"
        self.client.post(
            f"/v1/ros2/simulated-missions/{mission_id}/claim",
            json={"worker_id": worker_id},
            headers=self.headers,
        )
        self.client.post(
            f"/v1/ros2/simulated-missions/{mission_id}/status",
            json={"worker_id": worker_id, "status": "running"},
            headers=self.headers,
        )
        url = f"/v1/ros2/simulated-missions/{mission_id}/telemetry"
        base = {
            "worker_id": worker_id,
            "sequence": 1,
            "observed_at": datetime.now(timezone.utc).isoformat(),
        }
        empty = self.client.post(url, json=base, headers=self.headers)
        self.assertEqual(empty.status_code, 422)
        boolean_metric = self.client.post(
            url, json=dict(base, sequence=2, distance_remaining_m=True), headers=self.headers
        )
        self.assertEqual(boolean_metric.status_code, 422)
        non_finite = self.client.post(
            url, json=dict(base, sequence=3, distance_remaining_m="NaN"), headers=self.headers
        )
        self.assertEqual(non_finite.status_code, 422)
        naive_time = self.client.post(
            url,
            json=dict(base, sequence=3, distance_remaining_m=1.0, observed_at="2026-12-23T10:00:00"),
            headers=self.headers,
        )
        self.assertEqual(naive_time.status_code, 422)

    def test_ros2_nav2_mission_summary_calculates_progress_and_tracking_metrics(self):
        created = self._create_ros2_mission()
        self.assertEqual(created.status_code, 201, created.text)
        mission_id = created.json()["mission_id"]
        worker_id = "nav2-summary-worker"
        self.client.post(
            f"/v1/ros2/simulated-missions/{mission_id}/claim",
            json={"worker_id": worker_id},
            headers=self.headers,
        )
        self.client.post(
            f"/v1/ros2/simulated-missions/{mission_id}/status",
            json={"worker_id": worker_id, "status": "running"},
            headers=self.headers,
        )

        first_at = datetime.now(timezone.utc)
        second_at = first_at + timedelta(seconds=3)
        telemetry_url = f"/v1/ros2/simulated-missions/{mission_id}/telemetry"
        samples = [
            {
                "worker_id": worker_id,
                "sequence": 1,
                "observed_at": first_at.isoformat(),
                "distance_remaining_m": 5.0,
                "number_of_recoveries": 1,
                "current_x": 0.1,
                "current_y": 0.2,
                "current_yaw_rad": 0.3,
                "position_tracking_error_m": 0.1,
                "heading_tracking_error_rad": -0.04,
            },
            {
                "worker_id": worker_id,
                "sequence": 2,
                "observed_at": second_at.isoformat(),
                "distance_remaining_m": 2.0,
                "number_of_recoveries": 2,
                "current_x": 0.8,
                "current_y": 0.9,
                "current_yaw_rad": 0.7,
                "position_tracking_error_m": 0.3,
                "heading_tracking_error_rad": -0.08,
            },
        ]
        for sample in samples:
            response = self.client.post(telemetry_url, json=sample, headers=self.headers)
            self.assertEqual(response.status_code, 201, response.text)

        summary_response = self.client.get(
            f"/v1/ros2/simulated-missions/{mission_id}/summary",
            headers=self.headers,
        )
        self.assertEqual(summary_response.status_code, 200, summary_response.text)
        summary = summary_response.json()
        self.assertEqual(summary["mission_id"], mission_id)
        self.assertEqual(summary["mission_status"], "running")
        self.assertEqual(summary["telemetry_sample_count"], 2)
        self.assertEqual(summary["first_sequence"], 1)
        self.assertEqual(summary["last_sequence"], 2)
        self.assertAlmostEqual(summary["telemetry_span_seconds"], 3.0)
        self.assertEqual(summary["first_distance_remaining_m"], 5.0)
        self.assertEqual(summary["latest_distance_remaining_m"], 2.0)
        self.assertEqual(summary["distance_remaining_reduction_m"], 3.0)
        self.assertEqual(summary["max_number_of_recoveries"], 2)
        self.assertEqual(summary["latest_current_x"], 0.8)
        self.assertEqual(summary["latest_current_y"], 0.9)
        self.assertAlmostEqual(summary["mean_abs_position_tracking_error_m"], 0.2)
        self.assertAlmostEqual(summary["max_abs_position_tracking_error_m"], 0.3)
        self.assertAlmostEqual(summary["mean_abs_heading_tracking_error_rad"], 0.06)
        self.assertAlmostEqual(summary["max_abs_heading_tracking_error_rad"], 0.08)

    def test_ros2_nav2_mission_summary_handles_no_telemetry_and_unknown_mission(self):
        created = self._create_ros2_mission()
        mission_id = created.json()["mission_id"]
        url = f"/v1/ros2/simulated-missions/{mission_id}/summary"
        empty = self.client.get(url, headers=self.headers)
        self.assertEqual(empty.status_code, 200, empty.text)
        summary = empty.json()
        self.assertEqual(summary["telemetry_sample_count"], 0)
        self.assertIsNone(summary["first_sequence"])
        self.assertIsNone(summary["last_sequence"])
        self.assertIsNone(summary["telemetry_span_seconds"])
        self.assertIsNone(summary["distance_remaining_reduction_m"])
        self.assertIsNone(summary["mean_abs_position_tracking_error_m"])
        missing = self.client.get(
            "/v1/ros2/simulated-missions/00000000-0000-0000-0000-000000000000/summary",
            headers=self.headers,
        )
        self.assertEqual(missing.status_code, 404)

    def test_ros2_fleet_summary_aggregates_missions_and_telemetry_by_robot(self):
        first = self._create_ros2_mission(robot_id="bari-tb3-sim-01")
        second = self._create_ros2_mission(robot_id="bari-tb3-sim-02")
        third = self._create_ros2_mission(robot_id="bari-tb3-sim-02")
        self.assertEqual(first.status_code, 201, first.text)
        self.assertEqual(second.status_code, 201, second.text)
        self.assertEqual(third.status_code, 201, third.text)

        mission_a = first.json()["mission_id"]
        mission_b = second.json()["mission_id"]
        worker_a = "fleet-worker-a"
        worker_b = "fleet-worker-b"

        for mission_id, worker_id in ((mission_a, worker_a), (mission_b, worker_b)):
            claimed = self.client.post(
                f"/v1/ros2/simulated-missions/{mission_id}/claim",
                json={"worker_id": worker_id},
                headers=self.headers,
            )
            self.assertEqual(claimed.status_code, 200, claimed.text)
            running = self.client.post(
                f"/v1/ros2/simulated-missions/{mission_id}/status",
                json={"worker_id": worker_id, "status": "running"},
                headers=self.headers,
            )
            self.assertEqual(running.status_code, 200, running.text)

        now = datetime.now(timezone.utc)
        for sequence, distance, position_error, heading_error, recoveries in (
            (1, 5.0, 0.1, -0.04, 1),
            (2, 2.0, 0.3, -0.08, 2),
        ):
            sample = {
                "worker_id": worker_a,
                "sequence": sequence,
                "observed_at": (now + timedelta(seconds=sequence)).isoformat(),
                "distance_remaining_m": distance,
                "number_of_recoveries": recoveries,
                "position_tracking_error_m": position_error,
                "heading_tracking_error_rad": heading_error,
            }
            response = self.client.post(
                f"/v1/ros2/simulated-missions/{mission_a}/telemetry",
                json=sample,
                headers=self.headers,
            )
            self.assertEqual(response.status_code, 201, response.text)

        completed = self.client.post(
            f"/v1/ros2/simulated-missions/{mission_a}/status",
            json={"worker_id": worker_a, "status": "succeeded"},
            headers=self.headers,
        )
        self.assertEqual(completed.status_code, 200, completed.text)
        failed = self.client.post(
            f"/v1/ros2/simulated-missions/{mission_b}/status",
            json={"worker_id": worker_b, "status": "failed", "result_message": "synthetic test failure"},
            headers=self.headers,
        )
        self.assertEqual(failed.status_code, 200, failed.text)

        fleet_response = self.client.get("/v1/ros2/fleet/summary", headers=self.headers)
        self.assertEqual(fleet_response.status_code, 200, fleet_response.text)
        fleet = fleet_response.json()
        self.assertTrue(fleet["simulation_only"])
        self.assertEqual(fleet["total_missions"], 3)
        self.assertEqual(fleet["unique_robot_count"], 2)
        self.assertEqual(fleet["missions_with_telemetry"], 1)
        self.assertEqual(fleet["telemetry_sample_count"], 2)
        self.assertEqual(fleet["status_counts"]["succeeded"], 1)
        self.assertEqual(fleet["status_counts"]["failed"], 1)
        self.assertEqual(fleet["status_counts"]["queued"], 1)
        self.assertAlmostEqual(fleet["mean_abs_position_tracking_error_m"], 0.2)
        self.assertAlmostEqual(fleet["max_abs_position_tracking_error_m"], 0.3)
        self.assertAlmostEqual(fleet["mean_abs_heading_tracking_error_rad"], 0.06)
        self.assertAlmostEqual(fleet["max_abs_heading_tracking_error_rad"], 0.08)
        self.assertEqual(len(fleet["robots"]), 2)
        robot_a = next(item for item in fleet["robots"] if item["robot_id"] == "bari-tb3-sim-01")
        self.assertEqual(robot_a["mission_count"], 1)
        self.assertEqual(robot_a["telemetry_sample_count"], 2)
        self.assertEqual(robot_a["succeeded_missions"], 1)
        self.assertAlmostEqual(robot_a["mean_abs_position_tracking_error_m"], 0.2)

        date_filtered = self.client.get(
            "/v1/ros2/fleet/summary"
            f"?created_after={(datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat().replace('+00:00', 'Z')}"
            f"&created_before={(datetime.now(timezone.utc) + timedelta(minutes=2)).isoformat().replace('+00:00', 'Z')}",
            headers=self.headers,
        )
        self.assertEqual(date_filtered.status_code, 200, date_filtered.text)
        self.assertEqual(date_filtered.json()["total_missions"], 3)
        capped = self.client.get(
            "/v1/ros2/fleet/summary?limit=501", headers=self.headers
        )
        self.assertEqual(capped.status_code, 422)

        filtered = self.client.get(
            "/v1/ros2/fleet/summary?robot_id=bari-tb3-sim-01&status=succeeded",
            headers=self.headers,
        )
        self.assertEqual(filtered.status_code, 200, filtered.text)
        self.assertEqual(filtered.json()["total_missions"], 1)
        self.assertEqual(filtered.json()["unique_robot_count"], 1)
        self.assertEqual(filtered.json()["robot_id_filter"], "bari-tb3-sim-01")
        self.assertEqual(filtered.json()["status_filter"], "succeeded")

    def test_ros2_fleet_summary_rejects_invalid_filters_and_handles_empty_result(self):
        invalid_status = self.client.get(
            "/v1/ros2/fleet/summary?status=unknown", headers=self.headers
        )
        self.assertEqual(invalid_status.status_code, 422)
        naive_time = self.client.get(
            "/v1/ros2/fleet/summary?created_after=2026-12-23T10:00:00",
            headers=self.headers,
        )
        self.assertEqual(naive_time.status_code, 422)
        reversed_window = self.client.get(
            "/v1/ros2/fleet/summary?created_after=2026-12-23T10:00:00Z&created_before=2026-12-22T10:00:00Z",
            headers=self.headers,
        )
        self.assertEqual(reversed_window.status_code, 422)

        empty = self.client.get(
            "/v1/ros2/fleet/summary?robot_id=missing-simulation-robot",
            headers=self.headers,
        )
        self.assertEqual(empty.status_code, 200, empty.text)
        self.assertEqual(empty.json()["total_missions"], 0)
        self.assertEqual(empty.json()["unique_robot_count"], 0)
        self.assertEqual(empty.json()["telemetry_sample_count"], 0)
        self.assertIsNone(empty.json()["mean_abs_position_tracking_error_m"])

    def test_ros2_mission_replay_is_ordered_read_only_and_paginated(self):
        created = self._create_ros2_mission()
        self.assertEqual(created.status_code, 201, created.text)
        mission_id = created.json()["mission_id"]
        worker_id = "replay-worker"
        self.client.post(
            f"/v1/ros2/simulated-missions/{mission_id}/claim",
            json={"worker_id": worker_id},
            headers=self.headers,
        )
        self.client.post(
            f"/v1/ros2/simulated-missions/{mission_id}/status",
            json={"worker_id": worker_id, "status": "running"},
            headers=self.headers,
        )
        telemetry_url = f"/v1/ros2/simulated-missions/{mission_id}/telemetry"
        for sequence, distance in ((1, 4.0), (2, 2.0), (3, 0.5)):
            response = self.client.post(
                telemetry_url,
                json={
                    "worker_id": worker_id,
                    "sequence": sequence,
                    "observed_at": (datetime.now(timezone.utc) + timedelta(seconds=sequence)).isoformat(),
                    "distance_remaining_m": distance,
                },
                headers=self.headers,
            )
            self.assertEqual(response.status_code, 201, response.text)

        first_page = self.client.get(
            f"/v1/ros2/simulated-missions/{mission_id}/replay?limit=2",
            headers=self.headers,
        )
        self.assertEqual(first_page.status_code, 200, first_page.text)
        replay = first_page.json()
        self.assertTrue(replay["read_only"])
        self.assertEqual(replay["replay_mode"], "historical_read_only")
        self.assertEqual(replay["source"], "persisted_nav2_feedback")
        self.assertEqual(replay["sample_count"], 2)
        self.assertEqual([row["sequence"] for row in replay["samples"]], [1, 2])
        self.assertTrue(replay["has_more"])
        self.assertEqual(replay["next_start_sequence"], 3)

        second_page = self.client.get(
            f"/v1/ros2/simulated-missions/{mission_id}/replay?start_sequence=3&limit=2",
            headers=self.headers,
        )
        self.assertEqual(second_page.status_code, 200, second_page.text)
        self.assertEqual([row["sequence"] for row in second_page.json()["samples"]], [3])
        self.assertFalse(second_page.json()["has_more"])
        self.assertIsNone(second_page.json()["next_start_sequence"])

        bounded = self.client.get(
            f"/v1/ros2/simulated-missions/{mission_id}/replay?start_sequence=1&end_sequence=2",
            headers=self.headers,
        )
        self.assertEqual([row["sequence"] for row in bounded.json()["samples"]], [1, 2])

        mission_after = self.client.get(
            f"/v1/ros2/simulated-missions/{mission_id}", headers=self.headers
        )
        self.assertEqual(mission_after.json()["status"], "running")
        self.assertEqual(mission_after.json()["claimed_by"], worker_id)

    def test_ros2_mission_replay_rejects_invalid_ranges_and_unknown_mission(self):
        mission = self._create_ros2_mission()
        mission_id = mission.json()["mission_id"]
        reversed_range = self.client.get(
            f"/v1/ros2/simulated-missions/{mission_id}/replay?start_sequence=5&end_sequence=2",
            headers=self.headers,
        )
        self.assertEqual(reversed_range.status_code, 422)
        missing = self.client.get(
            "/v1/ros2/simulated-missions/00000000-0000-0000-0000-000000000000/replay",
            headers=self.headers,
        )
        self.assertEqual(missing.status_code, 404)

    def test_invalid_or_naive_timestamp_is_rejected(self):
        payload = {
            "event_id": "evt-naive",
            "domain": "facilities",
            "source_id": "rack-1",
            "metric": "inlet_temp",
            "value": 28,
            "unit": "celsius",
            "observed_at": "2026-12-23T10:00:00",
        }
        response = self.client.post("/v1/observations", json=payload, headers=self.headers)
        self.assertEqual(response.status_code, 422)


    def _ingest_analytics_observation(self, event_id, value, observed_at, *, quality=1.0):
        return self.client.post(
            "/v1/observations",
            json={
                "event_id": event_id,
                "domain": "telecom",
                "source_id": "site-analytics-01",
                "metric": "cabinet_temperature",
                "value": value,
                "unit": "celsius",
                "observed_at": observed_at.isoformat(),
                "quality": quality,
            },
            headers=self.headers,
        )

    def test_twin_history_replays_chronological_risk_projection(self):
        unauthorized = self.client.get("/v1/twin/history")
        self.assertEqual(unauthorized.status_code, 401)

        now = datetime.now(timezone.utc)
        points = [
            ("history-normal", 39.0, now - timedelta(hours=3)),
            ("history-warning", 46.0, now - timedelta(hours=2)),
            ("history-critical", 56.0, now - timedelta(hours=1)),
        ]
        for event_id, value, observed_at in points:
            response = self.client.post(
                "/v1/observations",
                json={
                    "event_id": event_id,
                    "domain": "telecom",
                    "source_id": "tower-history-01",
                    "metric": "cabinet_temperature",
                    "value": value,
                    "unit": "celsius",
                    "observed_at": observed_at.isoformat(),
                },
                headers=self.headers,
            )
            self.assertEqual(response.status_code, 201, response.text)

        start_q = (now - timedelta(hours=6)).isoformat().replace("+00:00", "Z")
        end_q = now.isoformat().replace("+00:00", "Z")
        response = self.client.get(
            f"/v1/twin/history?domain=telecom&source_id=tower-history-01"
            f"&metric=cabinet_temperature&start={start_q}&end={end_q}",
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()
        self.assertEqual(report["returned_count"], 3)
        self.assertFalse(report["truncated"])
        self.assertEqual(
            [item["risk_level"] for item in report["states"]],
            ["normal", "warning", "critical"],
        )
        self.assertEqual(
            [item["value"] for item in report["states"]],
            [39.0, 46.0, 56.0],
        )
        self.assertIn("not calibrated alarms", report["interpretation"])

    def test_twin_history_rejects_invalid_time_range_and_limit(self):
        naive = self.client.get(
            "/v1/twin/history?start=2026-12-23T00:00:00&end=2026-12-23T01:00:00",
            headers=self.headers,
        )
        self.assertEqual(naive.status_code, 422)
        reversed_range = self.client.get(
            "/v1/twin/history?start=2026-12-23T02:00:00Z&end=2026-12-23T01:00:00Z",
            headers=self.headers,
        )
        self.assertEqual(reversed_range.status_code, 422)
        long_range = self.client.get(
            "/v1/twin/history?start=2026-10-01T00:00:00Z&end=2026-12-23T00:00:00Z",
            headers=self.headers,
        )
        self.assertEqual(long_range.status_code, 422)
        excessive_limit = self.client.get(
            "/v1/twin/history?limit=501", headers=self.headers
        )
        self.assertEqual(excessive_limit.status_code, 422)

        future_end = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat().replace("+00:00", "Z")
        future_start = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat().replace("+00:00", "Z")
        future_range = self.client.get(
            f"/v1/twin/history?start={future_start}&end={future_end}", headers=self.headers
        )
        self.assertEqual(future_range.status_code, 422)

    def test_timeseries_api_buckets_persisted_observations(self):
        unauthorized = self.client.get("/v1/analytics/timeseries")
        self.assertEqual(unauthorized.status_code, 401)

        now = datetime.now(timezone.utc)
        start = now - timedelta(hours=6)
        same_bucket = (now - timedelta(hours=4)).replace(minute=10, second=0, microsecond=0)
        rows = [
            ("timeseries-1", 10.0, same_bucket),
            ("timeseries-2", 14.0, same_bucket + timedelta(minutes=5)),
            ("timeseries-3", 20.0, same_bucket + timedelta(hours=2)),
            ("timeseries-low-quality", 500.0, same_bucket, 0.1),
        ]
        for item in rows:
            event_id, value, observed_at = item[:3]
            quality = item[3] if len(item) == 4 else 1.0
            created = self._ingest_analytics_observation(
                event_id, value, observed_at, quality=quality
            )
            self.assertEqual(created.status_code, 201, created.text)

        start_q = start.isoformat().replace("+00:00", "Z")
        end_q = now.isoformat().replace("+00:00", "Z")
        response = self.client.get(
            f"/v1/analytics/timeseries?start={start_q}&end={end_q}"
            "&domain=telecom&source_id=site-analytics-01&bucket_minutes=60",
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()
        self.assertEqual(report["observations_considered"], 3)
        self.assertEqual(report["series_count"], 1)
        self.assertEqual(report["point_count"], 2)
        first = report["points"][0]
        self.assertEqual(first["sample_count"], 2)
        self.assertEqual(first["minimum"], 10.0)
        self.assertEqual(first["maximum"], 14.0)
        self.assertEqual(first["mean"], 12.0)
        self.assertIn("not forecasts", report["interpretation"])

    def test_timeseries_api_rejects_naive_reversed_and_excessive_ranges(self):
        naive = self.client.get(
            "/v1/analytics/timeseries?start=2026-12-23T00:00:00&end=2026-12-23T01:00:00",
            headers=self.headers,
        )
        self.assertEqual(naive.status_code, 422)

        reversed_range = self.client.get(
            "/v1/analytics/timeseries?start=2026-12-23T02:00:00Z&end=2026-12-23T01:00:00Z",
            headers=self.headers,
        )
        self.assertEqual(reversed_range.status_code, 422)

        excessive_range = self.client.get(
            "/v1/analytics/timeseries?start=2026-10-01T00:00:00Z&end=2026-12-23T00:00:00Z",
            headers=self.headers,
        )
        self.assertEqual(excessive_range.status_code, 422)

        excessive_limit = self.client.get(
            "/v1/analytics/timeseries?limit=5001", headers=self.headers
        )
        self.assertEqual(excessive_limit.status_code, 422)

        future_end = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat().replace("+00:00", "Z")
        future_start = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat().replace("+00:00", "Z")
        future_range = self.client.get(
            f"/v1/analytics/timeseries?start={future_start}&end={future_end}",
            headers=self.headers,
        )
        self.assertEqual(future_range.status_code, 422)

    def test_anomaly_analytics_is_authenticated_and_explains_robust_deviation(self):
        unauthorized = self.client.get("/v1/analytics/anomalies")
        self.assertEqual(unauthorized.status_code, 401)

        now = datetime.now(timezone.utc)
        for index, value in enumerate((9.0, 9.5, 10.0, 10.5, 11.0)):
            created = self._ingest_analytics_observation(
                f"analytics-baseline-{index}", value, now - timedelta(hours=48 + index)
            )
            self.assertEqual(created.status_code, 201, created.text)
        spike = self._ingest_analytics_observation(
            "analytics-spike", 18.0, now - timedelta(hours=1)
        )
        low_quality = self._ingest_analytics_observation(
            "analytics-low-quality", 99.0, now - timedelta(minutes=30), quality=0.1
        )
        self.assertEqual(spike.status_code, 201)
        self.assertEqual(low_quality.status_code, 201)

        response = self.client.get(
            "/v1/analytics/anomalies?domain=telecom&source_id=site-analytics-01"
            "&metric=cabinet_temperature&window_hours=24&baseline_hours=168"
            "&min_samples=5&threshold=3.5",
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()
        self.assertEqual(report["series_evaluated"], 1)
        self.assertEqual(report["baseline_observations_considered"], 5)
        self.assertEqual(report["evaluation_observations_considered"], 1)
        self.assertEqual(report["anomaly_count"], 1)
        finding = report["anomalies"][0]
        self.assertEqual(finding["event_id"], "analytics-spike")
        self.assertEqual(finding["severity"], "high")
        self.assertEqual(finding["direction"], "above_baseline")
        self.assertGreater(finding["robust_z_score"], 7.0)
        self.assertIn("no control action", finding["action"])
        self.assertIn("not alarms", report["interpretation"])

    def test_anomaly_analytics_rejects_invalid_filters_and_bounds_output(self):
        invalid = self.client.get(
            "/v1/analytics/anomalies?window_hours=0", headers=self.headers
        )
        self.assertEqual(invalid.status_code, 422)
        excessive_limit = self.client.get(
            "/v1/analytics/anomalies?limit=501", headers=self.headers
        )
        self.assertEqual(excessive_limit.status_code, 422)
        invalid_threshold = self.client.get(
            "/v1/analytics/anomalies?threshold=99", headers=self.headers
        )
        self.assertEqual(invalid_threshold.status_code, 422)

    def test_prometheus_metrics_are_authenticated_bounded_and_read_only(self):
        unauthorized = self.client.get("/metrics")
        self.assertEqual(unauthorized.status_code, 401)

        response = self.client.get("/metrics", headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("text/plain", response.headers["content-type"])
        self.assertIn("bari_pi_assets_total 0", response.text)
        self.assertIn(
            'bari_pi_assets_by_domain_and_status{domain="facilities",status="active"} 0',
            response.text,
        )
        self.assertIn("bari_pi_observations_total 0", response.text)
        self.assertIn('bari_pi_observations_by_domain{domain="robotics"} 0', response.text)
        self.assertIn("bari_pi_inspection_runs_total 0", response.text)
        self.assertIn(
            'bari_pi_inspection_runs_by_domain_and_risk{domain="telecom",risk="critical"} 0',
            response.text,
        )
        self.assertIn("bari_pi_simulated_missions_total 0", response.text)
        self.assertIn('bari_pi_simulated_missions_by_status{status="queued"} 0', response.text)
        self.assertIn("bari_pi_nav2_telemetry_samples_total 0", response.text)
        self.assertNotIn("robot_id", response.text)
        self.assertNotIn("worker_id", response.text)
        self.assertNotIn("NaN", response.text)


    def test_prometheus_metrics_include_cross_domain_observations_and_inspections(self):
        observation = {
            "event_id": "metrics-telecom-observation",
            "domain": "telecom",
            "source_id": "site-metrics-01",
            "metric": "cabinet_temperature",
            "value": 49.0,
            "unit": "celsius",
            "observed_at": datetime.now(timezone.utc).isoformat(),
        }
        created = self.client.post(
            "/v1/observations", json=observation, headers=self.headers
        )
        self.assertEqual(created.status_code, 201, created.text)

        inspection = {
            "frame_id": "metrics-inspection-frame",
            "domain": "telecom",
            "source_id": "site-metrics-01",
            "captured_at": datetime.now(timezone.utc).isoformat(),
            "image_width": 640,
            "image_height": 480,
            "model_id": "synthetic-metrics-detector",
            "model_version": "test-1",
            "detections": [{
                "label": "damaged_cable",
                "confidence": 0.95,
                "bounding_box": {
                    "x_min": 0.1, "y_min": 0.1, "x_max": 0.5, "y_max": 0.6
                },
            }],
        }
        evaluated = self.client.post(
            "/v1/inspections/evaluate", json=inspection, headers=self.headers
        )
        self.assertEqual(evaluated.status_code, 201, evaluated.text)

        response = self.client.get("/metrics", headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("bari_pi_observations_total 1", response.text)
        self.assertIn('bari_pi_observations_by_domain{domain="telecom"} 1', response.text)
        self.assertIn("bari_pi_inspection_runs_total 1", response.text)
        self.assertIn(
            'bari_pi_inspection_runs_by_domain_and_risk{domain="telecom",risk="critical"} 1',
            response.text,
        )
        self.assertNotIn("site-metrics-01", response.text)
        self.assertNotIn("metrics-inspection-frame", response.text)

    def test_grafana_dashboard_uses_exported_bounded_metrics(self):
        dashboard_path = (
            Path(__file__).resolve().parents[1]
            / "observability"
            / "grafana"
            / "dashboards"
            / "bari-pi-simulation-fleet.json"
        )
        dashboard = json.loads(dashboard_path.read_text(encoding="utf-8"))
        expressions = {
            target["expr"]
            for panel in dashboard["panels"]
            for target in panel.get("targets", [])
        }
        expected = {
            "bari_pi_simulated_missions_total",
            "bari_pi_assets_total",
            "bari_pi_assets_by_domain_and_status",
            "bari_pi_observations_total",
            "bari_pi_observations_by_domain",
            "bari_pi_inspection_runs_total",
            "bari_pi_inspection_runs_by_domain_and_risk",
            "bari_pi_nav2_telemetry_samples_total",
            "bari_pi_nav2_max_recoveries",
            "bari_pi_simulated_missions_by_status",
            "bari_pi_nav2_position_tracking_error_mean_abs_meters",
            "bari_pi_nav2_position_tracking_error_max_abs_meters",
            "bari_pi_nav2_heading_tracking_error_mean_abs_radians",
            "bari_pi_nav2_heading_tracking_error_max_abs_radians",
            "bari_pi_asset_pose_samples_total",
            "bari_pi_assets_with_pose_total",
            "bari_pi_asset_pose_quality_mean",
        }
        self.assertTrue(expected.issubset(expressions))
        serialized = json.dumps(dashboard)
        self.assertNotIn("robot_id", serialized)
        self.assertNotIn("worker_id", serialized)
        self.assertNotIn("mission_id", serialized)
        self.assertEqual(len(dashboard["panels"]), 15)
        self.assertEqual(dashboard["version"], 3)


if __name__ == "__main__":
    unittest.main()
