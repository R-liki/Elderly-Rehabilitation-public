from nursing_care.core.scheduler import (
    AlertPauseSet,
    Task,
    TaskScheduler,
    priority_for,
)


def mk(tid, kind):
    return Task(tid, kind, priority_for(kind), {})


def test_start_and_queue_same_priority_fifo():
    s = TaskScheduler()
    assert s.submit(mk("p1", "patrol")) == ["start:p1"]
    assert s.submit(mk("p2", "patrol")) == ["queue:p2"]
    assert s.submit(mk("p3", "patrol")) == ["queue:p3"]
    assert s.complete("p1") == ["done:p1", "start:p2"]
    assert s.complete("p2") == ["done:p2", "start:p3"]


def test_queued_tasks_picked_by_priority():
    s = TaskScheduler()
    s.pause_for_alert()  # nothing running, hold the queue
    assert s.submit(mk("p2", "patrol")) == ["queue:p2"]
    assert s.submit(mk("m1", "med_remind")) == ["queue:m1"]
    assert s.resume_after_alert() == ["start:m1"]
    assert s.complete("m1") == ["done:m1", "start:p2"]


def test_higher_priority_preempts_and_resumes():
    s = TaskScheduler()
    assert s.submit(mk("p1", "patrol")) == ["start:p1"]
    assert s.submit(mk("m1", "med_remind")) == ["preempt:p1", "start:m1"]
    assert s.current.task_id == "m1"
    assert [t.task_id for t in s.suspended] == ["p1"]
    assert s.complete("m1") == ["done:m1", "resume:p1"]
    assert s.current.task_id == "p1"


def test_pause_for_alert_blocks_queue_until_resume():
    s = TaskScheduler()
    s.submit(mk("p1", "patrol"))
    assert s.pause_for_alert() == ["paused:p1"]
    assert s.current is None
    assert s.submit(mk("m1", "med_remind")) == ["queue:m1"]
    assert s.submit(mk("p2", "patrol")) == ["queue:p2"]
    # resume picks the best candidate overall: med_remind m1 (queued during
    # the hold) must run before the suspended lower-priority patrol p1
    assert s.resume_after_alert() == ["start:m1"]
    assert s.current.task_id == "m1"
    assert s.complete("m1") == ["done:m1", "resume:p1"]
    assert s.current.task_id == "p1"
    assert s.complete("p1") == ["done:p1", "start:p2"]


def test_pause_when_idle_blocks_new_tasks():
    s = TaskScheduler()
    assert s.pause_for_alert() == []
    assert s.submit(mk("p1", "patrol")) == ["queue:p1"]
    assert s.current is None
    assert s.resume_after_alert() == ["start:p1"]


def test_cancel_current_starts_next():
    s = TaskScheduler()
    s.submit(mk("p1", "patrol"))
    s.submit(mk("p2", "patrol"))
    assert s.cancel_current() == ["cancelled:p1", "start:p2"]
    assert s.current.task_id == "p2"


def test_duplicate_task_id_ignored():
    s = TaskScheduler()
    assert s.submit(mk("p1", "patrol")) == ["start:p1"]
    assert s.submit(mk("p1", "patrol")) == []
    assert s.current.task_id == "p1"


def test_complete_wrong_task_id_ignored():
    s = TaskScheduler()
    s.submit(mk("p1", "patrol"))
    assert s.complete("other") == []
    assert s.current.task_id == "p1"


def test_return_home_priority_between_med_and_patrol():
    assert priority_for("emergency") < priority_for("med_remind")
    assert priority_for("med_remind") < priority_for("return_home")
    assert priority_for("return_home") < priority_for("patrol")


def test_alert_pause_set_tracks_each_elder():
    holds = AlertPauseSet()
    assert holds.update("elder_li", "pending_confirm") == "pause"
    # second elder in alert while already paused -> no second pause
    assert holds.update("elder_wang", "escalated") is None
    # acking one elder must NOT resume while the other is still in alert
    assert holds.update("elder_li", "acknowledged") is None
    assert holds.active_elders() == {"elder_wang"}
    assert holds.update("elder_wang", "resolved") == "resume"
    assert holds.active_elders() == set()
