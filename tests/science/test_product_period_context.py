"""Product-period observations and separately scoped exploratory associations.

All records are synthetic. These checks establish software behavior, not
personal prediction accuracy, device validity, or training-prescription value.
"""

import copy
import json
from contextlib import closing
from datetime import timedelta

from healthzip.analytics.body_metrics import analyze_questions
from healthzip.analytics.body_questions import sleep_sdnn_associations
from healthzip.db.repository import Repository
from healthzip.science.contracts import canonical_hash, instant
from tests.science.test_repair_association_training import association_inputs
from tests.synthetic_arrival import fixture_sql


def write_pairs(repo, *, n=90, source="独立设备甲"):
    episodes, points = association_inputs(4.3, n=n, source=source)
    identity = 0
    for episode, point in zip(episodes, next(iter(points.values()))):
        for metric, at, end, value in (
            ("sleep_stage", episode["event_start"], episode["event_end"], None),
            ("hrv_sdnn_ms", point["observed_at"], point["observations"][0]["end"], point["value"]),
        ):
            identity += 1
            unit = "category" if metric == "sleep_stage" else "ms"
            row = {
                "id": identity, "canonical_type": metric, "raw_type": metric,
                "normalized_value": value, "raw_value": str(value),
                "normalized_unit": unit, "raw_unit": unit,
                "category_value": "HKCategoryValueSleepAnalysisAsleepUnspecified"
                if metric == "sleep_stage" else None,
                "start_utc": at, "end_utc": end,
                "source_name": source, "device": "设备 " + source, "source_version": "test-3",
                "metadata_json": json.dumps({"protocol_id": "晨起坐姿", "posture": "seated",
                                             "sampling_mode": "active"}),
                "record_status": "active",
            }
            fixture_sql(repo.conn,
                "INSERT INTO source_revision(table_name,record_id,available_at,payload_json,temporal_provenance) "
                "VALUES('health_sample',?,?,?,'synthetic')", (identity, end, json.dumps(row)))
    repo.conn.commit()


def test_week_keeps_three_period_pairs_and_fits_predeclared_history(tmp_path):
    with closing(Repository(tmp_path / "synthetic-association.sqlite3")) as repo:
        write_pairs(repo)
        question = analyze_questions(repo, question_ids=["W6"], period="week",
            window_start="2024-04-15T00:00:00+08:00", window_end="2024-04-18T00:00:00+08:00",
            cutoff_time="2024-04-18T00:00:00+08:00", source_filter=["独立设备甲"])[0]
        association = question["association"]
        assert association["status"] == "descriptive_only"
        assert association["groups"][0]["identity"]["paired_dates"] == 3
        assert [p["date"] for p in association["groups"][0]["pairs"]] == [
            "2024-04-15", "2024-04-16", "2024-04-17"]
        assert association["report_period"]["status"] == "common_observation_only"
        assert association["report_period"]["minimum_comparable_dates_for_model"] == 10
        history = association["exploratory_history"]
        assert history["scope"]["preset_weeks"] == 8
        assert history["scope"]["start"].startswith("2024-02-22")
        assert history["groups"][0]["status"] == "estimated"
        assert history["groups"][0]["identity"]["paired_dates"] == 56
        assert "实际 56 个配对日" in history["label"]
        assert "本期" in question["observation"] and "3 个已配对日期" in question["observation"]
        assert all(instant(p["sdnn_first"]) >= instant(p["sleep_end"])
                   for p in history["groups"][0]["pairs"])
        assert "未完整控制" in history["model_scope_limitation"]


def test_w6_only_never_loads_training_or_action_history(tmp_path, monkeypatch):
    from healthzip.analytics import body_questions

    def forbidden(*args, **kwargs):
        raise AssertionError("unrelated history read")

    for name in ("_training", "visible_goal_actions", "action_observations"):
        monkeypatch.setattr(body_questions, name, forbidden)
    with closing(Repository(tmp_path / "synthetic-narrow.sqlite3")) as repo:
        write_pairs(repo)
        result = analyze_questions(repo, question_ids=["W6"], period="week",
            window_start="2024-04-15T00:00:00+08:00", window_end="2024-04-18T00:00:00+08:00",
            cutoff_time="2024-04-18T00:00:00+08:00")[0]
        assert result["association"]["exploratory_history"]["groups"]


def test_w4_default_has_no_goal_action_dependency_or_write(tmp_path, monkeypatch):
    from healthzip.analytics import body_questions

    def forbidden(*args, **kwargs):
        raise AssertionError("removed product action read")

    monkeypatch.setattr(body_questions, "visible_goal_actions", forbidden)
    monkeypatch.setattr(body_questions, "action_observations", forbidden)
    with closing(Repository(tmp_path / "synthetic-no-action.sqlite3")) as repo:
        before = repo.conn.total_changes
        question = analyze_questions(repo, question_ids=["W4"],
            window_start="2024-04-15T00:00:00+08:00", window_end="2024-04-18T00:00:00+08:00",
            cutoff_time="2024-04-18T00:00:00+08:00")[0]
        assert repo.conn.total_changes == before
        assert not question["action_reviews"] and question["goal_context"] is None
        assert "行动" not in question["observation"] and "目标" not in question["observation"]


def test_unknown_protocol_and_multisource_conflict_downgrade_with_raw_records():
    episodes, points = association_inputs(4.3, n=24)
    stream, days = next(iter(points.items()))
    unknown = (stream[0], stream[1], "context:posture-only", stream[3])
    result = sleep_sdnn_associations(episodes, {unknown: days}, timezone_name="Asia/Shanghai")
    assert result["groups"][0]["status"] == "descriptive_only"
    assert len(result["groups"][0]["pairs"]) == 24
    assert "协议未知" in result["groups"][0]["reason"]
    conflicts = []
    for e in episodes:
        for name in ("sleep-A", "sleep-B"):
            conflicts.append({**e, "protocol": (name, "sleep device", "sleep protocol", "1"),
                              "episode_id": name + e["episode_id"]})
    result = sleep_sdnn_associations(conflicts, points, timezone_name="Asia/Shanghai")
    assert not result["groups"]
    assert result["coverage"]["unmatched_observations"] == 24
    assert result["coverage"]["unmatched_reasons"] == {"可选睡眠来源不唯一": 24}
    assert all(p["source_record_id"] for p in result["unmatched"])
    assert [p["value"] for p in result["raw_sdnn_observations"]] == [p["value"] for p in days]
    assert all(p["start"] and p["end"] and p["source_record_id"]
               for p in result["raw_sdnn_observations"])
    assert len(result["raw_sleep_events"]) == 48


def test_missing_dates_preserve_actual_gaps_and_no_zero_imputation():
    episodes, points = association_inputs(-3.7, n=132)
    stream, days = next(iter(points.items()))
    retained = [p for i, p in enumerate(days) if i % 13 not in {3, 4, 5}]
    result = sleep_sdnn_associations(episodes, {stream: retained}, timezone_name="Asia/Shanghai")
    group = result["groups"][0]
    assert group["direction"] == "negative" and group["status"] == "estimated"
    assert len(group["pairs"]) == len(retained)
    assert group["diagnostics"]["max_gap_days"] == 4
    assert {p["date"] for p in group["pairs"]} == {p["date"] for p in retained}
    assert all(p["value"] != 0 for p in group["pairs"])


def test_recent_sleep_event_not_renamed_whole_night_and_main_scope_separate():
    episodes, points = association_inputs(4.3, n=24)
    stream, days = next(iter(points.items()))
    nap = copy.deepcopy(episodes[0])
    nap.update(event_start=days[0]["observations"][0]["start"], value=30,
               episode_id="synthetic-nap", classification="nap")
    nap["event_start"] = (instant(nap["event_start"]) - timedelta(minutes=45)).isoformat()
    nap["event_end"] = (instant(nap["event_start"]) + timedelta(minutes=30)).isoformat()
    # The most recently ended event is a recorded nap, never a whole night.
    result = sleep_sdnn_associations(episodes + [nap], {stream: days}, timezone_name="Asia/Shanghai")
    pair = result["groups"][0]["pairs"][0]
    assert pair["episode_id"] == "synthetic-nap" and pair["sleep_hours"] == .5
    assert pair["sleep_classification"] == "nap" and not pair["sleep_episode_complete"]
    declared = [{**e, "classification": "main", "episode_complete": True} for e in episodes]
    # Declarations are explicit synthetic inputs; ordinary inferred events keep
    # their original identity and do not acquire a main-sleep definition.
    result = sleep_sdnn_associations(declared[:12] + episodes[12:], points,
                                     timezone_name="Asia/Shanghai")
    assert {g["identity"]["sleep_definition"] for g in result["groups"]} == {
        "declared_main_sleep", "observed_sleep_event"}


def test_same_cutoff_unchanged_when_later_records_become_available(tmp_path):
    with closing(Repository(tmp_path / "synthetic-cutoff.sqlite3")) as repo:
        write_pairs(repo, n=75)
        arguments = dict(question_ids=["W6"], period="week",
            window_start="2024-04-15T00:00:00+08:00", window_end="2024-04-18T00:00:00+08:00",
            cutoff_time="2024-04-18T00:00:00+08:00")
        before = analyze_questions(repo, **arguments)[0]
        original_hash = canonical_hash(before)
        # A late correction at the same event date is invisible at the old cutoff.
        row = json.loads(repo.one("SELECT payload_json FROM source_revision WHERE record_id='150'")[0])
        row["normalized_value"] = 999
        fixture_sql(repo.conn,
            "INSERT INTO source_revision(table_name,record_id,available_at,payload_json,temporal_provenance) "
            "VALUES('health_sample','150','2024-04-22T00:00:00+08:00',?,'synthetic')", (json.dumps(row),))
        repo.conn.commit()
        assert canonical_hash(analyze_questions(repo, **arguments)[0]) == original_hash
