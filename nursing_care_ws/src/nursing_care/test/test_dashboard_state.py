from nursing_care.core.dashboard_state import DashboardState


def _state():
    return DashboardState([
        {"id": "elder_li", "name": "李爷爷", "device_id": "BAND-LI-001"},
        {"id": "elder_wang", "name": "王奶奶", "device_id": "BAND-WANG-001"},
    ])


def test_default_state_is_normal():
    st = _state().snapshot()
    assert [e["health_state"] for e in st["elders"]] == ["normal", "normal"]
    assert st["alerts"] == {}


def test_resolved_alert_shows_elder_as_normal_but_keeps_alert_record():
    s = _state()
    s.update_health_alert({"elder_id": "elder_li", "alert_id": "a1", "state": "pending_confirm",
                           "level": "warning", "message": "x"})
    assert s.snapshot()["elders"][0]["health_state"] == "pending_confirm"
    s.update_health_alert({"elder_id": "elder_li", "alert_id": "a1", "state": "resolved",
                           "level": "warning", "message": "ok"})
    snap = s.snapshot()
    assert snap["elders"][0]["health_state"] == "normal"
    assert snap["alerts"]["elder_li"]["state"] == "resolved"


def test_clear_on_reset_clears_ephemeral_state():
    s = _state()
    s.update_health_alert({"elder_id": "elder_li", "alert_id": "a1", "state": "escalated",
                           "level": "emergency", "message": "x"})
    s.update_task({"task_id": "t1", "kind": "patrol", "state": "running"})
    s.update_med({"task_id": "m1", "state": "reminding"})
    s.update_patrol_progress({"index": 2, "total": 8})
    s.update_patrol_report({"success": True})
    s.clear_on_reset()
    snap = s.snapshot()
    assert snap["alerts"] == {}
    assert snap["task"] is None and snap["med"] is None
    assert snap["patrol"]["progress"] is None and snap["patrol"]["report"] is None
    assert snap["elders"][0]["health_state"] == "normal"


def test_idle_med_message_clears_active_med():
    s = _state()
    s.update_med({"task_id": "m1", "state": "reminding"})
    assert s.snapshot()["med"]["task_id"] == "m1"
    s.update_med({"task_id": "", "state": "idle", "message": "reset"})
    assert s.snapshot()["med"] is None
