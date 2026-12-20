"""Monthly semantics beyond the core case, without model-authored responses.

Source changes and same-session ambiguity already have direct regressions in
test_report_observations.py. The formal historical visibility inventory is also
covered in test_multi_period_boundaries.py. Here the new observation projection
must preserve those boundaries through its own summaries and pending actions.
"""
import json
from contextlib import closing
from copy import deepcopy

import pytest

from healthzip.analytics.muscle_judgment import prepare_report_judgments
from healthzip.analytics.report_observations import attach_report_plan, describe_case, fact_reading
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.multi_period import build_multi_period
from healthzip.workflows.observation_followup import _context, bind_observation_followups
from healthzip.workflows.report_reading import observation_action_reading
from tests.monthly_report_v3_fixture import DAYS, seed_monthly_v3
from tests.muscle_judgment_fixture import BENCH, CHEST, training_clock
from tests.synthetic_arrival import fixture_sql


def _points(values, *, position=1, series="first", condition="original"):
    return [{"id": f"{series}-{index}", "revision": 1, "series_id": series, "exercise_id": BENCH,
             "exercise": "合成卧推", "set_position": position, "session_id": f"session-{index}",
             "date": DAYS[index + 2], "occurred_at": DAYS[index + 2] + "T18:00:00+08:00",
             "value": value, "phase": "in_period", "comparison_eligible": True, "unit": "repetitions",
             "condition": {"equipment_instance_id": condition}, "load": 60, "load_unit": "kg",
             "load_basis": "external_total_kg", "limitations": [], "exercise_position": 0,
             "sleep": None, "physiology": []} for index, value in enumerate(values)]


def _case(points, cutoff="2026-12-01T00:00:00+08:00"):
    scope = {"kind": "pretraining", "cutoff_time": cutoff, "timezone": "Asia/Shanghai",
             "observation_context": _context()}
    facts, actions = describe_case(points, [], scope)
    return {"status": "unavailable", "target_id": CHEST, "scope": scope,
            "outcomes": ["fixed_load_repetitions"], "plan": [],
            "attribution": {"declarations": [{"basis": "declared_training_target", "domain": "local_muscular_endurance",
                                               "goal_revision": "1"}]},
            "descriptive_facts": facts, "observation_actions": actions}


def _store_prior(repo, entry):
    review = {"review_id": "prior-observation", "session_uuid": "prior-session", "user_id": "local",
              "cutoff_time": entry["scope"]["cutoff_time"], "muscle_judgments": [entry]}
    with training_clock("2026-12-01T01:00:00+08:00"):
        TrainingService(repo)._mutate("issue_session_pretraining_review", "session_pretraining_review", "prior-session", {},
            lambda *_: {"status": "ready", "review": review, "review_id": "prior-observation"},
            event_id="prior-observation", invalidates=False)
    return repo.one("SELECT result_json FROM training_event WHERE event_id='prior-observation'")[0]


def _formal_cases(repo, seeded):
    multi = build_multi_period(repo, seeded["analysis"], period="month", report_month="2026-11", display_count=2,
                               with_calendar_facts=True, with_judgment_history=True)
    attach_report_plan(multi, repo, seeded["analysis"]["selection_context"])
    return multi, prepare_report_judgments(multi)


def test_same_median_in_reverse_time_order_has_opposite_observed_direction():
    left, _ = describe_case(_points([6, 7, 8, 11]), [], {"kind": "month"})
    right, _ = describe_case(_points([11, 8, 7, 6]), [], {"kind": "month"})
    assert left[0]["in_period"]["median"] == right[0]["in_period"]["median"] == 7.5
    assert "逐次增加" in fact_reading(left[0])
    assert "逐次减少" in fact_reading(right[0])
    assert left[0]["in_period"]["trailing_decreases"] == 0
    assert right[0]["in_period"]["trailing_decreases"] == 3


def test_first_group_decline_does_not_represent_other_working_positions():
    points = _points([11, 8, 7, 6]) + _points([12, 12, 12, 12], position=2, series="second")
    facts, actions = describe_case(points, [], {"kind": "month"})
    indexed = {fact["set_position"]: fact for fact in facts}
    assert indexed[1]["in_period"]["pattern"] == "falling"
    assert indexed[2]["in_period"]["pattern"] == "recorded_equal"
    assert "第 1 个工作组" in fact_reading(indexed[1])
    assert "记录值未变" in fact_reading(indexed[2])
    assert {action["set_position"] for action in actions} == {1}


def test_formal_plan_drafts_do_not_enter_actual_curves_or_completed_counts(tmp_path):
    with closing(Repository(tmp_path / "plan.db")) as repo:
        seeded = seed_monthly_v3(repo)
        plan = TrainingService(repo).get_session(seeded["plan_session_id"])
        draft_ids = {group["set_uuid"] for action in plan["exercises"] for group in action["sets"]}
        assert draft_ids and all(group["reps"] is None for action in plan["exercises"] for group in action["sets"])
        multi, cases = _formal_cases(repo, seeded)
        current = multi["periods"][-1]["training"]
        assert current["completed_sessions"] == 6 and current["completed_work_sets"] == 18
        actual = {point["id"]: point for case in cases for point in case["all_points"]}
        assert not draft_ids.intersection(actual)
        assert len([point for point in actual.values() if point["phase"] == "in_period"]) == 18
        assert all(point["value"] is not None for point in actual.values())


def test_formally_imported_late_and_post_training_rhr_stay_out_of_pretraining_pairs(tmp_path):
    with closing(Repository(tmp_path / "body-timing.db")) as repo:
        seeded = seed_monthly_v3(repo, "M08")
        # Public import created both synthetic records. As in the v3 fixture,
        # these explicit simulation edits set their historical time identities.
        late = repo.one("SELECT revision_id FROM source_revision WHERE table_name='health_sample' "
                        "AND json_extract(payload_json,'$.canonical_type')='resting_heart_rate_bpm' "
                        "AND json_extract(payload_json,'$.normalized_value')=68")
        fixture_sql(repo.conn, "UPDATE source_revision SET available_at=? WHERE revision_id=?",
                          ("2026-11-22T07:35:00+08:00", late[0]))
        post = repo.one("SELECT revision_id,payload_json FROM source_revision WHERE table_name='health_sample' "
                        "AND json_extract(payload_json,'$.canonical_type')='resting_heart_rate_bpm' "
                        "AND json_extract(payload_json,'$.normalized_value')=70")
        payload = json.loads(post[1])
        payload.update(start_utc="2026-11-25T19:30:00+08:00", end_utc="2026-11-25T19:30:00+08:00")
        fixture_sql(repo.conn, "UPDATE source_revision SET available_at=?,payload_json=? WHERE revision_id=?",
                          ("2026-11-25T19:35:00+08:00", json.dumps(payload), post[0]))
        repo.conn.commit()
        multi, cases = _formal_cases(repo, seeded)
        fact = next(fact for case in cases for fact in case["descriptive_facts"] if fact["exercise_id"] == BENCH)
        by_date = {point["date"]: point for point in fact["points"]}
        assert by_date["2026-11-16"]["physiology"]
        assert by_date["2026-11-21"]["physiology"] == []
        assert by_date["2026-11-25"]["physiology"] == []
        assert any(point["value"] == 68 for stream in multi["body"] for point in stream["points"])
        assert any(point["value"] == 70 for stream in multi["body"] for point in stream["points"])
        assert not [pair for stream in fact["body"]["physiology"] for pair in stream["pairs"]
                    if pair["to_date"] in {"2026-11-21", "2026-11-25"}]


def test_no_new_actual_keeps_pending_state_and_does_not_repeat_old_followup(tmp_path):
    with closing(Repository(tmp_path / "unchanged.db")) as repo:
        old = _case(_points([8, 10]))
        old["observation_actions"][0].update(status="observed_rise", followup={"before": 8, "after": 10})
        frozen = _store_prior(repo, old)
        current = _case(_points([8, 10]), "2026-12-03T00:00:00+08:00")
        bind_observation_followups(repo, [current])
        action, = current["observation_actions"]
        assert action["status"] == "awaiting_observation"
        assert "followup" not in action
        assert action["baseline"] == old["observation_actions"][0]["baseline"]
        assert repo.one("SELECT result_json FROM training_event WHERE event_id='prior-observation'")[0] == frozen


@pytest.mark.parametrize("change", ["none", "earlier_rir", "earlier_order", "earlier_rest", "revised_earlier",
                                    "new_rir", "new_order", "new_rest"])
def test_prior_higher_reference_requires_a_live_original_and_matching_recorded_execution(tmp_path, change):
    with closing(Repository(tmp_path / (change + ".db"))) as repo:
        points = _points([12, 8])
        for point in points:
            point.update(rir=2, rest_seconds=120, prior_completed_work_sets=0)
        field = {"rir": "rir", "order": "exercise_position", "rest": "rest_seconds"}
        if change.startswith("earlier_"):
            key = field[change.removeprefix("earlier_")]
            points[0][key] += 1
        old = _case(points)
        frozen = _store_prior(repo, old)
        current_points = deepcopy(points)
        if change == "revised_earlier":
            current_points[0].update(revision=2, value=13)
        latest = {**points[-1], "id": "new-actual", "session_id": "new-session", "date": "2026-12-02",
                  "occurred_at": "2026-12-02T18:00:00+08:00"}
        if change.startswith("new_"):
            key = field[change.removeprefix("new_")]
            latest[key] += 1
        current = _case([*current_points, latest], "2026-12-03T00:00:00+08:00")
        bind_observation_followups(repo, [current])
        action, = current["observation_actions"]
        expected = "observed_under_changed_conditions" if change.startswith("new_") else "observed_level"
        assert action["status"] == expected
        higher = action["followup"].get("prior_higher_record")
        if change == "none":
            assert (higher["id"], higher["revision"], higher["value"]) == (points[0]["id"], 1, 12)
            assert "仍低于" in observation_action_reading(action)
        else:
            assert higher is None
            assert "仍低于" not in observation_action_reading(action)
        assert repo.one("SELECT result_json FROM training_event WHERE event_id='prior-observation'")[0] == frozen


def test_new_condition_does_not_resolve_the_old_condition_observation(tmp_path):
    with closing(Repository(tmp_path / "different-condition.db")) as repo:
        old_points = _points([8])
        old = _case(old_points)
        _store_prior(repo, old)
        changed = _points([12], series="changed", condition="different-equipment")[0]
        changed.update(id="new-condition", date="2026-12-02", occurred_at="2026-12-02T18:00:00+08:00", session_id="new-session")
        current = _case(old_points + [changed], "2026-12-03T00:00:00+08:00")
        bind_observation_followups(repo, [current])
        previous_key = old["observation_actions"][0]["condition_key"]
        original = next(action for action in current["observation_actions"] if action["condition_key"] == previous_key)
        assert original["status"] in {"awaiting_observation", "incompatible_conditions"}
        assert "followup" not in original
        assert original["baseline"]["value"] == 8
        assert any(action["condition_key"] != previous_key and action["baseline"]["value"] == 12
                   for action in current["observation_actions"])


def test_baseline_correction_updates_new_report_reference_without_inventing_a_retest(tmp_path):
    with closing(Repository(tmp_path / "corrected-baseline.db")) as repo:
        old_points = _points([8])
        old = _case(old_points)
        frozen = _store_prior(repo, old)
        corrected = [{**old_points[0], "revision": 2, "value": 9}]
        current = _case(corrected, "2026-12-03T00:00:00+08:00")
        bind_observation_followups(repo, [current])
        action, = current["observation_actions"]
        assert action["baseline"]["revision"] == 2 and action["baseline"]["value"] == 9
        assert action["status"] == "awaiting_observation" and "followup" not in action
        assert repo.one("SELECT result_json FROM training_event WHERE event_id='prior-observation'")[0] == frozen
