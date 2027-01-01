#!/usr/bin/env python3
"""Deterministic dry-run of the full three-act demo (no ROS / no Gazebo).

Run:
    python3 -m nursing_care.sim.dry_run_demo --config-dir ../config

It exercises the pure-Python core state machines with a virtual clock and
prints a JSON report (exit code 0 = all assertions passed).  This is the
"smoke test" used in CI and for the metrics table in docs/metrics.md.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

from nursing_care.core.config import load_elders, load_health_config, load_waypoints
from nursing_care.core.health import BandSample, HealthMonitor
from nursing_care.core.medication import MedicationFlow
from nursing_care.core.patrol import PatrolTracker
from nursing_care.core.scheduler import Task, TaskScheduler, priority_for


def _sample(device_id: str, hr: float, spo2: float, ts: float, online: bool = True):
    return BandSample(
        device_id=device_id,
        heart_rate=hr,
        spo2=spo2,
        battery=86.0,
        online=online,
        timestamp=ts,
    )


def act_patrol(waypoints_data: dict) -> dict:
    route = list(waypoints_data["patrol_route"])
    tracker = PatrolTracker("patrol_dry_run", route)
    tracker.start(0.0)
    progress = []
    for i, wp in enumerate(route):
        progress.append(tracker.arrive(wp, 5.0 * (i + 1)).to_dict())
    report = tracker.finish(5.0 * len(route) + 2.0, success=True)

    # skip-on-failure path: a round where one waypoint could not be reached
    # is reported as completed_with_skips with per-waypoint stats
    skip_tracker = PatrolTracker("patrol_skip_dry_run", route)
    skip_tracker.start(0.0)
    for i, wp in enumerate(route):
        if i == 2:
            skip_tracker.skip(wp, 5.0 * (i + 1))
        else:
            skip_tracker.arrive(wp, 5.0 * (i + 1))
    skip_report = skip_tracker.finish(5.0 * len(route) + 2.0, success=True)

    passed = (
        report["visited"] == route
        and len(waypoints_data["waypoints"]) == 8
        and len(route) == 8
        and report["duration_s"] == 42.0
        and report["outcome"] == "completed"
        and skip_report["outcome"] == "completed_with_skips"
        and skip_report["skipped"] == [route[2]]
        and skip_report["stats"][route[2]]["skip"] == 1
    )
    return {
        "passed": passed,
        "visited": len(report["visited"]),
        "total": len(route),
        "duration_s": report["duration_s"],
        "progress_events": len(progress),
    }


def act_medication(elders: list) -> dict:
    elder = elders[0]
    checks = {}

    # path A: arrive -> timeout -> escalated -> late confirm
    flow = MedicationFlow(ack_timeout_s=15.0)
    flow.start("med_demo_a", elder.id, elder.name, "降压药", "red", 0.0)
    flow.on_arrived("med_demo_a", 3.0)
    escalated = flow.tick(3.0 + 15.0)
    escalated_state = escalated.state if escalated is not None else None
    confirm_late = flow.acknowledge(elder.id, 20.0)
    checks["timeout_escalation"] = escalated_state == "escalated"
    checks["late_confirm"] = (
        confirm_late is not None and confirm_late.state == "confirmed"
    )

    # path B: arrive -> confirmed in time
    flow2 = MedicationFlow(ack_timeout_s=15.0)
    flow2.start("med_demo_b", elder.id, elder.name, "降压药", "red", 100.0)
    flow2.on_arrived("med_demo_b", 103.0)
    confirmed = flow2.acknowledge(elder.id, 105.0)
    checks["in_time_confirm"] = (
        confirmed is not None
        and confirmed.state == "confirmed"
        and flow2.tick(120.0) is None
    )

    # path C: double-dose guard — a second trigger right after a confirmation
    # must be rejected inside the cooldown window
    flow3 = MedicationFlow(ack_timeout_s=15.0, cooldown_s=300.0)
    flow3.start("med_demo_c", elder.id, elder.name, "降压药", "red", 200.0)
    flow3.on_arrived("med_demo_c", 203.0)
    flow3.acknowledge(elder.id, 205.0)
    blocked = False
    try:
        flow3.start("med_demo_d", elder.id, elder.name, "降压药", "red", 210.0)
    except RuntimeError:
        blocked = True
    checks["double_dose_blocked"] = blocked and flow3.cooldown_remaining(elder.id, 210.0) > 0

    # path D: robot could not deliver -> failed (never silently confirmed)
    flow4 = MedicationFlow(ack_timeout_s=15.0)
    flow4.start("med_demo_e", elder.id, elder.name, "降压药", "red", 300.0)
    failed = flow4.fail("med_demo_e", "送药任务未完成，请人工处理", 305.0)
    checks["delivery_failure"] = (
        failed is not None
        and failed.state == "failed"
        and flow4.acknowledge(elder.id, 310.0) is None
    )

    # the late confirm counts as confirmed (one dose, one decision) — the
    # adherence summary must not double count the earlier escalation
    stats = flow.adherence_stats()
    checks["adherence_stats"] = stats["confirmed"] == 1 and stats["total"] == 1
    return {"passed": all(checks.values()), "checks": checks}


def act_health(elders: list, cfg) -> dict:
    by_id = {e.id: e for e in elders}
    elder = elders[0]
    dev = elder.device_id

    # 1) mild anomaly -> pending_confirm -> ack -> recovery -> resolved
    m = HealthMonitor([e.to_dict() for e in elders], cfg)
    events = []
    events += m.on_sample(_sample(dev, 72, 97, 0.0), now=0.0)
    for i in range(1, 7):  # 6 mild samples, 1 s apart
        events += m.on_sample(_sample(dev, 116, 92, float(i)), now=float(i))
    pending = [e for e in events if e.kind == "alert_created"]
    checks = {}
    # 0) a single mild reading must be filtered out by the noise reducer
    m0 = HealthMonitor([e.to_dict() for e in elders], cfg)
    ev0 = m0.on_sample(_sample(dev, 116, 92, 0.0), now=0.0)
    for i in range(1, 6):
        ev0 += m0.on_sample(_sample(dev, 72, 97, float(i)), now=float(i))
    checks["noisy_single_sample_ignored"] = (
        not any(e.kind.startswith("alert_") for e in ev0)
        and m0.snapshot()[elder.id]["state"] == "normal"
    )
    first_alert = pending[0].alert if pending else None
    checks["pending_after_persist"] = bool(pending) and first_alert.state == "pending_confirm"
    events2 = m.acknowledge(elder.id, source="elder", now=8.0)
    checks["ack"] = bool(events2) and events2[0].alert.state == "acknowledged"
    events3 = []
    for i in range(9, 12):
        events3 += m.on_sample(_sample(dev, 70, 97, float(i)), now=float(i))
    checks["resolved_after_recovery"] = any(e.kind == "alert_resolved" for e in events3)

    # 2) escalation when nobody confirms within 15 s
    m2 = HealthMonitor([e.to_dict() for e in elders], cfg)
    for i in range(0, 6):
        m2.on_sample(_sample(dev, 116, 92, float(i)), now=float(i))
    tick_events = m2.tick(5.0 + 15.0)
    checks["timeout_escalates"] = any(
        e.kind == "alert_escalated" and e.alert.state == "escalated" for e in tick_events
    )

    # 3) emergency threshold escalates on the first valid sample
    m3 = HealthMonitor([e.to_dict() for e in elders], cfg)
    em_events = m3.on_sample(_sample(dev, 136, 88, 0.0), now=0.0)
    checks["emergency_immediate"] = any(
        e.kind == "alert_escalated" and e.alert.level == "emergency" for e in em_events
    )

    # 4) invalid data is discarded, offline is reported once
    m4 = HealthMonitor([e.to_dict() for e in elders], cfg)
    inv = m4.on_sample(_sample(dev, 300, 20, 0.0), now=0.0)
    off1 = m4.on_sample(_sample(dev, 72, 97, 1.0, online=False), now=1.0)
    off2 = m4.on_sample(_sample(dev, 72, 97, 2.0, online=False), now=2.0)
    checks["invalid_discarded"] = len(inv) == 1 and inv[0].kind == "invalid_data"
    checks["offline_once"] = len(off1) == 1 and off1[0].kind == "device_offline" and off2 == []

    # 5) monitoring loss: a band offline for offline_escalate_s becomes a
    #    device alert that only a caregiver can acknowledge
    m5 = HealthMonitor([e.to_dict() for e in elders], cfg)
    m5.on_sample(_sample(dev, 72, 97, 0.0, online=False), now=0.0)
    dev_events = m5.tick(cfg.offline_escalate_s + 1.0)
    checks["offline_device_alert"] = (
        any(e.alert is not None and e.alert.kind == "device" for e in dev_events)
        and m5.acknowledge(elder.id, source="elder", now=cfg.offline_escalate_s + 2.0) == []
        and bool(m5.acknowledge(elder.id, source="caregiver", now=cfg.offline_escalate_s + 3.0))
    )

    return {"passed": all(checks.values()), "checks": checks, "elder": by_id[elder.id].name}


def act_scheduler() -> dict:
    s = TaskScheduler()
    patrol = Task("patrol_1", "patrol", priority_for("patrol"), {"route": ["a", "b"]})
    med = Task("med_1", "med_remind", priority_for("med_remind"), {"elder_id": "elder_li"})
    e1 = s.submit(patrol)
    e2 = s.submit(med)
    e3 = s.complete("med_1")
    paused = s.pause_for_alert()
    pause_ok = paused == ["paused:patrol_1"] and s.current is None
    resumed = s.resume_after_alert()
    checks = {
        "start_patrol": e1 == ["start:patrol_1"],
        "preempt_by_med": e2 == ["preempt:patrol_1", "start:med_1"],
        "resume_patrol": e3 == ["done:med_1", "resume:patrol_1"],
        "pause_on_alert": pause_ok,
        "resume_after_alert": resumed == ["resume:patrol_1"]
        and s.current is not None
        and s.current.task_id == "patrol_1",
    }
    return {"passed": all(checks.values()), "checks": checks}


def main(argv=None) -> int:
    here = Path(__file__).resolve()
    # parents: [0]=sim, [1]=nursing_care package, [2]=package root (has config/)
    default_cfg = here.parents[2] / "config"
    parser = argparse.ArgumentParser(description="dry-run demo of the nursing-care core")
    parser.add_argument("--config-dir", default=str(default_cfg))
    parser.add_argument("--out", default="", help="optional JSON report path")
    args = parser.parse_args(argv)

    cfg_dir = Path(args.config_dir)
    elders = load_elders(cfg_dir / "elders.yaml")
    cfg = load_health_config(cfg_dir / "health_rules.yaml")
    wps = load_waypoints(cfg_dir / "waypoints.yaml")

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "acts": {
            "act1_patrol": act_patrol(wps),
            "act2_medication": act_medication(elders),
            "act3_health": act_health(elders, cfg),
            "task_priority": act_scheduler(),
        },
    }
    report["passed"] = all(a["passed"] for a in report["acts"].values())

    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
