"""Simulation-only ROS 2 worker that dispatches BARI API missions through Nav2."""
from __future__ import annotations

import math
import os
import socket
import time

import rclpy
from action_msgs.msg import GoalStatus
from geometry_msgs.msg import PoseStamped
from nav2_msgs.action import NavigateToPose
from rclpy.action import ActionClient
from rclpy.node import Node

from .api_client import BARIAPIClient, BARIAPIError, BARIAPIDevicePoseClient
from .mission_protocol import Nav2Mission
from .telemetry import nav2_feedback_to_device_pose_payload, nav2_feedback_to_payload


class BARI_PI_Nav2MissionWorker(Node):
    def __init__(self) -> None:
        super().__init__("bari_pi_nav2_mission_worker")

        if not self.has_parameter("use_sim_time"):
            self.declare_parameter("use_sim_time", True)
        if self.get_parameter("use_sim_time").value is not True:
            raise RuntimeError("BARI PI Nav2 worker requires use_sim_time=true")

        self.declare_parameter("api_base_url", os.getenv("BARI_PI_API_BASE_URL", "http://127.0.0.1:8000"))
        self.declare_parameter("robot_id", "bari-tb3-sim-01")
        self.declare_parameter("action_name", "navigate_to_pose")
        self.declare_parameter("poll_interval_seconds", 1.0)
        self.declare_parameter("telemetry_interval_seconds", 2.0)

        api_key = os.getenv("BARI_PI_API_KEY", "")
        if not api_key:
            raise RuntimeError("BARI_PI_API_KEY must be supplied through the runtime secret environment")
        api_base_url = str(self.get_parameter("api_base_url").value)
        self.robot_id = str(self.get_parameter("robot_id").value)
        self.action_name = str(self.get_parameter("action_name").value)
        poll_interval = float(self.get_parameter("poll_interval_seconds").value)
        telemetry_interval = float(self.get_parameter("telemetry_interval_seconds").value)
        if not 0.25 <= poll_interval <= 30.0:
            raise ValueError("poll_interval_seconds must be between 0.25 and 30")
        if not math.isfinite(telemetry_interval) or not 0.5 <= telemetry_interval <= 60.0:
            raise ValueError("telemetry_interval_seconds must be between 0.5 and 60")
        if not self.robot_id.strip():
            raise ValueError("robot_id is required")

        self.worker_id = f"{socket.gethostname()}-{os.getpid()}"[:128]
        self.api = BARIAPIClient(api_base_url, api_key)
        pose_token = os.getenv("BARI_PI_DEVICE_POSE_TOKEN", "").strip()
        self.pose_api = BARIAPIDevicePoseClient(api_base_url, pose_token) if pose_token else None
        self.pose_quality = 1.0
        if self.pose_api is not None:
            try:
                self.pose_quality = float(os.getenv("BARI_PI_DEVICE_POSE_QUALITY", "1.0"))
            except ValueError as exc:
                raise ValueError("BARI_PI_DEVICE_POSE_QUALITY must be numeric") from exc
            if not math.isfinite(self.pose_quality) or not 0.0 <= self.pose_quality <= 1.0:
                raise ValueError("BARI_PI_DEVICE_POSE_QUALITY must be between 0 and 1")
        self.nav_client = ActionClient(self, NavigateToPose, self.action_name)
        self.active_mission_id: str | None = None
        self.telemetry_interval_seconds = telemetry_interval
        self.last_telemetry_monotonic = 0.0
        self.telemetry_sequence = 0
        self.poll_timer = self.create_timer(poll_interval, self._poll_queue)

        self.get_logger().info(
            f"Simulation-only Nav2 worker ready for robot_id={self.robot_id}; "
            f"action=/{self.action_name}"
        )

    def _poll_queue(self) -> None:
        if self.active_mission_id is not None:
            return
        if not self.nav_client.wait_for_server(timeout_sec=0.05):
            self.get_logger().debug("Waiting for Nav2 NavigateToPose action server")
            return
        try:
            pending = self.api.list_missions(status="queued", robot_id=self.robot_id, limit=20)
        except BARIAPIError as exc:
            self.get_logger().error(f"Unable to read BARI mission queue: {exc}")
            return

        for candidate in pending:
            try:
                claimed = self.api.claim_mission(candidate["mission_id"], self.worker_id)
            except BARIAPIError as exc:
                if exc.status_code == 409:
                    continue
                self.get_logger().error(f"Unable to claim simulation mission: {exc}")
                return

            try:
                mission = Nav2Mission.from_api(claimed)
            except ValueError as exc:
                self._try_set_status(candidate["mission_id"], "failed", f"Mission contract rejected: {exc}")
                continue

            self._dispatch(mission)
            return

    def _dispatch(self, mission: Nav2Mission) -> None:
        goal = NavigateToPose.Goal()
        goal.pose = PoseStamped()
        goal.pose.header.frame_id = mission.frame_id
        goal.pose.header.stamp = self.get_clock().now().to_msg()
        goal.pose.pose.position.x = mission.target_x
        goal.pose.pose.position.y = mission.target_y
        goal.pose.pose.position.z = 0.0
        goal.pose.pose.orientation.x = 0.0
        goal.pose.pose.orientation.y = 0.0
        goal.pose.pose.orientation.z = math.sin(mission.target_yaw / 2.0)
        goal.pose.pose.orientation.w = math.cos(mission.target_yaw / 2.0)

        self.active_mission_id = mission.mission_id
        self.telemetry_sequence = 0
        self.last_telemetry_monotonic = 0.0
        self.get_logger().info(
            f"Dispatching simulation mission {mission.mission_id} to "
            f"x={mission.target_x:.2f}, y={mission.target_y:.2f}, yaw={mission.target_yaw:.2f}"
        )
        future = self.nav_client.send_goal_async(
            goal,
            feedback_callback=self._on_feedback,
        )
        future.add_done_callback(lambda result: self._on_goal_response(mission, result))

    def _on_feedback(self, feedback_message) -> None:
        mission_id = self.active_mission_id
        if mission_id is None:
            return
        now = time.monotonic()
        if now - self.last_telemetry_monotonic < self.telemetry_interval_seconds:
            return
        self.last_telemetry_monotonic = now
        self.telemetry_sequence += 1
        try:
            payload = nav2_feedback_to_payload(
                feedback_message.feedback,
                worker_id=self.worker_id,
                sequence=self.telemetry_sequence,
            )
            self.api.record_telemetry(mission_id, payload)
            distance = payload.get("distance_remaining_m")
            if distance is not None:
                self.get_logger().debug(
                    f"Persisted Nav2 telemetry sequence={self.telemetry_sequence}; "
                    f"distance_remaining={distance:.2f} m"
                )
        except (BARIAPIError, ValueError) as exc:
            # Telemetry is observability data: a reporting fault must not alter
            # the navigation action or be mistaken for a safety interlock.
            self.get_logger().warning(f"Nav2 telemetry sample was not persisted: {exc}")

        if self.pose_api is not None:
            try:
                pose_payload = nav2_feedback_to_device_pose_payload(
                    feedback_message.feedback,
                    event_id=f"{mission_id}:{self.telemetry_sequence}",
                    quality=self.pose_quality,
                )
                self.pose_api.record_pose(pose_payload)
            except (BARIAPIError, ValueError) as exc:
                # Pose projection is optional observation only; never let it
                # affect Nav2 action execution or imply a motion safety check.
                self.get_logger().warning(f"Nav2 asset pose sample was not persisted: {exc}")

    def _on_goal_response(self, mission: Nav2Mission, future) -> None:
        try:
            goal_handle = future.result()
        except Exception as exc:
            self._try_set_status(mission.mission_id, "failed", f"Nav2 goal submission failed: {exc}")
            self.active_mission_id = None
            return

        if not goal_handle.accepted:
            self._try_set_status(mission.mission_id, "failed", "Nav2 rejected the goal")
            self.active_mission_id = None
            return

        try:
            self.api.update_status(
                mission.mission_id,
                self.worker_id,
                "running",
                "Nav2 NavigateToPose accepted the simulation goal",
            )
        except BARIAPIError as exc:
            self.get_logger().error(f"Could not record Nav2 running state: {exc}")
            cancel_future = goal_handle.cancel_goal_async()
            cancel_future.add_done_callback(
                lambda _future: self._try_set_status(
                    mission.mission_id, "canceled", "Canceled because BARI status update failed"
                )
            )
            self.active_mission_id = None
            return

        result_future = goal_handle.get_result_async()
        result_future.add_done_callback(lambda result: self._on_result(mission, result))

    def _on_result(self, mission: Nav2Mission, future) -> None:
        try:
            wrapped = future.result()
            if wrapped.status == GoalStatus.STATUS_SUCCEEDED:
                final_status = "succeeded"
                message = "Nav2 NavigateToPose completed successfully in simulation"
            elif wrapped.status == GoalStatus.STATUS_CANCELED:
                final_status = "canceled"
                message = "Nav2 simulation goal was canceled"
            else:
                final_status = "failed"
                message = f"Nav2 simulation goal ended with action status {wrapped.status}"
                nav_result = getattr(wrapped, "result", None)
                error_message = getattr(nav_result, "error_msg", "")
                if error_message:
                    message = f"{message}: {str(error_message)[:300]}"
        except Exception as exc:
            final_status = "failed"
            message = f"Nav2 result processing failed: {exc}"

        self._try_set_status(mission.mission_id, final_status, message)
        self.get_logger().info(f"Mission {mission.mission_id} finished: {final_status}")
        self.active_mission_id = None

    def _try_set_status(self, mission_id: str, status: str, message: str) -> None:
        try:
            self.api.update_status(mission_id, self.worker_id, status, message)
        except BARIAPIError as exc:
            self.get_logger().error(f"Unable to persist ROS 2 mission status {status}: {exc}")


def main(args=None) -> None:
    if os.getenv("BARI_PI_SIMULATION_ONLY") != "1":
        raise SystemExit("Refusing to start: explicitly set BARI_PI_SIMULATION_ONLY=1 for the Gazebo simulation profile")
    ros_domain_id = os.getenv("ROS_DOMAIN_ID", "")
    if not ros_domain_id.isdigit() or int(ros_domain_id) > 232:
        raise SystemExit("Refusing to start: set ROS_DOMAIN_ID to a dedicated integer from 0 to 232")
    rclpy.init(args=args)
    node = None
    try:
        node = BARI_PI_Nav2MissionWorker()
        rclpy.spin(node)
    finally:
        if node is not None:
            node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
