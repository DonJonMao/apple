"""Synthetic temporal revisions and bounded Phase 2 AssociationSpec outputs."""

import json
from contextlib import closing
from pathlib import Path

from healthzip.analytics.training_associations import (
    association_specs,
    build_body_training_associations,
)
from healthzip.analytics.workouts import build_activity_profiles
from healthzip.db.repository import Repository
from healthzip.importers.incremental import import_json_payload
from healthzip.training.service import TrainingService
from healthzip.workflows.multi_period import calendar_windows, strength_facts
from tests.final_sleep_zip_fixture import complete_training

START = "2026-11-16T00:00:00+08:00"
CUTOFF = "2026-11-23T00:00:00+08:00"
WINDOW = {"window_start": START, "window_end": CUTOFF, "cutoff_time": CUTOFF}
SOURCE = "Synthetic physiology"
RHR = "HKQuantityTypeIdentifierRestingHeartRate"
SDNN = "HKQuantityTypeIdentifierHeartRateVariabilitySDNN"
RMSSD = "hrv_rmssd_ms"
SLEEP = "HKCategoryTypeIdentifierSleepAnalysis"
SPO2 = "HKQuantityTypeIdentifierOxygenSaturation"
WEIGHT = "HKQuantityTypeIdentifierBodyMass"
LEAN = "HKQuantityTypeIdentifierLeanBodyMass"
VO2 = "HKQuantityTypeIdentifierVO2Max"


def at(day, hour, minute=0):
    return f"2026-11-{day:02d}T{hour:02d}:{minute:02d}:00+08:00"


def sample(kind, identifier, when, value, unit, **extra):
    return {"type": kind, "id": identifier, "date": when, "value": value, "unit": unit,
            "source": SOURCE, "sourceVersion": "synthetic-1", "device": "synthetic device A",
            "protocol_id": "synthetic_rest_5_min", "method": "ECG", **extra}


def insert(repo, measurements=(), workouts=(), *, available=START):
    last = repo.one("SELECT coalesce(max(revision_id),0) AS n FROM source_revision")["n"]
    response = import_json_payload({"samples": list(measurements), "workouts": list(workouts)}, repo,
                                  source_name="association fixture", source_kind="canonical_json")
    assert response.status == "completed", response.errors
    # Synthetic source arrivals let this test exercise lookback and late corrections.
    repo.conn.execute("UPDATE source_revision SET available_at=? WHERE revision_id>?", (available, last))
    repo.conn.commit()


def outcome(day, *, session=None, identifier=None, series="bench-fixed-reference"):
    return {"session_id": session or day, "record_id": identifier or f"set-{day}",
            "session_started_at": at(day, 18), "event_end": at(day, 18, 2),
            "available_at": at(day, 18, 3), "outcome_series_id": series,
            "exercise_id": "synthetic_bench", "exercise_definition_version": 1,
            "outcome_unit": "reps", "value": 10, "measurement_mode": "repetitions", "rir": None,
            "condition_key": "bench-reviewed-condition", "normalized_load": 30, "normalized_unit": "kg"}


def associations(repo, **kwargs):
    result = build_body_training_associations(repo, **WINDOW, **kwargs)
    return {item["relationship_id"]: item for item in result["associations"]}, result["competing_explanations"]


def test_spec_registry_is_fixed_and_missing_is_not_zero(tmp_path):
    runtime = association_specs()
    published = json.loads((Path(__file__).resolve().parents[2] / "artifacts/v171_phase2/association_specs.json").read_text())
    assert runtime == published and len(runtime["specs"]) == 8
    snapshot = association_specs()
    snapshot["specs"].clear()
    with closing(Repository(tmp_path / "empty.sqlite")) as repo:
        facts, explanations = associations(repo)
    assert len(facts) == len(explanations) == 8
    assert all(item["status"] == "insufficient_coverage" and item["inference_method"] is None for item in facts.values())
    assert all(item["observations"] == [] and item["exploratory"] for item in facts.values())
    assert all(item["evidence_level"] is None for item in explanations)


def test_physio_pairs_are_ordered_revision_safe_and_separate_by_metric_protocol_and_device(tmp_path):
    with closing(Repository(tmp_path / "physiology.sqlite")) as repo:
        original = sample(RHR, "rhr-original", at(17, 7), 62, "bpm")
        insert(repo, [original, sample(RHR, "rhr-after", at(17, 20), 99, "bpm"),
            sample(RHR, "rhr-later-clock", at(18, 8), 63, "bpm"),
            sample(SDNN, "one-sdnn", at(17, 7), 25, "ms"),
            sample(SDNN, "watch-sdnn", at(18, 7), 28, "ms", device="synthetic PPG unit", method="PPG"),
            sample(SDNN, "rhr-disguised", at(19, 7), 29, "ms", metric_identity="RMSSD"),
            sample(RMSSD, "one-rmssd", at(17, 7), 0.031, "s"),
            sample(RHR, "device-unknown", at(19, 7), 65, "bpm", device=None)])
        insert(repo, [{**original, "value": 89}], available=at(17, 19))
        reference = outcome(17)
        facts, _ = associations(repo, reference_observations=[reference, reference, outcome(18), outcome(19)])
    rhr = facts["resting_heart_rate_before_strength"]
    pairs = [pair for series in rhr["series"] for pair in series["pairs"]]
    assert sorted(pair["exposure"]["value"] for pair in pairs) == [62, 63, 99]
    assert all(pair["exposure"]["source_revision_id"] for pair in pairs)
    assert {tuple(s["source_identity"][-1:]) for s in rhr["series"]} == {(420,), (480,), (1200,)}
    assert rhr["coverage"]["candidate_outcomes"] == 3 and rhr["coverage"]["distinct_paired_outcomes"] == 2
    assert all(pair["outcome"]["rir"] is None for pair in pairs)
    sdnn = facts["sdnn_before_strength"]
    assert {s["source_identity"][4] for s in sdnn["series"]} == {"ecg", "ppg"}
    assert any(e["reason"] == "physiology_protocol_or_value_unverified" for e in sdnn["exclusions"])
    rmssd = facts["rmssd_before_strength"]["series"][0]["pairs"][0]
    assert rmssd["exposure"]["unit"] == "ms" and rmssd["exposure"]["value"] == 31


def test_ambiguous_same_session_references_are_excluded(tmp_path):
    with closing(Repository(tmp_path / "duplicates.sqlite")) as repo:
        insert(repo, [sample(RHR, "rhr", at(17, 7), 60, "bpm")])
        refs = [outcome(17), outcome(17, identifier="other-object"), outcome(17, series="other-endpoint")]
        facts, _ = associations(repo, reference_observations=refs)
    rhr = facts["resting_heart_rate_before_strength"]
    assert [s["outcome_series_id"] for s in rhr["series"]] == ["other-endpoint"]
    assert rhr["exclusions"][0]["reason"] == "multiple_references_for_same_session_and_outcome"
    assert rhr["coverage"]["distinct_paired_outcomes"] == 1


def test_sleep_pairs_use_real_end_time_and_only_selected_outcomes(tmp_path):
    with closing(Repository(tmp_path / "sleep.sqlite")) as repo:
        insert(repo, [sample(SLEEP, "before", at(16, 23), "HKCategoryValueSleepAnalysisAsleepCore", None,
                    end=at(17, 6)), sample(SLEEP, "overlap", at(18, 17, 30),
                    "HKCategoryValueSleepAnalysisAsleepCore", None, end=at(18, 18, 30))])
        active = [complete_training(repo, day=day) for day in (17, 18)]
        service = TrainingService(repo)
        events = service.events_as_of(cutoff_time=CUTOFF)
        histories = service.history_as_of(cutoff_time=CUTOFF, _events=events)
        windows = calendar_windows(CUTOFF, "Asia/Shanghai", "week", display_count=2)
        strength, _ = strength_facts(histories, events, windows, CUTOFF)
        refs = [outcome(day, session=session["id"], identifier=actual["set_uuid"])
                for day, (session, actual) in zip((17, 18), active)]
        facts, _ = associations(repo, reference_observations=refs, strength=strength,
                                sessions=[session for session, _ in active])
    pairs = [p for s in facts["sleep_before_strength"]["series"] for p in s["pairs"]]
    assert len(pairs) == 1
    assert pairs[0]["exposure"]["value"] == 420
    assert pairs[0]["outcome"]["record_id"] == active[0][1]["set_uuid"]


def test_night_spo2_stays_a_preserved_timepoint(tmp_path):
    with closing(Repository(tmp_path / "spo2.sqlite")) as repo:
        insert(repo, [sample(SLEEP, "night", at(16, 23), "HKCategoryValueSleepAnalysisAsleepCore", None,
                              end=at(17, 6)), sample(SPO2, "during", at(17, 5, 20), 97, "%"),
                      sample(SPO2, "exact-end", at(17, 6), 96, "%"), sample(SPO2, "outside", at(17, 20), 95, "%")])
        facts, _ = associations(repo)
    result = facts["sleep_interval_spo2"]
    assert [row["value"] for row in result["observations"]] == [0.97]
    assert result["observations"][0]["scope"] == "recorded_measurement_timepoint"
    assert len([e for e in result["exclusions"] if e["reason"] == "spo2_sleep_interval_missing_or_conflicted"]) == 2
    assert "nightly_oxygenation_from_sparse_samples" in result["limitations"]


def test_body_measurements_separate_scales_and_methods_keep_unknown_conditions(tmp_path):
    with closing(Repository(tmp_path / "body.sqlite")) as repo:
        insert(repo, [sample(WEIGHT, "same-scale-first", at(17, 7), 81, "kg", scale_id="scale-a"),
            sample(WEIGHT, "same-scale-second", at(18, 7), 80, "kg", scale_id="scale-a"),
            sample(WEIGHT, "different-scale", at(18, 7, 10), 83, "kg", scale_id="scale-b"),
            sample(LEAN, "bia", at(17, 7), 57, "kg", method="BIA", posture="standing", hydration="unknown"),
            sample(LEAN, "dxa", at(18, 7), 54, "kg", method="DXA", posture="supine"),
            sample(LEAN, "unqualified", at(19, 7), 54, "kg", method="DXA", protocol_id=None)])
        facts, _ = associations(repo, action_profiles=[{"fact_id": "action-fact"}],
                                 muscle_exposures=[{"fact_id": "exposure-fact"}])
    weight = facts["body_mass_alongside_strength"]
    assert weight["alongside"] == ["action-fact"] and len(weight["series"]) == 2
    same_series = next(s for s in weight["series"] if len(s["observations"]) == 2)
    assert same_series["change_layers"]["observed_difference"] == -1
    assert same_series["change_layers"]["exceeds_repeatability_limit"] is None
    composition = facts["body_composition_alongside_exposure"]
    assert composition["alongside"] == ["exposure-fact"]
    assert {s["source_identity"][4] for s in composition["series"]} == {"bia", "dxa"}
    assert any(not p["protocol_eligible_for_comparison"] for p in composition["observations"])
    assert "local_hypertrophy_from_whole_body_composition" in composition["limitations"]


def test_vo2_laboratory_and_wearable_are_separate_and_pair_only_to_aerobic_workout(tmp_path):
    workout = {"id": "outdoor-run", "name": "HKWorkoutActivityTypeRunning", "start": at(18, 6),
               "end": at(18, 6, 30), "duration": 1800, "distance": {"qty": 5, "units": "km"},
               "source": "synthetic GPS", "device": "synthetic tracker", "running_environment": "outdoor"}
    with closing(Repository(tmp_path / "vo2.sqlite")) as repo:
        insert(repo, [sample(VO2, "lab", at(17, 7), 54, "ml/kg/min", method="laboratory_direct", algorithm_version="lab-1"),
                      sample(VO2, "watch", at(17, 8), 43, "ml/kg/min", method="wearable_estimate", algorithm_version="watch-1"),
                      sample(VO2, "after", at(19, 7), 55, "ml/kg/min", method="laboratory_direct", algorithm_version="lab-1"),
                      sample(VO2, "unknown", at(17, 7), 44, "ml/kg/min")], [workout])
        activity = build_activity_profiles(repo, **WINDOW)
        assert activity["profiles"][0]["series"], activity
        facts, _ = associations(repo, activity_profiles=activity["profiles"], reference_observations=[outcome(18)])
    fact = facts["reported_vo2_alongside_aerobic_activity"]
    pairs = [p for stream in fact["series"] for p in stream["pairs"]]
    assert {p["exposure"]["value"] for p in pairs} == {43, 54}
    assert all(p["outcome"]["modality"] == "running" and p["outcome"]["endpoint"] == "pace" for p in pairs)
    assert fact["coverage"]["distinct_paired_outcomes"] == 1
    assert any(not p["source_identity"] for p in fact["observations"])


def test_sources_filter_and_physio_late_visibility_refuse_a_pretraining_pair(tmp_path):
    with closing(Repository(tmp_path / "late.sqlite")) as repo:
        insert(repo, [sample(SDNN, "late", at(17, 7), 22, "ms")], available=at(17, 19))
        insert(repo, [sample(SDNN, "other-source", at(17, 7), 33, "ms", source="another synthetic source")])
        facts, _ = associations(repo, reference_observations=[outcome(17)], source_filter=[SOURCE])
    fact = facts["sdnn_before_strength"]
    assert fact["coverage"]["distinct_paired_outcomes"] == 0
    assert fact["status"] == "insufficient_coverage" and not fact["series"]


def test_competing_explanation_retains_contradictory_training_observations(tmp_path):
    previous, lower, higher = [outcome(day) for day in (17, 18, 19)]
    contrasts = [{"previous": [previous["record_id"]], "current": [item["record_id"]],
        "prior_work_sets_before": 1, "prior_work_sets_now": 2, "reps_change": difference}
        for item, difference in ((lower, -1), (higher, 1))]
    context = {"grouped_clues": [{"fact_id": "synthetic-clue", "contrasts": contrasts}]}
    with closing(Repository(tmp_path / "competing.sqlite")) as repo:
        _, explanations = associations(repo, session_context=context, reference_observations=[previous, lower, higher])
    explanation = next(item for item in explanations if item["candidate_id"].startswith("prior_work_and_action_order:"))
    assert [p["reps_change"] for p in explanation["supporting_observations"]] == [-1]
    assert [p["reps_change"] for p in explanation["contradictory_observations"]] == [1]
    assert explanation["temporal_precedence"] and explanation["confounders"]["unassessed"]
    assert "causality" in explanation["applicability_limits"]
