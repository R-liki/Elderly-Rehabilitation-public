"""Small shared helpers for the ROS 2 nodes."""
from __future__ import annotations

import json
import os
from pathlib import Path

from rclpy.node import Node
from std_msgs.msg import String


def package_file(*parts: str) -> str:
    """Resolve a file installed under share/nursing_care, with source fallback."""
    try:
        from ament_index_python.packages import get_package_share_directory

        return os.path.join(get_package_share_directory("nursing_care"), *parts)
    except Exception:  # pragma: no cover - source-tree fallback
        return str(Path(__file__).resolve().parents[2].joinpath(*parts))


def publish_json(pub, data: dict) -> None:
    msg = String()
    msg.data = json.dumps(data, ensure_ascii=False)
    pub.publish(msg)


def parse_json(data: str, default=None):
    try:
        value = json.loads(data)
        return value if value is not None else default
    except Exception:  # noqa: BLE001
        return default


def declare_path(node: Node, name: str, default: str) -> str:
    node.declare_parameter(name, default)
    return str(node.get_parameter(name).value)
