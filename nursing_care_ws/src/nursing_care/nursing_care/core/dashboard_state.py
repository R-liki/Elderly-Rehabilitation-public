"""Thread-safe state aggregation for the caregiver dashboard (pure Python)."""
from __future__ import annotations

from collections import deque
import copy
import threading
import time
from typing import Deque, Dict, List, Optional


class DashboardState:
    def __init__(self, elders: List[dict]):
        self._lock = threading.RLock()
        self._elders = [dict(e) for e in elders]
        self._band: Dict[str, dict] = {}
        self._health: Dict[str, dict] = {}
        self._events: Deque[dict] = deque(maxlen=120)
        self._task: Optional[dict] = None
        self._task_history: Deque[dict] = deque(maxlen=40)
        self._med: Optional[dict] = None
        self._med_history: Deque[dict] = deque(maxlen=40)
        self._patrol_progress: Optional[dict] = None
        self._patrol_report: Optional[dict] = None
        self._vision: dict = {}
        self._started_at = time.time()

    # ------------------------------------------------------------------ updates
    def update_band(self, data: dict) -> None:
        with self._lock:
            self._band[data["device_id"]] = {
                "heart_rate": data.get("heart_rate"),
                "spo2": data.get("spo2"),
                "battery": data.get("battery"),
                "online": bool(data.get("online", False)),
                "ts": data.get("ts", time.time()),
            }

    def update_health_alert(self, alert: dict) -> None:
        with self._lock:
            self._health[alert["elder_id"]] = dict(alert)

    def update_task(self, task: dict) -> None:
        with self._lock:
            self._task = dict(task)
            self._task_history.appendleft(dict(task))

    def update_med(self, med: dict) -> None:
        with self._lock:
            if med.get("state") == "idle":
                # reset notification from med_reminder -> "no active task"
                self._med = None
                return
            self._med = dict(med)
            self._med_history.appendleft(dict(med))

    def update_patrol_progress(self, progress: dict) -> None:
        with self._lock:
            self._patrol_progress = dict(progress)

    def update_patrol_report(self, report: dict) -> None:
        with self._lock:
            self._patrol_report = dict(report)

    def update_vision(self, vision: dict) -> None:
        with self._lock:
            self._vision.update(vision)

    def add_event(self, event: dict) -> None:
        with self._lock:
            self._events.appendleft(dict(event))

    def clear_alerts(self) -> None:
        with self._lock:
            self._health = {}

    def clear_on_reset(self) -> None:
        with self._lock:
            self._health = {}
            self._task = None
            self._med = None
            self._patrol_progress = None
            self._patrol_report = None

    # ------------------------------------------------------------------ reads
    def snapshot(self) -> dict:
        with self._lock:
            elders_out = []
            for e in self._elders:
                band = self._band.get(e.get("device_id", ""), {})
                health = self._health.get(e["id"], {})
                # a resolved alert returns the elder card to "normal";
                # the last alert stays in `alerts` for history / UI filter
                raw_state = health.get("state", "normal")
                health_state = "normal" if raw_state in ("", "resolved", None) else raw_state
                elders_out.append(
                    {
                        **e,
                        "heart_rate": band.get("heart_rate"),
                        "spo2": band.get("spo2"),
                        "battery": band.get("battery"),
                        "online": band.get("online", False),
                        "band_ts": band.get("ts"),
                        "health_state": health_state,
                        "alert": health or None,
                    }
                )
            return {
                "server_time": time.time(),
                "uptime_s": time.time() - self._started_at,
                "elders": elders_out,
                "alerts": copy.deepcopy(self._health),
                "task": copy.deepcopy(self._task),
                "task_history": list(self._task_history),
                "med": copy.deepcopy(self._med),
                "med_history": list(self._med_history),
                "patrol": {
                    "progress": copy.deepcopy(self._patrol_progress),
                    "report": copy.deepcopy(self._patrol_report),
                },
                "events": list(self._events),
                "vision": copy.deepcopy(self._vision),
            }
