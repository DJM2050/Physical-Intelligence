import hashlib
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select

from bari_pi.api import create_app
from bari_pi.db import DeviceCredentialEventRow, DeviceCredentialRow, ObservationRow


class DeviceIdentityApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "device-identity.db")
        self.app = create_app(f"sqlite:///{self.db_path}", "admin-test-secret")
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.admin = {"X-API-Key": "admin-test-secret"}
        created = self.client.post(
            "/v1/assets",
            headers=self.admin,
            json={
                "domain": "facilities",
                "site_id": "site-device-01",
                "asset_tag": "DC-01-RACK-01",
                "name": "Data center rack 01",
                "asset_type": "rack",
                "location": {},
                "metadata": {},
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        self.asset_id = created.json()["asset_id"]

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.tmp.cleanup()

    def issue(self, *, source_id="DC-01-RACK-01", site_id="site-device-01", domain="facilities", expires=None):
        return self.client.post(
            "/v1/device-credentials",
            headers=self.admin,
            json={
                "device_id": "edge-gateway-01",
                "site_id": site_id,
                "domain": domain,
                "source_id": source_id,
                "asset_id": self.asset_id,
                "expires_at": (expires or datetime.now(timezone.utc) + timedelta(hours=2)).isoformat(),
            },
        )

    def observation(self, *, event_id="device-event-001", asset_id=None, source_id="DC-01-RACK-01", domain="facilities"):
        return {
            "event_id": event_id,
            "asset_id": asset_id or self.asset_id,
            "domain": domain,
            "source_id": source_id,
            "metric": "temperature",
            "value": 23.5,
            "unit": "Cel",
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "quality": 1.0,
        }

    def test_credential_is_one_time_disclosed_hashed_and_asset_scoped(self):
        issued = self.issue()
        self.assertEqual(issued.status_code, 201, issued.text)
        data = issued.json()
        token = data["device_token"]
        self.assertEqual(data["token_disclosure"], "shown_once")
        self.assertEqual(issued.text.count(token), 1)

        with self.app.state.session_factory() as session:
            row = session.get(DeviceCredentialRow, data["credential_id"])
            self.assertIsNotNone(row)
            self.assertEqual(row.token_sha256, hashlib.sha256(token.encode()).hexdigest())
            self.assertNotEqual(row.token_sha256, token)

        denied = self.client.post("/v1/device-observations", json=self.observation())
        self.assertEqual(denied.status_code, 401)

        observation = self.observation()
        accepted = self.client.post(
            "/v1/device-observations",
            headers={"X-Device-Token": token},
            json=observation,
        )
        self.assertEqual(accepted.status_code, 201, accepted.text)

        replay = self.client.post(
            "/v1/device-observations",
            headers={"X-Device-Token": token},
            json=observation,
        )
        self.assertEqual(replay.status_code, 200, replay.text)

        with self.app.state.session_factory() as session:
            row = session.get(DeviceCredentialRow, data["credential_id"])
            self.assertIsNotNone(row.last_used_at)

    def test_credential_cannot_write_outside_asset_domain_or_source_scope(self):
        issued = self.issue()
        token = issued.json()["device_token"]
        headers = {"X-Device-Token": token}

        wrong_source = self.client.post(
            "/v1/device-observations",
            headers=headers,
            json=self.observation(event_id="wrong-source", source_id="OTHER-ASSET"),
        )
        self.assertEqual(wrong_source.status_code, 403)

        wrong_domain = self.client.post(
            "/v1/device-observations",
            headers=headers,
            json=self.observation(event_id="wrong-domain", domain="telecom"),
        )
        self.assertEqual(wrong_domain.status_code, 403)

    def test_credential_issue_requires_admin_and_valid_asset_scope(self):
        no_admin = self.client.post(
            "/v1/device-credentials",
            json={
                "device_id": "edge-01",
                "site_id": "site-device-01",
                "domain": "facilities",
                "source_id": "DC-01-RACK-01",
                "asset_id": self.asset_id,
                "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
            },
        )
        self.assertEqual(no_admin.status_code, 401)

        mismatch = self.issue(site_id="another-site")
        self.assertEqual(mismatch.status_code, 409)

        expired = self.issue(expires=datetime.now(timezone.utc) - timedelta(minutes=1))
        self.assertEqual(expired.status_code, 422)

    def test_revocation_immediately_blocks_device_ingestion(self):
        issued = self.issue()
        data = issued.json()
        token = data["device_token"]
        revoked = self.client.post(
            f"/v1/device-credentials/{data['credential_id']}/revoke",
            headers=self.admin,
        )
        self.assertEqual(revoked.status_code, 200, revoked.text)
        self.assertEqual(revoked.json()["status"], "revoked")

        history = self.client.get(
            f"/v1/device-credentials/{data['credential_id']}/history",
            headers=self.admin,
        )
        self.assertEqual(history.status_code, 200, history.text)
        self.assertEqual([item["event_type"] for item in history.json()], ["issued", "revoked"])
        self.assertNotIn(token, history.text)
        with self.app.state.session_factory() as session:
            audit_rows = list(session.scalars(select(DeviceCredentialEventRow)).all())
        self.assertEqual(len(audit_rows), 2)

        blocked = self.client.post(
            "/v1/device-observations",
            headers={"X-Device-Token": token},
            json=self.observation(),
        )
        self.assertEqual(blocked.status_code, 401)

    def test_device_batch_is_atomic_scoped_and_idempotent(self):
        issued = self.issue()
        token = issued.json()["device_token"]
        headers = {"X-Device-Token": token}
        events = [
            self.observation(event_id="batch-device-001"),
            self.observation(event_id="batch-device-002"),
        ]

        accepted = self.client.post(
            "/v1/device-observations/batch",
            headers=headers,
            json={"events": events},
        )
        self.assertEqual(accepted.status_code, 201, accepted.text)
        self.assertEqual(accepted.json()["received_count"], 2)
        self.assertEqual(accepted.json()["created_count"], 2)
        self.assertEqual(accepted.json()["duplicate_count"], 0)

        replay = self.client.post(
            "/v1/device-observations/batch",
            headers=headers,
            json={"events": events},
        )
        self.assertEqual(replay.status_code, 201, replay.text)
        self.assertEqual(replay.json()["created_count"], 0)
        self.assertEqual(replay.json()["duplicate_count"], 2)

        changed = [dict(events[0], value=99.0), events[1]]
        conflict = self.client.post(
            "/v1/device-observations/batch",
            headers=headers,
            json={"events": changed},
        )
        self.assertEqual(conflict.status_code, 409)

        invalid_scope = [
            self.observation(event_id="batch-atomic-valid"),
            self.observation(event_id="batch-atomic-invalid", source_id="OTHER-ASSET"),
        ]
        rejected = self.client.post(
            "/v1/device-observations/batch",
            headers=headers,
            json={"events": invalid_scope},
        )
        self.assertEqual(rejected.status_code, 403)
        with self.app.state.session_factory() as session:
            ids = {row.event_id for row in session.scalars(select(ObservationRow)).all()}
        self.assertNotIn("batch-atomic-valid", ids)
        self.assertNotIn("batch-atomic-invalid", ids)

    def test_expired_credential_is_rejected_after_issuance(self):
        issued = self.issue()
        data = issued.json()
        token = data["device_token"]
        with self.app.state.session_factory() as session:
            row = session.get(DeviceCredentialRow, data["credential_id"])
            row.expires_at = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
            session.commit()

        response = self.client.post(
            "/v1/device-observations",
            headers={"X-Device-Token": token},
            json=self.observation(event_id="expired-device-event"),
        )
        self.assertEqual(response.status_code, 401)

    def test_unknown_token_and_malformed_credential_id_are_rejected(self):
        unknown = self.client.post(
            "/v1/device-observations",
            headers={"X-Device-Token": "not-a-real-token"},
            json=self.observation(),
        )
        self.assertEqual(unknown.status_code, 401)

        malformed = self.client.post(
            "/v1/device-credentials/not-a-uuid/revoke",
            headers=self.admin,
        )
        self.assertEqual(malformed.status_code, 422)


if __name__ == "__main__":
    unittest.main()
