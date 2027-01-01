import pytest

from nursing_care.core.health import (
    BandSample,
    HealthConfig,
    HealthMonitor,
)

ELDERS = [{"id": "elder_li", "name": "李爷爷", "device_id": "BAND-LI-001"}]
DEV = "BAND-LI-001"


@pytest.fixture
def monitor():
    cfg = HealthConfig(
        consecutive_samples=3,
        min_duration_s=5.0,
        confirm_timeout_s=15.0,
        recovery_samples=3,
    )
    return HealthMonitor(ELDERS, cfg)


def s(hr=72.0, spo2=97.0, ts=0.0, online=True, dev=DEV):
    return BandSample(dev, hr, spo2, 86.0, online, ts)


def test_normal_samples_produce_no_events(monitor):
    for i in range(10):
        assert monitor.on_sample(s(ts=float(i)), now=float(i)) == []


def test_single_mild_spike_is_filtered(monitor):
    assert monitor.on_sample(s(hr=116, spo2=92, ts=0.0), now=0.0) == []
    for i in range(1, 10):
        assert monitor.on_sample(s(ts=float(i)), now=float(i)) == []
    snap = monitor.snapshot()["elder_li"]
    assert snap["state"] == "normal"
    assert snap["alert"] is None


def test_persistent_mild_raises_warning_after_min_duration(monitor):
    for i in range(0, 5):  # 0..4: streak 5 but duration 4 < 5
        ev = monitor.on_sample(s(hr=116, spo2=92, ts=float(i)), now=float(i))
        assert ev == [], f"unexpected event at t={i}"
    ev = monitor.on_sample(s(hr=116, spo2=92, ts=5.0), now=5.0)
    assert len(ev) == 1
    assert ev[0].kind == "alert_created"
    assert ev[0].alert.level == "warning"
    assert ev[0].alert.state == "pending_confirm"


def test_confirm_timeout_escalates_once(monitor):
    for i in range(0, 6):
        monitor.on_sample(s(hr=116, spo2=92, ts=float(i)), now=float(i))
    assert monitor.tick(5.0 + 14.9) == []
    ev = monitor.tick(5.0 + 15.0)
    assert len(ev) == 1
    assert ev[0].kind == "alert_escalated"
    assert ev[0].alert.state == "escalated"
    assert monitor.tick(100.0) == []


def test_ack_then_recovery_resolves(monitor):
    for i in range(0, 6):
        monitor.on_sample(s(hr=116, spo2=92, ts=float(i)), now=float(i))
    ack = monitor.acknowledge("elder_li", source="elder", now=6.0)
    assert len(ack) == 1 and ack[0].alert.state == "acknowledged"
    # abnormal samples after ack do not re-alert
    assert monitor.on_sample(s(hr=116, spo2=92, ts=7.0), now=7.0) == []
    for i in range(8, 10):
        assert monitor.on_sample(s(ts=float(i)), now=float(i)) == []
    ev = monitor.on_sample(s(ts=10.0), now=10.0)
    assert len(ev) == 1 and ev[0].kind == "alert_resolved"
    assert monitor.snapshot()["elder_li"]["state"] == "normal"


def test_emergency_escalates_immediately(monitor):
    ev = monitor.on_sample(s(hr=136, spo2=88, ts=1.0), now=1.0)
    assert len(ev) == 1
    assert ev[0].kind == "alert_escalated"
    assert ev[0].alert.level == "emergency"
    assert ev[0].alert.state == "escalated"
    assert monitor.snapshot()["elder_li"]["state"] == "escalated"


def test_emergency_upgrades_pending_warning(monitor):
    for i in range(0, 6):
        monitor.on_sample(s(hr=116, spo2=92, ts=float(i)), now=float(i))
    ev = monitor.on_sample(s(hr=140, spo2=88, ts=6.0), now=6.0)
    assert len(ev) == 1
    assert ev[0].kind == "alert_escalated"
    assert ev[0].alert.level == "emergency"


def test_invalid_data_is_discarded_and_throttled(monitor):
    ev = monitor.on_sample(s(hr=300, spo2=97, ts=0.0), now=0.0)
    assert len(ev) == 1 and ev[0].kind == "invalid_data"
    # frames 2..4 are discarded silently (anti-spam), frame 5 is reported again
    for i in range(1, 4):
        assert monitor.on_sample(s(hr=72, spo2=10, ts=float(i)), now=float(i)) == []
    ev = monitor.on_sample(s(hr=72, spo2=10, ts=4.0), now=4.0)
    assert len(ev) == 1 and ev[0].kind == "invalid_data"
    assert monitor.snapshot()["elder_li"]["state"] == "normal"


def test_offline_reported_once_then_online(monitor):
    ev1 = monitor.on_sample(s(ts=0.0, online=False), now=0.0)
    ev2 = monitor.on_sample(s(ts=1.0, online=False), now=1.0)
    ev3 = monitor.on_sample(s(ts=2.0, online=True), now=2.0)
    assert [e.kind for e in ev1] == ["device_offline"]
    assert ev2 == []
    assert [e.kind for e in ev3] == ["device_online"]


def test_ack_without_alert_returns_empty(monitor):
    assert monitor.acknowledge("elder_li", now=0.0) == []


def test_out_of_order_sample_ignored(monitor):
    monitor.on_sample(s(ts=10.0), now=10.0)
    assert monitor.on_sample(s(ts=9.0), now=9.0) == []


def test_reset_clears_state(monitor):
    monitor.on_sample(s(hr=136, spo2=88, ts=0.0), now=0.0)
    monitor.reset("elder_li")
    assert monitor.snapshot()["elder_li"]["state"] == "normal"
    assert monitor.snapshot()["elder_li"]["alert"] is None


def test_unknown_device_ignored(monitor):
    assert monitor.on_sample(s(dev="OTHER"), now=0.0) == []


def test_emergency_elder_ack_is_refused(monitor):
    monitor.on_sample(s(hr=136, spo2=88, ts=1.0), now=1.0)
    assert monitor.acknowledge("elder_li", source="elder", now=2.0) == []
    assert monitor.snapshot()["elder_li"]["state"] == "escalated"
    ev = monitor.acknowledge("elder_li", source="caregiver", now=2.5)
    assert len(ev) == 1 and ev[0].alert.state == "acknowledged"


def test_acknowledged_but_persistent_abnormal_escalates_again(monitor):
    for i in range(0, 6):
        monitor.on_sample(s(hr=116, spo2=92, ts=float(i)), now=float(i))
    monitor.acknowledge("elder_li", source="elder", now=6.0)
    # still abnormal, but inside the renotify window -> stays acknowledged
    assert monitor.on_sample(s(hr=116, spo2=92, ts=30.0), now=30.0) == []
    ev = monitor.on_sample(s(hr=116, spo2=92, ts=66.0), now=66.0)
    assert len(ev) == 1 and ev[0].kind == "alert_escalated"
    assert monitor.snapshot()["elder_li"]["state"] == "escalated"


def test_offline_gap_breaks_the_abnormal_streak(monitor):
    monitor.on_sample(s(hr=116, spo2=92, ts=0.0), now=0.0)
    monitor.on_sample(s(hr=116, spo2=92, ts=1.0), now=1.0)
    monitor.on_sample(s(ts=2.0, online=False), now=2.0)
    ev1 = monitor.on_sample(s(hr=116, spo2=92, ts=3.0), now=3.0)
    assert [e.kind for e in ev1] == ["device_online"]  # streak restarted, no alert
    assert monitor.on_sample(s(hr=116, spo2=92, ts=4.0), now=4.0) == []
    snap = monitor.snapshot()["elder_li"]
    assert snap["state"] == "normal" and snap["bad_streak"] == 2
