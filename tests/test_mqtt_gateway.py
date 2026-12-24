import json
import unittest
import uuid
from datetime import datetime, timezone
from unittest.mock import patch

from bari_pi.core import Domain
from bari_pi.mqtt_gateway import (
    DuplicateEventError,
    HttpObservationSink,
    MQTTContractError,
    MQTTObservationGateway,
)


class MQTTObservationGatewayTests(unittest.TestCase):
    def setUp(self):
        self.accepted = []
        self.gateway = MQTTObservationGateway(self.accepted.append, deduplication_capacity=2)
        self.payload = {
            "schema_version": 1,
            "event_id": "evt-mqtt-001",
            "domain": "telecom",
            "source_id": "site-01",
            "metric": "cabinet_temperature",
            "value": 43.5,
            "unit": "celsius",
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "quality": 0.98,
            "asset_id": str(uuid.uuid4()),
        }
        self.topic = "bari/v1/observations/telecom/site-01"

    def test_device_scoped_gateway_rejects_observation_without_canonical_asset(self):
        gateway = MQTTObservationGateway(self.accepted.append, require_asset_id=True)
        payload = dict(self.payload)
        payload.pop("asset_id")
        with self.assertRaises(MQTTContractError):
            gateway.parse(self.topic, json.dumps(payload))
        self.assertEqual(self.accepted, [])

    def test_valid_event_maps_to_shared_observation_contract(self):
        event = self.gateway.ingest(self.topic, json.dumps(self.payload))
        self.assertEqual(event.domain, Domain.TELECOM)
        self.assertEqual(event.source_id, "site-01")
        self.assertEqual(event.value, 43.5)
        self.assertEqual(event.asset_id, self.payload["asset_id"])
        self.assertEqual(len(self.accepted), 1)

    def test_topic_and_payload_domain_must_match(self):
        payload = dict(self.payload, domain="robotics")
        with self.assertRaises(MQTTContractError):
            self.gateway.ingest(self.topic, json.dumps(payload))

    def test_topic_and_payload_source_must_match(self):
        payload = dict(self.payload, source_id="site-02")
        with self.assertRaises(MQTTContractError):
            self.gateway.ingest(self.topic, json.dumps(payload))

    def test_duplicate_event_id_is_rejected(self):
        self.gateway.ingest(self.topic, json.dumps(self.payload))
        with self.assertRaises(DuplicateEventError):
            self.gateway.ingest(self.topic, json.dumps(self.payload))

    def test_unknown_fields_and_schema_versions_are_rejected(self):
        with self.assertRaises(MQTTContractError):
            self.gateway.ingest(self.topic, json.dumps(dict(self.payload, secret="unexpected")))
        with self.assertRaises(MQTTContractError):
            self.gateway.ingest(self.topic, json.dumps(dict(self.payload, schema_version=2)))

    def test_invalid_timestamp_and_non_finite_values_are_rejected(self):
        with self.assertRaises(MQTTContractError):
            self.gateway.ingest(self.topic, json.dumps(dict(self.payload, observed_at="2026-12-23T10:00:00")))
        with self.assertRaises(MQTTContractError):
            self.gateway.ingest(self.topic, json.dumps(dict(self.payload, value=float("nan"))))

    def test_payload_size_and_topic_shape_are_bounded(self):
        gateway = MQTTObservationGateway(self.accepted.append, max_payload_bytes=256)
        with self.assertRaises(MQTTContractError):
            gateway.ingest(self.topic, b"x" * 257)
        with self.assertRaises(MQTTContractError):
            self.gateway.ingest("bari/v1/observations/telecom/site-01/extra", json.dumps(self.payload))

    def test_sink_failure_does_not_mark_event_as_accepted(self):
        def failing_sink(_event):
            raise RuntimeError("temporary sink error")

        gateway = MQTTObservationGateway(failing_sink)
        with self.assertRaises(RuntimeError):
            gateway.ingest(self.topic, json.dumps(self.payload))


class HttpObservationSinkTests(unittest.TestCase):
    def test_requires_https_for_non_loopback_hosts(self):
        with self.assertRaises(ValueError):
            HttpObservationSink("http://api.example.com", "test-key")
        with self.assertRaises(ValueError):
            HttpObservationSink("https://user:pass@api.example.com", "test-key")

    def test_device_token_mode_targets_scoped_endpoint_and_keeps_token_out_of_payload(self):
        sink = HttpObservationSink(
            "https://api.example.internal",
            api_key=None,
            device_token="device-scoped-secret",
        )
        gateway = MQTTObservationGateway(sink)
        payload = {
            "schema_version": 1,
            "event_id": "evt-device-forward-001",
            "domain": "facilities",
            "source_id": "rack-01",
            "metric": "inlet_temperature",
            "value": 24.5,
            "unit": "celsius",
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "asset_id": str(uuid.uuid4()),
        }

        class FakeResponse:
            status = 201

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

        with patch("bari_pi.mqtt_gateway.urlopen", return_value=FakeResponse()) as mocked:
            gateway.ingest(
                "bari/v1/observations/facilities/rack-01",
                json.dumps(payload),
            )
        request = mocked.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.example.internal/v1/device-observations")
        self.assertEqual(request.get_header("X-device-token"), "device-scoped-secret")
        self.assertIsNone(request.get_header("X-api-key"))
        forwarded = json.loads(request.data.decode("utf-8"))
        self.assertEqual(forwarded["asset_id"], payload["asset_id"])
        self.assertNotIn("device-scoped-secret", request.data.decode("utf-8"))

    def test_device_token_mode_requires_canonical_asset_link(self):
        sink = HttpObservationSink(
            "https://api.example.internal",
            api_key=None,
            device_token="device-scoped-secret",
        )
        gateway = MQTTObservationGateway(sink)
        payload = {
            "schema_version": 1,
            "event_id": "evt-device-forward-no-asset",
            "domain": "facilities",
            "source_id": "rack-01",
            "metric": "inlet_temperature",
            "value": 24.5,
            "unit": "celsius",
            "observed_at": datetime.now(timezone.utc).isoformat(),
        }
        with self.assertRaises(ValueError):
            gateway.ingest(
                "bari/v1/observations/facilities/rack-01",
                json.dumps(payload),
            )

    def test_http_sink_requires_exactly_one_authentication_mode(self):
        with self.assertRaises(ValueError):
            HttpObservationSink("https://api.example.internal")
        with self.assertRaises(ValueError):
            HttpObservationSink(
                "https://api.example.internal",
                api_key="admin-secret",
                device_token="device-secret",
            )

    def test_forwards_contract_with_api_key_header(self):
        sink = HttpObservationSink("http://127.0.0.1:8000", "test-key")
        event_gateway = MQTTObservationGateway(lambda event: sink(event))
        payload = {
            "schema_version": 1,
            "event_id": "evt-forward-001",
            "domain": "facilities",
            "source_id": "rack-01",
            "metric": "inlet_temperature",
            "value": 24.5,
            "unit": "celsius",
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "asset_id": str(uuid.uuid4()),
        }

        class FakeResponse:
            def __init__(self, status):
                self.status = status

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

        for acknowledged_status in (201, 200):
            # A new gateway models a distinct process/re-delivery attempt; the
            # local in-memory dedupe cache must not suppress the HTTP retry test.
            event_gateway = MQTTObservationGateway(lambda event: sink(event))
            with patch(
                "bari_pi.mqtt_gateway.urlopen",
                return_value=FakeResponse(acknowledged_status),
            ) as mocked:
                event_gateway.ingest(
                    "bari/v1/observations/facilities/rack-01", json.dumps(payload)
                )

        request = mocked.call_args.args[0]
        self.assertEqual(request.full_url, "http://127.0.0.1:8000/v1/observations")
        self.assertEqual(request.get_header("X-api-key"), "test-key")
        forwarded = json.loads(request.data.decode("utf-8"))
        self.assertEqual(forwarded["event_id"], "evt-forward-001")
        self.assertEqual(forwarded["asset_id"], payload["asset_id"])
        self.assertNotIn("schema_version", forwarded)


if __name__ == "__main__":
    unittest.main()
