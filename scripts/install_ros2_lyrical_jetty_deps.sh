#!/usr/bin/env bash
set -euo pipefail

ROS_DISTRO="${ROS_DISTRO:-lyrical}"
if [[ "$ROS_DISTRO" != "lyrical" ]]; then
  echo "This reference installer targets ROS 2 Lyrical; set ROS_DISTRO=lyrical." >&2
  exit 2
fi
if [[ ! -f "/opt/ros/$ROS_DISTRO/setup.bash" ]]; then
  echo "Install ROS 2 Lyrical Desktop from the official ROS instructions first." >&2
  echo "Expected /opt/ros/$ROS_DISTRO/setup.bash" >&2
  exit 2
fi

sudo apt-get update
sudo apt-get install -y \
  ros-lyrical-navigation2 \
  ros-lyrical-nav2-bringup \
  'ros-lyrical-nav2-minimal-tb3*' \
  ros-lyrical-ros-gz \
  python3-colcon-common-extensions \
  python3-rosdep

source "/opt/ros/$ROS_DISTRO/setup.bash"
if ! command -v rosdep >/dev/null 2>&1; then
  echo "rosdep is not available after package installation." >&2
  exit 3
fi
if [[ ! -f /etc/ros/rosdep/sources.list.d/20-default.list ]]; then
  sudo rosdep init
fi
rosdep update
rosdep install --from-paths ros2_ws/src --ignore-src -r -y --rosdistro "$ROS_DISTRO"

echo "ROS 2 Lyrical, Nav2 and ros_gz dependencies installed."
echo "Gazebo Jetty is the binary-supported ros_gz pairing for Lyrical."
