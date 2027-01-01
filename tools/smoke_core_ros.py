#!/usr/bin/env python3
"""Headless end-to-end smoke test of the nursing_care core stack (no Gazebo).

Launches ``ros2 launch nursing_care core_stack.launch.py`` on a free port and
drives the three demo acts only through the caregiver console HTTP API (the
same path the browser uses), then checks the aggregated /api/state.

Checks
  1. boot      : 2 elders online, band data arriving
  2. act1      : patrol task runs to completion (8/8 waypoints, success)
  3. act2      : medication reminder -> arrives -> timeout escalates -> ack confirms
  4. act3 mild : persistent mild anomaly -> pending_confirm -> ack -> recovery -> resolved
  5. act3 emer : emergency sample -> escalated immediately -> ack -> resolved
  6. reset     : /api/reset clears task + alerts

Usage:
    source nursing_care_ws/install/setup.bash
    /usr/bin/python3 tools/smoke_core_ros.py
Exit code 0 = all checks passed.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
import urllib.request

PORT = int(os.environ.get("SMOKE_PORT", "5057"))
BASE = f"http://127.0.0.1:{PORT}"
LOG_PATH = os.environ.get("SMOKE_LOG", "/tmp/nursing_smoke_core.log")


def get_state(timeout=3.0):
    with urllib.request.urlopen(BASE + "/api/state", timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def post(path, body=None, timeout=3.0):
    data = json.dumps(body or {}).encode("utf-8")
    req = urllib.request.Request(
        BASE + path, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def elder(state, elder_id):
    for e in state.get("elders", []):
        if e.get("id") == elder_id:
            return e
    return {}


def wait_for(pred, timeout, step=0.3):
    end = time.time() + timeout
    last = None
    while time.time() < end:
        try:
            last = get_state()
            if pred(last):
                return True, last
        except Exception:  # noqa: BLE001 - server may not be listening yet
            pass
        time.sleep(step)
    return False, last


def check(checks, name, ok, detail=""):
    checks[name] = bool(ok)
    print(f"  [{'PASS' if ok else 'FAIL'}] {name} {detail}")
    return ok


def main() -> int:
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    log = open(LOG_PATH, "w", encoding="utf-8")
    cmd = [
        "ros2", "launch", "nursing_care", "core_stack.launch.py",
        f"http_port:={PORT}", "ack_timeout_s:=3.0",
    ]
    print("launching:", " ".join(cmd))
    proc = subprocess.Popen(
        cmd, stdout=log, stderr=subprocess.STDOUT, env=env, start_new_session=True
    )
    checks: dict = {}
    try:
        # 1. boot
        ok, st = wait_for(
            lambda s: len(s.get("elders", [])) == 2
            and all(e.get("online") and e.get("heart_rate") is not None for e in s["elders"]),
            timeout=40,
        )
        check(checks, "boot_elders_online", ok)

        # 2. act 1: patrol
        post("/api/task", {"action": "start_patrol"})
        ok, st = wait_for(
            lambda s: (s.get("patrol", {}).get("report") or {}).get("success") is True, 25
        )
        rep = (st or {}).get("patrol", {}).get("report") or {}
        check(
            checks, "act1_patrol_complete", ok and len(rep.get("visited", [])) == 8,
            f"visited={len(rep.get('visited', []))}/8",
        )

        # 3. act 2: medication reminder -> escalated -> confirmed
        # let the patrol task report "done" before triggering medication
        wait_for(lambda s: (s.get("task") or {}).get("state") == "done", 10)
        post("/api/med/trigger", {"elder_id": "elder_li", "med_name": "降压药", "slot_color": "red"})
        ok_rem, st = wait_for(lambda s: (s.get("med") or {}).get("state") == "reminding", 15)
        check(checks, "act2_med_reminding", ok_rem, f"state={(st or {}).get('med', {}).get('state')}")
        ok_esc, st = wait_for(lambda s: (s.get("med") or {}).get("state") == "escalated", 10)
        check(checks, "act2_med_timeout_escalated", ok_esc, f"state={(st or {}).get('med', {}).get('state')}")
        post("/api/med/ack", {"elder_id": "elder_li"})
        ok_conf, st = wait_for(lambda s: (s.get("med") or {}).get("state") == "confirmed", 8)
        check(checks, "act2_med_confirmed", ok_conf)

        # 3b. double-dose guard: an immediate re-trigger after a confirmation
        #     must be rejected explicitly (med_cooldown event, no new reminder)
        post("/api/med/trigger", {"elder_id": "elder_li", "med_name": "降压药", "slot_color": "red"})
        ok_cd, st = wait_for(
            lambda s: any(e.get("kind") == "med_cooldown" for e in s.get("events", []))
            and (s.get("med") or {}).get("state") == "confirmed",
            6,
        )
        check(checks, "act2_med_cooldown_guard", ok_cd)

        # 4. act 3 mild: pending_confirm -> ack -> resolved
        post("/api/sim/band", {"elder_id": "elder_li", "mode": "mild"})
        ok_pending, st = wait_for(
            lambda s: elder(s, "elder_li").get("health_state") == "pending_confirm", 15
        )
        check(checks, "act3_mild_pending_confirm", ok_pending,
              f"state={elder((st or {}), 'elder_li').get('health_state')}")
        post("/api/health/ack", {"elder_id": "elder_li", "source": "elder"})
        ok_ack, st = wait_for(
            lambda s: elder(s, "elder_li").get("health_state") == "acknowledged", 8
        )
        check(checks, "act3_mild_acknowledged", ok_ack)
        post("/api/sim/band", {"elder_id": "elder_li", "mode": "normal"})
        ok_res, st = wait_for(
            lambda s: elder(s, "elder_li").get("health_state") == "normal", 15
        )
        check(checks, "act3_mild_resolved", ok_res)

        # 5. act 3 emergency: immediate escalate -> caregiver ack -> resolved
        post("/api/sim/band", {"elder_id": "elder_wang", "mode": "emergency"})
        ok_em, st = wait_for(
            lambda s: elder(s, "elder_wang").get("health_state") == "escalated"
            and (elder(s, "elder_wang").get("alert") or {}).get("level") == "emergency",
            8,
        )
        check(checks, "act3_emergency_escalated", ok_em)
        post("/api/health/ack", {"elder_id": "elder_wang", "source": "caregiver"})
        ok_em_ack, st = wait_for(
            lambda s: elder(s, "elder_wang").get("health_state") == "acknowledged", 8
        )
        check(checks, "act3_emergency_acknowledged", ok_em_ack)
        post("/api/sim/band", {"elder_id": "elder_wang", "mode": "normal"})
        ok_em_res, st = wait_for(
            lambda s: elder(s, "elder_wang").get("health_state") == "normal", 15
        )
        check(checks, "act3_emergency_resolved", ok_em_res)

        # 6. reset
        post("/api/reset", {})
        ok_reset, st = wait_for(
            lambda s: s.get("task") is None and not s.get("alerts") and s.get("med") is None, 8
        )
        check(checks, "reset_clears_state", ok_reset)
    finally:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGINT)
            proc.wait(timeout=8)
        except Exception:  # noqa: BLE001
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:  # noqa: BLE001
                pass
        log.close()

    passed = all(checks.values()) and len(checks) >= 10
    print(f"\nSMOKE RESULT: {'ALL PASSED' if passed else 'FAILED'} ({sum(checks.values())}/{len(checks)})")
    if not passed:
        print(f"--- tail {LOG_PATH} ---")
        try:
            print("".join(open(LOG_PATH, encoding="utf-8").readlines()[-40:]))
        except OSError:
            pass
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
