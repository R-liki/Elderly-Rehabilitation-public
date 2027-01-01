"""Extended tests for the optimised core models.

Covers the behaviour added in this optimisation round:
  * health: per-elder overrides, device alerts (offline / low battery),
    caregiver-only ack for device + emergency alerts, alert history;
  * medication: double-dose cooldown, fail(), adherence stats;
  * patrol: skip support, outcome classification, per-waypoint stats;
  * scheduler: cancel by id;
  * storage: patrol reports, alert history, vitals queries + pruning;
  * vision: slot verification helper and confidence;
  * config: elder overrides + waypoint numeric validation.
"""
import pytest

import json
import subprocess
import sys
from pathlib import Path

from nursing_care.core.config import Elder, load_elders, load_waypoints
from nursing_care.core.dashboard_state import DashboardState
from nursing_care.core.health import (
    KIND_DEVICE,
    BandSample,
    HealthConfig,
    HealthMonitor,
)
from nursing_care.core.medication import MedicationFlow
from nursing_care.core.patrol import PatrolTracker
from nursing_care.core.scheduler import Task, TaskScheduler
from nursing_care.core.storage import Storage
from nursing_care.core.vision import (
    majority_color_with_confidence,
    verify_medbox_observation,
)

ELDERS = [{"id": "elder_li", "name": "李爷爷", "device_id": "BAND-LI-001"}]
DEV = "BAND-LI-001"


# --------------------------------------------------------------------- health
def _monitor(elders=None, **cfg):
    base = dict(
        consecutive_samples=3,
        min_duration_s=5.0,
        confirm_timeout_s=15.0,
        recovery_samples=3,
    )
    base.update(cfg)
    return HealthMonitor(elders or ELDERS, HealthConfig(**base))


def _sample(hr=72.0, spo2=97.0, ts=0.0, online=True, battery=86.0, dev=DEV):
    return BandSample(dev, hr, spo2, battery, online, ts)


def test_per_elder_health_overrides_are_applied():
    elders = [
        {
            "id": "elder_li",
            "name": "李爷爷",
            "device_id": DEV,
            "health_overrides": {"hr_high": 115.0, "hr_low": 48.0},
        }
    ]
    mon = _monitor(elders)
    # 114 bpm is above the global 110 threshold but inside the personal 115
    # threshold, so the persistent abnormal streak must NOT raise an alert
    for i in range(0, 8):
        assert mon.on_sample(_sample(hr=114, ts=float(i)), now=float(i)) == []
    # the same reading on the global config does raise a warning
    default_mon = _monitor()
    events = []
    for i in range(0, 6):
        events += default_mon.on_sample(_sample(hr=114, ts=float(i)), now=float(i))
    assert [e.kind for e in events] == ["alert_created"]


def test_unknown_health_override_field_is_rejected():
    with pytest.raises(ValueError):
        _monitor(
            [
                {
                    "id": "elder_li",
                    "name": "李爷爷",
                    "device_id": DEV,
                    "health_overrides": {"not_a_field": 1},
                }
            ]
        )


def test_low_battery_is_reported_once_with_hysteresis():
    mon = _monitor()
    ev = mon.on_sample(_sample(battery=15.0, ts=0.0), now=0.0)
    assert [e.kind for e in ev] == ["device_low_battery"]
    # still low -> throttled
    assert mon.on_sample(_sample(battery=14.0, ts=1.0), now=1.0) == []
    # inside the +5 % hysteresis band (20..25) -> not re-armed yet
    assert mon.on_sample(_sample(battery=22.0, ts=2.0), now=2.0) == []
    assert mon.on_sample(_sample(battery=15.0, ts=3.0), now=3.0) == []
    # above 25 % -> re-armed, so a later dip is reported again
    assert mon.on_sample(_sample(battery=30.0, ts=4.0), now=4.0) == []
    ev = mon.on_sample(_sample(battery=12.0, ts=5.0), now=5.0)
    assert [e.kind for e in ev] == ["device_low_battery"]


def test_offline_band_raises_device_alert_after_threshold():
    mon = _monitor(offline_escalate_s=30.0)
    mon.on_sample(_sample(ts=0.0, online=False), now=0.0)
    assert mon.tick(29.0) == []
    ev = mon.tick(30.0)
    assert len(ev) == 1
    assert ev[0].kind == "alert_escalated"
    assert ev[0].alert.kind == KIND_DEVICE
    assert mon.snapshot()["elder_li"]["state"] == "escalated"


def test_device_alert_requires_caregiver_ack():
    mon = _monitor(offline_escalate_s=10.0)
    mon.on_sample(_sample(ts=0.0, online=False), now=0.0)
    mon.tick(10.0)
    # elder "I'm fine" cannot close a monitoring-loss alert
    assert mon.acknowledge("elder_li", source="elder", now=11.0) == []
    ev = mon.acknowledge("elder_li", source="caregiver", now=12.0)
    assert len(ev) == 1 and ev[0].alert.state == "acknowledged"


def test_alert_history_records_every_alert():
    mon = _monitor()
    mon.on_sample(_sample(hr=136, spo2=88, ts=1.0), now=1.0)
    history = mon.alert_history()
    assert len(history) == 1
    assert history[0].elder_id == "elder_li"
    assert mon.alert_history("other") == []
    assert mon.snapshot()["_alert_history"][0]["elder_id"] == "elder_li"


# ------------------------------------------------------------------ medication
def test_medication_cooldown_blocks_double_dose():
    flow = MedicationFlow(ack_timeout_s=15.0, cooldown_s=300.0)
    flow.start("t1", "elder_li", "李爷爷", "降压药", "red", now=0.0)
    flow.on_arrived("t1", now=1.0)
    flow.acknowledge("elder_li", now=2.0, source="caregiver")
    # a finished task no longer blocks the active slot, but the cooldown does
    assert flow.cooldown_remaining("elder_li", now=100.0) == pytest.approx(202.0)
    with pytest.raises(RuntimeError):
        flow.start("t2", "elder_li", "李爷爷", "降压药", "red", now=100.0)
    # another elder is not affected by elder_li's cooldown
    flow.start("t3", "elder_wang", "王奶奶", "钙片", "blue", now=100.0)


def test_medication_delivery_failure_marks_failed():
    flow = MedicationFlow(ack_timeout_s=15.0)
    flow.start("t1", "elder_li", "李爷爷", "降压药", "red", now=0.0)
    task = flow.fail("t1", "送药任务未完成（failed），请人工处理", now=5.0)
    assert task is not None and task.state == "failed"
    assert flow.has_unfinished() is False
    # a late ack must not turn a failed delivery into a confirmation
    assert flow.acknowledge("elder_li", now=6.0) is None


def test_medication_adherence_stats():
    flow = MedicationFlow(ack_timeout_s=10.0)
    flow.start("t1", "elder_li", "李爷爷", "降压药", "red", now=0.0)
    flow.on_arrived("t1", now=1.0)
    flow.acknowledge("elder_li", now=2.0)
    flow.start("t2", "elder_wang", "王奶奶", "钙片", "blue", now=10.0)
    flow.on_arrived("t2", now=11.0)
    flow.tick(100.0)  # t2 escalates
    stats = flow.adherence_stats()
    assert stats["confirmed"] == 1
    assert stats["escalated"] == 1
    assert stats["adherence_rate"] == pytest.approx(0.5)
    assert flow.adherence_stats("elder_li")["adherence_rate"] == pytest.approx(1.0)


# ---------------------------------------------------------------------- patrol
ROUTE = ["nw_bed", "ne_rehab", "se_desk"]


def test_patrol_completed_cleanly():
    tr = PatrolTracker("p1", ROUTE)
    tr.start(0.0)
    tr.arrive("nw_bed", 10.0)
    tr.arrive("ne_rehab", 20.0)
    tr.arrive("se_desk", 30.0)
    rep = tr.finish(31.0, success=True)
    assert rep["outcome"] == "completed"
    assert rep["skipped"] == []
    assert rep["duration_s"] == pytest.approx(31.0)
    assert rep["stats"]["nw_bed"]["success"] == 1


def test_patrol_with_skips_and_failure():
    tr = PatrolTracker("p2", ROUTE)
    tr.start(0.0)
    tr.arrive("nw_bed", 10.0)
    tr.skip("ne_rehab", 15.0)
    tr.arrive("se_desk", 30.0)
    rep = tr.finish(31.0, success=True)
    assert rep["outcome"] == "completed_with_skips"
    assert rep["skipped"] == ["ne_rehab"]
    assert rep["stats"]["ne_rehab"]["skip"] == 1

    tr2 = PatrolTracker("p3", ROUTE)
    tr2.start(0.0)
    tr2.mark_failed("ne_rehab")
    rep2 = tr2.finish(5.0, success=False)
    assert rep2["outcome"] == "failed"
    assert rep2["failed"] == ["ne_rehab"]
    assert rep2["stats"]["ne_rehab"]["fail"] == 1


# ------------------------------------------------------------------- scheduler
def test_scheduler_cancel_by_id_removes_queued_task():
    sched = TaskScheduler()
    sched.submit(Task("patrol1", "patrol", 3))
    sched.submit(Task("med1", "med_remind", 1))
    assert sched.current.task_id == "med1"
    # the preempted patrol is suspended (not queued) behind the med reminder
    assert [t.task_id for t in sched.suspended] == ["patrol1"]
    assert sched.queue == []
    events = sched.cancel("patrol1")
    assert events == ["cancelled:patrol1"]
    assert sched.suspended == []
    assert sched.current.task_id == "med1"
    assert sched.cancel("missing") == []


def test_scheduler_cancel_by_id_cancels_running_task():
    sched = TaskScheduler()
    sched.submit(Task("patrol1", "patrol", 3))
    sched.submit(Task("med1", "med_remind", 1))
    events = sched.cancel("med1")
    assert events == ["cancelled:med1", "resume:patrol1"]
    assert sched.current.task_id == "patrol1"


# --------------------------------------------------------------------- storage
def test_storage_patrol_reports_and_alert_history(tmp_path):
    db = Storage(tmp_path / "t.db")
    try:
        db.record_patrol_report(
            {
                "patrol_id": "p1",
                "outcome": "completed_with_skips",
                "visited": ["nw_bed", "se_desk"],
                "skipped": ["ne_rehab"],
                "total": 3,
                "duration_s": 31.0,
                "finished_at": 100.0,
            }
        )
        reports = db.recent_patrol_reports()
        assert reports[0]["outcome"] == "completed_with_skips"
        assert reports[0]["visited"] == 2 and reports[0]["skipped"] == 1
        assert db.count("patrol_reports") == 1

        db.record_event(
            {
                "timestamp": 1.0,
                "kind": "alert_created",
                "elder_id": "elder_li",
                "message": "warning",
            }
        )
        db.record_event(
            {
                "timestamp": 2.0,
                "kind": "device_offline",
                "elder_id": "elder_li",
                "message": "band offline",
            }
        )
        history = db.alert_history("elder_li")
        assert len(history) == 1
        assert history[0]["kind"] == "alert_created"
        assert len(db.alert_history()) == 1
    finally:
        db.close()


def test_storage_vitals_queries_and_prune(tmp_path):
    db = Storage(tmp_path / "t.db")
    try:
        for i in range(5):
            db.record_vital(
                {
                    "ts": float(i),
                    "elder_id": "elder_li",
                    "device_id": DEV,
                    "heart_rate": 70.0 + i,
                    "spo2": 97.0,
                    "battery": 80.0,
                    "online": True,
                }
            )
        recent = db.vitals_since("elder_li", 3.0)
        assert [r["heart_rate"] for r in recent] == [74.0, 73.0]
        removed = db.prune_vitals(2.0)
        assert removed == 2
        assert db.count("vitals") == 3
    finally:
        db.close()


# ---------------------------------------------------------------------- vision
def test_medbox_verification_reports_match():
    ok = verify_medbox_observation(["red", "blue", "green", "yellow"], 0)
    assert ok["match"] is True and ok["observed_color"] == "red"
    bad = verify_medbox_observation(["blue", "red", "green", "yellow"], 0)
    assert bad["match"] is False
    out_of_range = verify_medbox_observation([], 2)
    assert out_of_range["match"] is False and out_of_range["observed_color"] == "unknown"


def test_majority_color_with_confidence():
    # OpenCV HSV: H 0-179, S/V 0-255
    pixels = [(0.0, 200.0, 200.0), (2.0, 200.0, 200.0), (110.0, 200.0, 200.0)]
    color, conf = majority_color_with_confidence(pixels)
    assert color == "red" and conf == pytest.approx(2 / 3)
    assert majority_color_with_confidence([]) == ("unknown", 0.0)


# ------------------------------------------------------------- dashboard state
def test_dashboard_state_tracks_alert_history_and_adherence():
    state = DashboardState(
        [{"id": "elder_li", "name": "李爷爷", "device_id": DEV}]
    )
    state.update_health_alert(
        {
            "elder_id": "elder_li",
            "alert_id": "a1",
            "level": "warning",
            "state": "pending_confirm",
            "kind": "vitals",
            "message": "x",
            "ts": 1.0,
        }
    )
    state.update_health_alert(
        {
            "elder_id": "elder_li",
            "alert_id": "a1",
            "level": "warning",
            "state": "resolved",
            "kind": "vitals",
            "message": "ok",
            "ts": 2.0,
        }
    )
    # one medication task confirmed, one escalated -> 50 % adherence
    state.update_med({"task_id": "m1", "state": "reminding", "elder_id": "elder_li"})
    state.update_med({"task_id": "m1", "state": "confirmed", "elder_id": "elder_li"})
    state.update_med({"task_id": "m2", "state": "reminding", "elder_id": "elder_wang"})
    state.update_med({"task_id": "m2", "state": "escalated", "elder_id": "elder_wang"})
    snap = state.snapshot()
    assert [a["state"] for a in snap["alert_history"]] == ["resolved", "pending_confirm"]
    assert snap["med_adherence"]["confirmed"] == 1
    assert snap["med_adherence"]["escalated"] == 1
    assert snap["med_adherence"]["adherence_rate"] == pytest.approx(0.5)
    state.clear_on_reset()
    assert state.snapshot()["alert_history"] == []


def test_dashboard_state_merges_vision_payloads():
    state = DashboardState(
        [{"id": "elder_li", "name": "李爷爷", "device_id": DEV}]
    )
    state.update_vision({"face_count": 1, "ts": 1.0})
    state.update_vision({"medbox": {"slots": []}, "ts": 2.0})
    vision = state.snapshot()["vision"]
    assert vision["face_count"] == 1
    assert vision["medbox"] == {"slots": []}


# ----------------------------------------------------------------- dry run sim
def test_dry_run_report_covers_new_act():
    pkg_root = Path(__file__).resolve().parents[1]
    out = subprocess.run(
        [
            sys.executable,
            "-m",
            "nursing_care.sim.dry_run_demo",
            "--config-dir",
            str(pkg_root / "config"),
        ],
        cwd=str(pkg_root),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert out.returncode == 0, out.stderr + out.stdout
    report = json.loads(out.stdout)
    assert report["passed"] is True
    assert all(a["passed"] for a in report["acts"].values())


# ---------------------------------------------------------------------- config
def test_elder_rejects_empty_device_id():
    with pytest.raises(ValueError):
        Elder.from_dict({"id": "x", "device_id": ""})


def test_elder_health_overrides_round_trip():
    elder = Elder.from_dict(
        {
            "id": "x",
            "name": "X",
            "device_id": "D",
            "health_overrides": {"hr_high": 115.0},
        }
    )
    assert elder.to_dict()["health_overrides"] == {"hr_high": 115.0}


def test_load_waypoints_rejects_non_numeric(tmp_path):
    path = tmp_path / "wp.yaml"
    path.write_text(
        "waypoints:\n  bad:\n    x: abc\n    y: 1.0\n    yaw: 0.0\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        load_waypoints(path)


def test_shipped_configs_load():
    elders = load_elders("config/elders.yaml")
    assert {e.id for e in elders} == {"elder_li", "elder_wang"}
    overrides = {e.id: e.health_overrides for e in elders}
    assert overrides["elder_li"]["hr_high"] == 115.0
