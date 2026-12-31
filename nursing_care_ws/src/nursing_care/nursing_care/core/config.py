"""YAML configuration loading helpers."""
from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
from typing import Dict, List

import yaml

from .health import HealthConfig


@dataclass
class Elder:
    id: str
    name: str
    room: str = ""
    device_id: str = ""
    mobility: str = ""
    notes: str = ""
    health_overrides: dict | None = None

    @classmethod
    def from_dict(cls, data: dict) -> "Elder":
        device_id = str(data["device_id"])
        if not device_id:
            raise ValueError(f"elder {data['id']!r} has an empty device_id")
        overrides = data.get("health_overrides") or {}
        if not isinstance(overrides, dict):
            raise ValueError(f"elder {data['id']!r}: health_overrides must be a mapping")
        return cls(
            id=str(data["id"]),
            name=str(data.get("name", data["id"])),
            room=str(data.get("room", "")),
            device_id=device_id,
            mobility=str(data.get("mobility", "")),
            notes=str(data.get("notes", "")),
            health_overrides=dict(overrides),
        )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "room": self.room,
            "device_id": self.device_id,
            "mobility": self.mobility,
            "notes": self.notes,
            "health_overrides": dict(self.health_overrides or {}),
        }


def load_yaml(path: str | Path) -> dict:
    with open(path, "r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    if not isinstance(data, dict):
        raise ValueError(f"YAML root must be a mapping: {path}")
    return data


def load_elders(path: str | Path) -> List[Elder]:
    data = load_yaml(path)
    raw = data.get("elders", [])
    elders = [Elder.from_dict(item) for item in raw]
    if not elders:
        raise ValueError(f"No elders defined in {path}")
    ids = [e.id for e in elders]
    if len(ids) != len(set(ids)):
        raise ValueError(f"Duplicate elder ids in {path}")
    devices = [e.device_id for e in elders]
    if len(devices) != len(set(devices)):
        raise ValueError(f"Duplicate device ids in {path}")
    return elders


def load_health_config(path: str | Path) -> HealthConfig:
    return HealthConfig.from_dict(load_yaml(path))


def load_waypoints(path: str | Path) -> Dict[str, object]:
    data = load_yaml(path)
    waypoints = data.get("waypoints", {})
    for name, wp in waypoints.items():
        for key in ("x", "y", "yaw"):
            if key not in wp:
                raise ValueError(f"Waypoint {name!r} is missing {key!r}")
            try:
                value = float(wp[key])
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Waypoint {name!r} {key!r} is not a number: {wp[key]!r}") from exc
            if not math.isfinite(value):
                raise ValueError(f"Waypoint {name!r} {key!r} must be finite, got {value}")
    if "home" not in waypoints:
        raise ValueError(f"{path}: waypoints must define 'home' (return_home target)")
    for name in data.get("patrol_route", []):
        if name not in waypoints:
            raise ValueError(f"patrol_route references unknown waypoint {name!r}")
    for elder_id, route in data.get("med_routes", {}).items():
        for name in route:
            if name not in waypoints:
                raise ValueError(
                    f"med_routes[{elder_id!r}] references unknown waypoint {name!r}"
                )
    return data


def yaw_to_quaternion(yaw: float):
    """Convert a planar yaw (rad) into a quaternion tuple (x, y, z, w)."""
    return (0.0, 0.0, math.sin(yaw / 2.0), math.cos(yaw / 2.0))
