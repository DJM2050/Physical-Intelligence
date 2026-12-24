"""Small standard-library HTTP client for the BARI PI simulation mission queue."""
from __future__ import annotations

import json
import math
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen


class BARIAPIError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class BARIAPIClient:
    def __init__(self, base_url: str, api_key: str, timeout_seconds: float = 5.0):
        parts = urlsplit(base_url)
        if parts.scheme not in {"http", "https"} or not parts.netloc:
            raise ValueError("base_url must be an absolute HTTP(S) URL")
        if parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError("base_url cannot contain credentials, query or fragment")
        loopback = parts.hostname in {"localhost", "127.0.0.1", "::1"}
        if parts.scheme != "https" and not loopback:
            raise ValueError("HTTPS is required except for loopback simulation development")
        if not isinstance(api_key, str) or not api_key.strip():
            raise ValueError("api_key is required")
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive and finite")
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds

    def _request(self, method: str, path: str, payload: dict | None = None):
        body = None if payload is None else json.dumps(payload, separators=(",", ":")).encode("utf-8")
        request = Request(
            self.base_url + path,
            data=body,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "X-API-Key": self.api_key,
            },
            method=method,
        )
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                raw = response.read(1_048_577)
                if len(raw) > 1_048_576:
                    raise BARIAPIError("BARI PI API response exceeded the 1 MiB limit")
                if not raw:
                    return {}
                try:
                    return json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise BARIAPIError("BARI PI API returned invalid JSON") from exc
        except HTTPError as exc:
            raise BARIAPIError(f"BARI PI API returned HTTP {exc.code}", exc.code) from exc
        except URLError as exc:
            raise BARIAPIError("BARI PI API is unavailable") from exc

    def create_mission(self, payload: dict):
        return self._request("POST", "/v1/ros2/simulated-missions", payload)

    def list_missions(self, *, status: str | None = None, robot_id: str | None = None, limit: int = 50):
        query = {"limit": str(limit)}
        if status is not None:
            query["status"] = status
        if robot_id is not None:
            query["robot_id"] = robot_id
        return self._request("GET", "/v1/ros2/simulated-missions?" + urlencode(query))

    def get_mission(self, mission_id: str):
        return self._request("GET", f"/v1/ros2/simulated-missions/{mission_id}")

    def claim_mission(self, mission_id: str, worker_id: str):
        return self._request(
            "POST",
            f"/v1/ros2/simulated-missions/{mission_id}/claim",
            {"worker_id": worker_id},
        )

    def update_status(self, mission_id: str, worker_id: str, status: str, message: str = ""):
        return self._request(
            "POST",
            f"/v1/ros2/simulated-missions/{mission_id}/status",
            {"worker_id": worker_id, "status": status, "result_message": message[:512]},
        )

    def record_telemetry(self, mission_id: str, payload: dict):
        return self._request(
            "POST",
            f"/v1/ros2/simulated-missions/{mission_id}/telemetry",
            payload,
        )

    def list_telemetry(self, mission_id: str, *, limit: int = 100):
        return self._request(
            "GET",
            f"/v1/ros2/simulated-missions/{mission_id}/telemetry?" + urlencode({"limit": str(limit)}),
        )


class BARIAPIDevicePoseClient:
    """Send pose samples with one asset-scoped device token.

    This client is intentionally separate from BARIAPIClient: the mission
    worker keeps its administrative API key for queue/status operations, while
    pose ingestion uses only the robot asset's X-Device-Token credential.
    """

    def __init__(self, base_url: str, device_token: str, timeout_seconds: float = 5.0):
        parts = urlsplit(base_url)
        if parts.scheme not in {"http", "https"} or not parts.netloc:
            raise ValueError("base_url must be an absolute HTTP(S) URL")
        if parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError("base_url cannot contain credentials, query or fragment")
        loopback = parts.hostname in {"localhost", "127.0.0.1", "::1"}
        if parts.scheme != "https" and not loopback:
            raise ValueError("HTTPS is required except for loopback simulation development")
        if not isinstance(device_token, str) or not device_token.strip():
            raise ValueError("device_token is required")
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive and finite")
        self.base_url = base_url.rstrip("/")
        self.device_token = device_token
        self.timeout_seconds = timeout_seconds

    def record_pose(self, payload: dict):
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        request = Request(
            self.base_url + "/v1/device-poses",
            data=body,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "X-Device-Token": self.device_token,
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                raw = response.read(1_048_577)
                if len(raw) > 1_048_576:
                    raise BARIAPIError("BARI PI pose API response exceeded the 1 MiB limit")
                if not raw:
                    return {}
                try:
                    return json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise BARIAPIError("BARI PI pose API returned invalid JSON") from exc
        except HTTPError as exc:
            raise BARIAPIError(f"BARI PI pose API returned HTTP {exc.code}", exc.code) from exc
        except URLError as exc:
            raise BARIAPIError("BARI PI pose API is unavailable") from exc
