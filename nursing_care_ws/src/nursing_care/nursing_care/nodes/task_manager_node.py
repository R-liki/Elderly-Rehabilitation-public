#!/usr/bin/env python3
"""Priority-based task manager with preemption and health-alert interruption.

Task kinds
----------
patrol      : visit every waypoint in ``patrol_route`` and log arrivals
med_remind  : go to the medicine desk, then the elder's bedside
return_home : drive back to the charging waypoint

Navigation backend
------------------
``nav_mode:=sim``   deterministic hop timer (CI / dry demo without Gazebo)
``nav_mode:=nav2``  send ``nav2_msgs/action/NavigateToPose`` goals
"""
from __future__ import annotations

import os
import uuid

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.action import ActionClient
from rclpy.node import Node
from std_msgs.msg import String

from action_msgs.msg import GoalStatus

from nursing_care.core.config import load_waypoints, yaw_to_quaternion
from nursing_care.core.patrol import PatrolTracker
from nursing_care.core.scheduler import AlertPauseSet, Task, TaskScheduler, priority_for
from nursing_care.core.storage import Storage
from nursing_care.topics import (
    TOPIC_EVENT,
    TOPIC_HEALTH_ALERT,
    TOPIC_PATROL_PROGRESS,
    TOPIC_PATROL_REPORT,
    TOPIC_SIM_RESET,
    TOPIC_TASK_COMMAND,
    TOPIC_TASK_STATE,
)
from nursing_care_interfaces.msg import HealthAlert
from .util import package_file, parse_json, publish_json

try:  # nav2_msgs is only needed for nav_mode:=nav2
    from nav2_msgs.action import NavigateToPose
except Exception:  # pragma: no cover - optional dependency
    NavigateToPose = None


class TaskManagerNode(Node):
    def __init__(self) -> None:
        super().__init__("task_manager")
        self.declare_parameter(
            "waypoints_file", package_file("config", "waypoints.yaml")
        )
        self.declare_parameter("nav_mode", "sim")
        self.declare_parameter("sim_step_s", 0.35)
        self.declare_parameter("nav_timeout_s", 60.0)
        self.declare_parameter("nav_max_retries", 3)
        self.declare_parameter("nav_retry_backoff_s", 2.0)
        self.declare_parameter(
            "db_path", os.path.expanduser("~/.ros/nursing_care/nursing.db")
        )
        self.declare_parameter("tick_period_s", 0.1)

        self.wp_data = load_waypoints(self.get_parameter("waypoints_file").value)
        self.waypoints = self.wp_data["waypoints"]
        self.patrol_route = list(self.wp_data.get("patrol_route", []))
        self.med_routes = dict(self.wp_data.get("med_routes", {}))

        self.nav_mode = str(self.get_parameter("nav_mode").value)
        self.sim_step_s = float(self.get_parameter("sim_step_s").value)
        self.nav_timeout_s = float(self.get_parameter("nav_timeout_s").value)
        self.nav_max_retries = int(self.get_parameter("nav_max_retries").value)
        self.nav_retry_backoff_s = float(
            self.get_parameter("nav_retry_backoff_s").value
        )
        self.skip_failed_waypoints = bool(
            self.get_parameter("skip_failed_waypoints").value
        )
        if self.nav_mode == "nav2" and NavigateToPose is None:
            self.get_logger().error(
                "nav2_msgs is not installed; falling back to nav_mode:=sim"
            )
            self.nav_mode = "sim"

        self.scheduler = TaskScheduler()
        self._tasks: dict = {}
        self._progress: dict = {}
        self._trackers: dict = {}
        self._patrol_reports: dict = {}

        self.exec_task = None
        self.exec_plan = []
        self.exec_idx = 0
        self.exec_phase = "idle"  # idle | sim_wait | nav_wait | start_hop
        self._sim_ready_at = 0.0

        self._alert_holds = AlertPauseSet()   # one entry per elder in alert
        self._nav_state = "idle"   # idle | waiting | pending | succeeded | failed
        self._nav_gen = 0
        self._nav_retry = 0
        self._nav_retry_at = 0.0   # clock time before which no retry is sent
        self._nav_deadline = 0.0
        self._nav_goal_handle = None
        self._nav_client = None
        if self.nav_mode == "nav2":
            self._nav_client = ActionClient(self, NavigateToPose, "navigate_to_pose")

        self.task_state_pub = self.create_publisher(String, TOPIC_TASK_STATE, 20)
        self.progress_pub = self.create_publisher(String, TOPIC_PATROL_PROGRESS, 20)
        self.report_pub = self.create_publisher(String, TOPIC_PATROL_REPORT, 10)
        self.event_pub = self.create_publisher(String, TOPIC_EVENT, 30)

        self.create_subscription(String, TOPIC_TASK_COMMAND, self._on_task_command, 20)
        self.create_subscription(
            HealthAlert, TOPIC_HEALTH_ALERT, self._on_health_alert, 50
        )
        self.create_subscription(String, TOPIC_SIM_RESET, self._on_reset, 10)
        self.create_timer(
            float(self.get_parameter("tick_period_s").value), self._tick
        )

        db_path = str(self.get_parameter("db_path").value)
        self.storage = Storage(db_path) if db_path else None

        # Resume whatever was queued before a restart is intentionally not done:
        # the demo always starts from a clean state.
        self.get_logger().info(
            f"task_manager ready (nav_mode={self.nav_mode}, "
            f"waypoints={len(self.waypoints)}, patrol={len(self.patrol_route)})"
        )

    def _now(self) -> float:
        """Single time base for timers/deadlines/event ts (ROS clock).

        With use_sim_time:=true this is simulation time (same as /clock and the
        health monitor); with use_sim_time:=false it equals system time.
        """
        return self.get_clock().now().nanoseconds * 1e-9

    # ------------------------------------------------------------- task input
    def _on_task_command(self, msg: String) -> None:
        data = parse_json(msg.data, {})
        if not isinstance(data, dict):
            return
        action = data.get("action")
        if action == "start_patrol":
            task = Task(
                task_id=self._new_id("patrol"),
                kind="patrol",
                priority=priority_for("patrol"),
                payload={"route": list(self.patrol_route)},
                created_at=self._now(),
            )
            self._submit(task)
        elif action == "return_home":
            task = Task(
                task_id=self._new_id("return"),
                kind="return_home",
                priority=priority_for("return_home"),
                payload={"route": ["home"]},
                created_at=self._now(),
            )
            self._submit(task)
        elif action == "enqueue":
            self._enqueue_from_data(data)
        elif action == "cancel":
            task_id = str(data.get("task_id") or "")
            if task_id:
                self._handle_events(self.scheduler.cancel(task_id))
            else:
                self._handle_events(self.scheduler.cancel_current("user cancel"))
        elif action == "reset":
            self._reset()
        else:
            self.get_logger().warn(f"unknown task action: {action}")

    def _enqueue_from_data(self, data: dict) -> None:
        kind = str(data.get("kind", ""))
        task_id = str(data.get("task_id") or self._new_id(kind or "task"))
        payload = dict(data.get("payload", {})) if isinstance(data.get("payload"), dict) else {}
        if kind == "med_remind":
            elder_id = str(data.get("elder_id", payload.get("elder_id", "")))
            route = list(self.med_routes.get(elder_id, []))
            if not route:
                self.get_logger().warn(f"no med route configured for {elder_id!r}")
                self._publish_event("task_rejected", elder_id, "未配置该老人的取药航点")
                return
            payload = {"elder_id": elder_id, "route": route}
        elif kind == "patrol":
            payload = {"route": list(self.patrol_route)}
        elif not payload.get("route"):
            self.get_logger().warn(f"enqueue: unsupported kind {kind!r}")
            return
        task = Task(
            task_id=task_id,
            kind=kind,
            priority=priority_for(kind),
            payload=payload,
            created_at=self._now(),
        )
        self._submit(task)

    def _new_id(self, prefix: str) -> str:
        return f"{prefix}_{uuid.uuid4().hex[:8]}"

    def _submit(self, task: Task) -> None:
        self._tasks[task.task_id] = task
        self.get_logger().info(
            f"submit task {task.task_id} kind={task.kind} priority={task.priority}"
        )
        self._handle_events(self.scheduler.submit(task))

    # ----------------------------------------------------------- event handling
    def _handle_events(self, events) -> None:
        for ev in events or []:
            tag, _, tid = ev.partition(":")
            task = self._tasks.get(tid)
            if tag == "start":
                self._begin_task(task, resume=False)
            elif tag == "resume":
                self._begin_task(task, resume=True)
            elif tag == "preempt":
                self._stop_execution()
                if task is not None:
                    self._publish_task_state(task, "suspended", "preempted")
            elif tag == "paused":
                self._stop_execution()
                if task is not None:
                    self._publish_task_state(task, "suspended", "health alert")
            elif tag == "queue":
                if task is not None:
                    self._publish_task_state(task, "queued")
            elif tag == "done":
                if task is not None:
                    self._publish_task_state(task, "done")
            elif tag == "failed":
                if task is not None:
                    self._publish_task_state(task, "failed")
            elif tag == "cancelled":
                # only the task that is actually executing may stop the robot;
                # cancelling a queued / suspended task must not cancel the
                # in-flight navigation goal of the current task
                if self.exec_task is not None and self.exec_task.task_id == tid:
                    self._stop_execution()
                self._progress.pop(tid, None)
                if task is not None:
                    self._publish_task_state(task, "cancelled")

    # ----------------------------------------------------------- execution core
    def _begin_task(self, task, resume: bool) -> None:
        if task is None:
            return
        self.exec_task = task
        self.exec_plan = list(task.payload.get("route", []))
        self.exec_idx = int(self._progress.get(task.task_id, 0)) if resume else 0
        self._nav_retry = 0
        if not resume:
            self._progress[task.task_id] = 0
            if task.kind == "patrol":
                tracker = PatrolTracker(task.task_id, self.exec_plan)
                tracker.start(self._now())
                self._trackers[task.task_id] = tracker
        self.exec_phase = "start_hop"
        self._publish_task_state(task, "running", "resumed" if resume else "started")
        self.get_logger().info(
            f"{'resume' if resume else 'start'} task {task.task_id} "
            f"(from waypoint #{self.exec_idx})"
        )
        self._goto_next_waypoint()

    def _goto_next_waypoint(self) -> None:
        task = self.exec_task
        if task is None:
            return
        if self.exec_idx >= len(self.exec_plan):
            self._complete_current(True)
            return
        name = self.exec_plan[self.exec_idx]
        wp = self.waypoints[name]
        if self.nav_mode == "sim":
            self._sim_ready_at = self._now() + self.sim_step_s
            self.exec_phase = "sim_wait"
        else:
            self.exec_phase = "nav_wait"
            self._nav_state = "waiting"
            self._nav_retry = 0
            self._nav_retry_at = 0.0
            self._nav_deadline = self._now() + self.nav_timeout_s
            self._try_send_goal()

    def _tick(self) -> None:
        if self.exec_task is None:
            return
        now = self._now()
        if self.exec_phase == "sim_wait":
            if now >= self._sim_ready_at:
                self._on_arrive()
        elif self.exec_phase == "nav_wait":
            if self._nav_state == "succeeded":
                self._on_arrive()
            elif self._nav_state == "failed":
                if now >= self._nav_retry_at:
                    self._nav_fail_or_retry(now)
            elif now > self._nav_deadline:
                self._nav_fail_or_retry(now)
            elif self._nav_state == "waiting" and now >= self._nav_retry_at:
                # Nav2 may still be starting up: keep checking until the deadline
                self._try_send_goal()

    def _on_arrive(self) -> None:
        task = self.exec_task
        if task is None:
            return
        name = self.exec_plan[self.exec_idx]
        now = self._now()
        if task.kind == "patrol":
            tracker = self._trackers.get(task.task_id)
            if tracker is not None:
                progress = tracker.arrive(name, now)
                publish_json(self.progress_pub, progress.to_dict())
                if self.storage is not None:
                    try:
                        self.storage.record_patrol(progress.to_dict())
                    except Exception as exc:  # noqa: BLE001
                        self.get_logger().warn(f"record_patrol failed: {exc}")
        else:
            # NOTE: non-patrol tasks (med_remind / return_home) must NOT publish
            # to the patrol progress topic: the dashboard patrol card would
            # otherwise show them with an empty total.
            self.get_logger().info(
                f"{task.kind} {task.task_id} arrived at waypoint '{name}'"
            )
        self.exec_idx += 1
        self._progress[task.task_id] = self.exec_idx
        self.exec_phase = "start_hop"
        self._goto_next_waypoint()

    def _complete_current(self, ok: bool) -> None:
        task = self.exec_task
        if task is None:
            return
        now = self._now()
        if task.kind == "patrol":
            tracker = self._trackers.get(task.task_id)
            if tracker is not None:
                if not ok and self.exec_idx < len(self.exec_plan):
                    tracker.mark_failed(self.exec_plan[self.exec_idx])
                report = tracker.finish(now, success=ok)
                report["kind"] = "patrol"
                self._patrol_reports[task.task_id] = report
                publish_json(self.report_pub, report)
                if self.storage is not None:
                    try:
                        self.storage.record_patrol_report(report)
                    except Exception as exc:  # noqa: BLE001
                        self.get_logger().warn(f"record_patrol_report failed: {exc}")
        self.exec_task = None
        self.exec_phase = "idle"
        self.get_logger().info(
            f"task {task.task_id} finished (ok={ok}); handing back to scheduler"
        )
        self._handle_events(self.scheduler.complete(task.task_id, ok=ok))

    def _stop_execution(self) -> None:
        self.exec_phase = "idle"
        self.exec_task = None
        self._nav_gen += 1
        if self._nav_goal_handle is not None:
            try:
                self._nav_goal_handle.cancel_goal_async()
            except Exception:  # noqa: BLE001
                pass
            self._nav_goal_handle = None
        self._nav_state = "idle"

    # -------------------------------------------------------- health interrupt
    def _on_health_alert(self, msg: HealthAlert) -> None:
        # One hold per elder: a second elder's alert must not be ignored, and
        # acknowledging one elder must not resume the robot while another
        # elder is still in alert.
        action = self._alert_holds.update(msg.elder_id, msg.state)
        if action == "pause":
            self._handle_events(self.scheduler.pause_for_alert())
            self._publish_event("health_alert_interrupt", msg.elder_id, msg.message)
        elif action == "resume":
            self._handle_events(self.scheduler.resume_after_alert())
            self._publish_event("health_alert_resume", msg.elder_id, msg.message)

    def _on_reset(self, msg: String) -> None:
        self._reset()

    def _reset(self) -> None:
        self.scheduler = TaskScheduler()
        self._tasks.clear()
        self._progress.clear()
        self._trackers.clear()
        self._patrol_reports.clear()
        self._alert_holds.clear()
        self._stop_execution()
        self.get_logger().info("task_manager state reset")

    # -------------------------------------------------------------- nav2 glue
    def _try_send_goal(self) -> None:
        """Send the goal for the current waypoint if Nav2 is ready.

        Stays in ``waiting`` when the ``navigate_to_pose`` action server is not
        up yet (e.g. Nav2 still launching); ``_tick`` re-checks every tick until
        the deadline, so the task does not fail just because Nav2 boots later.
        """
        if self._nav_client is None or self.exec_task is None:
            self._nav_state = "failed"
            return
        if self.exec_idx >= len(self.exec_plan):
            return
        if not self._nav_client.server_is_ready():
            return
        self._send_nav_goal(self.waypoints[self.exec_plan[self.exec_idx]])

    def _cancel_nav_goal(self) -> None:
        """Cancel the in-flight goal and invalidate its callbacks."""
        self._nav_gen += 1
        handle = self._nav_goal_handle
        self._nav_goal_handle = None
        if handle is None:
            return
        try:
            handle.cancel_goal_async()
            self.get_logger().warn("cancelled the timed-out navigate_to_pose goal")
        except Exception as exc:  # noqa: BLE001
            self.get_logger().warn(f"cancel_goal_async failed: {exc}")

    def _nav_fail_or_retry(self, now: float) -> None:
        """Retry the current waypoint (with backoff) before failing the task.

        Typical trigger: Nav2 is still activating when the first goal arrives,
        so bt_navigator rejects it.  Retrying after a short backoff lets the
        lifecycle manager finish activation instead of failing the whole task.
        When the retry follows a goal *timeout* the old goal is cancelled first
        so Nav2 does not keep executing a goal whose result is already ignored.
        """
        if self.exec_task is None:
            return
        if self._nav_retry < self.nav_max_retries:
            if self._nav_state == "pending":
                self._cancel_nav_goal()
            self._nav_retry += 1
            self._nav_state = "waiting"
            self._nav_retry_at = now + self.nav_retry_backoff_s
            self._nav_deadline = now + self.nav_timeout_s
            self.get_logger().warn(
                f"navigate_to_pose failed for waypoint "
                f"'{self.exec_plan[self.exec_idx]}', retry "
                f"{self._nav_retry}/{self.nav_max_retries} in "
                f"{self.nav_retry_backoff_s:.1f}s"
            )
        else:
            waypoint = self.exec_plan[self.exec_idx]
            if self.skip_failed_waypoints and self.exec_task.kind == "patrol":
                # skip-on-failure: record the skip and continue the round
                # (med_remind / return_home never skip: their routes are
                # load-bearing for the reminder flow)
                self.get_logger().error(
                    f"navigate_to_pose failed {self.nav_max_retries + 1} times for "
                    f"'{waypoint}'; skipping it and continuing the patrol"
                )
                tracker = self._trackers.get(self.exec_task.task_id)
                if tracker is not None:
                    progress = tracker.skip(waypoint, now)
                    publish_json(self.progress_pub, progress.to_dict())
                    if self.storage is not None:
                        try:
                            self.storage.record_patrol(progress.to_dict())
                        except Exception as exc:  # noqa: BLE001
                            self.get_logger().warn(f"record_patrol failed: {exc}")
                self.exec_idx += 1
                self._progress[self.exec_task.task_id] = self.exec_idx
                self.exec_phase = "start_hop"
                self._goto_next_waypoint()
                return
            self.get_logger().error(
                f"navigate_to_pose failed {self.nav_max_retries + 1} times for "
                f"'{waypoint}', giving up"
            )
            self._complete_current(False)

    def _send_nav_goal(self, wp: dict) -> None:
        if self._nav_client is None:
            self._nav_state = "failed"
            return
        self._nav_state = "pending"
        goal = NavigateToPose.Goal()
        goal.pose.header.frame_id = str(self.wp_data.get("frame_id", "map"))
        goal.pose.header.stamp = self.get_clock().now().to_msg()
        goal.pose.pose.position.x = float(wp["x"])
        goal.pose.pose.position.y = float(wp["y"])
        goal.pose.pose.position.z = 0.0
        qx, qy, qz, qw = yaw_to_quaternion(float(wp["yaw"]))
        goal.pose.pose.orientation.x = qx
        goal.pose.pose.orientation.y = qy
        goal.pose.pose.orientation.z = qz
        goal.pose.pose.orientation.w = qw
        self._nav_gen += 1
        gen = self._nav_gen
        future = self._nav_client.send_goal_async(goal)
        future.add_done_callback(lambda f: self._nav_goal_cb(f, gen))

    def _nav_goal_cb(self, future, gen: int) -> None:
        if gen != self._nav_gen:
            return
        try:
            goal_handle = future.result()
        except Exception:  # noqa: BLE001
            self._nav_state = "failed"
            return
        if goal_handle is None or not goal_handle.accepted:
            self._nav_state = "failed"
            return
        self._nav_goal_handle = goal_handle
        result_future = goal_handle.get_result_async()
        result_future.add_done_callback(lambda f: self._nav_result_cb(f, gen))

    def _nav_result_cb(self, future, gen: int) -> None:
        if gen != self._nav_gen:
            return
        try:
            result = future.result()
            status = result.status
        except Exception:  # noqa: BLE001
            self._nav_state = "failed"
            return
        if status == GoalStatus.STATUS_SUCCEEDED:
            self._nav_state = "succeeded"
        else:
            self._nav_state = "failed"

    # ---------------------------------------------------------------- publish
    def _publish_task_state(self, task, state: str, detail: str = "") -> None:
        publish_json(
            self.task_state_pub,
            {
                "task_id": task.task_id,
                "kind": task.kind,
                "priority": task.priority,
                "state": state,
                "detail": detail,
                "elder_id": task.payload.get("elder_id", ""),
                "ts": self._now(),
            },
        )

    def _publish_event(self, kind: str, elder_id: str, message: str) -> None:
        publish_json(
            self.event_pub,
            {
                "kind": kind,
                "elder_id": elder_id,
                "message": message,
                "ts": self._now(),
            },
        )

    def destroy_node(self):
        try:
            if self.storage is not None:
                self.storage.close()
        finally:
            return super().destroy_node()


def main(args=None) -> None:
    rclpy.init(args=args)
    node = TaskManagerNode()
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
