"""A previous publication can ask about an old condition without owning newer sets."""

from contextlib import closing
from datetime import timedelta

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows import monthly_actions
from healthzip.workflows.monthly_actions import _points
from healthzip.workflows.period_report import load_report
from tests.integration.test_weekly_action_binding import _issue
from tests.muscle_judgment_fixture import (
    BENCH,
    CHEST,
    EQUIPMENT,
    MONTH_CUTOFF,
    _condition,
    _selection,
    training_clock,
)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "followup.db")) as db:
        key, kind, *_ = EQUIPMENT[BENCH]
        with training_clock("2026-10-01T12:00:00+08:00"):
            for code in (key, key + "-alternate"):
                TrainingService(db).create_equipment(code, kind, equipment_id=code)
        yield db


def _visit(repo, day, reps, *, pain=False, variant=None):
    service = TrainingService(repo)
    condition = _condition(BENCH, alternate=variant == "device")
    if variant == "rom":
        condition["rom_protocol"] = "short"
    with training_clock(f"2026-11-{day}T17:00:00+08:00") as clock:
        sid = service.start_session()["id"]
        ex = service.add_exercise(sid, BENCH, condition, _selection(CHEST, 1), populate_sets=False)
        clock[0] += timedelta(minutes=3)
        onset = clock[0].isoformat()
        clock[0] += timedelta(seconds=35)
        service.add_set(
            ex["id"],
            actual=dict(
                set_type="work",
                completion_state="completed",
                pain_flag=pain,
                stop_reason="pain" if pain else None,
                quality_status="acceptable",
                load_value=55 if variant == "weight" else 60,
                load_unit="kg",
                reps=reps,
                rir=2,
                started_at=onset,
                ended_at=clock[0].isoformat(),
            ),
        )
        clock[0] += timedelta(minutes=1)
        service.end_session(sid, ended_at=clock[0].isoformat())
    return repo.one("SELECT set_uuid,revision FROM strength_set WHERE session_id=?", (sid,))


def _week(repo, start):
    return _issue(
        repo, f"2026-11-{start + 7}T12:00:00+08:00", period="week", week_start=f"2026-11-{start:02}"
    )


@pytest.mark.parametrize("operation", ["edit", "delete"])
def test_disappearing_condition_keeps_history_and_the_other_load(repo, operation):
    uid, rev = _visit(repo, 11, 8)
    rid, _ = _week(repo, 9)
    before = load_report(repo, rid)["markdown"]
    second, _ = _visit(repo, 18, 9, variant="weight")
    service = TrainingService(repo)
    with training_clock("2026-11-19T12:00:00+08:00"):
        if operation == "edit":
            service.edit_set(uid, {"load_value": 57.5}, base_revision=rev)
        else:
            service.delete_set(uid, base_revision=rev)
    _, week = _week(repo, 16)
    old = next(a for a in week["actions"] if a["recorded_load"] == 60)
    assert old["status"] == "baseline_not_in_current_evidence"
    assert old["prior_observation"]["baseline"]["id"] == uid
    assert not old.get("restart") and not old.get("followup")
    if operation == "edit":
        assert old["baseline_revision_change"]["current"]["load"] == 57.5
    _, month = _issue(repo, MONTH_CUTOFF, period="month", report_month="2026-11")
    for summary in (week, month):
        assert any(
            a["recorded_load"] == 55 and a["baseline"]["id"] == second for a in summary["actions"]
        )
        assert not any(a.get("followup") for a in summary["actions"])
    assert load_report(repo, rid)["markdown"] == before


@pytest.mark.parametrize("variant", ["weight", "rom", "device"])
def test_restricted_anchor_cannot_claim_a_new_condition(repo, variant):
    uid, _ = _visit(repo, 11, 8, pain=True)
    _, first = _week(repo, 9)
    old_key = first["actions"][0]["condition_key"]
    next_uid, rev = _visit(repo, 18, 9, variant=variant)
    _, week = _week(repo, 16)
    focuses = [f for f in week["action_focus"] if f["anchor"] == next_uid]
    assert len(focuses) == 1
    assert focuses[0]["revision"] == rev and focuses[0]["condition_key"] != old_key
    assert all(not a.get("restart") for a in week["actions"] if a["condition_key"] == old_key)
    last, _ = _visit(repo, 25, 10, variant=variant)
    _, month = _issue(repo, MONTH_CUTOFF, period="month", report_month="2026-11")
    assert _points(month)[uid]["pain_flag"]
    followed = [a for a in month["actions"] if (a.get("prior_observation") or {}).get("was_focus")]
    assert len(followed) == 1
    action = followed[0]
    assert action["status"] == "observed_rise"
    assert action["followup"]["from_ref"]["id"] == next_uid
    assert action["followup"]["record_ids"] == [last]
    assert action["condition_key"] == focuses[0]["condition_key"]
    assert "原组已不适用" not in month["brief"]["finding"]


@pytest.mark.parametrize("fault", ["restart", "revision", "series", "load"])
def test_regenerating_focus_from_wrong_source_cannot_publish(repo, monkeypatch, fault):
    _visit(repo, 11, 8, pain=True)
    first, _ = _week(repo, 9)
    second, _ = _visit(repo, 18, 9, variant="weight")
    real = monthly_actions.bind_checks

    def broken(summary):
        real(summary)
        old = next(a for a in summary["actions"] if a["recorded_load"] == 60)
        current = next(a for a in summary["actions"] if a["recorded_load"] == 55)
        if fault == "restart":
            assert old["latest_actual"]["id"] == second
            old["restart"] = old["latest_actual"]
        elif fault == "revision":
            current["baseline"]["revision"] += 1
        elif fault == "series":
            current["series_id"] = old["series_id"]
        else:
            current["recorded_load"] = old["recorded_load"]
        summary["action_focus"] = monthly_actions._focuses(summary)

    with monkeypatch.context() as change:
        change.setattr(monthly_actions, "bind_checks", broken)
        with pytest.raises(ValueError, match="monthly_action_anchor_source"):
            _week(repo, 16)
    assert [r[0] for r in repo.rows("SELECT report_id FROM joint_period_report")] == [first]
    _, verified = _week(repo, 16)
    assert [f["anchor"] for f in verified["action_focus"]] == [second]
