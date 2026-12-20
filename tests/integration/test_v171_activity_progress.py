import json
from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest

from healthzip.analytics.v13 import analyze, persist
from healthzip.analytics.workouts import build_activity_profiles
from healthzip.db.repository import Repository
from healthzip.importers.apple_xml import import_apple_zip
from healthzip.science.contracts import canonical_hash
from healthzip.training.service import TrainingService
from healthzip.workflows.calendar_facts import read_report_day
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_catalog import trajectory_detail, trajectory_page
from tests.integration.test_multi_period_boundaries import clock
from tests.product_refresh_fixture import CONDITION, EXERCISE
from tests.synthetic_arrival import fixture_sql
from tests.training import phase5_report_fixture as phase5

START = "2026-11-01T00:00:00+00:00"
CUTOFF = "2026-11-20T00:00:00+00:00"
LATER = "2026-11-27T00:00:00+00:00"


@pytest.fixture
def workspace(tmp_path):
    with closing(Repository(tmp_path / "synthetic.sqlite3")) as repo:
        batch = repo.create_batch(file_sha256="synthetic-phase2", file_name="synthetic", file_size=0,
                                  xml_member_path="")
        yield repo, batch


def workout(workspace, day, *, modality="Running", duration=1800, distance=5, unit="km",
            metadata=None, device="Synthetic meter A", source="Synthetic workout app", suffix="", provider_id=None,
            start=None, end=None, available="2026-11-19T00:00:00+00:00"):
    repo, batch = workspace
    identifier, inserted = repo.insert_workout(batch, {
        "fingerprint": f"{modality}-{day}-{suffix}", "activity_type": f"HKWorkoutActivityType{modality}",
        "start_utc": start or f"2026-11-{day:02}T13:00:00+00:00",
        "end_utc": end or f"2026-11-{day:02}T14:00:00+00:00",
        "duration_seconds": duration, "distance_value": distance, "distance_unit": unit,
        "source_name": source, "source_version": "1", "device": device, "source_record_id": provider_id,
        "metadata_json": json.dumps({"HKIndoorWorkout": "0"} if metadata is None else metadata),
    })
    assert inserted
    fixture_sql(repo.conn, "UPDATE source_revision SET available_at=? WHERE table_name='workout' AND record_id=?",
                      (available, identifier))
    repo.conn.commit()
    return identifier


def profiles(workspace, cutoff=CUTOFF):
    return {row["modality"]: row for row in build_activity_profiles(
        workspace[0], cutoff_time=cutoff, window_start=START, window_end=cutoff)["profiles"]}


def test_running_protocol_units_devices_and_missing_endpoints(workspace):
    workout(workspace, 3)
    workout(workspace, 4, duration=1700)
    workout(workspace, 5, device="Synthetic meter B")
    workout(workspace, 6, unit="steps")
    workout(workspace, 7, duration=None)
    workout(workspace, 8, metadata={})
    running = profiles(workspace)["running"]
    first, _, _, unknown_unit, distance_only, unknown_environment = running["observations"]
    assert (first["distance_m"], first["pace"], first["speed_m_s"]) == (5000, 360, 5000 / 1800)
    assert (unknown_unit["distance_m"], unknown_unit["pace"]) == (None, None)
    assert distance_only["distance_m"] == 5000 and distance_only["pace"] is None
    assert "running_environment_unknown" in unknown_environment["reason_codes"]
    pace = [series for series in running["series"] if series["endpoint"] == "pace"]
    primary = next(row for row in pace if row["device"] == "Synthetic meter A")
    assert [item["value"] for item in primary["observations"]] == [360, 340]
    assert len(pace) == 2 and primary["session_intervals_seconds"] == [86400]


def test_swimming_environment_pool_length_and_elliptical_machine(workspace):
    workout(workspace, 3, modality="Swimming", distance=1000, unit="m", metadata={"MetadataEntry": [
        {"key": "HKSwimmingLocationType", "value": "1"}, {"key": "HKLapLength", "value": "25 m"},
        {"key": "HKSwimmingStrokeStyle", "value": "freestyle"},
    ]})
    workout(workspace, 4, modality="Swimming", distance=1000, unit="m", metadata={"swimming_location": "pool"})
    workout(workspace, 5, modality="Swimming", metadata={})
    workout(workspace, 6, modality="Elliptical", metadata={})
    workout(workspace, 7, modality="Elliptical", metadata={"machine_id": "machine A"})
    workout(workspace, 8, modality="Elliptical", metadata={"machine_id": "machine B"})
    data = profiles(workspace)
    swim = data["swimming"]
    assert swim["observations"][0]["pace"] == 180 and swim["observations"][0]["pace_unit"] == "s/100m"
    assert "pool_length_unknown" in swim["observations"][1]["reason_codes"]
    assert "swimming_location_unknown" in swim["observations"][2]["reason_codes"]
    assert all(len(item["observations"]) == 1 for item in swim["series"])
    elliptical = data["elliptical"]
    assert "elliptical_machine_unknown" in elliptical["observations"][0]["reason_codes"]
    assert len([item for item in elliptical["series"] if item["endpoint"] == "distance_m"]) == 2
    assert elliptical["observations"][0]["duration_seconds"] == 1800
    assert all(item["pace"] is None for item in elliptical["observations"])


def test_source_revision_duplicate_and_non_temporal_child_excluded(workspace):
    repo, _ = workspace
    identifier = workout(workspace, 3, duration=None, distance=None, unit=None)
    workout(workspace, 4)
    workout(workspace, 4, source="Synthetic other provider", suffix="duplicate")
    repo.insert_workout_stat(identifier, {"raw_type": "HKQuantityTypeIdentifierDistanceWalkingRunning",
                                          "sum_value": 4000, "unit": "m"})
    repo.conn.execute("UPDATE workout SET distance_value=4,distance_unit='km' WHERE id=?", (identifier,))
    fixture_sql(repo.conn, "UPDATE source_revision SET available_at='2026-11-22T00:00:00+00:00' WHERE revision_id="
                      "(SELECT MAX(revision_id) FROM source_revision WHERE table_name='workout' AND record_id=?)",
                      (identifier,))
    repo.conn.commit()
    first = build_activity_profiles(repo, cutoff_time=CUTOFF, window_start=START, window_end=CUTOFF)
    assert first["coverage"] == {"eligible_workouts": 1, "excluded_workouts": 2}
    assert {row["reason"] for row in first["exclusions"]} == {"suspected_duplicate_workout"}
    early = first["profiles"][0]["observations"][0]
    later = profiles(workspace, cutoff=LATER)["running"]["observations"][0]
    assert early["distance_m"] is None and later["distance_m"] == 4000
    assert early["source_revision_id"] != later["source_revision_id"]


def test_analysis_and_calendar_freeze_share_immutable_phase2_contract(workspace, tmp_path):
    repo, _ = workspace
    workout(workspace, 17)
    analysis = analyze(repo, cutoff_time=CUTOFF, window_start=START, window_end=CUTOFF,
                       include_training_longitudinal=True, use_cache=False)
    fact = analysis["training_longitudinal_profile"]
    assert fact["fact_id"] == canonical_hash({key: value for key, value in fact.items() if key != "fact_id"})
    assert fact["non_strength_activity_profiles"][0]["sample_count"] == 1
    assert not fact["action_performance_profiles"]
    assert all(profile["status"] == "unavailable" for profile in fact["muscle_exposure_profiles"])
    run_id = persist(repo, analysis)
    saved = repo.one("SELECT result_json FROM analysis_run WHERE run_id=?", (run_id,))
    assert json.loads(saved["result_json"])["training_longitudinal_profile"]["fact_id"] == fact["fact_id"]
    report = create_report(repo, analysis, period="week", display_count=2, include_details=True,
                           knowledge_root=tmp_path / "no-knowledge")
    frozen = report["multi_period"]["training_longitudinal_profile"]
    workout(workspace, 18)
    newer = create_report(repo, analysis, period="week", display_count=2, include_details=True,
                          knowledge_root=tmp_path / "no-knowledge")
    assert newer["multi_period"]["training_longitudinal_profile"]["fact_id"] != frozen["fact_id"]
    assert load_report(repo, report["report_id"], include_details=True)["multi_period"][
        "training_longitudinal_profile"] == frozen
    preview = load_report(repo, report["report_id"])["multi_period"]["training_longitudinal_profile"]
    assert preview["fact_id"] == frozen["fact_id"]


def test_standalone_window_builds_sleep_scope_from_actual_reference(workspace):
    repo, _ = workspace
    service = TrainingService(repo)
    session = service.start_session("Synthetic single-window training")
    machine = service.create_equipment("Synthetic barbell", "barbell")
    instance = service.add_exercise(session["id"], "psa.ex.barbell_bench_press", {
        "equipment_instance_id": machine["id"], "load_basis": "external_total_kg",
        "load_basis_confirmed": True, "settings_confirmed": True, "side": "both",
        "repetition_semantics": "simultaneous", "rom_protocol": "full", "reference_protocol": {
            "protocol_id": "synthetic-analysis", "version": "1", "reference_policy_id": "first-work-set",
            "effort_protocol": "user-planned", "tempo": "controlled", "rest_protocol": "recorded",
        },
    })
    draft = service.add_set(instance["id"], {"completion_state": "draft", "reference_set": True})
    began = datetime.now(timezone.utc)
    actual = service.edit_set(draft["set_uuid"], {"completion_state": "completed", "reps": 8,
        "load_value": 60, "load_unit": "kg", "rir": 2, "quality_status": "acceptable",
        "started_at": began.isoformat(), "ended_at": datetime.now(timezone.utc).isoformat()},
        base_revision=draft["revision"])
    cutoff = datetime.now(timezone.utc) + timedelta(seconds=1)
    result = analyze(repo, cutoff_time=cutoff.isoformat(), window_start=(cutoff - timedelta(days=1)).isoformat(),
                     window_end=cutoff.isoformat(), include_training_longitudinal=True, use_cache=False)
    fact = result["training_longitudinal_profile"]
    assert fact["coverage"]["performance"]["independent_reference_observations"] == 1
    assert fact["source_bindings"]["training_records"][0]["set_uuid"] == actual["set_uuid"]
    sleep = next(row for row in fact["body_training_associations"] if row["relationship_id"] == "sleep_before_strength")
    assert sleep["coverage"]["candidate_outcomes"] == 1
    assert sleep["coverage"]["distinct_paired_outcomes"] == 0


def test_audit_r1_reports_read_workout_endpoints_and_distinguish_activity_days(workspace, tmp_path):
    repo, _ = workspace
    provider = "synthetic-run-asset"
    run = workout(workspace, 17, distance=5000, unit="m", provider_id=provider)
    missing = workout(workspace, 18, distance=None, unit=None)
    mixed = workout(workspace, 19)
    with clock("2026-11-19T11:00:00+08:00"):
        service = TrainingService(repo)
        service.create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
        session = service.start_session("合成运动与力量")
        action = service.add_exercise(session["id"], EXERCISE, CONDITION)
        service.add_set(action["id"], {"completion_state": "completed", "load_value": 30, "load_unit": "kg",
            "reps": 5, "ended_at": "2026-11-19T11:00:00+08:00"})
        service.end_session(session["id"], ended_at="2026-11-19T11:00:00+08:00")
    args = {"knowledge_root": tmp_path / "no-knowledge"}
    selection = {"cutoff_time": CUTOFF, "timezone": "Asia/Shanghai"}

    def day(day_number, **changes):
        return create_report(repo, {**selection, **changes}, period="day", report_date=f"2026-11-{day_number:02}", **args)

    def facts(report):
        return read_report_day(repo, report, report["report_date"])

    pure, short, combined, empty = (day(value) for value in (17, 18, 19, 16))
    for report, identity, strength_count in ((pure, run, 0), (short, missing, 0), (combined, mixed, 1)):
        frozen = facts(report)
        assert frozen["training"]["actual_session_count"] == strength_count
        assert [row["record_id"] for row in frozen["activities"]] == [f"workout:{identity}"]
        assert f"{strength_count} 场力量训练" in report["markdown"] and "运动记录 1 次" in report["markdown"]
        assert "没有可见训练记录" not in report["markdown"] and "未找到可用训练记录" not in report["markdown"]
    assert "跑步 · 30 分钟 · 5 公里" in pure["markdown"]
    assert "跑步 · 30 分钟\n" in short["markdown"]
    assert "当天没有可见训练记录" in empty["markdown"] and not facts(empty)["activities"]
    missing_row, = facts(short)["activities"]
    assert missing_row["duration_seconds"] == 1800
    assert all(missing_row[key] is None for key in ("distance_m", "pace", "speed_m_s"))
    assert "workout_distance_missing_or_unit_unverified" in missing_row["reason_codes"]

    ref = f"workout:{run}"
    original = facts(pure)["activities"][0]
    endpoint_labels = {"距离": ("distance_m", 5000, "m"), "时长": ("duration_seconds", 1800, "s"),
                       "配速": ("pace", 360, "s/km"), "速度": ("speed_m_s", 5000 / 1800, "m/s")}
    previous = []
    for period in ("week", "month"):
        report = create_report(repo, selection, period=period, display_count=2, **args)
        for label, (endpoint, expected, unit) in endpoint_labels.items():
            track, = trajectory_page(repo, report["report_id"], kind="activity", query=label,
                date_from=pure["report_date"], date_to=pure["report_date"])["items"]
            detail = trajectory_detail(repo, report["report_id"], track["series_id"], record_ref=provider)
            item, = detail["items"]
            assert detail["series"]["endpoint"] == endpoint and detail["series"]["unit"] == unit
            assert item["point"]["value"] == item["row"][endpoint] == expected
            assert item["date"] == pure["report_date"] and item["record_ref"] == ref
            assert item["row"]["source_name"] == "Synthetic workout app"
            assert item["row"]["source_revision_id"] == original["source_revision_id"]
            previous.append((report["report_id"], track["series_id"], detail))
            if endpoint != "duration_seconds":
                with pytest.raises(ValueError, match="report_original_record_not_found"):
                    trajectory_detail(repo, report["report_id"], track["series_id"], record_ref=f"workout:{missing}")

    repo.conn.execute("UPDATE workout SET distance_value=6,distance_unit='km' WHERE id=?", (run,))
    fixture_sql(repo.conn, "UPDATE source_revision SET available_at='2026-11-22T00:00:00+00:00' WHERE revision_id="
                      "(SELECT MAX(revision_id) FROM source_revision WHERE table_name='workout' AND record_id=?)", (run,))
    repo.conn.commit()
    newer = day(17, cutoff_time=LATER)
    corrected, = facts(newer)["activities"]
    assert (corrected["distance_m"], corrected["raw_distance_unit"]) == (6000, "km")
    assert corrected["source_revision_id"] != original["source_revision_id"]
    assert newer["analysis_run_id"] != pure["analysis_run_id"] and newer["report_id"] != pure["report_id"]
    assert "跑步 · 30 分钟 · 6 公里" in newer["markdown"]
    reopened = load_report(repo, pure["report_id"])
    assert reopened["markdown"].encode() == pure["markdown"].encode()
    assert facts(reopened)["activities"] == [original] and original["raw_distance_unit"] == "m"
    for report, series, detail in previous:
        assert trajectory_detail(repo, report, series, record_ref=ref) == detail


def test_report_assigns_completed_cross_midnight_workout_to_its_start_day(workspace, tmp_path):
    repo, _ = workspace
    start_date, end_date = "2026-11-03", "2026-11-04"
    identity = workout(workspace, 3, distance=5000, unit="m", provider_id="synthetic-midnight-run",
                      start=start_date + "T23:50:00+08:00", end=end_date + "T00:20:00+08:00",
                      available=end_date + "T09:00:00+08:00")
    pending = workout(workspace, 5, start="2026-11-05T23:50:00+08:00", end="2026-11-06T00:20:00+08:00",
                      available="2026-11-05T23:55:00+08:00")
    crossed_week = workout(workspace, 1, start="2026-11-01T23:50:00+08:00", end="2026-11-02T00:20:00+08:00",
                           available="2026-11-02T09:00:00+08:00")
    cutoff = "2026-11-07T20:00:00+08:00"
    selection = {"timezone": "Asia/Shanghai", "cutoff_time": cutoff}
    knowledge = tmp_path / "no-knowledge"

    def daily(day, at=cutoff):
        report = create_report(repo, {**selection, "cutoff_time": at}, period="day", report_date=day,
                               knowledge_root=knowledge)
        return report, read_report_day(repo, report, day)["activities"]

    start_report, starts = daily(start_date)
    end_report, ends = daily(end_date)
    week = create_report(repo, selection, period="week", display_count=2, knowledge_root=knowledge)
    assert not ends and "当天没有可见训练记录" in end_report["markdown"]
    assert read_report_day(repo, week, end_date)["activities"] == ends
    assert read_report_day(repo, week, start_date)["activities"] == starts
    running, = starts
    assert running["record_id"] == f"workout:{identity}"
    assert (running["distance_m"], running["duration_seconds"]) == (5000, 1800)
    assert "运动记录 1 次" in start_report["markdown"] and "跑步 · 30 分钟 · 5 公里" in start_report["markdown"]
    assert "当天没有可见训练记录" not in start_report["markdown"]
    for report_id, query in ((start_report["report_id"], "跑步"), (week["report_id"], "跑步 · 距离")):
        tracks = trajectory_page(repo, report_id, kind="activity", query=query, date_from=start_date,
                                 date_to=start_date)["items"]
        track, = tracks
        detail = trajectory_detail(repo, report_id, track["series_id"], record_ref="synthetic-midnight-run")
        row, = detail["items"]
        assert (row["record_ref"], row["row"]["source_revision_id"], row["date"]) == (
            running["record_id"], running["source_revision_id"], start_date)
        assert row["row"]["distance_m"] == 5000 and row["row"]["duration_seconds"] == 1800

    for date, at in ((start_date, end_date + "T08:59:59+08:00"), ("2026-11-05", "2026-11-06T00:19:59+08:00")):
        early, activities = daily(date, at)
        assert not activities and "当天没有可见训练记录" in early["markdown"]

    # Availability and completion are inclusive at the report cutoff.
    _, available = daily(start_date, end_date + "T09:00:00+08:00")
    _, finished = daily("2026-11-05", "2026-11-06T00:20:00+08:00")
    assert available == starts
    assert [row["record_id"] for row in finished] == [f"workout:{pending}"]

    _, sunday = daily("2026-11-01")
    _, monday = daily("2026-11-02")
    assert [row["record_id"] for row in sunday] == [f"workout:{crossed_week}"] and not monday
    assert read_report_day(repo, week, "2026-11-01")["activities"] == sunday
    assert read_report_day(repo, week, "2026-11-02")["activities"] == monday


def test_report_lists_cycling_and_walking_as_recorded_workouts(workspace, tmp_path):
    repo, _ = workspace
    cycling = workout(workspace, 5, modality="Cycling", distance=12, provider_id="synthetic-cycle",
                      available="2026-11-06T09:00:00+08:00")
    walking = workout(workspace, 6, modality="Walking", distance=3, provider_id="synthetic-walk",
                      available="2026-11-07T09:00:00+08:00")
    selection = {"timezone": "Asia/Shanghai", "cutoff_time": "2026-11-07T20:00:00+08:00"}
    knowledge = tmp_path / "no-knowledge"
    week = create_report(repo, selection, period="week", display_count=2, knowledge_root=knowledge)
    for day, identity, label, kilometres in (("05", cycling, "骑行", 12), ("06", walking, "步行", 3)):
        date = f"2026-11-{day}"
        report = create_report(repo, selection, period="day", report_date=date, knowledge_root=knowledge)
        frozen = read_report_day(repo, report, date)
        activity, = frozen["activities"]
        assert (activity["record_id"], activity["distance_m"], activity["duration_seconds"]) == (
            f"workout:{identity}", kilometres * 1000, 1800)
        assert "运动记录 1 次" in report["markdown"] and f"{label} · 30 分钟 · {kilometres} 公里" in report["markdown"]
        assert "当天没有可见训练记录" not in report["markdown"]
        assert all(activity[key] is None for key in ("pace", "pace_unit", "speed_m_s"))
        track, = trajectory_page(repo, report["report_id"], kind="activity", query=label)["items"]
        row, = trajectory_detail(repo, report["report_id"], track["series_id"],
                                record_ref=activity["source_record_id"])["items"]
        assert row["record_ref"] == f"workout:{identity}" and row["row"] == activity and row["date"] == date
        assert read_report_day(repo, week, date)["activities"] == [activity]
    assert trajectory_page(repo, week["report_id"], kind="activity")["total"] == 0

    empty_date = "2026-11-07"
    empty = create_report(repo, selection, period="day", report_date=empty_date, knowledge_root=knowledge)
    assert not read_report_day(repo, empty, empty_date)["activities"]
    assert "当天没有可见训练记录" in empty["markdown"]
    assert trajectory_page(repo, empty["report_id"], kind="activity")["total"] == 0


@pytest.fixture
def imported_phase5_workouts(tmp_path):
    with closing(Repository(tmp_path / "synthetic-phase5.sqlite3")) as repo:
        archive = tmp_path / "synthetic-phase5.zip"
        phase5.import_fixture(repo, archive)
        yield repo, archive


def _phase5_daily(repo, archive, day, cutoff=phase5.CUTOFF):
    report = create_report(repo, {"timezone": phase5.ZONE, "cutoff_time": cutoff}, period="day", report_date=day,
                           knowledge_root=archive.parent / "no-knowledge")
    return report, read_report_day(repo, report, day)


def test_p5_f1_duplicate_workout_details_are_frozen_without_counting_or_progress(imported_phase5_workouts):
    repo, archive = imported_phase5_workouts
    report, day = _phase5_daily(repo, archive, phase5.DUPLICATE_DAY)
    assert day["training"]["actual_session_count"] == 0
    assert day["activity_counts"] == {"confirmed_count": 0, "pending_record_count": 2}
    assert "有疑似重复的跑步记录，次数待核对 · 原始条目 2 条" in report["markdown"]
    for text in ("当天没有可见训练记录", "当天未找到可用训练记录", "运动记录 2 次", "10 公里", "60 分钟"):
        assert text not in report["markdown"]
    assert all("未找到可用训练记录" not in message for message in day["attention"])
    raw = {row["source_record_id"]: row for row in day["activities"]}
    assert set(raw) == {"duplicate-watch", "duplicate-app"}
    assert len({row["record_id"] for row in raw.values()}) == 2
    assert len({row["source_revision_id"] for row in raw.values()}) == 2

    records = trajectory_page(repo, report["report_id"], kind="activity", query="跑步")
    track, = records["items"]
    for identity, source in (("duplicate-watch", phase5.WATCH), ("duplicate-app", phase5.APP)):
        observation = raw[identity]
        assert observation["count_exclusion_reason"] == "suspected_duplicate_workout"
        assert "suspected_duplicate_workout" in observation["reason_codes"]
        assert (observation["distance_m"], observation["duration_seconds"]) == (5000, 1800)
        assert observation["pace"] is observation["speed_m_s"] is None
        assert observation["source_name"] == source
        assert (observation["start_utc"], observation["end_utc"]) == (
            f"{phase5.DUPLICATE_DAY}T01:00:00Z", f"{phase5.DUPLICATE_DAY}T01:30:00Z")
        detail = trajectory_detail(repo, report["report_id"], track["series_id"], record_ref=observation["record_id"])
        item, = detail["items"]
        assert item["row"] == observation and item["date"] == phase5.DUPLICATE_DAY
    duplicate_refs = {row["record_id"] for row in raw.values()}
    for period in ("week", "month"):
        periodic = create_report(repo, {"timezone": phase5.ZONE, "cutoff_time": phase5.CUTOFF}, period=period,
                                 knowledge_root=archive.parent / "no-knowledge", include_details=True)
        slice_ = read_report_day(repo, periodic, phase5.DUPLICATE_DAY)
        assert (slice_["activity_counts"], slice_["activities"]) == (day["activity_counts"], day["activities"])
        fact = periodic["multi_period"]["training_longitudinal_profile"]
        excluded = {row["record_id"] for row in fact["exclusions"]["activity"]
                    if row["reason"] == "suspected_duplicate_workout"}
        assert duplicate_refs.issubset(excluded)
        for profile in fact["non_strength_activity_profiles"]:
            assert duplicate_refs.isdisjoint(row["record_id"] for row in profile["observations"])
        assert trajectory_page(repo, periodic["report_id"], kind="activity", date_from=phase5.DUPLICATE_DAY,
                               date_to=phase5.DUPLICATE_DAY)["total"] == 0


def test_p5_f1_independent_counts_and_same_zip_import_is_idempotent(imported_phase5_workouts):
    repo, archive = imported_phase5_workouts
    revisions = repo.one("SELECT COUNT(*) FROM source_revision WHERE table_name='workout'")[0]
    result = import_apple_zip(archive, repo)
    assert result.status == "already_imported" and result.records_inserted == 0
    assert repo.count("workout") == len(phase5.WORKOUTS)
    assert repo.one("SELECT COUNT(*) FROM source_revision WHERE table_name='workout'")[0] == revisions

    for date, accepted, pending, raw in ((phase5.EMPTY_DAY, 0, 0, set()),
             (phase5.SINGLE_DAY, 1, 0, {"single-run"}), (phase5.DUPLICATE_DAY, 0, 2, {"duplicate-watch", "duplicate-app"}),
             (phase5.MIXED_DAY, 1, 2, {"mixed-independent", "mixed-watch", "mixed-app"})):
        report, day = _phase5_daily(repo, archive, date)
        assert day["activity_counts"] == {"confirmed_count": accepted, "pending_record_count": pending}
        assert {row["source_record_id"] for row in day["activities"]} == raw
        assert ("当天没有可见训练记录" in report["markdown"]) == (not raw)
        assert ("运动记录 1 次" in report["markdown"]) == bool(accepted)
        assert ("次数待核对" in report["markdown"]) == bool(pending)
        if date == phase5.MIXED_DAY:
            accepted_row, = [row for row in day["activities"] if not row.get("count_exclusion_reason")]
            assert accepted_row["source_record_id"] == "mixed-independent"
            assert "跑步 · 20 分钟 · 3 公里" in report["markdown"]


def test_p5_f1_late_source_and_midnight_completion_keep_early_report_frozen(imported_phase5_workouts):
    repo, archive = imported_phase5_workouts
    early, before = _phase5_daily(repo, archive, phase5.DUPLICATE_DAY, phase5.EARLY_CUTOFF)
    assert before["activity_counts"] == {"confirmed_count": 1, "pending_record_count": 0}
    first, = before["activities"]
    assert first["source_record_id"] == "duplicate-watch" and not first.get("count_exclusion_reason")
    assert "运动记录 1 次" in early["markdown"] and "次数待核对" not in early["markdown"]
    late, after = _phase5_daily(repo, archive, phase5.DUPLICATE_DAY)
    assert after["activity_counts"] == {"confirmed_count": 0, "pending_record_count": 2}
    assert first["source_revision_id"] in {row["source_revision_id"] for row in after["activities"]}
    assert early["report_id"] != late["report_id"] and early["analysis_run_id"] != late["analysis_run_id"]
    reopened = load_report(repo, early["report_id"])
    assert reopened["markdown"].encode() == early["markdown"].encode()
    assert read_report_day(repo, reopened, phase5.DUPLICATE_DAY) == before

    _, in_progress = _phase5_daily(repo, archive, phase5.MIDNIGHT_DAY, f"{phase5.MIDNIGHT_END}T00:19:59+08:00")
    _, ended = _phase5_daily(repo, archive, phase5.MIDNIGHT_DAY, f"{phase5.MIDNIGHT_END}T00:20:00+08:00")
    _, end_day = _phase5_daily(repo, archive, phase5.MIDNIGHT_END)
    assert not in_progress["activities"] and not end_day["activities"]
    assert [row["source_record_id"] for row in ended["activities"]] == ["midnight-run"]
    assert ended["activity_counts"] == {"confirmed_count": 1, "pending_record_count": 0}
