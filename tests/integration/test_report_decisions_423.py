"""Signed reports use the complete exposure denominator and preserve constrained originals."""

from contextlib import closing
from datetime import datetime

import pytest

from healthzip.analytics.report_observations import body_observations, segment
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import load_report
from tests.decision_fixture_421 import (
    BENCH,
    CHEST,
    EQUIPMENT,
    MONTH_CUTOFF,
    history_session,
    import_sleep,
    plan_items,
    training_clock,
)
from tests.report_fixture_421 import issue
from tests.unit.test_report_observations import rows


@pytest.mark.parametrize(
    ("nights", "count", "trailing"),
    [
        ([], 0, 5),
        ([6], 0, 5),
        ([0, 1, 2], 1, 4),
        ([0, 1, 2, 3, 4, 5, 6], 5, 0),
        ([0, 1, 2, 4, 5, 6], 3, 0),
    ],
)
def test_coverage_is_independent_of_missing_nights(nights, count, trailing):
    points = rows([8, 10, 9, 8, 7, 6, 5])
    for i in nights:
        points[i]["sleep"] = [
            dict(
                minutes=405 if i else 450,
                protocol=["watch", None, "main", "v1"],
                record_refs=[str(i)],
            )
        ]
    body = body_observations(points)["sleep"]
    assert body["coverage"] == dict(falls=5, paired_falls=count, recent_missing=trailing)
    assert segment(points)["trailing_decreases"] == 5
    if count:
        assert body["counterexamples"][0]["outcome_after"] == 10
        points[2]["sleep"][0]["protocol"][0] = "another"
        assert body_observations(points)["sleep"]["coverage"]["paired_falls"] < count


def equipment(svc):
    with training_clock("2026-10-01T12:00:00+08:00"):
        key, kind, *_ = EQUIPMENT[BENCH]
        svc.create_equipment(key, kind, equipment_id=key)


def test_month_signed_partial_sleep_same_group_after_correction(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "sleep.db")) as repo:
        svc = TrainingService(repo)
        equipment(svc)
        originals = []
        for i, (day, n) in enumerate(
            zip((2, 5, 8, 12, 16, 21, 25), (8, 10, 9, 8, 7, 6, 5), strict=True)
        ):
            date = f"2026-11-{day:02}"
            if i < 3:
                import_sleep(
                    repo, datetime.fromisoformat(date + "T18:00:00+08:00"), 450 if i == 0 else 405
                )
            originals.extend(
                history_session(
                    svc, dict(day=date, sets={BENCH: [dict(reps=n, rir=0)]}), CHEST, "180s"
                )
            )
        doc, s = issue(repo, MONTH_CUTOFF)
        scope = s["graph"]["scopes"][0]
        (row,) = scope["rows"]
        expected = [o["set_uuid"] for o in originals]
        assert row["refs"] == expected and row["pairs"] == [expected[:2], expected[1:3]]
        assert row["coverage"] == dict(falls=5, paired_falls=1, recent_missing=4)
        assert scope["partial_body"] and not scope.get("attempts")
        assert all(
            t in s["brief"]["body"] for t in ("5 次回落", "1 次", "最近 4 次", "11/5→11/8", "405")
        )
        assert s["brief"]["body"] in doc["markdown"]
        with training_clock("2026-11-29T10:00:00+08:00"):
            svc.edit_set(expected[-1], {"reps": 12}, base_revision=originals[-1]["revision"])
        updated, new = issue(repo, MONTH_CUTOFF)
        old = load_report(repo, doc["report_id"])
        assert old["markdown"] == doc["markdown"] != updated["markdown"]
        assert old["multi_period"]["observation_summary"]["graph"] == s["graph"]
        assert new["graph"]["marks"][expected[-1]]["value"] == 12
        assert new["graph"]["scopes"][0]["rows"][0]["coverage"]["falls"] == 4


@pytest.mark.parametrize(
    ("state", "reps", "alert"),
    [("aborted", 0, True), ("aborted", 2, True), ("skipped", None, False)],
)
def test_attempt_does_not_become_a_completed_group(tmp_path, monkeypatch, state, reps, alert):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "attempt.db")) as repo:
        svc = TrainingService(repo)
        equipment(svc)
        for day, n in [(21, 9), (24, 10)]:
            history_session(
                svc, dict(day=f"2026-11-{day}", sets={BENCH: [dict(reps=n, rir=0)]}), CHEST, "180s"
            )
        with training_clock("2026-11-27T18:00:00+08:00") as clock:
            session = svc.start_session("合成尝试", session_goals={"muscle_target_ids": [CHEST]})
            plan = plan_items((BENCH,), CHEST, "180s")[0]
            inst = svc.add_exercise(
                session["id"], BENCH, plan["condition"], plan["targets"], populate_sets=False
            )
            draft = svc.add_set(inst["id"], dict(set_type="work", completion_state="draft"))
            clock[0] = datetime.fromisoformat("2026-11-27T18:03:00+08:00")
            uid = draft["set_uuid"]
            svc.edit_set(
                uid,
                dict(completion_state=state, reps=reps, ended_at=clock[0].isoformat()),
                base_revision=draft["revision"],
            )
            svc.end_session(session["id"])
        doc, s = issue(repo, MONTH_CUTOFF)
        scope = s["graph"]["scopes"][0]
        assert s["coverage"]["recorded_work_sets"] == 2
        assert uid not in scope["rows"][0]["refs"]
        assert bool(scope.get("attempts")) == alert
        if alert:
            assert scope["attempts"][0]["refs"][0] == uid
            assert "原因未记录" in doc["markdown"] and "11/24" in doc["markdown"]
            assert s["graph"]["marks"][uid]["value"] == reps
        assert (
            load_report(repo, doc["report_id"], include_details=True)["multi_period"][
                "observation_summary"
            ]
            == s
        )


def test_followup_distinguishes_a_new_attempt_from_missing_data(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "followup.db")) as repo:
        svc = TrainingService(repo)
        equipment(svc)
        for day, n in [(16, 8), (21, 9), (24, 10)]:
            history_session(
                svc, dict(day=f"2026-11-{day}", sets={BENCH: [dict(reps=n, rir=2)]}), CHEST, "180s"
            )
        old, _ = issue(repo, "2026-11-29T23:59:59+08:00")
        with training_clock("2026-12-02T18:00:00+08:00") as clock:
            session = svc.start_session("合成尝试", session_goals={"muscle_target_ids": [CHEST]})
            plan = plan_items((BENCH,), CHEST, "180s")[0]
            inst = svc.add_exercise(
                session["id"], BENCH, plan["condition"], plan["targets"], populate_sets=False
            )
            draft = svc.add_set(inst["id"], dict(set_type="work", completion_state="draft"))
            clock[0] = datetime.fromisoformat("2026-12-02T18:04:00+08:00")
            svc.edit_set(
                draft["set_uuid"],
                dict(completion_state="aborted", reps=0, ended_at=clock[0].isoformat()),
                base_revision=draft["revision"],
            )
            svc.end_session(session["id"])
        doc, summary = issue(repo, "2026-12-06T23:59:59+08:00")
        assert "没有新记录" not in doc["markdown"]
        assert "中止" in summary["brief"]["finding"]
        assert "没有新完成组" in summary["brief"]["finding"]
        assert summary["coverage"]["recorded_work_sets"] == 0
        assert load_report(repo, old["report_id"])["markdown"] == old["markdown"]
