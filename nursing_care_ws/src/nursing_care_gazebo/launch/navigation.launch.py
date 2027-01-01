"""Start Nav2 (localisation + navigation) for the nursing-home map.

Wraps nav2_bringup/bringup_launch.py with our map + params:
    map          maps/nursing_map.yaml
    params_file  config/nav2_params.yaml   (AMCL seeded at home 4.6, -4.2, 1.5708)

Requires gazebo_world.launch.py (for /clock, /odom, /scan, TF).
"""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration


def generate_launch_description():
    pkg = get_package_share_directory("nursing_care_gazebo")
    nav2_share = get_package_share_directory("nav2_bringup")
    default_map = os.path.join(pkg, "maps", "nursing_map.yaml")
    default_params = os.path.join(pkg, "config", "nav2_params.yaml")

    return LaunchDescription([
        DeclareLaunchArgument("map", default_value=default_map),
        DeclareLaunchArgument("params_file", default_value=default_params),
        DeclareLaunchArgument("use_sim_time", default_value="true"),
        DeclareLaunchArgument("autostart", default_value="true"),
        DeclareLaunchArgument("use_composition", default_value="False"),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(
                os.path.join(nav2_share, "launch", "bringup_launch.py")
            ),
            launch_arguments={
                "map": LaunchConfiguration("map"),
                "params_file": LaunchConfiguration("params_file"),
                "use_sim_time": LaunchConfiguration("use_sim_time"),
                "autostart": LaunchConfiguration("autostart"),
                "use_composition": LaunchConfiguration("use_composition"),
            }.items(),
        ),
    ])
