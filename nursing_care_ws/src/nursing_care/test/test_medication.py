import pytest

from nursing_care.core.medication import MedicationFlow


def test_full_flow_escalates_then_late_confirm():
    flow = MedicationFlow(ack_timeout_s=15.0)
    task = flow.start("med_1", "elder_li", "李爷爷", "降压药", "red", 0.0)
    assert task.state == "scheduled"
    assert flow.tick(10.0) is None  # not arrived yet
    assert flow.on_arrived("med_1", 3.0).state == "reminding"
    assert flow.tick(17.0) is None
    esc = flow.tick(18.0)
    assert esc is not None and esc.state == "escalated"
    done = flow.acknowledge("elder_li", 25.0)
    assert done.state == "confirmed"
    assert done.confirmed_by == "caregiver"


def test_confirm_in_time_never_escalates():
    flow = MedicationFlow(ack_timeout_s=15.0)
    flow.start("med_2", "elder_li", "李爷爷", "降压药", "red", 100.0)
    flow.on_arrived("med_2", 103.0)
    task = flow.acknowledge("elder_li", 104.0)
    assert task.state == "confirmed"
    assert flow.tick(200.0) is None


def test_ack_before_arrival_is_ignored():
    flow = MedicationFlow(ack_timeout_s=15.0)
    flow.start("med_3", "elder_li", "李爷爷", "降压药", "red", 0.0)
    assert flow.acknowledge("elder_li", 1.0) is None
    assert flow.active.state == "scheduled"


def test_ack_for_other_elder_is_ignored():
    flow = MedicationFlow(ack_timeout_s=15.0)
    flow.start("med_4", "elder_li", "李爷爷", "降压药", "red", 0.0)
    flow.on_arrived("med_4", 1.0)
    assert flow.acknowledge("elder_wang", 2.0) is None


def test_new_task_archives_confirmed_previous():
    flow = MedicationFlow(ack_timeout_s=15.0)
    flow.start("med_5", "elder_li", "李爷爷", "降压药", "red", 0.0)
    flow.on_arrived("med_5", 1.0)
    assert flow.acknowledge("elder_li", 2.0).state == "confirmed"
    flow.start("med_6", "elder_wang", "王奶奶", "钙片", "blue", 10.0)
    assert flow.active.task_id == "med_6"
    assert flow.history[-1].task_id == "med_5"
    assert flow.history[-1].state == "confirmed"


def test_start_while_unfinished_is_rejected():
    flow = MedicationFlow(ack_timeout_s=15.0)
    flow.start("med_a", "elder_li", "李爷爷", "降压药", "red", 0.0)
    assert flow.has_unfinished()
    with pytest.raises(RuntimeError):
        flow.start("med_b", "elder_wang", "王奶奶", "钙片", "blue", 5.0)
    assert flow.active.task_id == "med_a"
    assert flow.active.state == "scheduled"
    assert flow.history == []


def test_fail_marks_task_failed_and_frees_flow():
    flow = MedicationFlow(ack_timeout_s=15.0)
    flow.start("med_f", "elder_li", "李爷爷", "降压药", "red", 0.0)
    task = flow.fail("med_f", "送药任务未完成（failed），请人工处理", 3.0)
    assert task is not None and task.state == "failed"
    assert not flow.has_unfinished()
    # after a failed task the next reminder is accepted and archived properly
    flow.start("med_g", "elder_wang", "王奶奶", "钙片", "blue", 4.0)
    assert flow.active.task_id == "med_g"
    assert flow.history[-1].task_id == "med_f"


def test_ack_with_wrong_task_id_is_ignored():
    flow = MedicationFlow(ack_timeout_s=15.0)
    flow.start("med_x", "elder_li", "李爷爷", "降压药", "red", 0.0)
    flow.on_arrived("med_x", 1.0)
    assert flow.acknowledge("elder_li", 2.0, task_id="med_other") is None
    assert flow.active.state == "reminding"
    assert flow.acknowledge("elder_li", 2.0, task_id="med_x").state == "confirmed"
