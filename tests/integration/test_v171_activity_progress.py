import json
from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest

from healthzip.analytics.v13 import analyze, persist
from healthzip.analytics.workouts import build_activity_profiles
from healthzip.db.repository import Repository
from healthzip.science.contracts import canonical_hash
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report, load_report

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
            metadata=None, device="Synthetic meter A", source="Synthetic workout app", suffix=""):
    repo, batch = workspace
    identifier, inserted = repo.insert_workout(batch, {
        "fingerprint": f"{modality}-{day}-{suffix}", "activity_type": f"HKWorkoutActivityType{modality}",
        "start_utc": f"2026-11-{day:02}T13:00:00+00:00", "end_utc": f"2026-11-{day:02}T14:00:00+00:00",
        "duration_seconds": duration, "distance_value": distance, "distance_unit": unit,
        "source_name": source, "source_version": "1", "device": device,
        "metadata_json": json.dumps({"HKIndoorWorkout": "0"} if metadata is None else metadata),
    })
    assert inserted
    repo.conn.execute("UPDATE source_revision SET available_at='2026-11-19T00:00:00+00:00' "
                      "WHERE table_name='workout' AND record_id=?", (identifier,))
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
    repo.conn.execute("UPDATE source_revision SET available_at='2026-11-22T00:00:00+00:00' WHERE revision_id="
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
