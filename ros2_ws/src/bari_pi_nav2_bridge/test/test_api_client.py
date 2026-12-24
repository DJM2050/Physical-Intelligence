import unittest
from unittest.mock import patch

from bari_pi_nav2_bridge.api_client import BARIAPIClient, BARIAPIError


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload
        self.status = 200

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, _size=-1):
        return self.payload


class BARIAPIClientTests(unittest.TestCase):
    def test_non_loopback_http_is_rejected(self):
        with self.assertRaises(ValueError):
            BARIAPIClient("http://api.example.internal", "test-key")
        with self.assertRaises(ValueError):
            BARIAPIClient("https://user:pass@example.internal", "test-key")

    def test_loopback_http_is_allowed_for_local_simulation(self):
        client = BARIAPIClient("http://127.0.0.1:8000", "test-key")
        self.assertEqual(client.base_url, "http://127.0.0.1:8000")

    def test_mission_queue_get_uses_api_key_header(self):
        client = BARIAPIClient("http://localhost:8000", "test-key")
        with patch(
            "bari_pi_nav2_bridge.api_client.urlopen",
            return_value=FakeResponse(b'{"mission_id":"abc"}'),
        ) as mocked:
            result = client.list_missions(status="queued", robot_id="robot-1", limit=3)
        request = mocked.call_args.args[0]
        self.assertEqual(request.get_header("X-api-key"), "test-key")
        self.assertIn("status=queued", request.full_url)
        self.assertIn("robot_id=robot-1", request.full_url)
        self.assertEqual(result["mission_id"], "abc")

    def test_oversized_api_response_is_rejected(self):
        client = BARIAPIClient("http://localhost:8000", "test-key")
        with patch(
            "bari_pi_nav2_bridge.api_client.urlopen",
            return_value=FakeResponse(b"x" * 1_048_577),
        ):
            with self.assertRaises(BARIAPIError):
                client.list_missions()


if __name__ == "__main__":
    unittest.main()
