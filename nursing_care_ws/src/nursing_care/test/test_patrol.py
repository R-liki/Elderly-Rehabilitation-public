from nursing_care.core.patrol import PatrolTracker


def test_patrol_tracker_zero_start_is_not_treated_as_missing():
    t = PatrolTracker("p1", ["a", "b"])
    t.start(0.0)
    p1 = t.arrive("a", 5.0)
    assert p1.index == 1 and p1.total == 2 and p1.visited == ["a"]
    p2 = t.arrive("b", 10.0)
    assert p2.index == 2 and p2.visited == ["a", "b"]
    rep = t.finish(12.0, success=True)
    assert rep["duration_s"] == 12.0
    assert rep["success"] is True
    assert rep["visited"] == ["a", "b"]
    assert rep["started_at"] == 0.0
    assert rep["finished_at"] == 12.0


def test_patrol_finish_without_start_has_none_duration():
    t = PatrolTracker("p2", ["a"])
    rep = t.finish(3.0)
    assert rep["duration_s"] is None
    assert rep["visited"] == []
