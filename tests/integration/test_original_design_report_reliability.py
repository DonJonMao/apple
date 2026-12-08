"""Formal report signing with an isolated, reviewed synthetic calibration."""

from contextlib import closing
from datetime import datetime, timedelta

import pytest

from healthzip.db.repository import Repository
from healthzip.knowledge import KnowledgeWorkbench, core, store
from healthzip.knowledge.measurement_reliability import IDENTITY_FIELDS, VERSION
from healthzip.training import TrainingService
from healthzip.training import service as training_service
from healthzip.training.semantics import timestamp
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_catalog import (
    performance_series_reading,
    trajectory_detail,
    trajectory_page,
)
from tests.integration.test_v171_phase2_performance import BENCH, PROTOCOL, TARGET, selection

CUTOFF = "2026-11-23T00:00:00+08:00"
BEFORE = "2026-11-01T00:00:00+00:00"
LATE = "2026-11-24T00:00:00+00:00"
SOURCE = "synthetic-controlled-repeatability"
ANALYSIS = {"cutoff_time": CUTOFF, "timezone": "Asia/Shanghai"}


@pytest.fixture
def workspaces(tmp_path, monkeypatch):
    clock = [BEFORE]
    monkeypatch.setattr(store, "now", lambda: clock[0])
    monkeypatch.setattr(core, "now", lambda: clock[0])
    monkeypatch.setattr(training_service, "timestamp", lambda value=None: timestamp(value) if value is not None else clock[0])
    with closing(Repository(tmp_path / "training.sqlite3")) as repo:
        with closing(KnowledgeWorkbench(tmp_path / "authorized-synthetic")) as library:
            library.lib.seed({"sources": [{"source_id": SOURCE, "title": "Synthetic test material",
                "canonical_url": "https://example.invalid/synthetic-repeatability", "corpus_roles": ["research"]}]}, {"cards": []})
            version = library.lib.record_version(SOURCE, b"Synthetic repeatability source", "fulltext", {}, {},
                {"index_allowed": True, "noncommercial_only": False}, "matched",
                [{"section_path": "Controlled repeatability", "locator": {"paragraph": 1},
                  "text": "Synthetic calibration inputs and prescribed assumptions for this integration fixture."}])
            yield repo, library, clock, version


def freeze(repo, library, period):
    return create_report(repo, ANALYSIS, period=period, display_count=3, knowledge_root=library.root, include_details=True)


def evaluate(repo, library, period):
    report = freeze(repo, library, period)
    profile = report["multi_period"]["training_longitudinal_profile"]
    action, = profile["action_performance_profiles"]
    series, = action["outcome_series"]
    return report, action, series


def train(repo, clock, values, *, dates=(17, 18, 19, 20, 21), planned=1, performed=1):
    service = TrainingService(repo)
    clock[0] = BEFORE
    equipment = service.create_equipment("Synthetic bar", "barbell")
    condition = {"equipment_instance_id": equipment["id"], "load_basis": "external_total_kg",
                 "load_basis_confirmed": True, "rom_protocol": "declared_full", "side": "both",
                 "repetition_semantics": "simultaneous", "settings_confirmed": True, "reference_protocol": PROTOCOL}
    goals = {"muscle_target_ids": [TARGET], "outcome_selection": selection("hypertrophy", 1)}
    exercises = [BENCH] + [service.create_exercise(f"Synthetic lift {index}", "repetitions", "barbell",
                                                  "external_total_kg", side="bilateral")["exercise_id"]
                           for index in range(1, planned)]
    template = (service.create_template("Synthetic chest plan",
        [{"exercise_id": exercise, "condition": condition} for exercise in exercises], template_goals=goals)
        if planned > 1 else None)
    for day, reps in zip(dates, values, strict=True):
        start = datetime.fromisoformat(f"2026-11-{day:02d}T02:00:00+00:00")
        clock[0] = start.isoformat()
        session = service.start_session(template_id=template["id"] if template else None, session_goals=goals)
        actions = session["exercises"] or [service.add_exercise(session["id"], BENCH, condition)]
        drafts = [service.add_set(action["id"], {"completion_state": "draft", "reference_set": True})
                  for action in actions[:performed]]
        clock[0] = (start + timedelta(minutes=3)).isoformat()
        for draft in drafts:
            service.edit_set(draft["set_uuid"], {"completion_state": "completed", "load_value": 60, "load_unit": "kg",
                "reps": reps, "rir": 2, "quality_status": "acceptable", "started_at": (start + timedelta(minutes=2)).isoformat(),
                "ended_at": clock[0]}, base_revision=draft["revision"])
    return exercises


def register(library, clock, version, observed, *, variant="matched", magnitude=1.5, error_sd=0.2):
    identity = {key: observed[key] for key in IDENTITY_FIELDS}
    if variant == "protocol":
        identity["protocol"] = {**identity["protocol"], "reference_protocol_id": "different-protocol"}
    elif variant == "unit":
        identity["outcome_unit"] = "kg"
    elif variant == "one-rep-max":
        identity.update(measurement_mode="one_repetition_max", outcome_unit="kg")
    error = {**identity, "design": "matched_external", "error_kind": "TE", "error_value": error_sd,
             "error_definition": "single_score_absolute_error_sd", "mean_difference": 0.0, "maximum_absolute_bias": 0.2,
             "matched_population_and_conditions": True, "stable_measurement": True, "independent_repeats": True,
             "equal_variance": True, "approximately_gaussian_differences": True}
    if variant == "single-score-only":
        error["approximately_gaussian_differences"] = False
    contract = {"contract_version": VERSION, "measurement_error": error,
                "practical_equivalence": {"unit": "repetitions", "declared_before": BEFORE, "lower_magnitude": magnitude,
                                          "upper_magnitude": magnitude, "provenance": "Synthetic preregistration"},
                "trend_design": {"method": "ols_independent_errors", "alpha": 0.05, "minimum_sessions": 4,
                                 "minimum_span_days": 3, "minimum_coverage": 1, "assessed_at": BEFORE,
                                 "maximum_abs_lag1_residual_correlation": 0.8, "assumptions": {
                                     "linear_mean": True, "independent_observations": True, "equal_error_variance": True,
                                     "approximate_gaussian_errors": True}}}
    if variant == "model-assumption":
        contract["trend_design"]["assumptions"]["independent_observations"] = False
    if variant == "coverage":
        contract["trend_design"]["minimum_sessions"] = 6
    clock[0] = LATE if variant == "late-receipt" else "2026-11-02T00:00:00+00:00"
    claim = {"claim_id": f"synthetic-repeatability-claim:{observed['outcome_series_id']}", "version": "1", "numeric": True,
             "statement": "Reviewable synthetic repeatability registration", "limitations": ["Synthetic evidence only"],
             "scope": {"measurement_reliability": contract},
             "evidence_links": [{"source_id": SOURCE, "source_version_id": version, "span_ids": [f"{version}:s00000"]}]}
    review = {"reviewer": "Synthetic test fixture with AI-assisted contract checks", "reviewer_kind": "ai_assisted",
              "rationale": "Check the synthetic source scope and declared assumptions", "content_checked": True,
              "reviewed_at": BEFORE, "measurement_reliability_checked": variant != "not-reviewed"}
    if variant == "synthetic-review-kind":
        review["reviewer_kind"] = "synthetic_fixture"
    library.review_claim(claim, review)


@pytest.mark.parametrize(("values", "magnitude", "error_sd", "direction", "comparison", "meaning"), [
    ([8, 8, 8, 8, 8], 1.5, 0.2, "unchanged", "within", "no_material_change_candidate"),
    ([8, 8, 8, 8, 9], 5, 0.6, "increase", "within", "no_material_change_candidate"),
    ([8, 9, 10, 11, 12], 1.5, 0.2, "increase", "exceeds", "material_progress"),
    ([8, 9, 10, 11, 12], 7, 0.2, "increase", "exceeds", "no_material_change_candidate"),
])
def test_formal_reports_resolve_reviewed_calibration_by_cutoff(workspaces, values, magnitude, error_sd, direction, comparison, meaning):
    repo, library, clock, version = workspaces
    train(repo, clock, values)
    _, _, absent = evaluate(repo, library, "week")
    assert absent["reliability_status"] == "unresolved"
    register(library, clock, version, absent, magnitude=magnitude, error_sd=error_sd)
    for period in ("week", "month"):
        report, action, series = evaluate(repo, library, period)
        assert [point["value"] for point in series["points"]] == values
        assert series["description"]["direction"] == direction
        assert series["measurement_error_comparison"]["status"] == comparison
        assert series["model_conditional_trend"]["classification"] == meaning
        assert series["measurement_error"]["authority_receipt"]["available_at"] == clock[0]
        items = trajectory_page(repo, report["report_id"], performance_status=series["state"], evidence_status="applicable")["items"]
        assert items
        original = trajectory_detail(repo, report["report_id"], items[0]["series_id"])["items"]
        assert {item["record_ref"] for item in original} == set(action["source_record_ids"])


@pytest.mark.parametrize("variant", ["protocol", "unit", "one-rep-max", "late-receipt", "synthetic-review-kind", "not-reviewed",
                                      "rights-withdrawn", "coverage", "model-assumption", "single-score-only"])
def test_formal_reports_downgrade_missing_or_insufficient_contract_authority(workspaces, variant):
    repo, library, clock, version = workspaces
    train(repo, clock, [8] * 5)
    first, original_action, observed = evaluate(repo, library, "week")
    if variant == "not-reviewed":
        with pytest.raises(ValueError, match="reviewed numeric evidence"):
            register(library, clock, version, observed, variant=variant)
    else:
        register(library, clock, version, observed, variant=variant)
    previously_authorized = None
    if variant == "rights-withdrawn":
        previously_authorized, _, authorized = evaluate(repo, library, "week")
        assert authorized["reliability_status"] == "applicable"
        with library.lib.sources:
            library.lib.sources.execute("UPDATE version SET rights_json=? WHERE version_id=?", ('{"index_allowed":false}', version))
    for period in ("week", "month"):
        _, _, series = evaluate(repo, library, period)
        assert series["description"]["direction"] == "unchanged"
        if variant == "single-score-only":
            assert series["measurement_error_comparison"]["status"] == "unresolved"
            assert series["model_conditional_trend"]["classification"] == "no_material_change_candidate"
        else:
            assert series["model_conditional_trend"] is None
            assert series["state"] == "no_clear_change"
            expected = "within" if variant in {"coverage", "model-assumption"} else "unresolved"
            assert series["measurement_error_comparison"]["status"] == expected
    frozen = load_report(repo, first["report_id"], include_details=True)
    assert frozen["markdown"].encode() == first["markdown"].encode()
    actions = frozen["multi_period"]["training_longitudinal_profile"]["action_performance_profiles"]
    assert actions[0]["fact_id"] == original_action["fact_id"]
    if previously_authorized:
        license_archive = load_report(repo, previously_authorized["report_id"], include_details=True)
        assert license_archive["markdown"].encode() == previously_authorized["markdown"].encode()
        saved_profile = license_archive["multi_period"]["training_longitudinal_profile"]
        assert saved_profile == previously_authorized["multi_period"]["training_longitudinal_profile"]


@pytest.mark.parametrize("days", [(17, 19), (17, 19, 21), (17, 18, 19, 21), (10, 13, 17, 22)])
def test_formal_flat_history_is_descriptive_in_catalogue_and_detail(workspaces, days):
    repo, library, clock, _ = workspaces
    train(repo, clock, [8] * len(days), dates=days)
    for period in ("week", "month"):
        report, _, series = evaluate(repo, library, period)
        assert series["state"] == "no_clear_change"
        assert series["model_conditional_trend"] is None
        assert series["distinct_date_count"] == len(days)
        assert performance_series_reading(series) == ("多次可比训练未见明确进步", "缺少同协议误差依据", "实际意义依据不足")
        viewed = trajectory_page(repo, report["report_id"], performance_status="no_clear_change", evidence_status="unresolved")
        assert viewed["total"] > 0
        assert viewed["facets"]["performance_statuses"] == {"no_clear_change": "可比表现未见明确变化"}
        assert "possible_plateau_unconfirmed" not in viewed["facets"]["performance_statuses"]


@pytest.mark.parametrize(("performed", "dates", "values", "calibrate", "expected"), [
    (3, (17, 21), (10, 8), False, "concordant_observed_decline"),
    (3, (17, 18, 19, 20, 21), (12, 11, 10, 9, 8), True, "declining_signal"),
    (1, (17, 21), (10, 8), False, "single_comparable_exercise"),
])
def test_target_decline_and_planned_coverage_in_formal_reports(workspaces, performed, dates, values, calibrate, expected):
    repo, library, clock, version = workspaces
    exercises = train(repo, clock, values, dates=dates, planned=3, performed=performed)
    if calibrate:
        profile = freeze(repo, library, "week")["multi_period"]["training_longitudinal_profile"]
        for action in profile["action_performance_profiles"]:
            register(library, clock, version, action["outcome_series"][0])
    for period in ("week", "month"):
        profile = freeze(repo, library, period)["multi_period"]["training_longitudinal_profile"]
        target, = profile["user_intent_target_profiles"]
        assert target["cross_exercise_pattern"] == expected
        assert target["attribution_basis"] == "user_selected_plan" and target["measured_adaptation"] == "not_measured"
        if performed == 1:
            assert set(target["planned_without_observations"]) == set(exercises[1:])
        assert set(action["exercise_id"] for action in target["included_exercises"]) == set(exercises[:performed])
        for action in target["included_exercises"]:
            assert action["decline_continuity"] == ("model_supported" if calibrate else "unresolved")
            series, = action["outcome_series"]
            assert [point["value"] for point in series["points"]] == list(values)
            assert series["description"]["direction"] == "decrease"
            assert series["reliability_status"] == ("applicable" if calibrate else "unresolved")
