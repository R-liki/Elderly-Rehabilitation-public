"""Patrol route helpers (pure Python)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class PatrolProgress:
    patrol_id: str
    index: int
    total: int
    waypoint: str
    state: str = "arrived"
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
        self.started_at: Optional[float] = None
        self.finished_at: Optional[float] = None

    def start(self, now: float) -> None:
        self.started_at = now

    def arrive(self, waypoint: str, now: float) -> PatrolProgress:
        self.visited.append(waypoint)
        return PatrolProgress(
            patrol_id=self.patrol_id,
            index=len(self.visited),
            total=len(self.route),
            waypoint=waypoint,
            timestamp=now,
            visited=list(self.visited),
        )

    def finish(self, now: float, success: bool = True) -> dict:
        self.finished_at = now
        return {
            "patrol_id": self.patrol_id,
            "route": list(self.route),
            "visited": list(self.visited),
            "total": len(self.route),
            "success": bool(success),
            "started_at": self.started_at,
            "finished_at": now,
            "duration_s": (now - self.started_at) if self.started_at is not None else None,
        }
