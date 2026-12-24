import json
import tempfile
import unittest
from pathlib import Path

from bari_pi.core import Domain
from bari_pi.edge_opcua_runner import _load_mappings, _validate_device_token_mappings


class OpcUaNodeMapLoaderTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = Path(self.temp_dir.name) / "nodes.json"

    def tearDown(self):
        self.temp_dir.cleanup()

    def write(self, payload):
        self.path.write_text(json.dumps(payload), encoding="utf-8")
        return str(self.path)

    def test_loads_bounded_explicit_mappings_and_canonical_asset_ids(self):
        asset_id = "11111111-1111-4111-8111-111111111111"
        mappings = _load_mappings(self.write([{
            "node_id": "ns=2;s=Site01/Cabinet17/Temperature",
            "domain": "telecom",
            "source_id": "CABINET-17",
            "metric": "cabinet_temperature",
            "unit": "celsius",
            "quality": 0.95,
            "minimum_value": -20,
            "maximum_value": 100,
            "asset_id": asset_id,
        }]))
        self.assertEqual(len(mappings), 1)
        self.assertEqual(mappings[0].domain, Domain.TELECOM)
        self.assertEqual(mappings[0].asset_id, asset_id)

    def test_rejects_unknown_fields_duplicate_nodeids_and_invalid_assets(self):
        base = {
            "node_id": "ns=2;s=Site01/Cabinet17/Temperature",
            "domain": "telecom",
            "source_id": "CABINET-17",
            "metric": "cabinet_temperature",
            "unit": "celsius",
        }
        for payload in (
            [{**base, "unexpected": "not allowed"}],
            [base, base],
            [{**base, "asset_id": "not-a-uuid"}],
            [{"node_id": "ns=2;s=", "domain": "telecom", "source_id": "A", "metric": "m", "unit": "u"}],
            [],
        ):
            with self.subTest(payload=payload):
                with self.assertRaises(RuntimeError):
                    _load_mappings(self.write(payload))

    def test_device_token_requires_every_mapping_to_share_one_asset_scope(self):
        base = {
            "node_id": "ns=2;s=Site01/Cabinet17/Temperature",
            "domain": "telecom",
            "source_id": "CABINET-17",
            "metric": "cabinet_temperature",
            "unit": "celsius",
            "asset_id": "11111111-1111-4111-8111-111111111111",
        }
        valid = _load_mappings(self.write([base, {
            **base,
            "node_id": "ns=2;s=Site01/Cabinet17/Humidity",
            "metric": "cabinet_humidity",
        }]))
        _validate_device_token_mappings(valid)

        missing_asset = _load_mappings(self.write([{key: value for key, value in base.items() if key != "asset_id"}]))
        with self.assertRaises(RuntimeError):
            _validate_device_token_mappings(missing_asset)

        mixed_scope = _load_mappings(self.write([base, {
            **base,
            "node_id": "ns=2;s=Site01/Cabinet18/Temperature",
            "source_id": "CABINET-18",
            "asset_id": "22222222-2222-4222-8222-222222222222",
        }]))
        with self.assertRaises(RuntimeError):
            _validate_device_token_mappings(mixed_scope)

    def test_rejects_non_json_oversized_and_non_array_files(self):
        self.path.write_text("{invalid", encoding="utf-8")
        with self.assertRaises(RuntimeError):
            _load_mappings(str(self.path))
        self.path.write_text(json.dumps({"node": "not-an-array"}), encoding="utf-8")
        with self.assertRaises(RuntimeError):
            _load_mappings(str(self.path))
        self.path.write_text(" " * 65_537, encoding="utf-8")
        with self.assertRaises(RuntimeError):
            _load_mappings(str(self.path))


if __name__ == "__main__":
    unittest.main()
