import tempfile
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from bari_pi.core import Domain
from bari_pi.edge_opcua import OpcUaNodeMapping, OpcUaReadOnlyCollector
from bari_pi.outbox import DurableObservationOutbox


_MISSING = object()


class FakeNode:
    def __init__(self, data_value):
        self.data_value = data_value
        self.reads = 0
        self.write_attempts = 0

    async def read_data_value(self):
        self.reads += 1
        return self.data_value

    async def write_value(self, *_args, **_kwargs):
        self.write_attempts += 1
        raise AssertionError("the BARI OPC UA collector must never write")

    async def call_method(self, *_args, **_kwargs):
        raise AssertionError("the BARI OPC UA collector must never call server methods")


class FakeClient:
    def __init__(self, nodes):
        self.nodes = nodes
        self.security_string = None
        self.application_uri = None
        self.entered = False
        self.exited = False
        self.lookups = []
        self.namespace_lookups = []

    async def set_security_string(self, value):
        self.security_string = value

    async def __aenter__(self):
        self.entered = True
        return self

    async def __aexit__(self, *_args):
        self.exited = True
        return False

    async def get_namespace_index(self, namespace_uri):
        self.namespace_lookups.append(namespace_uri)
        return {"urn:bari:site01": 2}[namespace_uri]

    def get_node_from_string(self, node_id):
        self.lookups.append(node_id)
        if node_id.startswith("ns=2;"):
            node_id = node_id.replace("ns=2;", "nsu=urn:bari:site01;", 1)
        return self.nodes[node_id]


try:
    from asyncua import ua as asyncua_ua
except ImportError:  # The connector remains optional for API-only installs.
    asyncua_ua = None


class OpcUaNodeIdCompatibilityTests(unittest.TestCase):
    @unittest.skipIf(asyncua_ua is None, "install the optional edge-opcua extra")
    def test_asyncua_parses_namespace_uri_and_numeric_nodeids(self):
        expanded = asyncua_ua.ExpandedNodeId.from_string(
            "nsu=urn:bari:site01;s=Site01/Cabinet17/Temperature"
        )
        self.assertEqual(expanded.NamespaceUri, "urn:bari:site01")
        self.assertEqual(expanded.Identifier, "Site01/Cabinet17/Temperature")
        numeric = asyncua_ua.NodeId.from_string("ns=2;i=2258")
        self.assertEqual(numeric.NamespaceIndex, 2)
        self.assertEqual(numeric.Identifier, 2258)


class OpcUaReadOnlyCollectorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.ca = self.root / "trusted-server.der"
        self.client_cert = self.root / "client.der"
        self.client_key = self.root / "client-key.pem"
        for path in (self.ca, self.client_cert, self.client_key):
            path.write_text("synthetic test certificate material", encoding="utf-8")
        self.client_key.chmod(0o600)
        self.outbox = DurableObservationOutbox(str(self.root / "outbox.sqlite"))
        self.timestamp = datetime(2026, 12, 24, 10, 30, tzinfo=timezone.utc)
        self.asset_id = str(uuid.uuid4())
        self.mapping = OpcUaNodeMapping(
            node_id="nsu=urn:bari:site01;s=Site01/Cabinet17/Temperature",
            domain=Domain.TELECOM,
            source_id="CABINET-17",
            metric="cabinet_temperature",
            unit="celsius",
            minimum_value=-20,
            maximum_value=100,
            asset_id=self.asset_id,
        )

    def tearDown(self):
        self.outbox.close()
        self.temp_dir.cleanup()

    def data_value(self, value=42.5, source_timestamp=_MISSING):
        return SimpleNamespace(
            Value=SimpleNamespace(Value=value),
            SourceTimestamp=self.timestamp if source_timestamp is _MISSING else source_timestamp,
            ServerTimestamp=self.timestamp,
            StatusCode=SimpleNamespace(is_good=lambda: True),
        )

    def collector(self, data_value=None, *, mappings=None):
        node = FakeNode(data_value or self.data_value())
        client = FakeClient({self.mapping.node_id: node})
        factory_calls = []

        def client_factory(**kwargs):
            factory_calls.append(kwargs)
            return client

        instance = OpcUaReadOnlyCollector(
            endpoint="opc.tcp://opcua-lab.internal:4840/bari",
            client_certificate=str(self.client_cert),
            client_private_key=str(self.client_key),
            trusted_server_certificate=str(self.ca),
            client_application_uri="urn:bari:edge:opcua:site01",
            node_mappings=mappings or [self.mapping],
            outbox=self.outbox,
            client_factory=client_factory,
        )
        return instance, client, node, factory_calls

    async def test_secure_read_maps_source_timestamp_and_persists_once(self):
        collector, client, node, calls = self.collector()
        report = await collector.collect_once()

        self.assertEqual(report.nodes_configured, 1)
        self.assertEqual(report.observations_read, 1)
        self.assertEqual(report.observations_persisted, 1)
        self.assertEqual(report.duplicates, 0)
        self.assertEqual(report.rejected, 0)
        self.assertEqual(self.outbox.status()["pending_count"], 1)
        delivered = []
        flush = self.outbox.flush(delivered.append, now=datetime.now(timezone.utc) + timedelta(seconds=1))
        self.assertEqual(flush.delivered, 1)
        self.assertEqual(delivered[0].asset_id, self.asset_id)
        self.assertEqual(client.application_uri, "urn:bari:edge:opcua:site01")
        self.assertEqual(client.security_string.split(",")[:2], ["Basic256Sha256", "SignAndEncrypt"])
        self.assertIn(str(self.ca.resolve()), client.security_string)
        self.assertTrue(client.entered)
        self.assertTrue(client.exited)
        self.assertEqual(calls, [{"url": "opc.tcp://opcua-lab.internal:4840/bari"}])
        self.assertEqual(client.namespace_lookups, ["urn:bari:site01"])
        self.assertEqual(client.lookups, ["ns=2;s=Site01/Cabinet17/Temperature"])
        self.assertEqual(node.write_attempts, 0)

    async def test_same_source_timestamp_is_idempotently_buffered(self):
        collector, _client, _node, _calls = self.collector()
        first = await collector.collect_once()
        second = await collector.collect_once()
        self.assertEqual(first.observations_persisted, 1)
        self.assertEqual(second.duplicates, 1)
        self.assertEqual(self.outbox.status()["pending_count"], 1)

    async def test_changed_value_for_same_source_timestamp_is_reported_as_conflict(self):
        collector, _client, _node, _calls = self.collector()
        await collector.collect_once()
        conflicting = OpcUaReadOnlyCollector(
            endpoint=collector.endpoint,
            client_certificate=str(self.client_cert),
            client_private_key=str(self.client_key),
            trusted_server_certificate=str(self.ca),
            client_application_uri="urn:bari:edge:opcua:site01",
            node_mappings=[self.mapping],
            outbox=self.outbox,
            client_factory=lambda **_kwargs: FakeClient({
                self.mapping.node_id: FakeNode(self.data_value(value=43.0))
            }),
        )
        report = await conflicting.collect_once()
        self.assertEqual(report.rejected, 1)
        self.assertIn("OutboxConflictError", report.failure_types)
        self.assertEqual(self.outbox.status()["pending_count"], 1)

    async def test_bad_source_timestamp_and_non_numeric_values_are_rejected(self):
        for value, timestamp in (
            (42.0, None),
            (True, self.timestamp),
            (float("nan"), self.timestamp),
            ("42.0", self.timestamp),
        ):
            collector, _client, _node, _calls = self.collector(
                self.data_value(value=value, source_timestamp=timestamp)
            )
            report = await collector.collect_once()
            self.assertEqual(report.rejected, 1)
            self.assertEqual(report.observations_persisted, 0)
        self.assertEqual(self.outbox.status()["pending_count"], 0)

    async def test_uncertain_bad_or_missing_status_codes_are_rejected(self):
        for status_code in (
            SimpleNamespace(is_good=lambda: False),
            SimpleNamespace(is_bad=lambda: True),
            None,
        ):
            data = self.data_value()
            data.StatusCode = status_code
            collector, _client, _node, _calls = self.collector(data)
            report = await collector.collect_once()
            self.assertEqual(report.rejected, 1)
            self.assertEqual(report.observations_persisted, 0)
        self.assertEqual(self.outbox.status()["pending_count"], 0)

    async def test_naive_source_timestamp_and_engineering_range_are_rejected(self):
        collector, _client, _node, _calls = self.collector(
            self.data_value(source_timestamp=datetime(2026, 12, 24, 10, 30))
        )
        report = await collector.collect_once()
        self.assertEqual(report.rejected, 1)
        outside, _client, _node, _calls = self.collector(self.data_value(value=150.0))
        report = await outside.collect_once()
        self.assertEqual(report.rejected, 1)
        self.assertEqual(self.outbox.status()["pending_count"], 0)

    async def test_invalid_connection_security_and_node_mapping_are_rejected(self):
        with self.assertRaises(ValueError):
            OpcUaNodeMapping(
                node_id="ns=2;s=Bad",
                domain=Domain.TELECOM,
                source_id="",
                metric="temperature",
                unit="celsius",
            )
        with self.assertRaises(ValueError):
            OpcUaNodeMapping(
                node_id="ns=2;s=Bad",
                domain=Domain.TELECOM,
                source_id="CABINET-1",
                metric="temperature",
                unit="celsius",
                quality=True,
            )
        with self.assertRaises(ValueError):
            OpcUaNodeMapping(
                node_id="ns=2;s=Bad",
                domain=Domain.TELECOM,
                source_id="CABINET-1",
                metric="temperature",
                unit="celsius",
                minimum_value=100,
                maximum_value=0,
            )
        self.client_key.chmod(0o644)
        with self.assertRaises(ValueError):
            OpcUaReadOnlyCollector(
                endpoint="opc.tcp://opcua.internal:4840",
                client_certificate=str(self.client_cert),
                client_private_key=str(self.client_key),
                trusted_server_certificate=str(self.ca),
                client_application_uri="urn:bari:edge:opcua:site01",
                node_mappings=[self.mapping],
                outbox=self.outbox,
                client_factory=lambda **_kwargs: None,
            )
        self.client_key.chmod(0o600)
        with self.assertRaises(ValueError):
            OpcUaReadOnlyCollector(
                endpoint="opc.tcp://anonymous:password@opcua.internal:4840",
                client_certificate=str(self.client_cert),
                client_private_key=str(self.client_key),
                trusted_server_certificate=str(self.ca),
                client_application_uri="urn:bari:edge:opcua:site01",
                node_mappings=[self.mapping],
                outbox=self.outbox,
                client_factory=lambda **_kwargs: None,
            )
        with self.assertRaises(ValueError):
            OpcUaReadOnlyCollector(
                endpoint="opc.tcp://opcua.internal:4840",
                client_certificate=str(self.client_cert),
                client_private_key=str(self.client_key),
                trusted_server_certificate=str(self.ca),
                client_application_uri="urn:bari:edge:opcua:site01",
                node_mappings=[self.mapping, self.mapping],
                outbox=self.outbox,
                client_factory=lambda **_kwargs: None,
            )
        namespace_uri_mapping = OpcUaNodeMapping(
            node_id="nsu=urn:vendor:site01;s=Cabinet/Temperature",
            domain=Domain.TELECOM,
            source_id="CABINET-1",
            metric="temperature",
            unit="celsius",
        )
        numeric_namespace_mapping = OpcUaNodeMapping(
            node_id="ns=2;i=2258",
            domain=Domain.TELECOM,
            source_id="CABINET-1",
            metric="temperature",
            unit="celsius",
        )
        self.assertTrue(namespace_uri_mapping.node_id.startswith("nsu="))
        self.assertTrue(numeric_namespace_mapping.node_id.startswith("ns="))
        with self.assertRaises(ValueError):
            OpcUaNodeMapping(
                node_id="ns=2;s=",
                domain=Domain.TELECOM,
                source_id="CABINET-1",
                metric="temperature",
                unit="celsius",
            )


if __name__ == "__main__":
    unittest.main()
