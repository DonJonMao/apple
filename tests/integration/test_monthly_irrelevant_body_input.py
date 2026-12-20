"""Unpaired body background cannot redirect an unchanged target observation."""
from contextlib import closing

import pytest

from healthzip.analytics.cache import clear
from healthzip.db.repository import Repository
from healthzip.importers.incremental import import_json_payload
from healthzip.workflows.dependencies import input_version
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_multi_period, read_muscle_judgment
from tests.monthly_report_v3_fixture import seed_monthly_v3
from tests.muscle_judgment_fixture import BENCH, CHEST, INCLINE
from tests.synthetic_arrival import fixture_sql


@pytest.mark.parametrize("case", ["M01", "M08"])
def test_unpaired_respiratory_import_preserves_complete_target_facts_and_actions(
        tmp_path, monkeypatch, case):
    calls = []

    def unexpected_model(*args, **kwargs):
        calls.append(True)
        pytest.fail("A factual monthly control must not request a model")

    monkeypatch.setattr("healthzip.ai.muscle_judgment._send", unexpected_model)
    monkeypatch.setattr("healthzip.ai.client.AIClient.explain", unexpected_model)
    clear()
    with closing(Repository(tmp_path / "irrelevant-body.sqlite3")) as repo:
        fixture = seed_monthly_v3(repo, case)
        options = dict(period="month", report_month="2026-11", display_count=2,
                       knowledge_root=tmp_path / "no-knowledge", include_details=True)
        original = create_report(repo, fixture["analysis"], request_id="before-background", **options)
        first = read_muscle_judgment(repo, original, CHEST)
        assert first["reason_code"] == "model_not_requested"
        original_summary = original["multi_period"]["observation_summary"]
        assert {action["exercise_id"] for action in original_summary["actions"]} == {BENCH, INCLINE}
        assert not [row for row in original["multi_period"]["raw_body_records"]
                    if row["canonical_type"] == "respiratory_rate_bpm"]
        previous_inputs = input_version(repo, None, include_sleep_selection=True, include_target_attribution=True)

        # This is a supported imported field, measured in daytime four days
        # after the last actual training. It has no sleep/training pairing or
        # reviewed task explanation in this case. Do not fabricate a paired
        # context or feed the summary a hand-built observation object.
        previous_revision = repo.one("SELECT coalesce(max(revision_id),0) FROM source_revision")[0]
        imported = import_json_payload({"samples": [{
            "type": "HKQuantityTypeIdentifierRespiratoryRate", "id": "unpaired-daytime-respiration",
            "date": "2026-11-29T12:00:00+08:00", "value": 16, "unit": "count/min",
            "source": "Synthetic unrelated daytime respiration", "sourceVersion": "synthetic-1",
            "device": "synthetic-respiration-device", "protocol_id": "daytime-spot-observation",
        }]}, repo, source_name="monthly-unrelated-body-control", source_kind="canonical_json")
        assert imported.status == "completed" and imported.new == 1 and imported.invalid == 0
        # Match the existing fixture's explicitly simulated historical arrival
        # clock; the public importer creates the actual sample and revision.
        revisions = repo.rows("SELECT revision_id,payload_json FROM source_revision WHERE revision_id>?",
                              (previous_revision,))
        assert len(revisions) == 1
        fixture_sql(repo.conn, "UPDATE source_revision SET available_at=? WHERE revision_id=?",
                          ("2026-11-29T12:05:00+08:00", revisions[0]["revision_id"]))
        repo.conn.commit()
        sample = repo.one("SELECT * FROM health_sample WHERE canonical_type='respiratory_rate_bpm'")
        assert sample is not None and sample["normalized_value"] == 16

        # Do not clear caches after importing: the production input versions
        # must invalidate the report and include the newly supported record.
        later = create_report(repo, fixture["analysis"], request_id="after-background", **options)
        second = read_muscle_judgment(repo, later, CHEST)
        assert later["report_id"] != original["report_id"]
        current_inputs = input_version(repo, None, include_sleep_selection=True, include_target_attribution=True)
        assert int(current_inputs["source_data_version"]) > int(previous_inputs["source_data_version"])
        background = read_multi_period(repo, later, fields=("raw_body_records", "body"))
        imported_rows = [row for row in background["raw_body_records"]
                         if row["canonical_type"] == "respiratory_rate_bpm"]
        assert len(imported_rows) == 1 and imported_rows[0]["id"] == f"health_sample:{sample['id']}"
        stream, = [series for series in background["body"] if series["metric"] == "respiratory_rate_bpm"]
        assert any(point["value"] == 16 for point in stream["points"])
        observation, = stream["points"][0]["observations"]
        assert observation["sleep_interval_match"]["status"] == "no_matching_recorded_sleep_interval"

        # These are full producer facts/actions, including source identities,
        # revisions, conditions, complete trajectories and body counterexamples.
        # No IDs, timestamps, scientific fields or action bindings are removed.
        assert first["descriptive_facts"] == second["descriptive_facts"]
        assert first["body_reference_facts"] == second["body_reference_facts"]
        assert first["observation_actions"] == second["observation_actions"]
        assert first == second
        assert original_summary == later["multi_period"]["observation_summary"]
        assert load_report(repo, original["report_id"], include_details=True) == original
        assert load_report(repo, later["report_id"], include_details=True) == later
        assert calls == []
