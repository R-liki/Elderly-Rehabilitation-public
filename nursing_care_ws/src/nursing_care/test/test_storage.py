from nursing_care.core.storage import Storage


def test_storage_roundtrip(tmp_path):
    db = tmp_path / "nursing.db"
    st = Storage(db)
    st.upsert_elders([
        {"id": "elder_li", "name": "李爷爷", "room": "卧室", "device_id": "BAND-LI-001"},
        {"id": "elder_wang", "name": "王奶奶", "room": "娱乐区", "device_id": "BAND-WANG-001"},
    ])
    st.record_vital({
        "ts": 1.0, "elder_id": "elder_li", "device_id": "BAND-LI-001",
        "heart_rate": 72.0, "spo2": 97.0, "battery": 86.0, "online": True,
    })
    st.record_event({
        "timestamp": 2.0, "kind": "alert_created", "elder_id": "elder_li",
        "message": "test", "alert": {"alert_id": "a1"},
    })
    st.record_patrol({
        "timestamp": 3.0, "patrol_id": "p1", "waypoint": "home",
        "index": 1, "total": 8, "state": "arrived",
    })
    st.record_med({
        "created_at": 4.0, "updated_at": 4.0, "task_id": "med_1",
        "elder_id": "elder_li", "med_name": "降压药", "state": "scheduled",
        "message": "ok",
    })
    assert st.count("elders") == 2
    assert st.count("vitals") == 1
    assert st.count("events") == 1
    assert st.count("patrol_logs") == 1
    assert st.count("med_logs") == 1
    assert st.recent_events(5)[0]["kind"] == "alert_created"
    assert st.recent_patrol(5)[0]["waypoint"] == "home"
    try:
        st.count("nope")
        assert False, "should have raised"
    except ValueError:
        pass
    st.close()
