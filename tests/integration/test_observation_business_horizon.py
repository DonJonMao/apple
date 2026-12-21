"""An old selected month cannot replace a later pending observation."""
import json
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report, load_report
from tests.monthly_report_v3_fixture import (
    append_monthly_v3_followup,
    condition,
    plan_items,
    seed_monthly_v3,
)
from tests.muscle_judgment_fixture import BENCH, CHEST, INCLINE, report_clock, training_clock


def _report(repo, seeded, month, cutoff, *, mode="strict"):
    with report_clock(cutoff):
        return create_report(repo, {**seeded["analysis"], "cutoff_time": cutoff}, period="month", report_month=month,
                             knowledge_root=repo.path.parent / "no-knowledge", mode=mode)


def _actions(report):
    return {action["exercise_id"]: action for action in report["multi_period"]["observation_summary"]["actions"]}


def _v1_index(entries, references):
    from healthzip.workflows.observation_followup import observation_entry_index

    rows = [observation_entry_index(entry, ref) for entry, ref in zip(entries, references, strict=True)
            if entry.get("observation_actions")]
    for row in rows:
        row.pop("observed_end")
    return {"version": "report-observation-index-1", "entries": rows}


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("new_bench", [None, 10])
def test_later_generated_older_month_keeps_latest_business_observation(tmp_path, legacy, new_bench, monkeypatch):
    with closing(Repository(tmp_path / "selected-history.db")) as repo:
        seeded = seed_monthly_v3(repo, with_plan=False)
        with monkeypatch.context() as m:
            if legacy:
                m.setattr("healthzip.workflows.observation_followup.report_observation_index", _v1_index)
            november = _report(repo, seeded, "2026-11", "2026-12-01T00:00:00+08:00")
        source_id = november["report_id"]
        legacy_bytes = None
        if legacy:
            legacy_bytes = repo.one("SELECT payload_json FROM joint_period_report WHERE report_id=?", (source_id,))[0]
            assert json.loads(legacy_bytes)["observation_index"]["version"] == "report-observation-index-1"
        october = _report(repo, seeded, "2026-10", "2026-12-02T00:00:00+08:00")
        # A historical October review cannot borrow a November observation,
        # despite its later information cutoff and later generation request.
        assert all("prior_observation" not in action for action in _actions(october).values())
        assert all(action["baseline"]["date"] == "2026-10-26" for action in _actions(october).values())
        if new_bench is not None:
            append_monthly_v3_followup(repo, bench=new_bench)
        december = _report(repo, seeded, "2026-12", "2026-12-03T00:00:00+08:00")
        actions = _actions(december)
        assert {actions[exercise]["prior_observation"]["source_id"] for exercise in (BENCH, INCLINE)} == {source_id}
        for exercise in (BENCH, INCLINE):
            assert actions[exercise]["prior_observation"]["baseline"]["date"] == "2026-11-25"
        assert actions[INCLINE]["status"] == "awaiting_observation"
        assert "followup" not in actions[INCLINE]
        if new_bench is None:
            assert actions[BENCH]["status"] == "awaiting_observation"
            assert "followup" not in actions[BENCH]
        else:
            assert actions[BENCH]["status"] == "observed_rise"
            assert actions[BENCH]["followup"]["from_date"] == "2026-11-25"
            assert actions[BENCH]["followup"]["to_date"] == "2026-12-02"
            assert len(actions[BENCH]["followup"]["record_ids"]) == 1
        assert load_report(repo, november["report_id"])["markdown"] == november["markdown"]
        assert load_report(repo, october["report_id"])["markdown"] == october["markdown"]
        if legacy:
            assert repo.one("SELECT payload_json FROM joint_period_report WHERE report_id=?", (source_id,))[0] == legacy_bytes


def _november_bench_draft(repo):
    service = TrainingService(repo)
    targets = next(item["targets"] for item in plan_items() if item["exercise_id"] == BENCH)
    with training_clock("2026-11-29T17:55:00+08:00"):
        session = service.start_session("合成晚录十一月训练", started_at="2026-11-29T18:00:00+08:00",
                                        session_goals={"muscle_target_ids": [CHEST]})
        action = service.add_exercise(session["id"], BENCH, condition(BENCH), targets, populate_sets=False)
        group = service.add_set(action["id"], {"set_type": "work", "completion_state": "draft"})
    return session, group


def _complete_late_november_bench(repo, session, draft):
    service = TrainingService(repo)
    with training_clock("2026-12-02T09:00:00+08:00"):
        group = service.edit_set(draft["set_uuid"], {"set_type": "work", "completion_state": "completed",
            "load_value": 60, "load_unit": "kg", "reps": 9, "rir": 2, "quality_status": "acceptable",
            "pain_flag": False, "started_at": "2026-11-29T18:03:00+08:00", "ended_at": "2026-11-29T18:03:40+08:00"},
            base_revision=draft["revision"])
        service.end_session(session["id"], ended_at="2026-11-29T18:25:00+08:00")
    return group


def test_custom_late_arrival_review_does_not_replace_the_original_source(tmp_path):
    with closing(Repository(tmp_path / "late-arrival.db")) as repo:
        seeded = seed_monthly_v3(repo, with_plan=False)
        session, draft = _november_bench_draft(repo)
        first = _report(repo, seeded, "2026-11", "2026-12-01T00:00:00+08:00")
        late = _complete_late_november_bench(repo, session, draft)
        assert _report(repo, seeded, "2026-11", "2026-12-03T00:00:00+08:00") == first
        revised = _report(repo, seeded, "2026-11", "2026-12-03T00:00:00+08:00", mode="retrospective")
        assert revised["archive_kind"] == "custom" and revised["report_id"] != first["report_id"]
        action = _actions(revised)[BENCH]
        assert action["prior_observation"]["source_id"] == first["report_id"]
        assert action["status"] == "observed_rise"
        assert action["followup"]["record_ids"] == [late["set_uuid"]]
        assert action["baseline"]["date"] == "2026-11-29"
        december = _report(repo, seeded, "2026-12", "2026-12-04T00:00:00+08:00")
        latest = _actions(december)[BENCH]
        assert latest["prior_observation"]["source_id"] == first["report_id"]
        assert revised["report_id"] not in december["history_basis"]["issues"]
        assert latest["prior_observation"]["baseline"]["date"] == "2026-11-25"
        assert load_report(repo, first["report_id"])["markdown"] == first["markdown"]
