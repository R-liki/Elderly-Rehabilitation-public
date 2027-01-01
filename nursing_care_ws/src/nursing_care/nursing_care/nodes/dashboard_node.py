#!/usr/bin/env python3
"""Caregiver dashboard node: aggregates ROS topics and serves a local web UI."""
from __future__ import annotations

import time

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from std_msgs.msg import Int32, String

from nursing_care.core.config import load_elders
from nursing_care.core.dashboard_server import DashboardHTTPServer
from nursing_care.core.dashboard_state import DashboardState
from nursing_care.topics import (
    TOPIC_BAND,
    TOPIC_EVENT,
    TOPIC_HEALTH_ACK,
    TOPIC_HEALTH_ALERT,
    TOPIC_MED_ACK,
    TOPIC_MED_COMMAND,
    TOPIC_MED_TASK,
    TOPIC_PATROL_PROGRESS,
    TOPIC_PATROL_REPORT,
    TOPIC_SIM_BAND_COMMAND,
    TOPIC_SIM_RESET,
    TOPIC_TASK_COMMAND,
    TOPIC_TASK_STATE,
    TOPIC_VISION_FACE_COUNT,
    TOPIC_VISION_MEDBOX,
)
from nursing_care_interfaces.msg import BandData, HealthAlert, MedicationTask
from .util import package_file, parse_json, publish_json


class DashboardNode(Node):
    def __init__(self) -> None:
        super().__init__("dashboard")
        self.declare_parameter("elders_file", package_file("config", "elders.yaml"))
        # localhost by default; pass http_host:=0.0.0.0 to expose on the LAN
        self.declare_parameter("http_host", "127.0.0.1")
        self.declare_parameter("http_port", 5000)

        self.elders = load_elders(self.get_parameter("elders_file").value)
        self.state = DashboardState([e.to_dict() for e in self.elders])

        self.sim_band_pub = self.create_publisher(String, TOPIC_SIM_BAND_COMMAND, 10)
        self.health_ack_pub = self.create_publisher(String, TOPIC_HEALTH_ACK, 10)
        self.med_cmd_pub = self.create_publisher(String, TOPIC_MED_COMMAND, 10)
        self.med_ack_pub = self.create_publisher(String, TOPIC_MED_ACK, 10)
        self.task_cmd_pub = self.create_publisher(String, TOPIC_TASK_COMMAND, 10)
        self.reset_pub = self.create_publisher(String, TOPIC_SIM_RESET, 10)

        self.create_subscription(BandData, TOPIC_BAND, self._on_band, 20)
        self.create_subscription(HealthAlert, TOPIC_HEALTH_ALERT, self._on_alert, 30)
        self.create_subscription(String, TOPIC_TASK_STATE, self._on_task_state, 30)
        self.create_subscription(MedicationTask, TOPIC_MED_TASK, self._on_med, 20)
        self.create_subscription(
            String, TOPIC_PATROL_PROGRESS, self._on_patrol_progress, 20
        )
        self.create_subscription(String, TOPIC_PATROL_REPORT, self._on_patrol_report, 10)
        self.create_subscription(String, TOPIC_EVENT, self._on_event, 60)
        self.create_subscription(Int32, TOPIC_VISION_FACE_COUNT, self._on_face_count, 10)
        self.create_subscription(String, TOPIC_VISION_MEDBOX, self._on_medbox, 10)

        html_path = package_file("web", "dashboard.html")
        host = str(self.get_parameter("http_host").value)
        port = int(self.get_parameter("http_port").value)
        self.server = DashboardHTTPServer(
            self.state, html_path, self._handle_command, host=host, port=port
        )
        self.port = self.server.start()
        self.get_logger().info(f"dashboard listening on http://{host}:{self.port}")

    def _now(self) -> float:
        """ROS clock in seconds (sim time when use_sim_time:=true)."""
        return self.get_clock().now().nanoseconds * 1e-9

    # ------------------------------------------------------------- ROS inputs
    def _on_band(self, msg: BandData) -> None:
        stamp = msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9
        self.state.update_band(
            {
                "device_id": msg.device_id,
                "heart_rate": float(msg.heart_rate),
                "spo2": float(msg.spo2),
                "battery": float(msg.battery),
                "online": bool(msg.online),
                "ts": stamp if stamp > 0 else self._now(),
            }
        )

    def _on_alert(self, msg: HealthAlert) -> None:
        self.state.update_health_alert(
            {
                "alert_id": msg.alert_id,
                "elder_id": msg.elder_id,
                "level": msg.level,
                "state": msg.state,
                "kind": msg.kind,
                "heart_rate": float(msg.heart_rate),
                "spo2": float(msg.spo2),
                "message": msg.message,
                "ts": self._now(),
            }
        )
        # NOTE: the event timeline entry for this state change already comes
        # from health_monitor via /nursing/event (alert_created / alert_escalated
        # / alert_acknowledged / alert_resolved).  Do not add a second copy here.

    def _on_task_state(self, msg: String) -> None:
        data = parse_json(msg.data)
        if isinstance(data, dict):
            self.state.update_task(data)

    def _on_med(self, msg: MedicationTask) -> None:
        self.state.update_med(
            {
                "task_id": msg.task_id,
                "elder_id": msg.elder_id,
                "elder_name": msg.elder_name,
                "med_name": msg.med_name,
                "slot_color": msg.slot_color,
                "state": msg.state,
                "message": msg.message,
                "ts": self._now(),
            }
        )

    def _on_patrol_progress(self, msg: String) -> None:
        data = parse_json(msg.data)
        if isinstance(data, dict) and data.get("kind", "patrol") == "patrol":
            self.state.update_patrol_progress(data)

    def _on_patrol_report(self, msg: String) -> None:
        data = parse_json(msg.data)
        if isinstance(data, dict):
            self.state.update_patrol_report(data)

    def _on_event(self, msg: String) -> None:
        data = parse_json(msg.data)
        if isinstance(data, dict):
            self.state.add_event(data)
            if data.get("kind") == "reset":
                self.state.clear_on_reset()

    def _on_face_count(self, msg: Int32) -> None:
        self.state.update_vision({"face_count": int(msg.data), "ts": self._now()})

    def _on_medbox(self, msg: String) -> None:
        data = parse_json(msg.data)
        if isinstance(data, dict) and isinstance(data.get("slots"), list):
            self.state.update_vision({"medbox": data, "ts": self._now()})

    # ------------------------------------------------------------- HTTP->ROS
    def _handle_command(self, path: str, body: dict) -> dict:
        if path == "/api/sim/band":
            publish_json(
                self.sim_band_pub,
                {
                    "elder_id": str(body.get("elder_id", "all")),
                    "mode": str(body.get("mode", "normal")),
                },
            )
            return {"ok": True, "action": "sim_band", "body": body}
        if path == "/api/health/ack":
            publish_json(
                self.health_ack_pub,
                {
                    "elder_id": str(body.get("elder_id", "")),
                    "source": str(body.get("source", "elder")),
                },
            )
            return {"ok": True, "action": "health_ack"}
        if path == "/api/med/trigger":
            publish_json(
                self.med_cmd_pub,
                {
                    "action": "trigger",
                    "elder_id": str(body.get("elder_id", "elder_li")),
                    "med_name": str(body.get("med_name", "降压药")),
                    "slot_color": str(body.get("slot_color", "red")),
                },
            )
            return {"ok": True, "action": "med_trigger"}
        if path == "/api/med/ack":
            payload = {
                "elder_id": str(body.get("elder_id", "elder_li")),
                "source": str(body.get("source", "caregiver")),
            }
            if body.get("task_id"):
                payload["task_id"] = str(body["task_id"])
            publish_json(self.med_ack_pub, payload)
            return {"ok": True, "action": "med_ack"}
        if path == "/api/task":
            payload = dict(body)
            payload.pop("ts", None)
            if payload.get("action") == "reset":
                # "reset" means the whole demo stack, not only task_manager
                publish_json(self.reset_pub, {"scope": "all"})
                self.state.clear_on_reset()
                return {"ok": True, "action": "reset"}
            publish_json(self.task_cmd_pub, payload)
            return {"ok": True, "action": "task", "body": payload}
        if path == "/api/reset":
            publish_json(self.reset_pub, {"scope": "all"})
            # clear the local view immediately; the reset event from the other
            # nodes arrives a moment later and clears it again (idempotent)
            self.state.clear_on_reset()
            return {"ok": True, "action": "reset"}
        return {"ok": False, "error": f"unknown endpoint {path}"}

    def destroy_node(self):
        try:
            self.server.stop()
        finally:
            return super().destroy_node()


def main(args=None) -> None:
    rclpy.init(args=args)
    node = DashboardNode()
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
