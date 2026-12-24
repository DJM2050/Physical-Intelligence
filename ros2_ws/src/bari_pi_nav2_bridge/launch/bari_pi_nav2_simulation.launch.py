from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare


def generate_launch_description():
    headless = LaunchConfiguration("headless")
    api_base_url = LaunchConfiguration("api_base_url")
    robot_id = LaunchConfiguration("robot_id")

    nav2_simulation = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            PathJoinSubstitution([
                FindPackageShare("nav2_bringup"),
                "launch",
                "tb3_simulation_launch.py",
            ])
        ),
        launch_arguments={"headless": headless}.items(),
    )

    mission_worker = Node(
        package="bari_pi_nav2_bridge",
        executable="bari_pi_nav2_worker",
        name="bari_pi_nav2_mission_worker",
        output="screen",
        parameters=[{
            "use_sim_time": True,
            "api_base_url": api_base_url,
            "robot_id": robot_id,
            "action_name": "navigate_to_pose",
            "poll_interval_seconds": 1.0,
        }],
    )

    return LaunchDescription([
        DeclareLaunchArgument("headless", default_value="False"),
        DeclareLaunchArgument("api_base_url", default_value="http://127.0.0.1:8000"),
        DeclareLaunchArgument("robot_id", default_value="bari-tb3-sim-01"),
        nav2_simulation,
        mission_worker,
    ])
