"""Launch the complete nursing-care core stack (no Gazebo required).

Nodes:
  band_sim_node / health_monitor_node / task_manager_node /
  med_reminder_node / dashboard_node  (+ optional vision_node)

Examples:
  ros2 launch nursing_care core_stack.launch.py
  ros2 launch nursing_care core_stack.launch.py nav_mode:=nav2 use_sim_time:=true
  ros2 launch nursing_care core_stack.launch.py http_port:=5000 with_vision:=true
"""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def generate_launch_description():
    share = get_package_share_directory("nursing_care")
    cfg = os.path.join(share, "config")
    elders_file = os.path.join(cfg, "elders.yaml")
    rules_file = os.path.join(cfg, "health_rules.yaml")
    waypoints_file = os.path.join(cfg, "waypoints.yaml")

    nav_mode = LaunchConfiguration("nav_mode")
    use_sim_time = LaunchConfiguration("use_sim_time")
    http_port = LaunchConfiguration("http_port")
    sample_period_s = LaunchConfiguration("sample_period_s")
    sim_step_s = LaunchConfiguration("sim_step_s")
    ack_timeout_s = LaunchConfiguration("ack_timeout_s")
    db_path = LaunchConfiguration("db_path")
    with_vision = LaunchConfiguration("with_vision")
    nav_timeout_s = LaunchConfiguration("nav_timeout_s")
    nav_max_retries = LaunchConfiguration("nav_max_retries")
    skip_failed_waypoints = LaunchConfiguration("skip_failed_waypoints")
    med_cooldown_s = LaunchConfiguration("med_cooldown_s")
    medbox_roi = LaunchConfiguration("medbox_roi")

    args = [
        DeclareLaunchArgument(
            "nav_mode", default_value="sim",
            description="sim = virtual travel; nav2 = NavigateToPose (needs Nav2 running)"),
        DeclareLaunchArgument(
            "use_sim_time", default_value="false",
            description="true when Gazebo is running with /clock"),
        DeclareLaunchArgument("http_port", default_value="5000"),
        DeclareLaunchArgument("sample_period_s", default_value="1.0"),
        DeclareLaunchArgument("sim_step_s", default_value="0.35"),
        DeclareLaunchArgument("ack_timeout_s", default_value="15.0"),
        DeclareLaunchArgument(
            "db_path", default_value=os.path.expanduser("~/.ros/nursing_care/nursing.db")),
        DeclareLaunchArgument("with_vision", default_value="false"),
        DeclareLaunchArgument("nav_timeout_s", default_value="60.0"),
        DeclareLaunchArgument("nav_max_retries", default_value="3"),
        DeclareLaunchArgument(
            "skip_failed_waypoints", default_value="false",
            description="patrol only: skip a waypoint that exhausts retries and continue"),
        DeclareLaunchArgument("med_cooldown_s", default_value="300.0"),
        DeclareLaunchArgument(
            "medbox_roi", default_value="",
            description="normalised 'x0,y0,x1,y1' strip of 4 medicine-box slots; empty = off"),
    ]

    nodes = [
        Node(
            package="nursing_care",
            executable="band_sim_node",
            name="band_sim",
            output="screen",
            parameters=[
                {"elders_file": elders_file,
                 "sample_period_s": ParameterValue(sample_period_s, value_type=float),
                 "use_sim_time": ParameterValue(use_sim_time, value_type=bool)},
            ],
        ),
        Node(
            package="nursing_care",
            executable="health_monitor_node",
            name="health_monitor",
            output="screen",
            parameters=[
                {"elders_file": elders_file, "rules_file": rules_file,
                 "db_path": db_path,
                 "use_sim_time": ParameterValue(use_sim_time, value_type=bool)},
            ],
        ),
        Node(
            package="nursing_care",
            executable="task_manager_node",
            name="task_manager",
            output="screen",
            parameters=[
                {"waypoints_file": waypoints_file, "db_path": db_path,
                 "nav_mode": nav_mode,
                 "sim_step_s": ParameterValue(sim_step_s, value_type=float),
                 "nav_timeout_s": ParameterValue(nav_timeout_s, value_type=float),
                 "nav_max_retries": ParameterValue(nav_max_retries, value_type=int),
                 "skip_failed_waypoints": ParameterValue(
                     skip_failed_waypoints, value_type=bool),
                 "use_sim_time": ParameterValue(use_sim_time, value_type=bool)},
            ],
        ),
        Node(
            package="nursing_care",
            executable="med_reminder_node",
            name="med_reminder",
            output="screen",
            parameters=[
                {"elders_file": elders_file, "db_path": db_path,
                 "ack_timeout_s": ParameterValue(ack_timeout_s, value_type=float),
                 "med_cooldown_s": ParameterValue(med_cooldown_s, value_type=float),
                 "use_sim_time": ParameterValue(use_sim_time, value_type=bool)},
            ],
        ),
        Node(
            package="nursing_care",
            executable="dashboard_node",
            name="dashboard",
            output="screen",
            parameters=[
                {"elders_file": elders_file,
                 "http_port": ParameterValue(http_port, value_type=int),
                 "use_sim_time": ParameterValue(use_sim_time, value_type=bool)},
            ],
        ),
        Node(
            package="nursing_care",
            executable="vision_node",
            name="vision",
            output="screen",
            condition=IfCondition(with_vision),
            parameters=[
                {"image_topic": "/camera/image_raw",
                 "medbox_roi": medbox_roi,
                 "use_sim_time": ParameterValue(use_sim_time, value_type=bool)},
            ],
        ),
    ]
    return LaunchDescription(args + nodes)
