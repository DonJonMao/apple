"""Verify old questions against the full path, not the number of generated reports."""

from contextlib import closing
from datetime import datetime, timedelta

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import load_report
from tests.muscle_judgment_fixture import (
    BACK,
    BENCH,
    CHEST,
    PULLDOWN,
    WEEK_CUTOFF,
    _items,
    _session,
    seed_judgment_user,
    training_clock,
)
from tests.report_fixture_421 import NEXT, issue, replay

FINAL = "2026-12-20T23:59:59+08:00"
MIDDLE = "2026-12-13T23:59:59+08:00"


def _add(repo, day, value, rest=None, *, hour=17, method="manual", reserve=2, load=5, pain=False):
    start = datetime.fromisoformat(f"2026-{day}T{hour:02d}:00:00+08:00")
    service = TrainingService(repo)
    with training_clock(start) as clock:
        session = service.start_session(session_goals={"muscle_target_ids": [BACK]})
        (item,) = _items([PULLDOWN], BACK, representative=PULLDOWN)
        ex = service.add_exercise(
            session["id"], PULLDOWN, item["condition"], item["targets"], populate_sets=False
        )
        clock[0] += timedelta(minutes=5)
        complete = dict(
            set_type="work",
            completion_state="completed",
            load_value=load,
            load_unit="level",
            reps=value,
            rir=reserve,
            quality_status="acceptable",
            pain_flag=pain,
            started_at=(clock[0] - timedelta(seconds=35)).isoformat(),
            ended_at=clock[0].isoformat(),
        )
        if rest is not None:
            complete.update(rest_recorded_s=rest, rest_recorded_method=method)
        record = service.add_set(ex["id"], complete)
        clock[0] += timedelta(minutes=2)
        service.end_session(session["id"])
        return record


def _baseline(repo, rest=None):
    seed_judgment_user(repo, through="2026-10-01")
    _add(repo, "11-21", 13, rest)
    anchor = _add(repo, "11-25", 8, rest)
    doc, _ = issue(repo, WEEK_CUTOFF)
    return anchor, doc


def _summary(repo, cutoff=FINAL):
    doc, summary = issue(repo, cutoff)
    (x,) = [
        a for a in summary["actions"] if a["exercise_id"] == PULLDOWN and a["recorded_load"] == 5
    ]
    assert load_report(repo, doc["report_id"])["markdown"] == doc["markdown"]
    assert summary["brief"]["action"] in doc["markdown"]
    return x, summary


def _revision(point):
    return point["id"], point["revision"]


@pytest.mark.parametrize("rest", [None, 185])
def test_same_problem_same_actuals_same_directions_with_or_without_middle_reports(
    tmp_path, monkeypatch, rest
):
    monkeypatch.chdir(tmp_path)
    answers = []
    for publish in (True, False):
        with closing(Repository(tmp_path / f"case-{publish}.db")) as repo:
            anchor, doc = _baseline(repo)
            actuals = []
            for day, reps, pause, cutoff in [
                ("12-05", 10, 185, NEXT),
                ("12-12", 11, 185, MIDDLE),
                ("12-19", 9, rest, FINAL),
            ]:
                actuals.append(_add(repo, day, reps, pause))
                if publish and cutoff != FINAL:
                    issue(repo, cutoff)
            question, report = _summary(repo)
            pair = question["followup"]
            expected = [(p["set_uuid"], p["revision"]) for p in actuals]
            assert question["status"] == "observed_under_changed_conditions"
            assert question["baseline"]["id"] == anchor["set_uuid"]
            assert [_revision(p) for p in pair["history"]] == expected
            assert [_revision(p) for p in pair["points"]] == (
                expected[-1:] if publish else expected
            )
            assert [_revision(p) for p in pair["recent"]] == (
                expected[-1:] if rest is None else expected
            )
            assert report["coverage"]["recorded_work_sets"] == report["coverage"]["sessions"] == 1
            finding = report["brief"]["finding"]
            assert all(word in finding for word in ("少 2 次", "11 月 25 日", "多 1 次", "185 秒"))
            assert "已回升" not in finding
            if rest is None:
                assert "本次未填" in finding and "回落是否重复" in report["brief"]["action"]
            else:
                assert "10→11→9 次" in finding and "看能否回升" in report["brief"]["action"]
                assert "先记下实际休息" not in report["brief"]["action"]
            claims = [c for c in report["brief_claims"] if "多 1 次" in c["text"]]
            refs = {r for c in claims for i in c["evidence"] for r in report["evidence"][i]["refs"]}
            assert {anchor["set_uuid"], *(p["set_uuid"] for p in actuals)} <= refs
            assert doc["markdown"] == load_report(repo, doc["report_id"])["markdown"]
            answers.append(
                (
                    report["brief"]["action"],
                    report["brief"]["update"],
                    question["followup_condition_changes"],
                )
            )
    assert answers[0] == answers[1]


@pytest.mark.parametrize(
    "before,after,method,reserve,terms",
    [
        (None, None, "manual", 2, ("约定 180 秒", "实际休息均未填")),
        (180, None, "manual", 2, ("手记 180 秒", "本次未填")),
        (None, 185, "manual", 0, ("休息未填", "185 秒", "自报余力 2→0")),
        (180, 180, "timer", 2, ("手记 180 秒", "计时器 180 秒", "记录方式不同")),
        (180, 185, "manual", 2, ("手记 180 秒", "手记 185 秒")),
        (None, 185, "秒表", 2, ("休息未填", "本次秒表 185 秒")),
        (None, 185, "手记", 2, ("休息未填", "本次手记 185 秒")),
        (None, 185, "计时器", 2, ("休息未填", "本次计时器 185 秒")),
        (180, 180, "manual", 2, ("两次实际休息均为手记 180 秒",)),
    ],
)
def test_method_and_reserve_are_independent_conditions(
    tmp_path, monkeypatch, before, after, method, reserve, terms
):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "effort.db")) as repo:
        _baseline(repo, before)
        _add(repo, "12-05", 10, after, method=method, reserve=reserve)
        question, report = _summary(repo, NEXT)
        x = question["followup"]
        assert (x["before"], x["after"]) == (8, 10)
        assert x["from_ref"]["rest_seconds"] == before
        assert x["history"][0]["rest_seconds"] == after
        assert x["history"][0]["rest_recorded_method"] == (method if after is not None else None)
        finding = report["brief"]["finding"]
        assert all(word in finding for word in terms)
        assert ("休息待确认" in finding) == (None in (before, after) and before != after)
        if before != after or method == "timer":
            assert question["status"] == "observed_under_changed_conditions"
            assert "已回升" not in finding
        else:
            assert question["status"] == "observed_rise"


def test_same_day_workouts_sorted_by_occurrence_not_insertion_or_set_id(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "same-day.db")) as repo:
        _baseline(repo)
        evening = _add(repo, "12-05", 9, hour=19)
        _session(repo, "2026-12-05", {BENCH: 6}, order=[BENCH], target=CHEST)
        morning = _add(repo, "12-05", 11, hour=7)
        question, report = _summary(repo, NEXT)
        pair = question["followup"]
        assert pair["record_ids"] == [morning["set_uuid"], evening["set_uuid"]]
        assert [_revision(p) for p in pair["history"]] == [
            (r["set_uuid"], r["revision"]) for r in (morning, evening)
        ]
        finding = report["brief"]["finding"]
        assert all(w in finding for w in ("07:05", "19:05", "少 2 次", "多 1 次"))
        assert "已回升" not in finding


@pytest.mark.parametrize("change", ["pain", "withdraw", "same_time", "load", "order"])
def test_intermediate_invalid_or_ambiguous_record_cannot_be_skipped(tmp_path, monkeypatch, change):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "gap.db")) as repo:
        _baseline(repo)
        row = _add(repo, "12-05", 11, 185)
        issue(repo, NEXT)
        if change == "withdraw":
            with training_clock("2026-12-11T12:00:00+08:00"):
                TrainingService(repo).delete_set(row["set_uuid"], base_revision=row["revision"])
        elif change == "pain":
            with training_clock("2026-12-11T12:00:00+08:00"):
                TrainingService(repo).edit_set(
                    row["set_uuid"], dict(pain_flag=True), base_revision=row["revision"]
                )
        elif change == "order":
            _session(
                repo, "2026-12-12", {PULLDOWN: 12, BENCH: 6}, order=(BENCH, PULLDOWN), target=BACK
            )
        else:
            _add(
                repo,
                "12-05" if change == "same_time" else "12-12",
                12,
                load=6 if change == "load" else 5,
            )
        _add(repo, "12-19", 9)
        question, report = _summary(repo)
        assert question["status"] in {
            "new_record_ineligible",
            "incompatible_conditions",
            "observed_under_changed_conditions",
        }
        assert "已回升" not in report["brief"]["finding"]
        if change == "order":
            assert "exercise_position" in question["followup_condition_changes"]
            assert [p["value"] for p in question["followup"]["recent"]] == [9]
        else:
            assert "followup" not in question


def test_signature_after_actual_is_not_training_in_response(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "late.db")) as repo:
        _, docs = replay(repo, "before_signature")
        doc, summary = docs[NEXT]
        assert summary["coverage"]["sessions"] == 1
        text = summary["brief"]["finding"]
        assert all(
            word in text
            for word in (
                "12 月 1 日",
                "计入本周",
                "12 月 2 日",
                "12 月 5 日",
                "补录",
                "不能用来验证",
            )
        )
        assert "已回升" not in text
        assert text in doc["markdown"]
