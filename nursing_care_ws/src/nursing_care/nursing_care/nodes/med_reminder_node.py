#!/usr/bin/env python3
"""Medication reminder workflow node.

Flow:
  1. ``/nursing/med_command`` {"action":"trigger","elder_id":...} ->
     create a MedicationTask (scheduled) and ask task_manager for a
     ``med_remind`` task.
  2. task_manager reports ``done`` for that task -> robot is at the bedside:
     state becomes ``reminding`` and a confirmation timer starts.
  3. ``/nursing/med_ack`` {"elder_id":...} -> ``confirmed`` (logged).
  4. timeout without ack -> ``escalated``.
"""
from __future__ import annotations

import os
import uuid

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from std_msgs.msg import String

from nursing_care.core.config import load_elders
from nursing_care.core.medication import MedicationFlow
from nursing_care.core.storage import Storage
from nursing_care.topics import (
    TOPIC_EVENT,
    TOPIC_MED_ACK,
    TOPIC_MED_COMMAND,
    TOPIC_MED_TASK,
    TOPIC_SIM_RESET,
    TOPIC_TASK_COMMAND,
    TOPIC_TASK_STATE,
)
from nursing_care_interfaces.msg import MedicationTask as MedicationTaskMsg
from .util import package_file, parse_json, publish_json


class MedReminderNode(Node):
    def __init__(self) -> None:
        super().__init__("med_reminder")
        self.declare_parameter("elders_file", package_file("config", "elders.yaml"))
        self.declare_parameter("ack_timeout_s", 15.0)
        # double-dose guard: after a confirmed reminder the same elder cannot
        # be reminded again for this many seconds (0 disables the guard)
        self.declare_parameter("med_cooldown_s", 300.0)
        self.declare_parameter(
            "db_path", os.path.expanduser("~/.ros/nursing_care/nursing.db")
        )
        self.declare_parameter("tick_period_s", 0.2)

        self.elders = {e.id: e for e in load_elders(self.get_parameter("elders_file").value)}
        self.ack_timeout_s = float(self.get_parameter("ack_timeout_s").value)
        self.med_cooldown_s = float(self.get_parameter("med_cooldown_s").value)
        self.flow = MedicationFlow(self.ack_timeout_s, cooldown_s=self.med_cooldown_s)

        self.med_pub = self.create_publisher(MedicationTaskMsg, TOPIC_MED_TASK, 10)
        self.event_pub = self.create_publisher(String, TOPIC_EVENT, 20)
        self.task_cmd_pub = self.create_publisher(String, TOPIC_TASK_COMMAND, 10)

        self.create_subscription(String, TOPIC_MED_COMMAND, self._on_med_command, 10)
        self.create_subscription(String, TOPIC_MED_ACK, self._on_med_ack, 10)
        self.create_subscription(String, TOPIC_TASK_STATE, self._on_task_state, 50)
        self.create_subscription(String, TOPIC_SIM_RESET, self._on_reset, 10)
        self.create_timer(
            float(self.get_parameter("tick_period_s").value), self._on_timer
        )

        db_path = str(self.get_parameter("db_path").value)
        self.storage = Storage(db_path) if db_path else None
        self.get_logger().info(
            f"med_reminder ready (ack_timeout={self.ack_timeout_s}s)"
        )

    def _now(self) -> float:
        """Single time base for deadlines and event ts (ROS clock)."""
        return self.get_clock().now().nanoseconds * 1e-9

    # ---------------------------------------------------------------- commands
    def _on_med_command(self, msg: String) -> None:
        data = parse_json(msg.data, {})
        if not isinstance(data, dict):
            return
        if data.get("action", "trigger") != "trigger":
            return
        elder_id = str(data.get("elder_id", ""))
        elder = self.elders.get(elder_id)
        if elder is None:
            self.get_logger().warn(f"med_command unknown elder_id: {elder_id!r}")
            return
        if self.flow.has_unfinished():
            # never silently overwrite a reminder that is still awaiting
            # delivery / confirmation (single-active design, explicit reject)
            active = self.flow.active
            self._event(
                "med_busy",
                elder_id,
                f"{active.elder_name} 的服药提醒（{active.state}）尚未确认，"
                "请先处理后再发起新的提醒",
            )
            return
        remaining = self.flow.cooldown_remaining(elder_id, self._now())
        if remaining > 0:
            # double-dose guard: this elder was just confirmed; a second
            # reminder inside the cooldown window is rejected explicitly
            self._event(
                "med_cooldown",
                elder_id,
                f"{elder.name} 刚确认过服药（{remaining:.0f} 秒内不再重复提醒，"
                "防止重复给药）",
            )
            return
        med_name = str(data.get("med_name", "降压药"))
        slot_color = str(data.get("slot_color", "red"))
        task_id = str(data.get("task_id") or f"med_{uuid.uuid4().hex[:8]}")
        now = self._now()
        task = self.flow.start(
            task_id, elder_id, elder.name, med_name, slot_color, now
        )
        self._publish_med(task)
        self._record(task)
        self._event("med_scheduled", elder_id, task.message)
        publish_json(
            self.task_cmd_pub,
            {
                "action": "enqueue",
                "kind": "med_remind",
                "task_id": task_id,
                "elder_id": elder_id,
            },
        )

    def _on_med_ack(self, msg: String) -> None:
        data = parse_json(msg.data)
        task_id = None
        if isinstance(data, dict):
            elder_id = str(data.get("elder_id", ""))
            source = str(data.get("source", "caregiver"))
            task_id = data.get("task_id") or None
        else:
            elder_id = str(msg.data).strip()
            source = "caregiver"
        task = self.flow.acknowledge(
            elder_id, self._now(), source=source, task_id=task_id
        )
        if task is None:
            self.get_logger().warn(f"med_ack ignored for {elder_id!r}")
            return
        self._publish_med(task)
        self._record(task)
        self._event("med_confirmed", elder_id, task.message)

    def _on_task_state(self, msg: String) -> None:
        data = parse_json(msg.data, {})
        if not isinstance(data, dict):
            return
        active = self.flow.active
        if active is None or data.get("task_id") != active.task_id:
            return
        state = data.get("state")
        now = self._now()
        if state == "done":
            task = self.flow.on_arrived(active.task_id, now)
            if task is not None:
                self._publish_med(task)
                self._record(task)
                self._event("med_reminding", task.elder_id, task.message)
        elif state in ("failed", "cancelled"):
            task = self.flow.fail(
                active.task_id,
                f"送药任务未完成（{state}），请人工处理",
                now,
            )
            if task is not None:
                self._publish_med(task)
                self._record(task)
                self._event("med_failed", task.elder_id, task.message)

    def _on_reset(self, msg: String) -> None:
        self.flow = MedicationFlow(self.ack_timeout_s, cooldown_s=self.med_cooldown_s)
        reset_msg = MedicationTaskMsg()
        reset_msg.header.stamp = self.get_clock().now().to_msg()
        reset_msg.state = "idle"
        reset_msg.message = "服药提醒已复位"
        self.med_pub.publish(reset_msg)
        self._event("med_reset", "", "服药提醒已复位")

    def _on_timer(self) -> None:
        task = self.flow.tick(self._now())
        if task is not None:
            self._publish_med(task)
            self._record(task)
            self._event("med_escalated", task.elder_id, task.message)

    # ---------------------------------------------------------------- helpers
    def _publish_med(self, task) -> None:
        msg = MedicationTaskMsg()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.task_id = task.task_id
        msg.elder_id = task.elder_id
        msg.elder_name = task.elder_name
        msg.med_name = task.med_name
        msg.slot_color = task.slot_color
        msg.state = task.state
        msg.message = task.message
        self.med_pub.publish(msg)

    def _record(self, task) -> None:
        if self.storage is not None:
            try:
                self.storage.record_med(task.to_dict())
            except Exception as exc:  # noqa: BLE001
                self.get_logger().warn(f"record_med failed: {exc}")

    def _event(self, kind: str, elder_id: str, message: str) -> None:
        publish_json(
            self.event_pub,
            {
                "kind": kind,
                "elder_id": elder_id,
                "message": message,
                "ts": self._now(),
            },
        )
        self.get_logger().info(f"[{kind}] {message}")

    def destroy_node(self):
        try:
            if self.storage is not None:
                self.storage.close()
        finally:
            return super().destroy_node()


def main(args=None) -> None:
    rclpy.init(args=args)
    node = MedReminderNode()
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
