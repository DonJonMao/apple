"""A restriction belongs to a specific original set, not to the next comparison."""

from contextlib import closing
from datetime import datetime, timedelta

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import load_report
from healthzip.workflows.report_objects import read_multi_period
from tests.integration.test_monthly_followup_handoff import _report
from tests.muscle_judgment_fixture import (
    BENCH,
    EQUIPMENT,
    MONTH_CUTOFF,
    WEEK_CUTOFF,
    _condition,
    training_clock,
)
from tests.report_fixture_421 import issue

DAYS = ("11-03", "11-10", "11-17", "11-24")
BOTH = "不适、动作质量受限"


@pytest.fixture
def history(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "events.db")) as repo:
        service = TrainingService(repo)
        with training_clock("2026-10-20T10:00:00+08:00"):
            name, kind, _, unit, _ = EQUIPMENT[BENCH]
            service.create_equipment(
                name, kind, equipment_id=_condition(BENCH)["equipment_instance_id"]
            )

        def record(day, state="", hour=15, minute=0):
            t = datetime.fromisoformat(f"2026-{day}T{hour:02}:{minute:02}:00+08:00")
            with training_clock(t) as now:
                sid = service.start_session("合成卧推", started_at=t.isoformat())["id"]
                inst = service.add_exercise(
                    sid,
                    BENCH,
                    _condition(BENCH),
                    {"sets": [dict(reps_min=7, reps_max=11)] * 3},
                    populate_sets=False,
                )
                for i in range(3):
                    now[0] += timedelta(minutes=3)
                    start = now[0].isoformat()
                    now[0] += timedelta(seconds=30)
                    status = state if i == 2 else ""
                    flags = (
                        {}
                        if status == "unknown"
                        else dict(
                            pain_flag="不适" in status,
                            quality_status="technique_limited"
                            if "质量" in status
                            else "acceptable",
                        )
                    )
                    receipt = service.add_set(
                        inst["id"],
                        actual=dict(
                            set_type="work",
                            completion_state="completed",
                            load_unit=unit,
                            load_value=60,
                            reps=8,
                            rir=2,
                            started_at=start,
                            ended_at=now[0].isoformat(),
                            **(
                                dict(rest_recorded_method="manual", rest_recorded_s=180)
                                if i
                                else {}
                            ),
                            **flags,
                        ),
                    )
                now[0] += timedelta(minutes=1)
                service.end_session(sid, ended_at=now[0].isoformat())
                return receipt

        yield repo, service, record


def _read(repo):
    doc, summary = issue(repo, MONTH_CUTOFF)
    assert load_report(repo, doc["report_id"])["markdown"] == doc["markdown"]
    (scope,) = summary["graph"]["scopes"]
    row = next(r for r in scope["rows"] if r["position"] == 3)
    return scope, row, summary["brief"]["finding"], doc


@pytest.mark.parametrize(
    "where", [0, 1, 2, 3, None], ids=["first", "middle", "third", "last", "none"]
)
def test_only_the_actual_session_owns_a_restriction(history, where):
    repo, _, record = history
    raw = [record(d, BOTH if i == where else "") for i, d in enumerate(DAYS)]
    scope, row, finding, doc = _read(repo)
    entries = scope["tables"][0]["rows"]
    assert [e["date"] for e in entries if BOTH in e["reason"]] == (
        ["2026-" + DAYS[where]] if where is not None else []
    )
    assert len(scope["restrictions"]) == int(where is not None)
    assert len(entries) == 4 and scope["work_sets"] == 12
    assert finding in doc["markdown"]
    if where is None:
        assert BOTH not in finding and not row["breaks"]
        return
    date = DAYS[where]
    ref = raw[where]["set_uuid"]
    (event,) = scope["restrictions"]
    assert (event["ref"], event["revision"], event["date"], event["set_position"]) == (
        ref,
        raw[where]["revision"],
        "2026-" + date,
        3,
    )
    assert event["status"] == BOTH
    assert date.replace("-", "/") in finding and BOTH in finding and "第 3 组" in finding
    assert finding.count(BOTH) == 1 and event["note"] in finding
    assert scope["proofs"]["month"][0] == ref
    assert ("最近尝试受限" in scope["titles"]["month"]) == (where == 3)
    assert ("末场" in scope["progress"][0]["title"]) == (where == 3)
    if where == 3:
        assert "最近有效完成" in finding
    assert entries[where]["restriction_refs"] == [ref] and entries[where]["total"] is None
    assert BOTH in scope["progress"][0]["rows"][where]["text"]
    assert date.replace("-", "/") in scope["progress"][0]["title"]
    for i, (left, right) in enumerate(zip(raw, raw[1:])):
        before, after = left["set_uuid"], right["set_uuid"]
        if ref in (before, after):
            stop = row["break_details"][after]
            assert stop["refs"] == [before, after] and stop["restricted_refs"] == [ref]
            assert entries[i + 1]["break_refs"] == [before, after]
            assert after in row["breaks"]
            if ref == before:
                assert "上次" in entries[i + 1]["reason"] and BOTH not in row["breaks"][after]
        else:
            assert after not in row["breaks"]


@pytest.mark.parametrize(
    "before,after", [("不适", ""), ("", "动作质量受限"), ("不适", "动作质量受限"), ("unknown", "")]
)
def test_endpoint_status_never_moves_across_a_break(history, before, after):
    repo, _, record = history
    left, right = [record(day, state)["set_uuid"] for day, state in zip(DAYS, [before, after])]
    scope, row, finding, doc = _read(repo)
    expected = {k: v for k, v in [(left, before), (right, after)] if v not in ("", "unknown")}
    assert {event["ref"]: event["status"] for event in scope["restrictions"]} == expected
    assert scope["proofs"]["month"][: len(expected)] == list(expected)
    for event in scope["restrictions"]:
        assert event["note"] in finding and event["ref"] in scope["finding_refs"]["month"]
    for entry, key in zip(scope["tables"][0]["rows"], [left, right], strict=True):
        assert entry["restriction_refs"] == ([key] if key in expected else [])
        details = [line for line in doc["markdown"].splitlines() if f"原组 {key} · 修订" in line]
        assert len(details) >= 2  # key-record index and detailed graph sample
        for label in ["不适", "动作质量受限"]:
            for text in [entry["reason"], *details]:
                assert (label in text) == (label in expected.get(key, ""))
    if expected:
        assert row["break_details"][right]["restricted_refs"] == list(expected)
        assert row["break_details"][right]["refs"] == [left, right]
        assert not row["recent_refs"] and row["aligned"]["delta"] is None
        assert all(status in finding for status in expected.values())
    else:
        assert "不适" not in finding and "动作质量受限" not in finding
        summary = read_multi_period(repo, doc, fields=("observation_summary",))[
            "observation_summary"
        ]
        point = summary["graph"]["marks"][left]
        assert point["pain_flag"] is None and point["quality"] in (None, "unknown")
        assert not point["status"]


def test_reference_is_not_an_in_period_event(history):
    repo, _, record = history
    left = record("10-27", BOTH)["set_uuid"]
    right = record("11-03")["set_uuid"]
    scope, row, finding, doc = _read(repo)
    assert not scope["restrictions"]
    assert row["break_details"][right]["refs"] == [left, right]
    assert row["break_details"][right]["restricted_refs"] == [left]
    assert row["aligned"]["delta"] is None and row["refs"] == [right]
    assert BOTH not in finding
    assert BOTH not in scope["tables"][0]["rows"][0]["reason"]
    assert "上次" in row["breaks"][right] and "10/27" in row["breaks"][right]
    source = next(line for line in doc["markdown"].splitlines() if f"原组 {left} · 修订" in line)
    assert BOTH in source and "2026-10-27" in source


def test_two_sessions_on_same_day_have_distinct_receipts(history):
    repo, _, record = history
    first = record("11-10", BOTH, 9)["set_uuid"]
    second = record("11-10", "", 18)["set_uuid"]
    scope, row, finding, doc = _read(repo)
    (event,) = scope["restrictions"]
    assert event["ref"] == first and event["local_time"] == "09:10"
    assert "11/10 09:10" in finding and "11/10 09:10" in event["note"]
    a, b = scope["tables"][0]["rows"]
    assert event["session_id"] == a["session_id"] != b["session_id"]
    assert event["session_exercise_id"] == a["session_exercise_id"] != b["session_exercise_id"]
    assert row["break_details"][second]["restricted_refs"] == [first]
    assert BOTH in a["reason"] and BOTH not in b["reason"]
    assert "2026-11-10 09:10" in doc["markdown"]


@pytest.mark.parametrize("edit", ["correct", "delete"])
def test_a_later_revision_does_not_rewrite_signed_events(history, edit):
    repo, service, record = history
    raw = record("11-03", BOTH)
    record("11-10")
    scope, _, _, doc = _read(repo)
    key, rev = raw["set_uuid"], raw["revision"]
    assert scope["restrictions"][0]["revision"] == rev
    with training_clock("2026-12-01T08:00:00+08:00"):
        if edit == "delete":
            service.delete_set(key, base_revision=rev)
        else:
            service.edit_set(
                key, dict(quality_status="acceptable", pain_flag=False), base_revision=rev
            )
    revised = _report(repo, cutoff="2026-12-01T12:00:00+08:00")
    reopened = load_report(repo, doc["report_id"])
    assert reopened["markdown"] == doc["markdown"]
    assert revised["report_id"] != doc["report_id"]
    for report in [revised, reopened]:
        summary = read_multi_period(repo, report, fields=("observation_summary",))[
            "observation_summary"
        ]
        graph = summary["graph"]
        if report == reopened:
            assert graph["scopes"][0]["restrictions"] == scope["restrictions"]
            assert graph["marks"][key]["revision"] == rev
        else:
            assert not graph["scopes"][0]["restrictions"] and BOTH not in report["markdown"]
            if edit == "delete":
                assert key not in graph["marks"]
            else:
                assert graph["marks"][key]["revision"] > rev


def test_midnight_event_uses_the_time_of_the_affected_set(history):
    repo, _, record = history
    left = record("11-10", BOTH, 23, 51)["set_uuid"]
    right = record("11-17")["set_uuid"]
    scope, row, finding, doc = _read(repo)
    (event,) = scope["restrictions"]
    assert event["ref"] == left and event["date"] == "2026-11-11"
    assert event["local_time"] == "00:01" and "11/11 第 3 组" in finding
    assert "11/11 第 3 组" in scope["tables"][0]["rows"][0]["reason"]
    assert "11/11 第 3 组" in scope["progress"][0]["rows"][0]["text"]
    assert "上次（11/11）" in row["breaks"][right]
    assert "2026-11-11 00:01" in doc["markdown"]


@pytest.mark.parametrize("current", [True, False])
def test_weekly_break_retains_both_ends_without_relabeling_the_reference(history, current):
    repo, _, record = history
    left = record("11-17", "" if current else BOTH)["set_uuid"]
    right = record("11-24", BOTH if current else "")["set_uuid"]
    doc, summary = issue(repo, WEEK_CUTOFF)
    (scope,) = summary["graph"]["scopes"]
    row = next(r for r in scope["rows"] if r["position"] == 3)
    assert [event["ref"] for event in scope["restrictions"]] == ([right] if current else [])
    assert row["last"]["refs"] == [left, right] and row["last"]["delta"] is None
    gap = row["break_details"][right]
    assert gap["refs"] == [left, right] and gap["restricted_refs"] == [right if current else left]
    assert row["last"]["reason"] == gap["reason"]
    assert ("最近尝试受限" in scope["titles"]["last"]) == current
    assert (BOTH in summary["brief"]["finding"]) == current
    assert "原组 " + left in doc["markdown"] and "原组 " + right in doc["markdown"]
