#!/usr/bin/env python3
"""Health monitor node: watches band samples and runs the alert state machine.

Subscribes :data:`TOPIC_BAND`, publishes :data:`TOPIC_HEALTH_ALERT` on every
alert state change and records vitals/events to SQLite.
"""
from __future__ import annotations

import json
import os
import time

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from std_msgs.msg import String

from nursing_care.core.config import load_elders, load_health_config
from nursing_care.core.health import BandSample, HealthEvent, HealthMonitor
from nursing_care.core.storage import Storage
from nursing_care.topics import (
    TOPIC_BAND,
    TOPIC_EVENT,
    TOPIC_HEALTH_ACK,
    TOPIC_HEALTH_ALERT,
    TOPIC_SIM_RESET,
)
from nursing_care_interfaces.msg import BandData, HealthAlert
from .util import declare_path, package_file, parse_json


class HealthMonitorNode(Node):
    def __init__(self) -> None:
        super().__init__("health_monitor")
        self.declare_parameter("elders_file", package_file("config", "elders.yaml"))
        self.declare_parameter(
            "rules_file", package_file("config", "health_rules.yaml")
        )
        self.declare_parameter(
            "db_path", os.path.expanduser("~/.ros/nursing_care/nursing.db")
        )
        # Optional overrides (used by tests / demos with shorter timers).
        self.declare_parameter("confirm_timeout_s", -1.0)
        self.declare_parameter("min_duration_s", -1.0)
        self.declare_parameter("consecutive_samples", -1)
        self.declare_parameter("recovery_samples", -1)
        self.declare_parameter("tick_period_s", 0.2)

        self.elders = load_elders(self.get_parameter("elders_file").value)
        self.cfg = load_health_config(self.get_parameter("rules_file").value)
        self._apply_overrides()
        self.monitor = HealthMonitor(
            [e.to_dict() for e in self.elders], self.cfg
        )
        self._device_to_elder = {e.device_id: e.id for e in self.elders}

        self.db_path = str(self.get_parameter("db_path").value)
        self.storage = Storage(self.db_path) if self.db_path else None
        if self.storage is not None:
            self.storage.upsert_elders([e.to_dict() for e in self.elders])

        self.alert_pub = self.create_publisher(HealthAlert, TOPIC_HEALTH_ALERT, 10)
        self.event_pub = self.create_publisher(String, TOPIC_EVENT, 10)

        self.create_subscription(BandData, TOPIC_BAND, self._on_band, 20)
        self.create_subscription(String, TOPIC_HEALTH_ACK, self._on_ack, 10)
        self.create_subscription(String, TOPIC_SIM_RESET, self._on_reset, 10)
        self.create_timer(
            float(self.get_parameter("tick_period_s").value), self._on_timer
        )
        self.get_logger().info(
            f"health_monitor ready: {len(self.elders)} elders, "
            f"confirm_timeout={self.cfg.confirm_timeout_s}s"
        )

    # ------------------------------------------------------------------ setup
    def _apply_overrides(self) -> None:
        v = float(self.get_parameter("confirm_timeout_s").value)
        if v >= 0:
            self.cfg.confirm_timeout_s = v
        v = float(self.get_parameter("min_duration_s").value)
        if v >= 0:
            self.cfg.min_duration_s = v
        v = int(self.get_parameter("consecutive_samples").value)
        if v > 0:
            self.cfg.consecutive_samples = v
        v = int(self.get_parameter("recovery_samples").value)
        if v > 0:
            self.cfg.recovery_samples = v

    # ------------------------------------------------------------------ input
    def _on_band(self, msg: BandData) -> None:
        stamp = msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9
        ts = stamp if stamp > 0 else self._now()
        sample = BandSample(
            device_id=msg.device_id,
            heart_rate=float(msg.heart_rate),
            spo2=float(msg.spo2),
            battery=float(msg.battery),
            online=bool(msg.online),
            timestamp=ts,
        )
        events = self.monitor.on_sample(sample, now=ts)

        if self.storage is not None:
            try:
                self.storage.record_vital(
                    {
                        "ts": ts,
                        "elder_id": self._device_to_elder.get(msg.device_id, ""),
                        "device_id": msg.device_id,
                        "heart_rate": float(msg.heart_rate),
                        "spo2": float(msg.spo2),
                        "battery": float(msg.battery),
                        "online": bool(msg.online),
                    }
                )
            except Exception as exc:  # noqa: BLE001 - a DB hiccup must not kill the callback
                self.get_logger().warn(f"sqlite record_vital failed: {exc}")
        self._emit(events)

    def _on_ack(self, msg: String) -> None:
        data = parse_json(msg.data)
        if isinstance(data, dict):
            elder_id = str(data.get("elder_id", ""))
            source = str(data.get("source", "elder"))
        else:
            elder_id = str(msg.data).strip()
            source = "elder"
        if not elder_id:
            return
        events = self.monitor.acknowledge(
            elder_id, source=source, now=self._now()
        )
        if not events:
            self.get_logger().warn(
                f"ack ignored for {elder_id} (no pending/escalated alert, or "
                f"an emergency alert needs source=caregiver)"
            )
        self._emit(events)

    def _now(self) -> float:
        """ROS clock in seconds (sim time when use_sim_time:=true)."""
        now = self.get_clock().now().nanoseconds / 1e9
        return now if now > 0 else time.time()

    def _on_reset(self, msg: String) -> None:
        self.monitor.reset()
        self._emit(
            [
                HealthEvent(
                    "reset",
                    "",
                    "健康告警状态已复位",
                    None,
                    self._now(),
                )
            ]
        )

    def _on_timer(self) -> None:
        self._emit(self.monitor.tick(self._now()))

    # ----------------------------------------------------------------- output
    def _emit(self, events) -> None:
        for ev in events or []:
            self._publish_event(ev)
            if ev.alert is not None:
                self._publish_alert(ev.alert)
            if self.storage is not None:
                try:
                    self.storage.record_event(ev.to_dict())
                except Exception as exc:  # noqa: BLE001
                    self.get_logger().warn(f"sqlite record_event failed: {exc}")

    def _publish_event(self, ev: HealthEvent) -> None:
        payload = {
            "kind": ev.kind,
            "elder_id": ev.elder_id,
            "message": ev.message,
            "ts": ev.timestamp,
        }
        if ev.alert is not None:
            payload["level"] = ev.alert.level
            payload["state"] = ev.alert.state
            payload["alert_id"] = ev.alert.alert_id
            payload["alert_kind"] = ev.alert.kind
        msg = String()
        msg.data = json.dumps(payload, ensure_ascii=False)
        self.event_pub.publish(msg)
        log = self.get_logger().info if ev.kind != "invalid_data" else self.get_logger().warn
        log(f"[{ev.kind}] {ev.message}")

    def _publish_alert(self, alert) -> None:
        msg = HealthAlert()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = alert.elder_id
        msg.alert_id = alert.alert_id
        msg.elder_id = alert.elder_id
        msg.level = alert.level
        msg.state = alert.state
        msg.kind = getattr(alert, "kind", "vitals")
        msg.heart_rate = float(alert.heart_rate)
        msg.spo2 = float(alert.spo2)
        msg.message = alert.message
        self.alert_pub.publish(msg)

    def destroy_node(self):
        try:
            if self.storage is not None:
                self.storage.close()
        finally:
            return super().destroy_node()


def main(args=None) -> None:
    rclpy.init(args=args)
    node = HealthMonitorNode()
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
