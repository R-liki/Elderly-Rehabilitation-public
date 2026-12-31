"""Medication reminder workflow (pure Python).

State machine:
    scheduled --(robot arrived at bedside)--> reminding
    reminding --(caregiver/elder confirms)--> confirmed
    reminding --(timeout)--> escalated --(late confirm)--> confirmed

Safety rules (borrowed from clinical medication-reminder designs):
  * single active reminder: while one reminder is still awaiting delivery or
    confirmation, starting another one is rejected (never silently archived);
  * double-dose cooldown: after a reminder is confirmed, the same elder cannot
    be reminded again for ``cooldown_s`` seconds (per elder), so an accidental
    double trigger cannot produce a double dose;
  * adherence accounting: every finished reminder is kept in a bounded history
    and summarised by :meth:`MedicationFlow.adherence_stats` for the caregiver
    dashboard (confirmed / escalated / failed counts and the adherence rate).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Dict, List, Optional


@dataclass
class MedicationTask:
    task_id: str
    elder_id: str
    elder_name: str
    med_name: str
    slot_color: str
    state: str
    created_at: float
    updated_at: float
    deadline: Optional[float] = None
    message: str = ""
    confirmed_by: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class MedicationFlow:
    def __init__(
        self,
        ack_timeout_s: float = 15.0,
        cooldown_s: float = 0.0,
        history_max: int = 200,
    ):
        self.ack_timeout_s = float(ack_timeout_s)
        self.cooldown_s = float(cooldown_s)
        self.history_max = max(1, int(history_max))
        self.active: Optional[MedicationTask] = None
        self.history: List[MedicationTask] = []
        self._last_confirmed: Dict[str, float] = {}

    # ------------------------------------------------------------------ queries
    def has_unfinished(self) -> bool:
        """True while a reminder is still waiting for delivery / confirmation."""
        return self.active is not None and self.active.state in (
            "scheduled",
            "reminding",
            "escalated",
        )

    def cooldown_remaining(self, elder_id: str, now: float) -> float:
        """Seconds until this elder may be reminded again (0 = allowed now)."""
        if self.cooldown_s <= 0:
            return 0.0
        last = self._last_confirmed.get(elder_id)
        if last is None:
            return 0.0
        return max(0.0, self.cooldown_s - (now - last))

    def adherence_stats(self, elder_id: Optional[str] = None) -> dict:
        """Summarise finished reminders (history + active) for the dashboard.

        ``adherence_rate`` is confirmed / (confirmed + escalated + failed):
        reminders that were delivered but never confirmed count against it,
        reminders still in flight do not.
        """
        tasks = list(self.history)
        if self.active is not None:
            tasks.append(self.active)
        if elder_id is not None:
            tasks = [t for t in tasks if t.elder_id == elder_id]
        counts = {"confirmed": 0, "escalated": 0, "failed": 0}
        for t in tasks:
            if t.state in counts:
                counts[t.state] += 1
        decided = counts["confirmed"] + counts["escalated"] + counts["failed"]
        return {
            "total": len(tasks),
            "confirmed": counts["confirmed"],
            "escalated": counts["escalated"],
            "failed": counts["failed"],
            "adherence_rate": (counts["confirmed"] / decided) if decided else None,
        }

    # ------------------------------------------------------------------ create
    def start(
        self,
        task_id: str,
        elder_id: str,
        elder_name: str,
        med_name: str,
        slot_color: str,
        now: float,
    ) -> MedicationTask:
        if self.has_unfinished():
            # never silently archive a reminder that is still in progress
            raise RuntimeError(
                f"medication task {self.active.task_id} is still active "
                f"({self.active.state})"
            )
        remaining = self.cooldown_remaining(elder_id, now)
        if remaining > 0:
            # double-dose guard: the same elder was just confirmed
            raise RuntimeError(
                f"medication cooldown for {elder_id}: {remaining:.0f}s remaining"
            )
        self._archive_active()
        task = MedicationTask(
            task_id=task_id,
            elder_id=elder_id,
            elder_name=elder_name,
            med_name=med_name,
            slot_color=slot_color,
            state="scheduled",
            created_at=now,
            updated_at=now,
            message=f"已生成 {elder_name} 的服药提醒任务，等待机器人到床边",
        )
        self.active = task
        return task

    # ------------------------------------------------------------- transitions
    def on_arrived(self, task_id: str, now: float) -> Optional[MedicationTask]:
        """Robot has reached the bedside and issued the reminder."""
        if self.active is None or self.active.task_id != task_id:
            return None
        if self.active.state != "scheduled":
            return None
        self.active.state = "reminding"
        self.active.updated_at = now
        self.active.deadline = now + self.ack_timeout_s
        self.active.message = (
            f"已到床边提醒 {self.active.elder_name} 服药，等待护理员确认"
        )
        return self.active

    def fail(
        self, task_id: str, message: str, now: float
    ) -> Optional[MedicationTask]:
        """The robot could not deliver the reminder (task failed / cancelled)."""
        if self.active is None or self.active.task_id != task_id:
            return None
        if self.active.state not in ("scheduled", "reminding"):
            return None
        self.active.state = "failed"
        self.active.updated_at = now
        self.active.message = message
        return self.active

    def acknowledge(
        self,
        elder_id: str,
        now: float,
        source: str = "caregiver",
        task_id: Optional[str] = None,
    ) -> Optional[MedicationTask]:
        if self.active is None:
            return None
        if self.active.elder_id != elder_id:
            return None
        if task_id and self.active.task_id != task_id:
            return None
        if self.active.state not in ("reminding", "escalated"):
            return None
        self.active.state = "confirmed"
        self.active.updated_at = now
        self.active.confirmed_by = source
        self.active.message = (
            f"{self.active.elder_name} 服药已确认（{source}）"
        )
        self._last_confirmed[elder_id] = now
        return self.active

    def tick(self, now: float) -> Optional[MedicationTask]:
        if self.active is None or self.active.state != "reminding":
            return None
        if self.active.deadline is not None and now >= self.active.deadline:
            self.active.state = "escalated"
            self.active.updated_at = now
            self.active.message = (
                f"{self.active.elder_name} 的服药提醒超时未确认，已升级至护理端"
            )
            return self.active
        return None

    # ------------------------------------------------------------------ helpers
    def _archive_active(self) -> None:
        if self.active is not None:
            self.history.append(self.active)
            while len(self.history) > self.history_max:
                self.history.pop(0)
            self.active = None

    def snapshot(self) -> Dict[str, Optional[dict]]:
        return {
            "active": self.active.to_dict() if self.active else None,
            "history": [h.to_dict() for h in self.history],
        }
