"""Priority task scheduler with preemption / suspend / resume (pure Python).

Event strings returned by public methods:
    "start:<id>"      task started for the first time
    "preempt:<id>"    current task was suspended due to a higher-priority task
    "resume:<id>"     a suspended task was resumed
    "queue:<id>"      task queued behind the current one
    "done:<id>" / "failed:<id>" / "cancelled:<id>"
    "paused:<id>"     current task suspended because of a health alert
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

# Lower number == higher priority.
TASK_PRIORITY: Dict[str, int] = {
    "emergency": 0,
    "med_remind": 1,
    "return_home": 2,
    "patrol": 3,
}


def priority_for(kind: str) -> int:
    return TASK_PRIORITY.get(kind, 9)


@dataclass
class Task:
    task_id: str
    kind: str
    priority: int
    payload: dict = field(default_factory=dict)
    state: str = "queued"
    created_at: float = 0.0
    seq: int = 0

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "kind": self.kind,
            "priority": self.priority,
            "payload": self.payload,
            "state": self.state,
            "created_at": self.created_at,
        }


class TaskScheduler:
    """Single-robot task queue.

    - A newly submitted task with strictly higher priority preempts the running
      task (which is pushed onto the suspended stack).
    - ``pause_for_alert()`` suspends whatever is running and blocks starting
      queued tasks until ``resume_after_alert()`` is called.
    - When a task finishes (or a health-alert hold is released), the next task
      is the best of suspended + queued by (priority, seq): a high-priority
      task that arrived while the queue was held is NOT starved by a
      lower-priority task that was suspended earlier.
    """

    def __init__(self, seen_max: int = 1000) -> None:
        self.current: Optional[Task] = None
        self.queue: List[Task] = []
        self.suspended: List[Task] = []
        self.paused: bool = False
        self._seq: int = 0
        # bounded duplicate guard: task ids are uuids, but a long-running
        # demo must not grow this set forever (dict keeps insertion order)
        self._seen: Dict[str, None] = {}
        self._seen_max = max(1, int(seen_max))

    # ------------------------------------------------------------------ submit
    def submit(self, task: Task) -> List[str]:
        if task.task_id in self._seen:
            return []
        self._seen[task.task_id] = None
        while len(self._seen) > self._seen_max:
            self._seen.pop(next(iter(self._seen)))
        self._seq += 1
        task.seq = self._seq
        if task.priority is None:
            task.priority = priority_for(task.kind)

        if self.paused:
            self.queue.append(task)
            task.state = "queued"
            return [f"queue:{task.task_id}"]

        if self.current is None:
            self.current = task
            task.state = "running"
            return [f"start:{task.task_id}"]

        if task.priority < self.current.priority:
            old = self.current
            old.state = "suspended"
            self.suspended.append(old)
            self.current = task
            task.state = "running"
            return [f"preempt:{old.task_id}", f"start:{task.task_id}"]

        self.queue.append(task)
        task.state = "queued"
        return [f"queue:{task.task_id}"]

    # ------------------------------------------------------------------ finish
    def complete(self, task_id: str, ok: bool = True) -> List[str]:
        if self.current is None or self.current.task_id != task_id:
            return []
        self.current.state = "done" if ok else "failed"
        events = [f"done:{task_id}" if ok else f"failed:{task_id}"]
        self.current = None
        if not self.paused:
            events.extend(self._start_next())
        return events

    def cancel_current(self, reason: str = "") -> List[str]:
        if self.current is None:
            return []
        task_id = self.current.task_id
        self.current.state = "cancelled"
        self.current = None
        events = [f"cancelled:{task_id}"]
        if not self.paused:
            events.extend(self._start_next())
        return events

    def cancel(self, task_id: str) -> List[str]:
        """Cancel one task by id, wherever it currently sits.

        Cancelling the running task behaves like :meth:`cancel_current`;
        cancelling a queued/suspended task just drops it (the running task is
        untouched).  Unknown ids return no events.
        """
        if self.current is not None and self.current.task_id == task_id:
            return self.cancel_current("cancelled by id")
        for pool in (self.queue, self.suspended):
            for task in pool:
                if task.task_id == task_id:
                    pool.remove(task)
                    task.state = "cancelled"
                    return [f"cancelled:{task_id}"]
        return []

    # ------------------------------------------------------------------ alerts
    def pause_for_alert(self) -> List[str]:
        """Suspend the running task and hold the queue (health alert)."""
        self.paused = True
        if self.current is None:
            return []
        old = self.current
        old.state = "suspended"
        self.suspended.append(old)
        self.current = None
        return [f"paused:{old.task_id}"]

    def resume_after_alert(self) -> List[str]:
        """Clear the hold and resume the most important suspended task."""
        self.paused = False
        if self.current is not None:
            return []
        return self._start_next()

    # ------------------------------------------------------------------ helpers
    def _start_next(self) -> List[str]:
        if self.current is not None:
            return []
        pool = self.suspended + self.queue
        if not pool:
            return []
        # Suspended and queued tasks compete by the same key (priority, seq).
        # Taking `suspended` unconditionally caused priority inversion: e.g. a
        # med_remind queued during an alert hold lost to a suspended patrol.
        task = min(pool, key=lambda t: (t.priority, t.seq))
        if task in self.suspended:
            self.suspended.remove(task)
            event = f"resume:{task.task_id}"
        else:
            self.queue.remove(task)
            event = f"start:{task.task_id}"
        task.state = "running"
        self.current = task
        return [event]

    def snapshot(self) -> dict:
        return {
            "current": self.current.to_dict() if self.current else None,
            "queue": [t.to_dict() for t in self.queue],
            "suspended": [t.to_dict() for t in self.suspended],
            "paused": self.paused,
        }


class AlertPauseSet:
    """Tracks which elders currently hold the task queue paused.

    A single boolean loses information when two elders raise alerts: the
    second alert is ignored and the first acknowledgement resumes the robot
    although the other elder is still in alert.  This helper keeps one entry
    per elder and only reports "pause" when the set turns non-empty and
    "resume" when it becomes empty again.
    """

    ACTIVE = ("pending_confirm", "escalated")
    CLEARED = ("acknowledged", "resolved")

    def __init__(self) -> None:
        self._elders: set = set()

    def update(self, elder_id: str, state: str):
        """Return 'pause' / 'resume' / None for one alert state change."""
        if state in self.ACTIVE:
            was_empty = not self._elders
            self._elders.add(elder_id)
            return "pause" if was_empty else None
        if state in self.CLEARED:
            if elder_id in self._elders:
                self._elders.discard(elder_id)
                return "resume" if not self._elders else None
        return None

    def active_elders(self):
        return set(self._elders)

    def clear(self) -> None:
        self._elders.clear()
