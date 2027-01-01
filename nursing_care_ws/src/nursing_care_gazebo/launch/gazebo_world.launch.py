"""Start Gazebo Classic with nursing_home.world and spawn TurtleBot3 Waffle.

What runs
---------
  gzserver nursing_home.world   (libgazebo_ros_init.so + libgazebo_ros_factory.so
                                 are SystemPlugins, passed with -s; the world file
                                 itself only carries the gazebo_ros_state WorldPlugin)
  gzclient                      (only when gui:=true)
  robot_state_publisher         (TurtleBot3 Waffle URDF)
  spawn_entity.py               (spawns the Waffle at the home waypoint)

The world uses official Gazebo Fuel models (TrolleyBedPatient, BedsideTable,
...) plus models/nursing_elder_wheelchair.  Run ``python3 tools/fetch_models.py``
once so the meshes exist under GAZEBO_MODEL_PATH (~/.gazebo/models is also
searched).

Examples:
    ros2 launch nursing_care_gazebo gazebo_world.launch.py
    ros2 launch nursing_care_gazebo gazebo_world.launch.py gui:=false
"""
import os

from ament_index_python.packages import (
    get_package_prefix,
    get_package_share_directory,
)
from launch import LaunchDescription
from launch.actions import (
    DeclareLaunchArgument,
    ExecuteProcess,
    SetEnvironmentVariable,
)
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    pkg = get_package_share_directory("nursing_care_gazebo")
    default_world = os.path.join(pkg, "worlds", "nursing_home.world")
    models_dir = os.path.join(pkg, "models")

    tb3_share = get_package_share_directory("turtlebot3_gazebo")

    # GAZEBO_MODEL_PATH: our models first, then the stock TurtleBot3 models
    # (turtlebot3_common/meshes/* is what the Waffle SDF references — without
    # it Gazebo prints "No mesh specified" and the robot is invisible), then
    # the user's ~/.gazebo/models, whatever was already exported, and the
    # system models (sun, ground_plane).
    model_parts = [
        models_dir,
        os.path.join(tb3_share, "models"),
        os.path.expanduser("~/.gazebo/models"),
        os.environ.get("GAZEBO_MODEL_PATH", ""),
        "/usr/share/gazebo-11/models",
    ]
    model_path = os.pathsep.join(p for p in model_parts if p)

    # GAZEBO_PLUGIN_PATH: ROS 2 gazebo plugins live in <ros prefix>/lib
    plugin_parts = [
        os.path.join(get_package_prefix("gazebo_ros"), "lib"),
        os.environ.get("GAZEBO_PLUGIN_PATH", ""),
    ]
    plugin_path = os.pathsep.join(p for p in plugin_parts if p)

    urdf_path = os.path.join(tb3_share, "urdf", "turtlebot3_waffle.urdf")
    sdf_path = os.path.join(tb3_share, "models", "turtlebot3_waffle", "model.sdf")
    with open(urdf_path, "r", encoding="utf-8") as f:
        robot_description = f.read()

    world = LaunchConfiguration("world")
    gui = LaunchConfiguration("gui")
    x_pose = LaunchConfiguration("x_pose")
    y_pose = LaunchConfiguration("y_pose")
    yaw = LaunchConfiguration("yaw")

    args = [
        DeclareLaunchArgument(
            "world", default_value=default_world, description="SDF world file"),
        DeclareLaunchArgument(
            "gui", default_value="true", description="Start gzclient (set false on headless hosts)"),
        DeclareLaunchArgument("x_pose", default_value="4.6", description="home waypoint x"),
        DeclareLaunchArgument("y_pose", default_value="-4.2", description="home waypoint y"),
        DeclareLaunchArgument("yaw", default_value="1.5708", description="home yaw (facing north)"),
    ]

    actions = [
        SetEnvironmentVariable("GAZEBO_MODEL_PATH", model_path),
        SetEnvironmentVariable("GAZEBO_PLUGIN_PATH", plugin_path),
        # gzserver: libgazebo_ros_init.so / libgazebo_ros_factory.so are SystemPlugins
        # in ROS 2 Gazebo Classic -> they MUST be passed with -s on the command line
        # (putting them in the .world fails with "incorrect plugin type").
        # gazebo_ros_state is a WorldPlugin and stays inside the world file.
        ExecuteProcess(
            cmd=[
                "gzserver", world, "--verbose",
                "-s", "libgazebo_ros_init.so",
                "-s", "libgazebo_ros_factory.so",
            ],
            output="screen",
        ),
        ExecuteProcess(cmd=["gzclient"], output="screen", condition=IfCondition(gui)),
        Node(
            package="robot_state_publisher",
            executable="robot_state_publisher",
            name="robot_state_publisher",
            output="screen",
            parameters=[{"use_sim_time": True, "robot_description": robot_description}],
        ),
        Node(
            package="gazebo_ros",
            executable="spawn_entity.py",
            name="spawn_turtlebot3",
            output="screen",
            arguments=[
                "-entity", "turtlebot3_waffle",
                "-file", sdf_path,
                "-x", x_pose,
                "-y", y_pose,
                "-z", "0.01",
                "-Y", yaw,
            ],
        ),
    ]
    return LaunchDescription(args + actions)
