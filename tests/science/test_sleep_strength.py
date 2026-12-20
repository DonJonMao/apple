"""Independent arithmetic expectations for the predeclared sleep/reps question."""
import json
from contextlib import closing
from copy import deepcopy
from datetime import datetime

import pytest

from healthzip.analytics.sleep_strength import build_sleep_strength
from healthzip.db.repository import Repository
from healthzip.science.contracts import Window
from healthzip.science.state import observed_sleep_episodes
from healthzip.training.service import TrainingService
from healthzip.workflows.multi_period import build_multi_period
from tests.sleep_strength_fixture import CUTOFF, START, import_sleep, make_sleep_strength
from tests.synthetic_arrival import fixture_sql


def calculate(path, fields, *, start=START, cutoff=CUTOFF):
    with closing(Repository(path)) as repo:
        multi = build_multi_period(repo, {**fields, "cutoff_time": cutoff}, period="week")
        sessions = TrainingService(repo).sessions_as_of(cutoff_time=cutoff)
        return build_sleep_strength(repo, multi["strength"], sessions, window_start=start,
            window_end=cutoff, cutoff_time=cutoff, timezone_name="Asia/Shanghai")


def first(metric):
    return metric["value"]["groups"][0]


def test_six_actual_sessions_have_six_nights_and_descriptive_counterexample(tmp_path):
    path = tmp_path / "six.sqlite3"
    fields = make_sleep_strength(path)
    metric = calculate(path, fields)
    group = first(metric)
    assert metric["data_status"] == "valid" and metric["evidence_status"] == "descriptive"
    assert metric["valid_n"] == metric["total_n"] == 6
    assert group["candidate_session_count"] == group["paired_session_count"] == group["distinct_sleep_nights"] == 6
    assert group["groups"]["shorter"]["reps"] == [9, 8, 10]
    assert group["groups"]["typical"]["reps"] == [10, 11, 10]
    assert group["groups"]["shorter"]["median_reps"] == 9
    assert group["groups"]["typical"]["median_reps"] == 10
    assert group["median_difference"] == -1
    assert [p["date"] for p in group["counterexamples"]] == ["2026-11-17"]
    assert len(group["adjacent_changes"]) == 5
    # First prior 28 nights: sorted values 430x6,440x6,450x6,460x5,470x5
    # (including 11/1-2 drops the earliest Oct dates): direct independent
    # inclusive percentiles, not the production classification as fixture input.
    reference = group["rows"][0]["reference"]
    assert reference["recorded_days"] == 28
    assert reference["value"] == 450
    assert reference["quartiles"] == [440, 450, 460]
    assert [r["reference"]["quartiles"] for r in group["rows"]] == [
        [440, 450, 460], [440, 450, 460], [440, 450, 460],
        [440, 450, 460], [440, 450, 460], [437.5, 450, 460]]
    assert [r["reference"]["difference_from_median_minutes"] for r in group["rows"]] == [-105, 5, -100, 5, -95, 5]
    assert group["rows"][0]["sleep_classification"] == "main"
    assert all(r["known_before_training"] and r["rir"] == 2 for r in group["rows"])
    assert all(r["sleep_source_record_ids"] and r["record_refs"] and r["sleep_source_revisions"] for r in group["rows"])
    assert "−已记录参考范围）-1 次" in group["summary"]
    assert "2026-11-17" in group["summary"]
    assert calculate(path, fields) == metric


def test_three_identical_repetition_outcomes_are_substantively_described(tmp_path):
    path = tmp_path / "flat.sqlite3"
    fields = make_sleep_strength(path, flat=True)
    group = first(calculate(path, fields))
    assert group["candidate_session_count"] == group["distinct_sleep_nights"] == 3
    assert group["groups"]["shorter"]["reps"] == [10, 10]
    assert group["median_difference"] == 0
    assert len(group["adjacent_changes"]) == 2
    assert "这些场次都是 30 kg × 10 次，记录的 RIR 都是 2" in group["summary"]
    assert "其中 2 场前夜完整主睡眠比本人同口径已记录参考短，这些场次也都做了 10 次" in group["summary"]
    assert any("次数无变异" in limit for limit in group["limitations"])


def test_unclassified_events_do_not_become_nights_or_previous_night_prose(tmp_path):
    path = tmp_path / "unclassified.sqlite3"
    fields = make_sleep_strength(path, flat=True)
    with closing(Repository(path)) as repo:
        for row in repo.rows("SELECT revision_id,payload_json FROM source_revision WHERE table_name='health_sample'"):
            payload = json.loads(row["payload_json"])
            metadata = json.loads(payload.get("metadata_json") or "{}")
            metadata.pop("sleep_episode", None)
            payload["metadata_json"] = json.dumps(metadata)
            repo.conn.execute("UPDATE source_revision SET payload_json=? WHERE revision_id=?",
                (json.dumps(payload), row["revision_id"]))
        repo.conn.commit()
    group = first(calculate(path, fields))
    assert group["sleep_definition"] == "unclassified"
    assert group["distinct_sleep_nights"] is None and group["distinct_sleep_events"] == 3
    assert group["groups"]["shorter"]["distinct_sleep_nights"] is None
    assert group["groups"]["shorter"]["distinct_sleep_events"] == 2
    assert "前夜" not in group["summary"] and "睡眠夜" not in group["summary"]
    assert "未分类睡眠" in group["summary"] and "未确认主睡眠" in group["summary"]


def test_current_week_has_only_its_actual_sessions_and_shared_night_is_not_two_nights(tmp_path):
    path = tmp_path / "week.sqlite3"
    fields = make_sleep_strength(path)
    group = first(calculate(path, fields, start="2026-11-16T00:00:00+08:00"))
    assert group["paired_session_count"] == group["distinct_sleep_nights"] == 2
    with closing(Repository(path)) as repo:
        from tests.product_refresh_fixture import training_session
        training_session(TrainingService(repo), datetime.fromisoformat("2026-11-17T12:00:00+08:00"), 10, extra_sets=False)
    group = first(calculate(path, fields, start="2026-11-16T00:00:00+08:00"))
    assert group["paired_session_count"] == 3 and group["distinct_sleep_nights"] == 2
    assert group["groups"]["shorter"]["session_count"] == 2
    assert group["groups"]["shorter"]["distinct_sleep_nights"] == 1


def test_many_work_sets_do_not_inflate_session_or_night_denominators(tmp_path):
    path = tmp_path / "sets.sqlite3"
    fields = make_sleep_strength(path, extra_sets=True)
    metric = calculate(path, fields)
    assert len(metric["value"]["groups"]) == 3
    assert metric["valid_n"] == 18
    assert all(g["candidate_session_count"] == g["paired_session_count"] == g["distinct_sleep_nights"] == 6 for g in metric["value"]["groups"])
    for first, second, third in zip(*(g["rows"] for g in metric["value"]["groups"]), strict=True):
        assert first["session_id"] == second["session_id"] == third["session_id"]
        for field in ("reference", "sleep_24h_source_record_ids"):
            assert first[field] == second[field] == third[field]
            assert first[field] is not second[field] and first[field] is not third[field]
        assert first["sleep_24h_observed_minutes"] == second["sleep_24h_observed_minutes"] == third["sleep_24h_observed_minutes"]


def test_sleep_ending_previous_local_date_is_still_pretraining(tmp_path):
    path = tmp_path / "midnight.sqlite3"
    fields = make_sleep_strength(path, training_hour=0)
    group = first(calculate(path, fields))
    assert group["paired_session_count"] == 6
    assert all(r["sleep_date"] < r["date"] for r in group["rows"])


def test_late_arrival_allowed_in_later_review_marked_unknown_at_training(tmp_path):
    path = tmp_path / "late.sqlite3"
    fields = make_sleep_strength(path)
    with closing(Repository(path)) as repo:
        row = repo.one("SELECT id FROM health_sample WHERE source_record_id LIKE '%sleep-2026-11-17'")
        fixture_sql(repo.conn, "UPDATE source_revision SET available_at='2026-11-18T09:00:00+08:00' WHERE table_name='health_sample' AND record_id=?", (row["id"],))
        repo.conn.commit()
    metric = calculate(path, fields)
    late = next(r for r in first(metric)["rows"] if r["date"] == "2026-11-17")
    assert late["known_before_training"] is False
    early = calculate(path, fields, cutoff="2026-11-17T17:55:00+08:00")
    assert all("2026-11-17" != e["date"] for e in early["value"]["sleep_episodes"])


def test_migration_with_unknown_historical_visibility_does_not_forge_known_absence(tmp_path):
    path = tmp_path / "migration.sqlite3"
    fields = make_sleep_strength(path)
    with closing(Repository(path)) as repo:
        row = repo.one("SELECT id FROM health_sample WHERE source_record_id LIKE '%sleep-2026-11-17'")
        repo.conn.execute("UPDATE source_revision SET temporal_provenance='observed_at_migration_historical_visibility_unknown' WHERE table_name='health_sample' AND record_id=?", (row["id"],))
        repo.conn.commit()
    group = first(calculate(path, fields))
    assert next(r for r in group["rows"] if r["date"] == "2026-11-17")["known_before_training"] is None


def test_multiple_instances_and_missing_rir_preserve_original_records(tmp_path):
    path = tmp_path / "unknown.sqlite3"
    fields = make_sleep_strength(path)
    with closing(Repository(path)) as repo:
        multi = build_multi_period(repo, fields, period="week")
        series = deepcopy(multi["strength"])
        series[0]["points"][0]["comparison_eligible"] = False
        series[0]["points"][1]["rir"] = None
        metric = build_sleep_strength(repo, series, TrainingService(repo).sessions_as_of(cutoff_time=CUTOFF),
            window_start=START, window_end=CUTOFF, cutoff_time=CUTOFF)
    group = first(metric)
    assert group["candidate_session_count"] == 6 and group["paired_session_count"] == 5
    assert group["exclusions"][0]["reason"] == "physical_condition_or_original_position_not_uniquely_comparable"
    assert any(r["rir"] is None for r in group["rows"])
    assert any("RIR 缺失" in limit for limit in group["limitations"])


def test_only_calendar_date_does_not_become_a_pretraining_exposure(tmp_path):
    path = tmp_path / "date-only.sqlite3"
    fields = make_sleep_strength(path)
    with closing(Repository(path)) as repo:
        import_sleep(repo, datetime.fromisoformat("2026-11-17T00:00:00+08:00"), 355,
            time_precision="calendar_day")
    group = first(calculate(path, fields))
    assert group["candidate_session_count"] == 6 and group["paired_session_count"] == 5
    assert not any(r["date"] == "2026-11-17" for r in group["rows"])
    assert any(e["reason"] == "sleep_time_precision_unknown_direction_not_identifiable" for e in group["exclusions"])


def test_conflicting_source_is_separate_and_never_adds_independent_sessions(tmp_path):
    path = tmp_path / "sources.sqlite3"
    fields = make_sleep_strength(path)
    with closing(Repository(path)) as repo:
        import_sleep(repo, datetime.fromisoformat("2026-11-17T00:00:00+08:00"), 480,
            source="合成第二设备", namespace="synthetic-second-exporter", device="synthetic-second-watch")
    metric = calculate(path, fields)
    groups = metric["value"]["groups"]
    assert len(groups) == 2
    assert sorted(g["paired_session_count"] for g in groups) == [1, 6]
    assert metric["valid_n"] == metric["n_sessions"] == 6
    assert len({tuple(g["sleep_source_identity"]) for g in groups}) == 2
    assert any(e["source_conflicts"] for e in metric["value"]["sleep_episodes"])
    secondary = next(g for g in groups if g["paired_session_count"] == 1)
    assert "个人参考不足组 1 场／1 夜，实际次数 [10.0] 次" in secondary["summary"]


def test_longer_sleep_group_remains_in_the_user_summary(tmp_path):
    path = tmp_path / "longer.sqlite3"
    fields = make_sleep_strength(path)
    with closing(Repository(path)) as repo:
        import_sleep(repo, datetime.fromisoformat("2026-11-17T00:00:00+08:00"), 600)
    group = first(calculate(path, fields))
    assert group["groups"]["longer"]["session_count"] == 1
    assert "高于已记录参考四分位范围组 1 场／1 夜，实际次数 [10.0] 次" in group["summary"]


@pytest.mark.parametrize("start,end,expected", [
    ("2026-11-01T00:30:00-04:00", "2026-11-01T02:30:00-05:00", 180),
    ("2026-03-08T01:30:00-05:00", "2026-03-08T03:30:00-04:00", 60)])
def test_sleep_elapsed_minutes_preserve_dst_offset_transition(start, end, expected):
    row = {"id": "synthetic-dst-night", "canonical_type": "sleep_stage", "category_value": "asleep",
        "source_name": "Synthetic DST watch", "device": "synthetic-watch", "protocol_id": "synthetic-dst-v1",
        "event_start": start, "event_end": end, "available_at": end}
    episodes = observed_sleep_episodes([row], Window("2026-01-01T00:00:00-05:00", "2026-12-01T00:00:00-05:00",
        "2026-12-01T00:00:00-05:00", "America/New_York"))
    assert episodes[0]["value"] == expected
    assert len(episodes) == 1


@pytest.mark.parametrize("change", ["start", "end", "origin", "declared_at", "complete"])
def test_main_sleep_is_only_an_explicit_exact_source_declaration(tmp_path, change):
    import json

    from healthzip.analytics.body_metrics import _rows
    from healthzip.science.contracts import instant
    with closing(Repository(tmp_path / "declaration.sqlite3")) as repo:
        import_sleep(repo, datetime.fromisoformat("2026-11-03T00:00:00+08:00"), 420)
        rows = _rows(repo, "health_sample", ["sleep_stage"], instant(START), instant(CUTOFF), CUTOFF, ())
    metadata = json.loads(rows[0]["metadata_json"])
    metadata["sleep_episode"][change] = {"start": START, "end": CUTOFF, "origin": "guessed",
        "declared_at": "2026-11-03T06:59:00+08:00", "complete": "true"}[change]
    rows[0]["metadata_json"] = json.dumps(metadata)
    episode = observed_sleep_episodes(rows, Window(START, CUTOFF, CUTOFF, "Asia/Shanghai"))[0]
    assert episode["classification"] == "unclassified" and episode["episode_complete"] is None
    assert episode["completeness_basis"] == "unknown" and episode["declaration"] is None
