"""Normal report creation, reading and export over independent source imports."""
import json
from contextlib import closing
from copy import deepcopy

import pytest

from healthzip.db.repository import Repository
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import audit_bundle, read_multi_period, reconstruct_report
from tests.sleep_strength_fixture import CUTOFF, make_sleep_strength
from tests.synthetic_arrival import fixture_sql


@pytest.mark.parametrize("period", ["week", "month"])
@pytest.mark.parametrize("flat", [False, True], ids=["six-session", "three-identical"])
def test_normal_frozen_report_answers_sleep_question_and_reconstructs(tmp_path, period, flat):
    path = tmp_path / "synthetic.sqlite3"
    fields = make_sleep_strength(path, flat=flat)
    with closing(Repository(path)) as repo:
        report = create_report(repo, fields, period=period, knowledge_root=tmp_path / "missing")
        compact = report["multi_period"]["sleep_strength"]["value"]["groups"]
        full = read_multi_period(repo, report)
        group, = full["sleep_strength"]["value"]["groups"]
        expected = {"paired_sessions": 3 if flat else 6, "distinct_nights": 3 if flat else 6,
            "shorter_reps": [10, 10] if flat else [9, 8, 10],
            "typical_reps": [10] if flat else [10, 11, 10], "median_difference": 0 if flat else -1,
            "counterexample_dates": ["2026-11-03", "2026-11-17"] if flat else ["2026-11-17"]}
        assert group["candidate_session_count"] == group["paired_session_count"] == expected["paired_sessions"]
        assert group["distinct_sleep_nights"] == expected["distinct_nights"]
        assert group["groups"]["shorter"]["reps"] == expected["shorter_reps"]
        assert group["groups"]["typical"]["reps"] == expected["typical_reps"]
        assert group["median_difference"] == expected["median_difference"]
        assert [r["date"] for r in group["counterexamples"]] == expected["counterexample_dates"]
        assert compact[0]["fact_id"] == group["fact_id"]
        assert "rows" not in compact[0]
        assert group["summary"] in report["markdown"]
        assert all(r["date"] in report["markdown"] for r in group["rows"])
        assert all(r["known_before_training"] is True for r in group["rows"])
        if period == "week":
            current, = full["sleep_strength_current"]["value"]["groups"]
            assert current["paired_session_count"] == (1 if flat else 2)
            assert {r["date"] for r in current["rows"]} == ({"2026-11-17"} if flat else {"2026-11-17", "2026-11-20"})
        receipt = report["sleep_strength_evidence"]["sleep_strength"]
        assert receipt["personal_cause_allowed"] is False
        assert receipt["numeric_training_decision_allowed"] is False
        assert receipt["status"] in {"partial_answer", "descriptive_answer"}
        assert next(c for c in receipt["checks"] if c["check"] == "personal_pairing")["status"] == "described"
        original = deepcopy(report)
        detailed = load_report(repo, report["report_id"], include_details=True)
        exported = json.loads(json.dumps(audit_bundle(repo, report["report_id"])))
        assert reconstruct_report(exported) == detailed
        # A later source correction has its own visibility. It cannot rewrite
        # the issued document or fill its old evidence with current records.
        row = repo.one("SELECT * FROM source_revision WHERE table_name='health_sample' ORDER BY revision_id LIMIT 1")
        changed = json.loads(row["payload_json"])
        changed["category_value"] = "HKCategoryValueSleepAnalysisAwake"
        fixture_sql(repo.conn, "INSERT INTO source_revision(table_name,record_id,available_at,payload_json,temporal_provenance) VALUES(?,?,?,?,?)",
            ("health_sample", row["record_id"], "2026-11-23T08:00:00+08:00", json.dumps(changed), "synthetic_late_correction"))
        repo.conn.commit()
        assert load_report(repo, report["report_id"]) == original
        assert read_multi_period(repo, report) == full
        assert reconstruct_report(exported) == detailed
        assert repo.one("SELECT COUNT(*) FROM review_action")[0] == 0


def test_calendar_boundary_has_no_invented_current_observation_window(tmp_path):
    path = tmp_path / "synthetic.sqlite3"
    fields = make_sleep_strength(path)
    fields["cutoff_time"] = "2026-11-23T00:00:00+08:00"
    with closing(Repository(path)) as repo:
        report = create_report(repo, fields, period="week", knowledge_root=tmp_path / "missing")
        full = read_multi_period(repo, report)
        assert full["sleep_strength_current"] is None
        assert full["sleep_strength_current_scope"]["status"] == "no_elapsed_current_period"
        assert full["sleep_strength"]["value"]["groups"][0]["paired_session_count"] == 6
        assert report["cutoff_time"] != CUTOFF
