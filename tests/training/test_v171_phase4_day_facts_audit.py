"""Daily reports preserve historical group decisions and the two training clocks."""
from contextlib import closing
from copy import deepcopy

import pytest
from test_v171_phase1_governance import EXERCISE, observation_condition

from healthzip.db.repository import Repository
from healthzip.training import service as training_service
from healthzip.training import session_review
from healthzip.training.semantics import timestamp
from healthzip.workflows import calendar_facts
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_reading import history_comparability_label, session_timing_lines

DAY = "2026-06-01"
ZONE = "Asia/Shanghai"
PROTOCOL = {"protocol_id": "合成固定卧推", "version": "1", "reference_policy_id": "first-work",
            "effort_protocol": "rir-2", "tempo": "controlled", "rest_protocol": "user-fixed"}


def at(clock, day=DAY):
    return f"{day}T{clock}:00+08:00"


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    now = [at("16:50", "2026-05-31")]

    def clock(value=None):
        return timestamp(value) if value else now[0]

    monkeypatch.setattr(training_service, "timestamp", clock)
    monkeypatch.setattr(session_review, "timestamp", clock)
    with closing(Repository(tmp_path / "synthetic.sqlite")) as repo:
        yield repo, training_service.TrainingService(repo), now, tmp_path / "no-knowledge"


def daily(ledger, cutoff):
    repo, _, _, knowledge = ledger
    report = create_report(repo, {"cutoff_time": at(cutoff), "timezone": ZONE}, period="day", report_date=DAY,
                           knowledge_root=knowledge)
    return report, calendar_facts.read_report_day(repo, report, DAY)


def sign(ledger, session, request):
    repo, _, _, knowledge = ledger
    capture = session_review.capture_request(repo, session["id"], request_id=request, knowledge_root=knowledge)
    return session_review.issue_review(repo, capture)["review"]


def actual(service, action, **updates):
    return service.add_set(action["id"], {"completion_state": "completed", "load_value": 30,
                                        "load_unit": "kg", "reps": 5, **updates})


def history_fixture(ledger, mode, bound):
    _, service, now, _ = ledger
    historical_condition = {**observation_condition(service), "reference_protocol": PROTOCOL}
    current_condition = dict(historical_condition)
    if mode == "equipment":
        current_condition["equipment_instance_id"] = service.create_equipment("合成新杠铃", "barbell")["id"]
    records = []
    if mode != "first":
        previous = service.start_session("历史场次")
        history_action = service.add_exercise(previous["id"], EXERCISE, historical_condition)
        now[0] = at("16:51", "2026-05-31")
        if mode == "mixed":
            records.append(actual(service, history_action, set_type="warmup", load_value=15, reps=6))
        now[0] = at("16:52", "2026-05-31")
        records.append(actual(service, history_action))
        service.end_session(previous["id"])
    now[0] = at("16:50")
    session = service.start_session("本次训练")
    action = service.add_exercise(session["id"], EXERCISE, current_condition)
    service.add_set(action["id"], planned={"reps_min": 8, "reps_max": 8})
    now[0] = at("16:55")
    review = sign(ledger, session, "history-review") if bound else None
    now[0] = at("17:30")
    actual(service, action, load_value=40, reps=8, started_at=at("17:00"), ended_at=at("17:01"))
    return review, records


@pytest.mark.parametrize("bound", [True, False], ids=["signed-review", "unbound-history"])
@pytest.mark.parametrize("mode", ["equipment", "mixed", "first"])
def test_daily_history_preserves_the_domain_decision_per_frozen_group(ledger, bound, mode):
    review, records = history_fixture(ledger, mode, bound)
    _, day = daily(ledger, "17:31")
    session, = day["sessions"]
    action, = session["actions"]
    history = action["history"]
    assert session["binding"]["review_id"] == (review["review_id"] if bound else None)
    assert [row["set_uuid"] for row in history["records"]] == [row["set_uuid"] for row in records]
    expected = {"equipment": "history_not_comparable", "mixed": "history_available", "first": "no_history"}
    assert history["status"] == expected[mode]
    comparable = {records[-1]["set_uuid"]} if mode == "mixed" else set()
    assert set(history["comparable_set_uuids"]) == comparable
    if bound:
        signed = review["actions"][0]["history"]
        assert history == session["review"]["actions"][0]["history"]
        assert history["comparable_set_uuids"] == signed["comparable_set_uuids"]
        if mode == "equipment":
            assert not any(option.get("load") is not None for group in review["actions"][0]["groups"]
                           for option in group.get("options", ()))
    if records:
        assert history["session"]["occurred_at"].startswith("2026-05-31")
    for row, original in zip(history["records"], records, strict=True):
        assert (row["load_value"], row["load_unit"], row["reps"], row["revision"]) == (
            original["load_value"], "kg", original["reps"], original["revision"])
        decision = row["daily_comparability"]
        assert decision["comparable"] == (row["set_uuid"] in comparable)
        if mode == "equipment":
            assert decision["reason_codes"] == ["daily_physical_condition_changed"]
            diff, = decision["differences"]
            assert diff["field"] == "equipment_instance_id" and diff["planned"] != diff["historical"]
            assert history_comparability_label(history, row) == "同动作历史，器械不同"
        elif row["set_type"] == "warmup":
            assert decision["reason_codes"] == ["completed_measurable_work_set_required"]
            assert history_comparability_label(history, row) == "同动作历史，仅已完成且有可用读数的工作组可比"
        else:
            assert decision["reason_codes"] == []
            assert history_comparability_label(history, row) == "可比历史组"


@pytest.mark.parametrize("bound", [True, False])
def test_legacy_history_reads_only_the_saved_group_revision_and_bound_review(ledger, monkeypatch, bound):
    repo, _, _, _ = ledger
    review, _ = history_fixture(ledger, "mixed", bound)
    projection = calendar_facts._historical

    def legacy(action):
        saved = projection(action)
        for key in ("match_version", "comparable_set_uuids", "reason_codes", "cutoff_time"):
            saved.pop(key, None)
        for record in saved["records"]:
            record.pop("daily_comparability")
        return saved

    with monkeypatch.context() as patch:
        patch.setattr(calendar_facts, "_historical", legacy)
        report, _ = daily(ledger, "17:31")
    manifest = load_report(repo, report["report_id"], include_details=True)
    saved = manifest["calendar_facts"]["days"][DAY]
    saved_bytes = deepcopy(saved)
    reopened = calendar_facts.read_report_day(repo, manifest, DAY)
    old = saved["sessions"][0]["actions"][0]["history"]
    history = reopened["sessions"][0]["actions"][0]["history"]
    assert "daily_comparability" not in old["records"][-1]
    assert history["records"][-1]["load_value"] == old["records"][-1]["load_value"] == "30"
    if bound:
        assert history["comparable_set_uuids"] == review["actions"][0]["history"]["comparable_set_uuids"]
        assert history_comparability_label(history, history["records"][-1]) == "可比历史组"
        tampered = deepcopy(manifest)
        wrong = tampered["calendar_facts"]["days"][DAY]["sessions"][0]["actions"][0]["history"]
        wrong["records"][-1]["revision"] += 1
        result = calendar_facts.read_report_day(repo, tampered, DAY)["sessions"][0]["actions"][0]["history"]
        assert history_comparability_label(result, result["records"][-1]) == "同动作历史，可比性判定未保存"
    else:
        assert history_comparability_label(history, history["records"][-1]) == "同动作历史，可比性判定未保存"
    assert saved == saved_bytes
    assert load_report(repo, report["report_id"])["markdown"] == report["markdown"]


def test_daily_timing_uses_the_frozen_session_end_and_keeps_first_work_identity(ledger):
    repo, service, now, _ = ledger
    now[0] = at("09:00")
    early = service.start_session("上午场")
    now[0] = at("10:00")
    service.end_session(early["id"], ended_at=at("09:20"))
    now[0] = at("16:50")
    late = service.start_session("傍晚场")
    action = service.add_exercise(late["id"], EXERCISE, observation_condition(service))
    now[0] = at("17:30")
    first = actual(service, action, started_at=at("17:00"), ended_at=at("17:01"))
    actual(service, action, ended_at=at("17:04"))
    active, active_day = daily(ledger, "17:31")
    still_training = active_day["sessions"][-1]
    assert still_training["ended_at"] is None and still_training["session_status"] == "in_progress"
    active_text = active["markdown"].partition("傍晚场")[2]
    assert "当时进行中。" in active_text and "整场实际结束" not in active_text
    assert session_timing_lines(still_training, ZONE) == [
        "当时进行中", f"首组开始 {DAY} 17:00", f"首组完成 {DAY} 17:01", f"首组入账 {DAY} 17:30"]

    now[0] = at("17:32")
    closed = service.end_session(late["id"], ended_at=at("17:05"))
    complete, final_day = daily(ledger, "17:33")
    morning, evening = final_day["sessions"]
    assert (morning["session_id"], evening["session_id"]) == (early["id"], late["id"])
    assert evening["ended_at"] == at("17:05") and evening["session_status"] == "completed"
    assert evening["source_training_event_id"] == closed["event_id"]
    assert evening["binding"]["boundary"]["event_id"] == first["event_id"]
    assert evening["binding"]["boundary"]["set_uuid"] == first["set_uuid"]
    assert f"整场实际结束 {DAY} 09:20。" in complete["markdown"].partition("上午场")[2].partition("傍晚场")[0]
    evening_markdown = complete["markdown"].partition("傍晚场")[2]
    assert f"整场实际结束 {DAY} 17:05。" in evening_markdown
    assert f"首组完成 {DAY} 17:01。" in evening_markdown
    assert f"首组入账 {DAY} 17:30。" in evening_markdown
    assert f"整场实际结束 {DAY} 17:01" not in evening_markdown
    assert complete["report_id"] != active["report_id"] and complete["source_run_id"] != active["source_run_id"]
    reloaded = load_report(repo, active["report_id"])
    assert reloaded["markdown"] == active["markdown"]
    assert calendar_facts.read_report_day(repo, reloaded, DAY) == active_day


@pytest.mark.parametrize("aborted", [False, True])
@pytest.mark.parametrize("closed_at,issue_at,warmup", [
    ("09:20", "09:35", True), ("09:20", "09:10", False), (None, "09:10", False),
])
def test_daily_timing_for_completed_or_aborted_sessions_without_work(ledger, aborted, closed_at, issue_at, warmup):
    _, service, now, _ = ledger
    now[0] = at("08:50")
    session = service.start_session("合成无工作组场次")
    action = service.add_exercise(session["id"], EXERCISE, observation_condition(service))
    if warmup:
        actual(service, action, set_type="warmup", pain_flag=False, quality_status="acceptable", stop_reason="plan_target")
    now[0] = at(issue_at)
    review = sign(ledger, session, "review-without-work")
    now[0] = at("10:00")
    status = "aborted" if aborted else "completed"
    changes = {"session_status": status, "ended_at": at(closed_at) if closed_at else None}
    closed = service.update_session(session["id"], changes, base_revision=service.get_session(session["id"])["revision"])
    report, day = daily(ledger, "10:01")
    fact, = day["sessions"]
    binding = fact["binding"]
    assert fact["session_status"] == status and day["training"]["work_set_count"] == 0
    assert binding["review_id"] == (review["review_id"] if closed_at and issue_at < closed_at else None)
    assert binding["boundary"]["event_id"] == closed["event_id"]
    assert binding["boundary"]["set_uuid"] is None
    label = f"整场实际结束 {DAY} {closed_at}" if closed_at else "整场实际结束时间未记录"
    assert label in session_timing_lines(fact, ZONE)
    assert label + "。" in report["markdown"] and f"场次关闭入账 {DAY} 10:00。" in report["markdown"]
    assert "首组完成" not in report["markdown"]
