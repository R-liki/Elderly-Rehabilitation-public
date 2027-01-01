from pathlib import Path

import pytest

from nursing_care.core.config import (
    load_elders,
    load_health_config,
    load_waypoints,
    yaw_to_quaternion,
)

CFG = Path(__file__).resolve().parents[1] / "config"


def test_elders():
    elders = load_elders(CFG / "elders.yaml")
    assert [e.id for e in elders] == ["elder_li", "elder_wang"]
    assert elders[0].device_id == "BAND-LI-001"


def test_health_rules():
    cfg = load_health_config(CFG / "health_rules.yaml")
    assert cfg.hr_high == 110
    assert cfg.spo2_low == 93
    assert cfg.confirm_timeout_s == 15
    assert cfg.consecutive_samples == 3


def test_waypoints():
    data = load_waypoints(CFG / "waypoints.yaml")
    assert len(data["waypoints"]) == 8
    assert len(data["patrol_route"]) == 8
    assert "elder_li" in data["med_routes"]
    assert "elder_wang" in data["med_routes"]
    for route in data["med_routes"].values():
        assert all(w in data["waypoints"] for w in route)


def test_yaw_to_quaternion_is_normalized():
    x, y, z, w = yaw_to_quaternion(1.5708)
    assert abs((x * x + y * y + z * z + w * w) - 1.0) < 1e-9


def test_waypoints_require_home(tmp_path):
    wp = tmp_path / "wp.yaml"
    wp.write_text("waypoints:\n  a: {x: 0, y: 0, yaw: 0}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_waypoints(wp)
