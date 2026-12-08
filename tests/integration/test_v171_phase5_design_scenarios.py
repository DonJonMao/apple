"""Phase 5 exercises the specified directional contrasts on synthetic facts."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
from math import sqrt
from statistics import stdev

import pytest

from healthzip.advice import save_profile
from healthzip.db.repository import Repository
from healthzip.training import TrainingService, session_review
from healthzip.training import service as training_service
from healthzip.training.semantics import timestamp
from healthzip.ui.training_bridge import _session_review_reading
from tests.integration.test_daily_training_page import ordinary_setup
from tests.integration.test_multi_period_boundaries import revision
from tests.integration.test_v171_phase2_performance import (
    BENCH,
    PROTOCOL,
    TARGET,
    _dedicated_pairs,
    _repeat_contract,
    build,
    history_profile,
    observation,
    selection,
)
from tests.integration.test_v171_phase2_performance import (
    temporal_workbench as temporal_workbench,
)
from tests.integration.test_v171_phase3_action_review import numbers
from tests.integration.test_v171_training_associations import (
    RHR,
    SDNN,
    associations,
    at,
    insert,
    outcome,
    sample,
)
from tests.product_refresh_fixture import training_session
from tests.science.test_sleep_strength import calculate
from tests.sleep_strength_fixture import CUTOFF, START, import_sleep

INCLINE = "psa.ex.smith_incline_press"
FLY = "psa.ex.cable_chest_fly"
CHEST_ACTIONS = (BENCH, INCLINE, FLY)


@pytest.mark.parametrize(("reps", "pattern", "states"), [
    ([(8, 10), (10, 11), (12, 13)], "concordant_improvement", ["progressing_signal"] * 3),
    ([(8, 8), (10, 10), (12, 12)], "concordant_no_clear_change", ["no_clear_change"] * 3),
    ([(8, 8), (10, 11), (12, 11)], "heterogeneous", ["no_clear_change", "progressing_signal", "declining_signal"]),
    ([(10, 8), (10, 8), (10, 8)], "concordant_observed_decline", ["declining_signal"] * 3),
    ([(8, 10)], "single_exercise_only", ["progressing_signal"]),
], ids=["three-up", "three-stable", "flat-up-down", "three-observed-down", "one-action"])
def test_p5_chest_performance_retains_each_action_direction_and_original_unit(reps, pattern, states):
    exercises = CHEST_ACTIONS[:len(reps)]
    rows = []
    for index, (exercise, values) in enumerate(zip(exercises, reps)):
        for visit, count in enumerate(values, 1):
            identity = f"chest-{index}-{visit}"
            rows.append({**observation(visit, reps=count, load_value=30 + index * 10),
                "set_id": identity, "id": identity, "exercise_id": exercise,
                "session_exercise_id": f"instance-{visit}-{index}",
                "reference_protocol": {**PROTOCOL, "protocol_id": f"synthetic-{index}"}})

    def plan(session, cutoff):
        visit = session.rsplit("-", 1)[-1]
        return {"exercises": [{"id": f"instance-{visit}-{index}"} for index in range(len(reps))],
                "plan_snapshot": {"session_goals": {"muscle_target_ids": [TARGET],
                    "outcome_selection": selection("hypertrophy", 1)}}}

    result = build(rows, plan)
    target, = result["user_intent_target_profiles"]
    assert target["target_id"] == TARGET and target["cross_exercise_pattern"] == pattern
    assert target["coverage"] == {"exercise_trajectories": len(reps), "comparable_exercise_trajectories": len(reps)}
    assert target["attribution_basis"] == "user_selected_plan" and target["measured_adaptation"] == "not_measured"
    assert not {"score", "total_load", "total_reps", "e1rm", "total_e1rm", "volume", "outcome_series"} & set(target)
    for index, action in enumerate(target["included_exercises"]):
        assert (action["exercise_id"], action["state"]) == (exercises[index], states[index])
        series, = action["outcome_series"]
        assert [point["record_id"] for point in series["points"]] == [f"chest-{index}-1", f"chest-{index}-2"]
        assert [point["value"] for point in series["points"]] == list(reps[index])
        assert series["outcome_unit"] == "repetitions" and series["normalized_unit"] == "kg"
        assert series["normalized_load"] == 30 + index * 10 and series["reliability_status"] == "unresolved"
        assert action["decline_continuity"] == "unresolved"
        if pattern == "concordant_observed_decline":
            assert series["description"]["direction"] == "decrease"
            assert not series["model_conditional_trend"]
            assert series["measurement_error_comparison"]["status"] == "unresolved"


def test_p5_more_sessions_do_not_mean_an_improvement_in_constant_performance():
    rows = [observation(day, reps=8) for day in (1, 8, 10)]
    days = [datetime.fromisoformat(row["event_end"]).date() for row in rows]
    assert days[0].isocalendar().week != days[1].isocalendar().week == days[2].isocalendar().week
    profile, = build(rows)["action_performance_profiles"]
    assert profile["training_session_count"] == 3 and profile["observation_session_count"] == 3
    assert profile["state"] == "no_clear_change"
    series, = profile["outcome_series"]
    assert [point["value"] for point in series["points"]] == [8, 8, 8]
    assert series["description"]["observed_change"] == 0 and series["model_conditional_trend"] is None


@pytest.mark.parametrize(("values", "classification", "below_limit"), [
    ([8, 8, 9, 9, 9], "uncertain", True),
    ([8, 11, 14, 17, 20], "material_progress", False),
], ids=["below-repeatability", "above-repeatability"])
def test_p5_repeatability_limits_require_the_recorded_protocol(temporal_workbench, values, classification, below_limit):
    service, session, _ = temporal_workbench
    pairs = _dedicated_pairs(session)
    actuals = [session(f"2026-11-{day:02d}", reps) for day, reps in zip((1, 5, 9, 13, 17), values)]
    references = history_profile(service)["reference_observations"]
    point = references[0]
    result = history_profile(service, {point["outcome_series_id"]: _repeat_contract(point, pairs)})
    profile, = result["action_performance_profiles"]
    series, = profile["outcome_series"]
    difference = values[-1] - values[0]
    known_limit = 1.96 * stdev([1, -1])
    assert series["description"]["observed_change"] == difference
    assert {point["record_id"] for point in series["points"]} == {row["set_uuid"] for row in actuals}
    assert series["measurement_error"]["TE"] == pytest.approx(stdev([1, -1]) / sqrt(2))
    assert series["measurement_error"]["MDC95_two_scores"] == pytest.approx(known_limit)
    assert (difference < known_limit) == below_limit
    model = series["model_conditional_trend"]
    assert model["classification"] == classification and model["evidence_status"] == "model_conditional"
    assert series["state"] == "progressing_signal"  # Descriptive direction, independently of interval classification.


def test_p5_strength_drop_on_equal_typical_sleep_preserves_both_original_facts(tmp_path):
    path = tmp_path / "synthetic-equal-sleep.sqlite3"
    start = datetime.fromisoformat(START)
    with closing(Repository(path)) as repo:
        service = TrainingService(repo)
        service.create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
        for offset in range(-28, 11):
            import_sleep(repo, start + timedelta(days=offset), 450)
        actual_sets = []
        for day, reps in ((3, 10), (10, 8)):
            _, (actual,) = training_session(service, start.replace(day=day, hour=18), reps, extra_sets=False)
            actual_sets.append(actual["set_uuid"])
    metric = calculate(path, {"timezone": "Asia/Shanghai"}, cutoff=CUTOFF)
    group, = metric["value"]["groups"]
    assert [(row["sleep_minutes"], row["reps"], row["classification"]) for row in group["rows"]] == [
        (450, 10, "typical"), (450, 8, "typical")]
    assert [ref for row in group["rows"] for ref in row["record_refs"]] == actual_sets
    adjacent, = group["adjacent_changes"]
    assert (adjacent["sleep_minutes_difference"], adjacent["reps_difference"]) == (0, -2)
    assert group["median_difference"] is None and not group["support"]
    assert any("配对睡眠时长无变异" in limitation for limitation in group["limitations"])


def test_p5_rhr_sdnn_and_actual_improvement_can_disagree_without_a_causal_claim(tmp_path):
    with closing(Repository(tmp_path / "synthetic-physiology-direction.sqlite3")) as repo:
        insert(repo, [sample(RHR, "rhr-first", at(17, 7), 60, "bpm"), sample(RHR, "rhr-next", at(18, 7), 68, "bpm"),
            sample(SDNN, "sdnn-first", at(17, 7), 41, "ms"), sample(SDNN, "sdnn-next", at(18, 7), 26, "ms")])
        facts, explanations = associations(repo, reference_observations=[outcome(17), {**outcome(18), "value": 12}])
    for fact_id, values in (("resting_heart_rate_before_strength", [60, 68]), ("sdnn_before_strength", [41, 26])):
        fact = facts[fact_id]
        series, = fact["series"]
        assert [item["exposure"]["value"] for item in series["pairs"]] == values
        assert [item["outcome"]["value"] for item in series["pairs"]] == [10, 12]
        assert [item["outcome"]["record_id"] for item in series["pairs"]] == ["set-17", "set-18"]
        assert fact["status"] == "descriptive_only" and fact["inference_method"] is None
        candidate = next(item for item in explanations if item["candidate_id"] == fact_id)
        assert not candidate["supporting_observations"] and not candidate["contradictory_observations"]
        assert candidate["evidence_level"] == "co_occurrence" and "causality" in candidate["applicability_limits"]


def test_p5_three_action_review_order_changes_only_before_binding(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    now = datetime.fromisoformat("2026-11-04T08:00:00+08:00")

    def clock(value=None):
        return timestamp(value) if value is not None else now.isoformat()

    def advance():
        nonlocal now
        now += timedelta(minutes=1)

    monkeypatch.setattr(training_service, "timestamp", clock)
    monkeypatch.setattr(session_review, "timestamp", clock)
    with closing(Repository(tmp_path / "synthetic-chest-plan.sqlite3")) as repo:
        service = TrainingService(repo)
        definitions = [service.get_exercise(exercise) for exercise in CHEST_ACTIONS]
        assert [definition["exercise_id"] for definition in definitions] == list(CHEST_ACTIONS)
        assert [definition["equipment_type"] for definition in definitions] == ["barbell", "smith", "cable"]
        assert [definition["movement_patterns"] for definition in definitions] == [
            ["horizontal_push"], ["horizontal_push"], ["shoulder_adduction"]]
        assert len({definition["exercise_id"] for definition in definitions}) == 3
        assert all(not definition.get("reviewed_anatomy") and definition["scientific_review"]["status"] == "unreviewed"
                   for definition in definitions)
        roles = [{row["muscle_id"]: row["proposed_role"] for row in definition["muscle_participation_proposals"]}
                 for definition in definitions]
        assert [item["pectoralis_major"] for item in roles] == ["direct"] * 3
        assert [item.get("triceps_brachii") for item in roles] == ["direct", "indirect", None]

        earlier = service.start_session("合成胸日历史实绩")
        prior_sets = []
        for exercise, load, reps in zip(CHEST_ACTIONS, (55, 40, 17.5), (7, 9, 11)):
            action = service.add_exercise(earlier["id"], exercise, {})
            advance()
            saved = service.add_set(action["id"], {"completion_state": "completed", "reps": reps,
                "load_value": load, "load_unit": "kg", "ended_at": clock()})
            prior_sets.append((saved["set_uuid"], load, reps))
        advance()
        service.end_session(earlier["id"], ended_at=clock())
        now += timedelta(days=3)
        session = service.start_session("合成胸日三动作")
        sid = session["id"]
        actions, planned = [], []
        for exercise, load, reps in zip(CHEST_ACTIONS, (60, 45, 20), (8, 10, 12)):
            action = service.add_exercise(sid, exercise, {})
            target = {"load_value": load, "load_unit": "kg", "reps_min": reps, "reps_max": reps}
            group = service.add_set(action["id"], planned=target)
            actions.append(action["id"])
            planned.append((group, load, reps))

        def issue(identity, *, refresh=False):
            advance()
            request = session_review.capture_request(repo, sid, request_id=identity, refresh=refresh)
            result = session_review.issue_review(repo, request)
            assert result["status"] == "ready"
            review = result["review"]
            assert review["cutoff_time"] == request["cutoff_time"] == clock()
            return review

        first = issue("synthetic-original-order")
        view = _session_review_reading(repo, service.get_session(sid), {})["review"]
        assert view["review_id"] == first["review_id"]
        assert [action["exercise_id"] for action in view["actions"]] == list(CHEST_ACTIONS)
        for action, (group, load, reps), (old_id, old_load, old_reps) in zip(view["actions"], planned, prior_sets):
            assert datetime.fromisoformat(action["cutoff_time"]) == datetime.fromisoformat(first["cutoff_time"])
            original, = action["original_plan"]
            assert original["set_uuid"] == group["set_uuid"]
            assert (float(original["target"]["load_value"]), original["target"]["load_unit"],
                    original["target"]["reps_min"]) == (load, "kg", reps)
            historical, = action["history"]["records"]
            assert (historical["set_uuid"], float(historical["load_value"]), historical["load_unit"],
                    historical["reps"]) == (old_id, old_load, "kg", old_reps)
            assert not any(option["load"] is not None for group in action["groups"] for option in group["options"])
        assert view["goals"]["outcome_status"] == "unspecified"
        assert view["muscle_coverage"]["status"] == "unavailable"

        advance()
        service.reorder_exercises(sid, actions[::-1], base_revision=service.get_session(sid)["revision"])
        second = issue("synthetic-reordered", refresh=True)
        assert [action["instance_id"] for action in second["actions"]] == actions[::-1]
        assert second["review_id"] != first["review_id"] and second["plan_revision"] != first["plan_revision"]
        assert session_review.load_review(repo, sid, first["review_id"]) == first

        advance()
        first_set = planned[0][0]
        assert service.edit_set(first_set["set_uuid"], {"completion_state": "completed", "reps": 8,
            "load_value": 60, "load_unit": "kg", "ended_at": clock()}, base_revision=first_set["revision"])["status"] == "saved"
        extra = service.add_exercise(sid, "psa.ex.barbell_back_squat", {})
        actual = service.add_set(extra["id"], {"completion_state": "completed", "reps": 7,
            "load_value": 40, "load_unit": "kg", "ended_at": clock()})
        changed = service.edit_set(actual["set_uuid"], {"reps": 6}, base_revision=actual["revision"])
        assert changed["reps"] == 6
        locked = _session_review_reading(repo, service.get_session(sid), {})
        assert locked["status"] == "locked" and locked["review"]["review_id"] == second["review_id"]
        assert [action["instance_id"] for action in locked["review"]["actions"]] == actions[::-1]
        assert session_review.load_review(repo, sid, second["review_id"]) == second
        requests = repo.one("SELECT COUNT(*) FROM training_event WHERE action='issue_session_pretraining_review'")[0]
        assert requests == 2


def test_p5_visible_body_values_do_not_change_reviewed_load_options(tmp_path, monkeypatch):
    repo, service, action, *_ = ordinary_setup(tmp_path, monkeypatch)
    with closing(repo):
        save_profile(repo, {"training_goal": "strength"})
        sid = action["session_id"]
        initial = session_review.issue_review(repo, session_review.capture_request(repo, sid, request_id="no-body"))["review"]
        options = numbers(initial["actions"][0])
        assert options and initial["body"]["metrics"]["STATE-RHR"]["value"] is None

        entered = datetime.now(timezone.utc)
        revision(repo, 901, "resting_heart_rate_bpm", 79, (entered - timedelta(hours=1)).isoformat(),
                 available=entered.isoformat())
        repo.conn.commit()
        refreshed = session_review.capture_request(repo, sid, request_id="body-visible", refresh=True)
        observed = session_review.issue_review(repo, refreshed)["review"]
        assert observed["review_id"] != initial["review_id"]
        assert observed["body"]["metrics"]["STATE-RHR"]["value"] is not None
        assert numbers(observed["actions"][0]) == options
        assert observed["actions"][0]["original_plan"] == initial["actions"][0]["original_plan"]
        assert service.get_set(action["sets"][0]["set_uuid"])["completion_state"] == "draft"
