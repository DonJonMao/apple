"""The published v3 inputs must remain reachable through the real services."""
from contextlib import closing
from datetime import datetime

from healthzip.db.repository import Repository
from healthzip.science.contracts import instant
from healthzip.training.service import TrainingService
from tests.monthly_report_v3_fixture import CUTOFF, DAYS, ORDER, seed_monthly_v3
from tests.muscle_judgment_fixture import BENCH, INCLINE


def test_core_fixture_separates_current_plan_from_actuals(tmp_path):
    with closing(Repository(tmp_path / "core.sqlite3")) as repo:
        fixture = seed_monthly_v3(repo)
        service = TrainingService(repo)
        rows = service.history_as_of(cutoff_time=CUTOFF, include_incomplete=True)
        completed = [row for row in rows if row.get("completion_state") == "completed"]
        november = [row for row in completed if str(row.get("ended_at", "")).startswith("2026-11")]
        assert len(completed) == 24 and len(november) == 18
        assert len({row["session_id"] for row in november}) == 6
        plan = service.get_session(fixture["plan_session_id"])
        assert plan["session_status"] == "in_progress"
        assert tuple(item["catalog_id"] for item in plan["exercises"]) == ORDER
        assert sum(len(item["sets"]) for item in plan["exercises"]) == 3
        assert all(row["completion_state"] == "draft" for item in plan["exercises"] for row in item["sets"])
        assert all(item["planned"]["sets"][0].get("rir") is None for item in plan["exercises"])
        assert fixture["analysis"]["selection_context"]["report_plan_session_id"] == plan["id"]
        assert len(fixture["sleep"]) == 8
        assert len([row for row in fixture["sleep"] if row["training_date"].startswith("2026-11")]) == 6
        assert all(instant(row["available_at"]) < instant(row["training_date"] + "T18:00:00+08:00")
                   for row in fixture["sleep"])
        expected = (8, 9, 10, 12, 10, 8)
        for exercise in (BENCH, INCLINE):
            assert tuple(fixture["sessions"][day]["records"][exercise]["reps"] for day in DAYS[2:]) == expected
        assert all(item["condition"]["reference_protocol"].get("rest_protocol") is None for item in plan["exercises"])


def test_non_sleep_variants_change_only_body_inputs(tmp_path):
    fixtures = []
    for case in ("M07", "M08", "M09"):
        with closing(Repository(tmp_path / (case + ".sqlite3"))) as repo:
            item = seed_monthly_v3(repo, case)
            assert item["sleep"] == []
            assert repo.one("SELECT COUNT(*) AS n FROM health_sample WHERE canonical_type='sleep_stage'")["n"] == 0
            assert all(instant(row["available_at"]) <= instant(CUTOFF) for row in item["rhr"])
            fixtures.append(item)
    actuals = [[(day, {exercise: row["reps"] for exercise, row in session["records"].items()})
                for day, session in item["sessions"].items()] for item in fixtures]
    assert actuals[0] == actuals[1] == actuals[2]
    assert fixtures[0]["rhr"] == []
    joint = {row["date"]: row["value"] for row in fixtures[1]["rhr"]}
    opposite = {row["date"]: row["value"] for row in fixtures[2]["rhr"]}
    assert len(joint) == len(opposite) == 58
    assert [joint[day] for day in DAYS[-2:]] == [68, 70]
    assert [opposite[day] for day in DAYS[-2:]] == [60, 60]
    assert opposite["2026-11-10"] == 70
    assert min(datetime.fromisoformat(row["measured_at"]) for row in fixtures[1]["rhr"]).date().isoformat() == "2026-10-04"


def test_no_plan_variant_does_not_mint_a_current_plan(tmp_path):
    with closing(Repository(tmp_path / "no-plan.sqlite3")) as repo:
        fixture = seed_monthly_v3(repo, with_plan=False)
        assert fixture["plan_session_id"] is None and fixture["template"] is None
        assert fixture["analysis"]["selection_context"] == {}
        assert TrainingService(repo).list_templates() == []
