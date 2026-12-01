"""Independent counterexamples for complete nights and comparable training gaps."""
import json
from contextlib import closing
from datetime import datetime

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from tests.product_refresh_fixture import training_session
from tests.science.test_sleep_strength import calculate, first
from tests.sleep_strength_fixture import make_sleep_strength


def declaration_completeness(path, date, complete):
    with closing(Repository(path)) as repo:
        rows = repo.rows("SELECT revision_id,payload_json FROM source_revision WHERE table_name='health_sample'")
        for row in rows:
            payload = json.loads(row["payload_json"])
            if not str(payload.get("source_record_id", "")).endswith("sleep-" + date):
                continue
            metadata = json.loads(payload["metadata_json"])
            if complete == "missing":
                metadata["sleep_episode"].pop("complete")
            else:
                metadata["sleep_episode"]["complete"] = complete
            payload["metadata_json"] = json.dumps(metadata)
            repo.conn.execute("UPDATE source_revision SET payload_json=? WHERE revision_id=?",
                (json.dumps(payload), row["revision_id"]))
        repo.conn.commit()


@pytest.mark.parametrize("complete", [False, "missing"])
def test_main_sleep_fragments_remain_visible_without_whole_night_comparison(tmp_path, complete):
    complete_path, fragment_path = tmp_path / "complete.sqlite3", tmp_path / "fragment.sqlite3"
    complete_fields = make_sleep_strength(complete_path)
    fragment_fields = make_sleep_strength(fragment_path)
    declaration_completeness(fragment_path, "2026-11-17", complete)
    original = first(calculate(complete_path, complete_fields))
    changed = calculate(fragment_path, fragment_fields)
    groups = changed["value"]["groups"]
    assert original["groups"]["shorter"]["session_count"] == 3
    assert original["distinct_sleep_nights"] == 6
    partial = next(g for g in groups if any(r["date"] == "2026-11-17" for r in g["rows"]))
    row = next(r for r in partial["rows"] if r["date"] == "2026-11-17")
    assert row["sleep_classification"] == "main"
    assert row["sleep_episode_complete"] is (False if complete is False else None)
    assert row["sleep_minutes"] == 355 and row["reps"] == 10 and row["record_refs"]
    assert partial["distinct_sleep_nights"] == 0
    assert "该次主睡眠记录到 355 分钟，整夜时长未知" in row["sleep_observation_text"]
    assert partial["complete_main_sleep_count"] == partial["distinct_sleep_nights"] == 0
    assert partial["groups"]["shorter"]["session_count"] == 0
    assert partial["groups"]["typical"]["session_count"] == 0
    assert not partial["counterexamples"] and not partial["support"]
    assert "前夜睡得比自己平时短" not in partial["summary"]
    assert "整夜时长未知" in partial["summary"]
    assert sum(g["complete_main_sleep_count"] for g in groups) == 5
    assert changed["valid_n"] == changed["total_n"] == 6


def test_comparable_gap_uses_training_without_sleep_while_pair_gap_is_explicit(tmp_path):
    path = tmp_path / "gap.sqlite3"
    fields = make_sleep_strength(path)
    with closing(Repository(path)) as repo:
        row = repo.one("SELECT id FROM health_sample WHERE source_record_id LIKE '%sleep-2026-11-06'")
        repo.conn.execute("DELETE FROM source_revision WHERE table_name='health_sample' AND record_id=?", (row["id"],))
        repo.conn.execute("DELETE FROM health_sample WHERE id=?", (row["id"],))
        repo.conn.commit()
    group = first(calculate(path, fields))
    tenth = next(r for r in group["rows"] if r["date"] == "2026-11-10")
    assert tenth["previous_comparable_session_elapsed_hours"] == 96
    assert tenth["previous_sleep_paired_session_elapsed_hours"] == 168
    assert group["candidate_session_count"] == 6 and group["paired_session_count"] == 5
    assert any(e["date"] == "2026-11-06" and e["reason"] == "no_sleep_event_ended_in_pretraining_24_elapsed_hours" for e in group["exclusions"])
    assert len(group["comparable_training_sessions"]) == 6


def test_sparse_reference_is_named_by_its_actual_observations(tmp_path):
    path = tmp_path / "sparse.sqlite3"
    fields = make_sleep_strength(path, flat=True)
    with closing(Repository(path)) as repo:
        rows = repo.rows("SELECT revision_id,payload_json FROM source_revision WHERE table_name='health_sample'")
        for row in rows:
            payload = json.loads(row["payload_json"])
            day = str(payload.get("source_record_id", ""))[-10:]
            if day < "2026-11-03" and day not in {"2026-11-01", "2026-11-02"}:
                repo.conn.execute("DELETE FROM source_revision WHERE revision_id=?", (row["revision_id"],))
        repo.conn.commit()
    group = first(calculate(path, fields, cutoff="2026-11-04T23:00:00+08:00"))
    reference = group["rows"][0]["reference"]
    assert reference["recorded_days"] == 2
    assert "平时" not in group["summary"] and "典型" not in group["summary"]
    assert "有效2日／28日" in reference["coverage_text"]
    assert "已记录的 2 次参考" in group["summary"]


def test_shared_complete_night_and_missing_sleep_keep_distinct_counts(tmp_path):
    path = tmp_path / "counts.sqlite3"
    fields = make_sleep_strength(path)
    with closing(Repository(path)) as repo:
        training_session(TrainingService(repo), datetime.fromisoformat("2026-11-17T12:00:00+08:00"), 10, extra_sets=False)
        training_session(TrainingService(repo), datetime.fromisoformat("2026-11-18T18:00:00+08:00"), 10, extra_sets=False)
        rows = repo.rows("SELECT revision_id,payload_json FROM source_revision WHERE table_name='health_sample'")
        for row in rows:
            if "sleep-2026-11-18" in row["payload_json"]:
                repo.conn.execute("DELETE FROM source_revision WHERE revision_id=?", (row["revision_id"],))
        repo.conn.commit()
    group = first(calculate(path, fields))
    assert group["candidate_session_count"] == 8
    assert group["paired_session_count"] == 7
    assert group["complete_main_sleep_count"] == group["distinct_sleep_nights"] == 6
    assert group["partial_sleep_session_count"] == 0
    assert len(group["comparable_training_sessions"]) == 8
