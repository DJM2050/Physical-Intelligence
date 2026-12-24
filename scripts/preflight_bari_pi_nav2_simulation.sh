#!/usr/bin/env bash
set -euo pipefail

# This script performs checks only. It does not launch Gazebo, start Nav2,
# publish a goal, or write a mission to the BARI PI API.

ROS_DISTRO="${ROS_DISTRO:-lyrical}"
if [[ "$ROS_DISTRO" != "lyrical" ]]; then
  echo "This reference acceptance path is pinned to ROS 2 Lyrical." >&2
  exit 2
fi

: "${BARI_PI_SIMULATION_ONLY:?Explicitly set BARI_PI_SIMULATION_ONLY=1 to opt into simulation checks}"
if [[ "$BARI_PI_SIMULATION_ONLY" != "1" ]]; then
  echo "BARI_PI_SIMULATION_ONLY must equal 1." >&2
  exit 2
fi
: "${ROS_DOMAIN_ID:?Set a dedicated ROS_DOMAIN_ID after isolating the DDS network}"
if ! [[ "$ROS_DOMAIN_ID" =~ ^[0-9]+$ ]] || (( ROS_DOMAIN_ID > 232 )); then
  echo "ROS_DOMAIN_ID must be an integer from 0 to 232." >&2
  exit 2
fi
: "${BARI_PI_API_KEY:?Set the simulation API key}"

command -v curl >/dev/null 2>&1 || { echo "curl is required." >&2; exit 2; }
command -v timeout >/dev/null 2>&1 || { echo "timeout is required." >&2; exit 2; }
source "/opt/ros/$ROS_DISTRO/setup.bash"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
source "$ROOT/ros2_ws/install/setup.bash"

for package in nav2_bringup bari_pi_nav2_bridge; do
  ros2 pkg prefix "$package" >/dev/null 2>&1 || {
    echo "ROS package is not discoverable: $package. Build/install the workspace first." >&2
    exit 3
  }
done

API_BASE_URL="${BARI_PI_API_BASE_URL:-http://127.0.0.1:8000}"
curl --fail --silent --show-error "$API_BASE_URL/health" >/dev/null
curl --fail --silent --show-error \
  -H "X-API-Key: $BARI_PI_API_KEY" \
  "$API_BASE_URL/v1/ros2/simulated-missions?limit=1" >/dev/null

# Before bringing up the Gazebo profile, fail if any Nav2 NavigateToPose
# action server is already visible in this ROS domain. This is only a
# discovery check, not proof that the network is physically isolated.
if ! ACTIONS="$(timeout 15s ros2 action list -t 2>&1)"; then
  echo "Unable to inspect the ROS action graph; refusing preflight." >&2
  echo "$ACTIONS" >&2
  exit 4
fi
if grep -Eiq '(^|/)navigate_to_pose([[:space:]]|$)' <<<"$ACTIONS"; then
  echo "A NavigateToPose action server is already visible in ROS_DOMAIN_ID=$ROS_DOMAIN_ID." >&2
  echo "Stop and isolate the domain before starting the Gazebo simulation." >&2
  exit 4
fi

echo "BARI PI preflight passed (ROS_DOMAIN_ID=$ROS_DOMAIN_ID)."
echo "No Nav2 action server was visible before launch; this does not prove physical isolation."
echo "Next, run scripts/launch_bari_nav2_simulation.sh only on the isolated simulation host."
