"""Patrol route helpers (pure Python).

The tracker records every waypoint arrival, supports skipping a waypoint that
Nav2 could not reach (``skip_failed_waypoints`` in the task manager), keeps
per-waypoint success/fail/skip statistics, and builds the final patrol report
with an explicit ``outcome`` (``completed`` / ``completed_with_skips`` /
``failed``) so the dashboard and the SQLite log can tell a clean round from a
round that had to skip a waypoint.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class PatrolProgress:
    patrol_id: str
    index: int
    total: int
    waypoint: str
    state: str = "arrived"  # arrived | skipped
    timestamp: float = 0.0
    visited: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "patrol_id": self.patrol_id,
            "index": self.index,
            "total": self.total,
            "waypoint": self.waypoint,
            "state": self.state,
            "timestamp": self.timestamp,
            "visited": list(self.visited),
        }


class PatrolTracker:
    """Tracks a patrol run's visited waypoints and builds the final report."""

    def __init__(self, patrol_id: str, route: List[str]):
        self.patrol_id = patrol_id
        self.route = list(route)
        self.visited: List[str] = []
        self.skipped: List[str] = []
        self.failed: List[str] = []
        self.stats: Dict[str, Dict[str, int]] = {
            name: {"success": 0, "fail": 0, "skip": 0} for name in self.route
        }
        self.started_at: Optional[float] = None
        self.finished_at: Optional[float] = None

    def start(self, now: float) -> None:
        self.started_at = now

    def _bump(self, waypoint: str, key: str) -> None:
        if waypoint not in self.stats:
            self.stats[waypoint] = {"success": 0, "fail": 0, "skip": 0}
        self.stats[waypoint][key] += 1

    def arrive(self, waypoint: str, now: float) -> PatrolProgress:
        self.visited.append(waypoint)
        self._bump(waypoint, "success")
        return PatrolProgress(
            patrol_id=self.patrol_id,
            index=len(self.visited) + len(self.skipped),
            total=len(self.route),
            waypoint=waypoint,
            state="arrived",
            timestamp=now,
            visited=list(self.visited),
        )

    def skip(self, waypoint: str, now: float) -> PatrolProgress:
        """Record a waypoint that could not be reached (skip-on-failure mode)."""
        self.skipped.append(waypoint)
        self._bump(waypoint, "skip")
        return PatrolProgress(
            patrol_id=self.patrol_id,
            index=len(self.visited) + len(self.skipped),
            total=len(self.route),
            waypoint=waypoint,
            state="skipped",
            timestamp=now,
            visited=list(self.visited),
        )

    def mark_failed(self, waypoint: str) -> None:
        self.failed.append(waypoint)
        self._bump(waypoint, "fail")

    def finish(self, now: float, success: bool = True) -> dict:
        self.finished_at = now
        if not success:
            outcome = "failed"
        elif self.skipped:
            outcome = "completed_with_skips"
        else:
            outcome = "completed"
        return {
            "patrol_id": self.patrol_id,
            "route": list(self.route),
            "visited": list(self.visited),
            "skipped": list(self.skipped),
            "failed": list(self.failed),
            "stats": {k: dict(v) for k, v in self.stats.items()},
            "total": len(self.route),
            "success": bool(success),
            "outcome": outcome,
            "started_at": self.started_at,
            "finished_at": now,
            "duration_s": (now - self.started_at) if self.started_at is not None else None,
        }
