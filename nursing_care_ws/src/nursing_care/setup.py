from glob import glob
import os

from setuptools import find_packages, setup

package_name = "nursing_care"

setup(
    name=package_name,
    version="1.0.0",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
        ("share/" + package_name + "/launch", glob("launch/*.launch.py")),
        ("share/" + package_name + "/config", glob("config/*.yaml")),
        # dashboard.html lives inside the python package (nursing_care/web)
        ("share/" + package_name + "/web", glob("nursing_care/web/*")),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="Yihu-Zhiban Team",
    maintainer_email="maintainer@example.com",
    description="Yihu-Zhiban nursing-care robot ROS 2 package",
    license="MIT",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            "band_sim_node = nursing_care.nodes.band_sim_node:main",
            "health_monitor_node = nursing_care.nodes.health_monitor_node:main",
            "task_manager_node = nursing_care.nodes.task_manager_node:main",
            "med_reminder_node = nursing_care.nodes.med_reminder_node:main",
            "dashboard_node = nursing_care.nodes.dashboard_node:main",
            "vision_node = nursing_care.nodes.vision_node:main",
            "dry_run_demo = nursing_care.sim.dry_run_demo:main",
        ],
    },
)
