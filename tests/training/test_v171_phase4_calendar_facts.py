"""Calendar windows, coverage and immutable report reachability with synthetic ledgers."""
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

import pytest
from test_v171_phase1_governance import EXERCISE, approve, candidate, observation_condition
from test_v171_phase1_governance import evidence as phase1_evidence  # noqa: F401 - shared pytest fixture

from healthzip.db.repository import Repository
from healthzip.knowledge import KnowledgeWorkbench
from healthzip.training.anatomy import AnatomyReview
from healthzip.training.service import TrainingService
from healthzip.workflows.calendar_facts import read_report_day, report_day_dates
from healthzip.workflows.period_report import (
    create_report,
    load_report,
    report_identity_for_request,
)
from healthzip.workflows.report_objects import (
    audit_bundle,
    read_multi_period,
    reconstruct_report,
    save_object,
)
from tests.integration.test_review_candidate_flow import synthetic_authority
from tests.synthetic_arrival import fixture_sql

TZ = "Asia/Shanghai"
CUTOFF = "2026-07-06T12:00:00+08:00"
TARGET = "muscle.pectoralis_major"
SECOND = "psa.ex.barbell_overhead_press"
SCHEDULE = (
    ("2026-05-31T09:00:00+08:00", ((EXERCISE, 2),)),
    ("2026-06-01T09:00:00+08:00", ((EXERCISE, 2), (SECOND, 1))),
    ("2026-06-01T18:00:00+08:00", ((SECOND, 1),)),
    ("2026-06-07T09:00:00+08:00", ((EXERCISE, 1),)),
    ("2026-06-08T09:00:00+08:00", ((SECOND, 1),)),
    ("2026-06-30T23:55:00+08:00", ((EXERCISE, 2),)),
    ("2026-07-01T00:00:00+08:00", ((SECOND, 3),)),
)


@pytest.fixture
def calendar_workspace(tmp_path, monkeypatch, phase1_evidence):  # noqa: F811
    from healthzip.analytics import muscle_exposure

    def clock(value=None):
        return datetime.fromisoformat(value).isoformat() if value else now[0].isoformat()

    now = [datetime.fromisoformat("2026-05-25T12:00:00+08:00")]
    monkeypatch.setattr("healthzip.training.service.timestamp", clock)
    monkeypatch.setattr("healthzip.training.anatomy.timestamp", clock)
    # The published registry began later. The test uses an otherwise identical
    # synthetic registry effective before the required dated calendar fixture.
    registry = muscle_exposure.muscle_target_registry()
    monkeypatch.setattr(muscle_exposure, "muscle_target_registry", lambda: {
        **registry, "effective_from": "2026-05-01T00:00:00+08:00"})
    with closing(Repository(tmp_path / "phase4-report.sqlite")) as repo:
        yield repo, TrainingService(repo), now, phase1_evidence


def _approval(service, evidence, now, exercise, *, role="direct"):
    anatomy = AnatomyReview(service)
    mapping = candidate(exercise_id=exercise, mapping_id=f"synthetic.phase4.{exercise}", participation_role=role)
    anatomy.propose(mapping)
    approve(anatomy, mapping, evidence, reviewed_at=now[0].isoformat(), effective_from=now[0].isoformat())
    return mapping


def _session(service, now, condition, actions, timestamp, mappings, *, label):
    now[0] = datetime.fromisoformat(timestamp)
    session = service.start_session(label)
    sets = []
    for exercise, count in actions:
        instance = service.add_exercise(session["id"], exercise, condition,
                                       reviewed_anatomy_snapshot=mappings.get(exercise))
        for _ in range(count):
            now[0] += timedelta(seconds=20)
            saved = service.add_set(instance["id"], {"completion_state": "completed", "load_value": 40,
                                                    "load_unit": "kg", "reps": 8 + len(sets)})
            sets.append(saved)
    service.end_session(session["id"], ended_at=now[0].isoformat())
    return session["id"], sets


def _window(report, start):
    return next(period for period in report["calendar_facts"]["periods"] if period["window"]["start"].startswith(start))


def _counts(value, session_rows, indices):
    selected = [session_rows[index] for index in indices]
    training = value["training"]
    session_ids = {identity for identity, _ in selected}
    set_ids = {row["set_uuid"] for _, rows in selected for row in rows}
    assert training["actual_session_count"] == len(session_ids)
    assert training["work_set_count"] == len(set_ids)
    assert set(training["actual_session_ids"]) == session_ids
    assert set(training["work_set_ids"]) == set_ids
    return set_ids


@pytest.mark.parametrize("mapped", [True, False], ids=["approved-direct", "zero-approvals"])
def test_phase4_b1_hand_counts_use_half_open_calendar_and_exact_frozen_ids(calendar_workspace, mapped):
    repo, svc, now, evidence = calendar_workspace
    knowledge = evidence[0].root
    condition = observation_condition(svc)
    mappings = {exercise: _approval(svc, evidence, now, exercise) for exercise in (EXERCISE, SECOND)} if mapped else {}
    sessions = [_session(svc, now, condition, actions, at, mappings, label=f"S{index}")
                for index, (at, actions) in enumerate(SCHEDULE)]
    common = {"cutoff_time": CUTOFF, "timezone": TZ}
    day_report = create_report(repo, common, period="day", report_date="2026-06-01", knowledge_root=knowledge)
    week_report = create_report(repo, common, period="week", display_count=6, knowledge_root=knowledge)
    month_report = create_report(repo, common, period="month", display_count=3, knowledge_root=knowledge)
    short_month = create_report(repo, common, period="month", display_count=2, knowledge_root=knowledge)
    day = read_report_day(repo, day_report, "2026-06-01")
    assert report_day_dates(day_report) == ["2026-06-01"] and len(day["sessions"]) == 2
    assert read_report_day(repo, week_report, "2026-06-01")["training"] == day["training"]
    assert day["training"]["actual_training_day_count"] == 1
    with pytest.raises(ValueError, match="report_day_not_found"):
        read_report_day(repo, day_report, "2026-06-30")
    for fact, indices in ((day, (1, 2)), (_window(week_report, "2026-06-01"), (1, 2, 3)),
                          (_window(month_report, "2026-06-01"), (1, 2, 3, 4, 5)),
                          (_window(week_report, "2026-06-29"), (5, 6)), (_window(month_report, "2026-05-01"), (0,)),
                          (_window(month_report, "2026-07-01"), (6,))):
        expected = _counts(fact, sessions, indices)
        exposure = fact["exposure"]
        assert exposure["coverage"]["eligible_completed_work_parent_sets"] == len(expected)
        if mapped:
            chest, = [item for item in exposure["profiles"] if item["target_id"] == TARGET]
            assert set(chest["direct_parent_set_ids"]) == expected
            assert set(chest["direct_session_ids"]) == {sessions[index][0] for index in indices}
            assert chest["direct_count"] == len(expected) and chest["indirect_count"] == 0
        else:
            assert exposure["status"] == "unavailable" and exposure["profiles"] == []
    assert _window(short_month, "2026-06-01")["training"] == _window(month_report, "2026-06-01")["training"]
    assert _window(short_month, "2026-06-01")["exposure"] == _window(month_report, "2026-06-01")["exposure"]
    frozen = read_multi_period(repo, month_report, fields=("training_report_summary",))["training_report_summary"]
    reading = month_report["reading_view"]["multi_period"]["training_report_summary"]
    assert reading["training"] == frozen["training"] and reading["monthly"] == frozen["monthly"]
    assert all(line in month_report["markdown"] for line in (*reading["training"], *reading["monthly"]))
    assert any("2026-06 · 完整月" in line and "5 场 / 4 个训练日" in line for line in reading["monthly"])
    assert any("2026-07 · 未完月" in line and "3 个实际工作组 · 1 场 / 1 个训练日" in line for line in reading["monthly"])
    assert ("胸大肌直接组 3" in month_report["markdown"]) == mapped
    assert day["body"]["status"] == "unavailable" and not day["body"]["records"]
    multi = read_multi_period(repo, week_report)
    assert not any(group["rows"] for group in multi["sleep_strength"]["value"]["groups"])
    for report in (day_report, week_report, month_report):
        original = load_report(repo, report["report_id"], include_details=True)
        assert reconstruct_report(audit_bundle(repo, report["report_id"])) == original


def test_phase4_b2_partial_exposure_late_actual_and_measurement_preserve_original_report(calendar_workspace):
    repo, svc, now, evidence = calendar_workspace
    knowledge = evidence[0].root
    synthetic_authority(knowledge, "external_total_kg")
    condition = observation_condition(svc)
    mapped = _approval(svc, evidence, now, EXERCISE, role="indirect")
    sid, rows = _session(svc, now, condition, ((EXERCISE, 1), (SECOND, 1)), "2026-06-01T09:00:00+08:00",
                         {EXERCISE: mapped}, label="已记录")
    args = {"period": "day", "report_date": "2026-06-01", "knowledge_root": knowledge}
    first = create_report(repo, {"cutoff_time": "2026-06-02T12:00:00+08:00", "timezone": TZ}, **args)
    day = read_report_day(repo, first, args["report_date"])
    frozen = json.dumps(audit_bundle(repo, first["report_id"]), sort_keys=True)
    chest, = day["exposure"]["profiles"]
    assert chest["status"] == "partial" and chest["indirect_count"] == 1 and chest["direct_count"] == 0
    assert chest["indirect_parent_set_ids"] == [rows[0]["set_uuid"]]
    assert day["sessions"][0]["session_id"] == sid
    assert day["sessions"][0]["actions"][0]["goals"]["outcome_status"] == "unspecified"
    now[0] = datetime.fromisoformat("2026-06-03T10:00:00+08:00")
    svc.edit_set(rows[1]["set_uuid"], {"reps": 12}, base_revision=rows[1]["revision"])
    AnatomyReview(svc).revoke(mapped, base_revision=2, reviewer_id="Synthetic reviewer", reason="verified historical fixture")
    with closing(KnowledgeWorkbench(knowledge)) as library:
        library.theory_state("TC-progression-load-repetition-options", "0.1.0", "revoked",
                             actor="Synthetic reviewer", rationale="synthetic permission change")
    late = svc.start_session("晚到的周一训练", started_at="2026-06-01T18:00:00+08:00")
    late_action = svc.add_exercise(late["id"], EXERCISE, condition)
    late_set = svc.add_set(late_action["id"], {
        "completion_state": "completed", "reps": 9, "started_at": "2026-06-01T18:03:00+08:00",
        "ended_at": "2026-06-01T18:04:00+08:00"})
    svc.end_session(late["id"], ended_at="2026-06-01T18:10:00+08:00")
    measurement_at = "2026-06-01T08:00:00+08:00"
    raw = {"id": 505, "canonical_type": "resting_heart_rate_bpm", "normalized_value": 66,
           "normalized_unit": "count/min", "raw_value": "66", "raw_unit": "count/min",
           "source_name": "合成设备", "device": "fixture", "start_utc": measurement_at,
           "end_utc": measurement_at, "record_status": "active"}
    fixture_sql(repo.conn, "INSERT INTO source_revision(table_name,record_id,available_at,payload_json,temporal_provenance) "
                      "VALUES('health_sample',505,?,?,'synthetic')", (now[0].isoformat(), json.dumps(raw)))
    repo.conn.commit()
    later = create_report(repo, {"cutoff_time": "2026-06-04T12:00:00+08:00", "timezone": TZ}, **args)
    newer_day = read_report_day(repo, later, args["report_date"])
    assert newer_day["body"]["records"][0]["normalized_value"] == 66
    assert newer_day["body"]["records"][0]["source_revision_id"]
    assert newer_day["sessions"][0]["actions"][1]["groups"][0]["reps"] == 12
    assert any("revoked_after_exposure" in group["reason_codes"] for group in newer_day["exposure"]["parent_sets"])
    assert newer_day["training"]["actual_session_count"] == 2
    assert late_set["set_uuid"] in newer_day["training"]["work_set_ids"]
    assert newer_day["sessions"][1]["binding"]["review_id"] is None
    assert later["knowledge_signature"] != first["knowledge_signature"]
    assert later["report_id"] != first["report_id"] and later["source_run_id"] != first["source_run_id"]
    assert load_report(repo, first["report_id"])["markdown"] == first["markdown"]
    assert read_report_day(repo, load_report(repo, first["report_id"]), args["report_date"]) == day
    assert json.dumps(audit_bundle(repo, first["report_id"]), sort_keys=True) == frozen


def test_month_reading_uses_one_parent_anchor_for_segments_crossing_month_boundary(calendar_workspace):
    repo, service, now, evidence = calendar_workspace
    condition = observation_condition(service)
    approved = _approval(service, evidence, now, EXERCISE)
    now[0] = datetime.fromisoformat("2026-06-30T23:50:00+08:00")
    session = service.start_session("跨月父组")
    action = service.add_exercise(session["id"], EXERCISE, condition, reviewed_anatomy_snapshot=approved)
    base = {"completion_state": "completed", "load_value": 40, "load_unit": "kg", "reps": 8,
            "relation_kind": "drop", "relation_group_id": "same-parent"}
    now[0] = datetime.fromisoformat("2026-06-30T23:58:00+08:00")
    parent = service.add_set(action["id"], {**base, "ended_at": now[0].isoformat()})
    now[0] = datetime.fromisoformat("2026-07-01T00:04:00+08:00")
    child = service.add_set(action["id"], {**base, "load_value": 30, "parent_set_uuid": parent["set_uuid"],
                                          "ended_at": now[0].isoformat()})
    service.end_session(session["id"], ended_at=now[0].isoformat())
    report = create_report(repo, {"cutoff_time": CUTOFF, "timezone": TZ}, period="month", knowledge_root=evidence[0].root)
    june, july = (_window(report, day) for day in ("2026-06-01", "2026-07-01"))
    assert june["training"]["work_set_ids"] == [parent["set_uuid"]]
    assert july["training"]["work_set_ids"] == [child["set_uuid"]]
    chest, = june["exposure"]["profiles"]
    assert chest["direct_count"] == 1 and chest["direct_parent_set_ids"] == [parent["set_uuid"]]
    assert july["exposure"]["profiles"] == []
    assert july["exposure"]["coverage"]["eligible_completed_work_parent_sets"] == 0
    summary = report["reading_view"]["multi_period"]["training_report_summary"]
    assert not any("胸大肌直接组" in line for line in summary["training"])
    assert any("2026-07 · 未完月" in line and "1 个实际工作组 · 1 场 / 1 个训练日" in line for line in summary["monthly"])


def test_phase4_c3_atomic_report_repair_retries_same_request_and_deduplicates(calendar_workspace):
    repo, svc, _, _ = calendar_workspace
    common = {"cutoff_time": CUTOFF, "timezone": TZ}
    args = {"period": "day", "report_date": "2026-06-01", "request_id": "synthetic-fixed-request"}
    repo.conn.execute("CREATE TEMP TRIGGER injected_publish_failure BEFORE INSERT ON joint_period_report "
                      "BEGIN SELECT RAISE(ABORT, 'synthetic publication failure'); END")
    with pytest.raises(sqlite3.IntegrityError, match="synthetic publication failure"):
        create_report(repo, common, **args)
    for table in ("joint_period_report", "report_content_object", "analysis_run"):
        assert repo.one(f"SELECT count(*) FROM {table}")[0] == 0
    assert svc.start_session("仍可记录")["id"]
    repo.conn.execute("DROP TRIGGER injected_publish_failure")
    report = create_report(repo, common, **args)
    assert report["report_id"] == report_identity_for_request(args["request_id"])
    assert create_report(repo, common, **args) == report
    with pytest.raises(ValueError, match="different_inputs"):
        create_report(repo, common, **{**args, "report_date": "2026-06-02"})
    assert repo.one("SELECT count(*) FROM joint_period_report")[0] == 1


def test_old_frozen_date_directory_reads_past_compact_preview(calendar_workspace):
    repo, _, _, _ = calendar_workspace
    first = {"title": "旧日值", "points": [{"date": "2026-05-31", "value": 60}]}
    hidden = {"title": "后面的旧轨迹", "points": [{"date": "2026-06-17", "value": 61}]}
    sample = {"id": "health_sample:legacy-7", "event_end": "2026-06-16T23:00:00+00:00", "normalized_value": 61}
    original = {"window": {"timezone": TZ}, "body": [first, hidden], "raw_body_records": [sample]}
    reference = save_object(repo, "report-multi-period", original)
    repo.conn.commit()
    report = {"period": "week", "multi_period": {"body": [first]}, "multi_period_details_ref": reference}
    assert report_day_dates(report) == ["2026-05-31"]
    assert report_day_dates(report, repo=repo) == ["2026-05-31", "2026-06-17"]
    detail = read_report_day(repo, report, "2026-06-17")
    assert detail["status"] == "legacy_partial" and detail["sessions"] == []
    assert detail["body"]["records"] == [sample]
    assert read_multi_period(repo, report) == original
