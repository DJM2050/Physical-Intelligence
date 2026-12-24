import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]


class Nav2SimulationSafetyGateTests(unittest.TestCase):
    def test_launch_wrappers_require_explicit_simulation_and_ros_domain(self):
        for relative in (
            "scripts/launch_bari_nav2_simulation.sh",
            "scripts/run_bari_nav2_scenarios.sh",
        ):
            content = (ROOT / relative).read_text(encoding="utf-8")
            self.assertIn('BARI_PI_SIMULATION_ONLY:?', content)
            self.assertIn('BARI_PI_SIMULATION_ONLY" != "1"', content)
            self.assertIn('ROS_DOMAIN_ID', content)
            self.assertNotIn('export BARI_PI_SIMULATION_ONLY=1', content)
            subprocess.run(["bash", "-n", str(ROOT / relative)], check=True)

    def test_launch_description_does_not_implicitly_enable_simulation(self):
        launch = (
            ROOT / "ros2_ws/src/bari_pi_nav2_bridge/launch/bari_pi_nav2_simulation.launch.py"
        ).read_text(encoding="utf-8")
        self.assertNotIn("SetEnvironmentVariable", launch)
        self.assertIn("use_sim_time", launch)

    def test_worker_and_scenario_runner_require_dedicated_ros_domain(self):
        worker = (
            ROOT / "ros2_ws/src/bari_pi_nav2_bridge/bari_pi_nav2_bridge/mission_worker.py"
        ).read_text(encoding="utf-8")
        scenario = (
            ROOT / "ros2_ws/src/bari_pi_nav2_bridge/bari_pi_nav2_bridge/scenario_runner.py"
        ).read_text(encoding="utf-8")
        for content in (worker, scenario):
            self.assertIn('os.getenv("BARI_PI_SIMULATION_ONLY") != "1"', content)
            self.assertIn('os.getenv("ROS_DOMAIN_ID", "")', content)
            self.assertIn("> 232", content)

    def test_preflight_is_read_only_and_checks_action_discovery(self):
        script = (ROOT / "scripts/preflight_bari_pi_nav2_simulation.sh").read_text(encoding="utf-8")
        self.assertIn("does not launch Gazebo", script)
        self.assertIn("ros2 action list -t", script)
        self.assertIn("navigate_to_pose", script)
        self.assertIn("BARI_PI_SIMULATION_ONLY", script)
        subprocess.run(["bash", "-n", str(ROOT / "scripts/preflight_bari_pi_nav2_simulation.sh")], check=True)


if __name__ == "__main__":
    unittest.main()
