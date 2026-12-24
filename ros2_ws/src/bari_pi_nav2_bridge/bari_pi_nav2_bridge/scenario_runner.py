"""Submit repeatable BARI Nav2 waypoint scenarios and wait for outcomes."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
import time
import uuid

from ament_index_python.packages import get_package_share_directory

from .api_client import BARIAPIClient, BARIAPIError


TERMINAL = {"succeeded", "failed", "canceled"}


def load_scenarios() -> dict:
    path = Path(get_package_share_directory("bari_pi_nav2_bridge")) / "scenarios" / "nav2_scenarios.json"
    return json.loads(path.read_text(encoding="utf-8"))


def run_scenario(client: BARIAPIClient, name: str, data: dict, robot_id: str, timeout_seconds: int) -> dict:
    mission_id = str(uuid.uuid4())
    expires_at = (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()
    payload = {
        "mission_id": mission_id,
        "robot_id": robot_id,
        "frame_id": data.get("frame_id", "map"),
        "target_x": data["target_x"],
        "target_y": data["target_y"],
        "target_yaw": data["target_yaw"],
        "simulation_only": True,
        "expires_at": expires_at,
    }
    created = client.create_mission(payload)
    deadline = time.monotonic() + timeout_seconds
    latest = created
    while time.monotonic() < deadline:
        latest = client.get_mission(mission_id)
        if latest["status"] in TERMINAL:
            return {
                "scenario": name,
                "mission_id": mission_id,
                "status": latest["status"],
                "result_message": latest.get("result_message", ""),
                "target": {
                    "x": latest["target_x"],
                    "y": latest["target_y"],
                    "yaw": latest["target_yaw"],
                },
            }
        time.sleep(1.0)
    return {
        "scenario": name,
        "mission_id": mission_id,
        "status": "timeout",
        "last_observed_status": latest.get("status", "unknown"),
        "target": {
            "x": payload["target_x"],
            "y": payload["target_y"],
            "yaw": payload["target_yaw"],
        },
    }


def main(args=None) -> None:
    parser = argparse.ArgumentParser(description="Run repeatable BARI ROS 2/Nav2 Gazebo smoke scenarios.")
    parser.add_argument("--scenario-set", default="smoke")
    parser.add_argument("--robot-id", default="bari-tb3-sim-01")
    parser.add_argument("--timeout-seconds", type=int, default=240)
    parser.add_argument("--api-base-url", default=os.getenv("BARI_PI_API_BASE_URL", "http://127.0.0.1:8000"))
    parsed = parser.parse_args(args)

    if os.getenv("BARI_PI_SIMULATION_ONLY") != "1":
        parser.error("BARI_PI_SIMULATION_ONLY=1 must be explicitly set for the simulation scenario runner")
    ros_domain_id = os.getenv("ROS_DOMAIN_ID", "")
    if not ros_domain_id.isdigit() or int(ros_domain_id) > 232:
        parser.error("ROS_DOMAIN_ID must be set to a dedicated integer from 0 to 232")
    api_key = os.getenv("BARI_PI_API_KEY", "")
    if not api_key:
        parser.error("BARI_PI_API_KEY must be set")
    if not 30 <= parsed.timeout_seconds <= 600:
        parser.error("--timeout-seconds must be between 30 and 600")

    config = load_scenarios()
    if config.get("simulation_only") is not True:
        parser.error("scenario catalog must be explicitly simulation_only=true")
    names = config.get("scenario_sets", {}).get(parsed.scenario_set)
    if not names:
        parser.error(f"unknown or empty scenario set: {parsed.scenario_set}")

    client = BARIAPIClient(parsed.api_base_url, api_key)
    results = []
    for name in names:
        scenario = config["scenarios"].get(name)
        if scenario is None:
            parser.error(f"scenario definition is missing: {name}")
        try:
            result = run_scenario(client, name, scenario, parsed.robot_id, parsed.timeout_seconds)
        except BARIAPIError as exc:
            print(json.dumps({"scenario": name, "error": str(exc)}), file=sys.stderr)
            raise SystemExit(1) from exc
        results.append(result)
        print(json.dumps(result, sort_keys=True), flush=True)
        if result["status"] != "succeeded":
            raise SystemExit(1)

    print(json.dumps({"scenario_set": parsed.scenario_set, "passed": len(results), "status": "passed"}))


if __name__ == "__main__":
    main()
