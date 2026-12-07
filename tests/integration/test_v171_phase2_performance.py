"""Synthetic action series, historical intent and measurement gate receipts."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
from math import sqrt

import pytest

from healthzip.analytics.training_performance import build_performance_profiles
from healthzip.db.repository import Repository
from healthzip.science.contracts import Window
from healthzip.training import TrainingService
from healthzip.training import service as service_module
from healthzip.training.semantics import timestamp
from tests.science.test_contracts_and_strength import row as science_row

WINDOW = Window("2026-11-01T00:00:00+00:00", "2026-12-01T00:00:00+00:00",
                "2026-12-02T00:00:00+00:00")
BENCH = "psa.ex.barbell_bench_press"
TARGET = "muscle.pectoralis_major"
TARGET_B = "muscle.latissimus_dorsi"
PROTOCOL = {"protocol_id": "synthetic-bench-protocol", "version": "1", "reference_policy_id": "first-work-set",
            "effort_protocol": "target-rir-2", "tempo": "controlled", "rest_protocol": "user-180s"}


def observation(index, **fields):
    date = datetime(2026, 11, 1, 1, tzinfo=timezone.utc) + timedelta(days=index)
    session = f"session-{index}"
    return science_row(index, session_id=session, session_exercise_id=f"instance-{index}",
                       exercise_id=BENCH, reference_protocol=PROTOCOL,
                       session_started_at=(date - timedelta(minutes=10)).isoformat(),
                       started_at=(date - timedelta(minutes=1)).isoformat(),
                       ended_at=date.isoformat(), event_end=date.isoformat(),
                       available_at=date.isoformat(), **fields)


def selection(domain, revision):
    return {"domain_id": domain, "target_source": "user_explicit", "revision": revision,
            "effective_from": "2026-09-01T00:00:00+00:00"}


def build(rows, plan=None, **kwargs):
    def lookup(session, cutoff):
        return {} if plan is None else plan(session, cutoff)

    return build_performance_profiles(None, rows, window=WINDOW, historical_sessions=lookup, **kwargs)


def test_action_performance_retains_reference_and_all_ordinary_points():
    first, second = observation(1, reps=8), observation(2, reps=10)
    bonus = {**second, "set_id": "bonus", "id": "bonus", "set_position": 2,
             "reps": 99, "is_reference": False, "rir": None}
    result = build([first, second, bonus])
    action = result["action_performance_profiles"][0]
    series = action["outcome_series"][0]
    assert action["state"] == "progressing_signal"
    assert [p["value"] for p in series["points"]] == [8, 10]
    assert result["ordinary_descriptions"]["record_count"] == 3
    assert series["description"]["method"] == "theil_sen_descriptive_only"
    assert series["model_conditional_trend"] is None


@pytest.mark.parametrize("change", [
    {"equipment_instance_id": "another-bar"}, {"rom_protocol": "half"},
    {"settings": {"grip_width": "wide"}}, {"load_basis": "plates_per_side_kg"}, {"bench_angle": 25},
])
def test_condition_change_separates_tasks(change):
    result = build([observation(1, reps=8), observation(3, reps=9, **change)])
    action = result["action_performance_profiles"][0]
    assert action["state"] == "insufficient_data"
    assert len(action["outcome_series"]) == 2
    assert not action["component_comparisons"]


@pytest.mark.parametrize("change", [
    {"pain_flag": True}, {"quality_status": "restricted"},
    {"settings_confirmed": False}, {"available_at": None}, {"conflicted": True},
])
def test_restricted_or_unverifiable_observations_are_excluded(change):
    row = {**observation(2, reps=10), **change}
    result = build([observation(1, reps=8), row])
    assert result["coverage"]["independent_reference_observations"] == 1
    assert any(item["record_id"] == "set-2" for item in result["exclusions"])


@pytest.mark.parametrize(("later", "status"), [
    ({"load_value": 65, "reps": 6, "rir": 2}, "component_tradeoff"),
    ({"load_value": 60, "reps": 10, "rir": 0}, "component_tradeoff"),
    ({"load_value": 60, "reps": 10, "rir": None}, "component_missing"),
])
def test_repetition_load_and_effort_tradeoffs_are_preserved(later, status):
    result = build([observation(1, reps=8), observation(2, **later)])
    action = result["action_performance_profiles"][0]
    assert action["state"] == "no_clear_change"
    assert action["component_comparisons"][0]["status"] == status
    point = result["reference_observations"][-1]
    assert point["raw_rir"] == later["rir"]
    assert point["rir"] == later["rir"]
    if later["load_value"] == 65:
        assert len(action["outcome_series"]) == 2


@pytest.mark.parametrize(("mode", "field", "unit"), [
    ("duration", "duration_s", "s"), ("distance", "distance_m", "m"),
])
def test_duration_distance_strength_keep_independent_endpoints(mode, field, unit):
    extra = {"measurement_mode": mode, "reps": None, "rir": None}
    result = build([observation(1, **extra, **{field: 30}), observation(2, **extra, **{field: 45})])
    series = result["action_performance_profiles"][0]["outcome_series"][0]
    assert series["outcome_unit"] == unit
    assert series["state"] == "progressing_signal"
    assert series["description"]["observed_change"] == 15


def test_selection_prefers_prospective_explicit_and_never_best():
    first = observation(1, reps=8)
    second = {**first, "set_id": "explicit", "id": "explicit", "reps": 7, "set_position": 2,
              "reference_protocol": {**PROTOCOL, "reference_policy_id": "explicit-position"},
              "reference_selection": {"origin": "user_explicit"}}
    output = build([first, second])
    assert [point["record_id"] for point in output["reference_observations"]] == ["explicit"]
    late = {**second, "reference_declared_at": "2026-11-25T00:00:00Z"}
    assert [point["record_id"] for point in build([first, late])["reference_observations"]] == ["set-1"]


def test_at_least_rir_retains_the_entered_value_and_open_interval():
    raw = observation(1, reps=8, rir=4, rir_qualifier="at_least")
    point = build([raw])["reference_observations"][0]
    assert point["raw_rir"] == 4 and point["rir"] is None
    assert point["rir_interval"] == {"lower": 4, "upper": None}


def test_target_separates_action_directions_goal_revisions_and_ambiguous_defaults():
    def plan(session, cutoff):
        index = int(session.rsplit("-", 1)[-1])
        target_ids = [TARGET, TARGET_B] if index == 6 else [TARGET]
        domain, version = ("power", 2) if index == 5 else ("hypertrophy", 1)
        return {"exercises": [{"id": f"instance-{index}"}], "plan_snapshot": {
            "session_goals": {"muscle_target_ids": target_ids, "outcome_selection": selection(domain, version)},
        }}

    other_id = "psa.ex.machine_chest_press"
    rows = [observation(1, reps=8), observation(2, reps=10),
            {**observation(3, reps=10), "exercise_id": other_id},
            {**observation(4, reps=8), "exercise_id": other_id},
            observation(5), observation(6)]
    output = build(rows, plan)
    groups = {group["goal_revision"]: group for group in output["user_intent_target_profiles"] if group["target_id"]}
    assert groups[1]["cross_exercise_pattern"] == "heterogeneous"
    assert groups[1]["attribution_basis"] == "user_selected_plan"
    assert groups[1]["measured_adaptation"] == "not_measured"
    assert groups[1]["supporting_observation_ids"] == ["set-2"]
    assert groups[1]["contradictory_observation_ids"] == ["set-4"]
    assert groups[2]["cross_exercise_pattern"] == "single_exercise_only"
    ambiguous = next(group for group in output["user_intent_target_profiles"] if not group["target_id"])
    assert ambiguous["cross_exercise_pattern"] == "target_assignment_ambiguous"
    assert ambiguous["possible_target_ids"] == [TARGET, TARGET_B]
    assert not ambiguous["included_exercises"]


def test_same_day_two_sessions_and_no_repeat_error_do_not_establish_plateau():
    at = "2026-11-02T05:03:00+00:00"
    same_day = {**observation(2), "ended_at": at, "started_at": at, "event_end": at, "available_at": at}
    single_day = build([observation(1), same_day])["action_performance_profiles"][0]
    assert single_day["state"] == "insufficient_data"
    two_days = build([observation(1), observation(2)])["action_performance_profiles"][0]
    assert two_days["state"] == "no_clear_change"
    flat = build([observation(i) for i in range(1, 5)])["action_performance_profiles"][0]
    assert flat["state"] == "possible_plateau_unconfirmed"
    assert flat["outcome_series"][0]["model_conditional_trend"] is None


@pytest.fixture
def temporal_workbench(tmp_path, monkeypatch):
    now = [datetime(2026, 9, 1, 2, tzinfo=timezone.utc)]
    monkeypatch.setattr(service_module, "timestamp", lambda value=None: timestamp(value) if value is not None else now[0].isoformat())
    with closing(Repository(tmp_path / "synthetic-training.sqlite")) as repo:
        service = TrainingService(repo, user_id="synthetic-phase2")
        machine = service.create_equipment("Synthetic bar", "barbell")
        condition = {"equipment_instance_id": machine["id"], "load_basis": "external_total_kg",
                     "load_basis_confirmed": True, "rom_protocol": "declared_full", "side": "both",
                     "repetition_semantics": "simultaneous", "settings_confirmed": True,
                     "reference_protocol": PROTOCOL}
        def session(day, reps, *, goals=None, template=None, repeat_design=None):
            now[0] = datetime.fromisoformat(day + "T02:00:00+00:00")
            started = service.start_session(template_id=template, session_goals=goals)
            action = (started["exercises"] or [service.add_exercise(started["id"], BENCH, condition)])[0]
            planned = {"repeat_measurement_design_id": repeat_design} if repeat_design else {}
            draft = service.add_set(action["id"], {"completion_state": "draft", "reference_set": True}, planned=planned)
            now[0] += timedelta(minutes=3)
            recorded = service.edit_set(draft["set_uuid"], {"completion_state": "completed", "load_value": 60,
                "load_unit": "kg", "reps": reps, "rir": 2, "quality_status": "acceptable",
                "started_at": (now[0] - timedelta(minutes=1)).isoformat(), "ended_at": now[0].isoformat()},
                base_revision=draft["revision"])
            return recorded
        yield service, session, condition


def history_profile(service, reliability=None):
    events = service.events_as_of(cutoff_time=WINDOW.cutoff_time, window_start=WINDOW.start, window_end=WINDOW.end,
                                  _replay_only=True)
    rows = service.history_as_of(cutoff_time=WINDOW.cutoff_time, window_start=WINDOW.start, window_end=WINDOW.end,
                                include_incomplete=True, _events=events)
    return build_performance_profiles(service, rows, window=WINDOW, training_events=events,
                                      protocol_reliability=reliability)


def _repeat_contract(point, repeat_pairs):
    scope = {key: point[key] for key in ("task_id", "outcome_series_id", "outcome_unit", "measurement_mode", "protocol")}
    return {"measurement_error": {**scope, "design": "dedicated_test_retest", "declaration_id": "synthetic-calibration-v1",
            "dedicated_protocol_provenance": "synthetic controlled test-retest design",
            "declared_at": "2026-09-01T00:00:00Z", "available_at": "2026-10-21T00:00:00Z",
            "maximum_absolute_bias": 0.5, "independent_repeats": True, "equal_variance": True,
            "no_systematic_change": True, "approximately_gaussian_differences": True,
            "repeat_pairs": [{"first_record_id": first["set_uuid"], "second_record_id": later["set_uuid"]}
                             for first, later in repeat_pairs]},
            "trend_design": {"method": "ols_independent_errors", "alpha": 0.05,
                "minimum_sessions": 4, "minimum_span_days": 10, "minimum_coverage": 1,
                "assessed_at": "2026-10-21T00:00:00Z", "maximum_abs_lag1_residual_correlation": 0.8,
                "assumption_evidence_refs": ["synthetic controlled study design"],
                "assumptions": {"linear_mean": True, "independent_observations": True,
                    "equal_error_variance": True, "approximate_gaussian_errors": True}},
            "practical_equivalence": {"unit": "repetitions", "lower_magnitude": 5, "upper_magnitude": 5,
                "declared_before": "2026-10-31T00:00:00Z", "provenance": "synthetic preregistration"}}


def _dedicated_pairs(session, final_reps=7):
    design = {"repeat_design": "synthetic-calibration-v1"}
    return [(session("2026-10-01", 8, **design), session("2026-10-02", 9, **design)),
            (session("2026-10-03", 8, **design), session("2026-10-04", final_reps, **design))]


def test_dedicated_repeat_error_and_preregistered_equivalence_require_ledger_facts(temporal_workbench):
    service, session, _ = temporal_workbench
    paired = _dedicated_pairs(session)
    ordinary = session("2026-10-05", 8)
    for day in (1, 5, 10, 15, 20):
        session(f"2026-11-{day:02d}", 8)
    point = history_profile(service)["reference_observations"][0]
    contract = _repeat_contract(point, paired)
    def evaluate():
        return history_profile(service, {point["outcome_series_id"]: contract})["action_performance_profiles"][0]["outcome_series"][0]
    series = evaluate()
    assert series["state"] == "possible_plateau_supported"
    assert series["measurement_error"]["TE"] == pytest.approx(1)
    assert series["measurement_error"]["MDC95_two_scores"] == pytest.approx(1.96 * sqrt(2))
    assert len(series["measurement_error"]["repeat_event_ids"]) == 4
    assert len(series["measurement_error"]["preregistration_event_ids"]) == 4
    contract["measurement_error"]["approximately_gaussian_differences"] = False
    assert evaluate()["measurement_error"]["MDC95_two_scores"] is None
    contract["practical_equivalence"] = None
    assert evaluate()["state"] == "possible_plateau_unconfirmed"
    contract["measurement_error"]["repeat_pairs"][0]["first_record_id"] = ordinary["set_uuid"]
    assert "repeat_measurement_design_not_preregistered" in evaluate()["reason_codes"]
    contract["measurement_error"]["repeat_pairs"][0]["first_record_id"] = "nonexistent-repeat"
    assert "repeat_pair_provenance_incomplete" in evaluate()["reason_codes"]


@pytest.mark.parametrize(("mode", "reason"), [
    ("icc_only", "dedicated_or_external_repeat_design_required"),
    ("wrong_protocol", "measurement_error_task_protocol_mismatch"),
    ("post_hoc", "practical_equivalence_not_preregistered"),
    ("systematic_bias", "repeat_measurement_learning_or_systematic_bias"),
    ("autocorrelation", "ols_residual_autocorrelation_exceeds_protocol_bound"),
])
def test_reliability_gate_fails_closed_for_mismatched_or_unchecked_evidence(temporal_workbench, mode, reason):
    service, session, _ = temporal_workbench
    paired = _dedicated_pairs(session, final_reps=11 if mode == "systematic_bias" else 7)
    for day, reps in ((1, 8), (5, 11), (10, 12), (15, 11), (20, 8)):
        session(f"2026-11-{day:02d}", reps)
    point = history_profile(service)["reference_observations"][0]
    contract = _repeat_contract(point, paired)
    if mode == "icc_only":
        contract["measurement_error"].update(design="icc_only", ICC=.95)
    elif mode == "wrong_protocol":
        contract["measurement_error"]["protocol"] = {"reference_protocol_id": "1RM"}
    elif mode == "post_hoc":
        contract["practical_equivalence"]["declared_before"] = "2026-11-04T00:00:00Z"
    elif mode == "autocorrelation":
        contract["trend_design"]["maximum_abs_lag1_residual_correlation"] = 0
    action = history_profile(service, {point["outcome_series_id"]: contract})["action_performance_profiles"][0]
    series = action["outcome_series"][0]
    assert series["state"] != "possible_plateau_supported"
    assert series["model_conditional_trend"] is None
    assert reason in series["reason_codes"]


def test_fast_goal_replay_preserves_actual_session_template_versions(temporal_workbench):
    service, session, condition = temporal_workbench
    template = service.create_template("Synthetic historic goals", [], template_goals={
        "muscle_target_ids": [TARGET], "outcome_selection": selection("hypertrophy", 1)})
    first = session("2026-11-02", 8, template=template["id"])
    service.update_template(template["id"], template["name"], [], base_revision=1, template_goals={
        "muscle_target_ids": [TARGET_B], "outcome_selection": selection("maximal_strength", 2)})
    second = session("2026-11-04", 9, template=template["id"])
    profile = history_profile(service)
    targets = {(group["target_id"], group["goal_revision"], group["outcome_domain"])
               for group in profile["user_intent_target_profiles"]}
    assert targets == {(TARGET, 1, "hypertrophy"), (TARGET_B, 2, "maximal_strength")}
    assert [row["record_id"] for row in profile["reference_observations"]] == [first["set_uuid"], second["set_uuid"]]
