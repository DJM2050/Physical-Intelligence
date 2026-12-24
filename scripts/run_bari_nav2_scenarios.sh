#!/usr/bin/env bash
set -euo pipefail

ROS_DISTRO="${ROS_DISTRO:-lyrical}"
source "/opt/ros/$ROS_DISTRO/setup.bash"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
source "$ROOT/ros2_ws/install/setup.bash"

: "${BARI_PI_API_KEY:?Set BARI_PI_API_KEY}"
: "${BARI_PI_SIMULATION_ONLY:?Explicitly set BARI_PI_SIMULATION_ONLY=1 before running simulation scenarios}"
if [[ "$BARI_PI_SIMULATION_ONLY" != "1" ]]; then
  echo "Refusing to run scenarios: BARI_PI_SIMULATION_ONLY must equal 1." >&2
  exit 2
fi
: "${ROS_DOMAIN_ID:?Set ROS_DOMAIN_ID to the dedicated simulation domain}"
if ! [[ "$ROS_DOMAIN_ID" =~ ^[0-9]+$ ]] || (( ROS_DOMAIN_ID > 232 )); then
  echo "ROS_DOMAIN_ID must be an integer between 0 and 232." >&2
  exit 2
fi
export BARI_PI_API_BASE_URL="${BARI_PI_API_BASE_URL:-http://127.0.0.1:8000}"

exec ros2 run bari_pi_nav2_bridge bari_pi_nav2_scenarios \
  --scenario-set "${SCENARIO_SET:-smoke}" \
  --robot-id "${BARI_PI_ROBOT_ID:-bari-tb3-sim-01}" \
  --timeout-seconds "${SCENARIO_TIMEOUT_SECONDS:-240}"
