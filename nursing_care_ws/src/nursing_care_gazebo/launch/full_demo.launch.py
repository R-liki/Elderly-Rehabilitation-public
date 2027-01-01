"""One-command full demo: Gazebo world + Nav2 + nursing-core stack.

    ros2 launch nursing_care_gazebo full_demo.launch.py
    ros2 launch nursing_care_gazebo full_demo.launch.py gui:=false nav_mode:=sim

then open the caregiver console:  http://localhost:5000

Launch arguments
----------------
  gui           true   start gzclient
  nav_mode      nav2   'nav2' (NavigateToPose) or 'sim' (virtual travel, no Nav2 needed)
  with_vision   false  also start the face-count vision node
  http_port     5000   caregiver dashboard port
  ack_timeout_s 15.0   seconds to wait for a medication ack before escalating
"""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, TimerAction
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration


def generate_launch_description():
    here = os.path.dirname(os.path.abspath(__file__))
    nursing_share = get_package_share_directory("nursing_care")

    def _here(name):
        return os.path.join(here, name)

    def _nursing(name):
        return os.path.join(nursing_share, "launch", name)

    return LaunchDescription([
        DeclareLaunchArgument("gui", default_value="true"),
        DeclareLaunchArgument("nav_mode", default_value="nav2"),
        DeclareLaunchArgument("with_vision", default_value="false"),
        DeclareLaunchArgument("http_port", default_value="5000"),
        DeclareLaunchArgument("ack_timeout_s", default_value="15.0"),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(_here("gazebo_world.launch.py")),
            launch_arguments={"gui": LaunchConfiguration("gui")}.items(),
        ),
        # Start Nav2 10 s after Gazebo so world loading + robot spawn finish
        # before lifecycle bringup (avoids the map_server configure stall and
        # bt_navigator's 1 s follow_path wait flaking out on a 2-core box).
        TimerAction(
            period=10.0,
            actions=[
                IncludeLaunchDescription(
                    PythonLaunchDescriptionSource(_here("navigation.launch.py")),
                ),
            ],
        ),
        # Start the nursing stack after Nav2 bringup has settled (robot spawned
        # + lifecycle activation done), so the 5 python nodes don't steal CPU
        # from Nav2 activation. A goal sent too early is still retried.
        TimerAction(
            period=22.0,
            actions=[
                IncludeLaunchDescription(
                    PythonLaunchDescriptionSource(_nursing("core_stack.launch.py")),
                    launch_arguments={
                        "nav_mode": LaunchConfiguration("nav_mode"),
                        "use_sim_time": "true",
                        "with_vision": LaunchConfiguration("with_vision"),
                        "http_port": LaunchConfiguration("http_port"),
                        "ack_timeout_s": LaunchConfiguration("ack_timeout_s"),
                    }.items(),
                ),
            ],
        ),
    ])
