#!/usr/bin/env bash
set -euo pipefail

ROS_DISTRO="${ROS_DISTRO:-lyrical}"
source "/opt/ros/$ROS_DISTRO/setup.bash"

cd "$(dirname "$0")/.."
rosdep install --from-paths ros2_ws/src --ignore-src -r -y --rosdistro "$ROS_DISTRO"
colcon build --symlink-install --base-paths ros2_ws/src
source ros2_ws/install/setup.bash
colcon test --base-paths ros2_ws/src --packages-select bari_pi_nav2_bridge
colcon test-result --verbose

echo "BARI PI ROS 2 workspace built and package tests completed."
