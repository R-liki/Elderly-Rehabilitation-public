#!/usr/bin/env python3
"""Simulated wrist-band publisher.

Publishes one :class:`BandData` sample per elder per period with a small
deterministic jitter.  Modes can be switched at runtime through
``/nursing/sim/band_command``::

    {"elder_id": "elder_li", "mode": "mild"}      # warning-level anomaly
    {"elder_id": "elder_li", "mode": "emergency"} # emergency-level anomaly
    {"elder_id": "elder_li", "mode": "offline"}   # device offline
    {"elder_id": "all", "mode": "normal"}
"""
from __future__ import annotations

import random

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from std_msgs.msg import String

from nursing_care.core.config import load_elders
from nursing_care.topics import TOPIC_BAND, TOPIC_SIM_BAND_COMMAND, TOPIC_SIM_RESET
from nursing_care_interfaces.msg import BandData
from .util import declare_path, package_file, parse_json

# Base (heart_rate, spo2) for each simulated mode.
_MODE_BASE = {
    "normal": (72.0, 97.5),
    "mild": (116.0, 92.0),
    "emergency": (136.0, 88.0),
}
_VALID_MODES = {"normal", "mild", "emergency", "offline"}


class BandSimNode(Node):
    def __init__(self) -> None:
        super().__init__("band_sim")
        self.declare_parameter(
            "elders_file", package_file("config", "elders.yaml")
        )
        self.declare_parameter("sample_period_s", 1.0)
        self.declare_parameter("mode", "normal")
        self.declare_parameter("seed", 20270101)

        self.elders = load_elders(self.get_parameter("elders_file").value)
        self.period = float(self.get_parameter("sample_period_s").value)
        self.rng = random.Random(int(self.get_parameter("seed").value))

        default_mode = str(self.get_parameter("mode").value)
        if default_mode not in _VALID_MODES:
            default_mode = "normal"
        self.mode = {e.id: default_mode for e in self.elders}
        self.battery = {e.id: 88.0 for e in self.elders}
        self._last_hr = {e.id: 72.0 for e in self.elders}
        self._last_spo2 = {e.id: 97.5 for e in self.elders}

        self.pub = self.create_publisher(BandData, TOPIC_BAND, 10)
        self.create_subscription(
            String, TOPIC_SIM_BAND_COMMAND, self._on_command, 10
        )
        self.create_subscription(String, TOPIC_SIM_RESET, self._on_reset, 10)
        self.create_timer(self.period, self._on_timer)

    # ------------------------------------------------------------------ input
    def _on_command(self, msg: String) -> None:
        data = parse_json(msg.data, {})
        if not isinstance(data, dict):
            return
        elder_id = str(data.get("elder_id", "all"))
        mode = str(data.get("mode", "normal"))
        if mode not in _VALID_MODES:
            self.get_logger().warn(f"unknown band mode: {mode}")
            return
        if elder_id == "all":
            for eid in self.mode:
                self.mode[eid] = mode
        elif elder_id in self.mode:
            self.mode[elder_id] = mode
        else:
            self.get_logger().warn(f"unknown elder_id: {elder_id}")

    def _on_reset(self, msg: String) -> None:
        for eid in self.mode:
            self.mode[eid] = "normal"
            self.battery[eid] = 88.0

    # ----------------------------------------------------------------- output
    def _on_timer(self) -> None:
        stamp = self.get_clock().now().to_msg()
        for elder in self.elders:
            eid = elder.id
            mode = self.mode[eid]
            if mode == "offline":
                hr, spo2, online = self._last_hr[eid], self._last_spo2[eid], False
            elif mode == "normal":
                hr = 72.0 + self.rng.uniform(-3.0, 3.0)
                spo2 = 97.5 + self.rng.uniform(-0.6, 0.6)
                online = True
            elif mode == "mild":
                hr = 116.0 + self.rng.uniform(-2.0, 2.0)
                spo2 = 92.0 + self.rng.uniform(-0.5, 0.5)
                online = True
            else:  # emergency
                hr = 136.0 + self.rng.uniform(-3.0, 3.0)
                spo2 = 88.0 + self.rng.uniform(-1.0, 1.0)
                online = True

            if mode != "offline":
                self._last_hr[eid] = hr
                self._last_spo2[eid] = spo2
                self.battery[eid] = max(15.0, self.battery[eid] - 0.01)

            msg = BandData()
            msg.header.stamp = stamp
            msg.device_id = elder.device_id
            msg.heart_rate = float(hr)
            msg.spo2 = float(spo2)
            msg.battery = float(self.battery[eid])
            msg.online = bool(online)
            self.pub.publish(msg)


def main(args=None) -> None:
    rclpy.init(args=args)
    node = BandSimNode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
