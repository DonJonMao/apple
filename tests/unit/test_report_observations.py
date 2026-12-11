"""Record patterns must not acquire stronger meanings through summarization."""
from copy import deepcopy

import pytest

from healthzip.analytics.report_observations import (
    bind_action_plan,
    body_observations,
    describe_case,
    segment,
)


def rows(values):
    return [{"id": f"set-{i}", "revision": 1, "series_id": "track", "exercise_id": "action", "exercise": "动作",
             "set_position": 1, "session_id": str(i), "date": f"2026-11-{i + 1:02}",
             "occurred_at": f"2026-11-{i + 1:02}T18:00:00+08:00", "value": value,
             "phase": "in_period", "comparison_eligible": True, "unit": "repetitions", "condition": {"equipment_instance_id": "one"},
             "load": 60, "load_unit": "kg", "load_basis": "external_total_kg", "limitations": [],
             "exercise_position": 0, "sleep": None, "physiology": []} for i, value in enumerate(values)]


@pytest.mark.parametrize(("values", "pattern", "tail"), [
    ([11, 8, 7, 6], "falling", 3), ([13, 13, 13, 13, 13, 12], "falling", 1),
    ([11, 8, 10, 7], "fluctuating", 1), ([8, 9, 10, 12, 10, 8], "fluctuating", 2),
    ([12] * 4, "recorded_equal", 0),
])
def test_all_transitions_and_real_tail(values, pattern, tail):
    fact = segment(rows(values))
    assert fact["pattern"] == pattern
    assert fact["trailing_decreases"] == tail
    assert len(fact["transitions"]) == len(values) - 1


def test_within_session_sets_and_ambiguous_instances_are_not_independent_retests():
    points = rows([11, 8, 7, 6])
    for p in points:
        p.update(session_id="same", date="2026-11-01")
    assert segment(points)["transitions"] == []
    points = rows([10, 5, 6])
    points[1].update(session_id=points[0]["session_id"], date=points[0]["date"])
    assert segment(points)["transitions"] == []


@pytest.mark.parametrize("reversed_input", [False, True])
def test_same_day_distinct_sessions_keep_both_directions_and_distinct_day_count(reversed_input):
    from healthzip.analytics.report_observations import fact_reading

    points = rows([8, 12, 8])
    for point, day, hour in zip(points, ("2026-11-01", "2026-11-01", "2026-11-02"), (8, 18, 8), strict=True):
        point.update(date=day, occurred_at=f"{day}T{hour:02}:00:00+08:00")
    if reversed_input:
        points.reverse()
    facts, _ = describe_case(points, [], {"kind": "month"})
    fact, = facts
    sequence = fact["in_period"]
    assert sequence["pattern"] == "fluctuating"
    assert [change["delta"] for change in sequence["transitions"]] == [4, -4]
    assert sequence["sessions"] == 3 and sequence["dates"] == ["2026-11-01", "2026-11-02"]
    assert sequence["first"] == sequence["last"] == 8 and sequence["max"] == 12
    assert "月内有升有降" in fact_reading(fact)
    assert "分步减少" not in fact_reading(fact)


def test_ineligible_middle_point_is_retained_and_breaks_continuous_decline():
    points = rows([10, 9, 8, 7])
    points[2]["comparison_eligible"] = False
    fact = segment(points)
    assert fact["records"] == 4
    assert fact["trailing_decreases"] == 0
    assert len(fact["transitions"]) == 1


def test_sleep_sources_cannot_be_silently_paired():
    points = rows([10, 8])
    for i, point in enumerate(points):
        point["sleep"] = [{"minutes": 450 - i * 45, "protocol": ["source-" + str(i)], "record_refs": [str(i)]}]
    body = body_observations(points)["sleep"]
    assert body["pairs"] == []
    assert body["missing"][0]["reason"] == "source_protocol_changed"


def test_plan_duplicate_instances_and_changed_load_are_explicit():
    action = {"exercise_id": "action", "set_position": 1, "recorded_load": 60, "recorded_load_unit": "kg",
              "comparison_condition": {"equipment_instance_id": "one"}}
    plan = {"exercise_id": "action", "applicability": "included_in_current_plan",
            "condition": {"equipment_instance_id": "two"}, "targets": {"sets": [{"load_value": 65, "load_unit": "kg"}]}}
    bind_action_plan(action, [plan])
    assert action["plan_status"] == "conditions_changed"
    assert set(action["plan_condition_changes"]) == {"equipment_instance_id", "load_value"}
    bind_action_plan(action, [plan, deepcopy(plan)])
    assert action["plan"] is None and action["plan_status"] == "ambiguous_instances"


def test_full_facts_keep_tracks_beyond_model_presentation_budget():
    points = []
    for i in range(15):
        for p in rows([8, 10, 9]):
            points.append({**p, "id": f"{i}-" + p["id"], "series_id": f"track-{i}", "exercise_id": f"action-{i}"})
    facts, actions = describe_case(points, [], {"kind": "month"})
    assert len(facts) == 15 and len(actions) == 15
    assert all(f["in_period"]["pattern"] == "fluctuating" for f in facts)
    assert all(f["in_period"]["trailing_decreases"] == 1 for f in facts)


def test_unknown_fatigue_protocol_is_background_and_sdnn_has_no_recovery_direction():
    from healthzip.analytics.muscle_judgment import _physiology
    from healthzip.analytics.report_observations import body_reading

    points = rows([10, 8])
    for i, point in enumerate(points):
        context = {"date": point["date"], "fatigue": [{"record_ref": f"subjective:{i}", "value": 2 + i,
                    "known_before_training": True, "observed_at": point["date"] + "T10:00:00+08:00",
                    "available_at": point["date"] + "T11:00:00+08:00"}]}
        point["physiology"] = _physiology(context, {})
        point["physiology"].append({"metric": "hrv_sdnn_ms", "value": 40 + i, "record_ref": str(i),
                                    "source_protocol": ["watch", "sdnn"]})
    facts, _ = describe_case(points, [], {"kind": "month"})
    fatigue, = [f for f in facts[0]["body"]["physiology"] if f["metric"] == "STATE-FATIGUE"]
    assert fatigue["pairs"] == []
    text = "\n".join(body_reading(facts[0]))
    assert "主观疲劳记录" in text and "量表或协议未明确" in text
    assert "SDNN" in text and "不能由其升降独立判断" in text


def test_body_mass_is_reported_separately_from_local_muscle_morphology():
    from healthzip.workflows.report_reading import build_observation_summary

    summary = build_observation_summary([], {}, body_series=[{"metric": "body_mass_kg", "title": "体重", "unit": "kg",
        "source": "synthetic scale", "periods": [{"value": 80}]}])
    assert "80" in summary["body"][0]
    assert "不能拆成某块肌肉" in summary["body"][0]


def test_sleep_pair_without_support_or_counterexample_stays_neutral():
    from healthzip.ai.muscle_body import selected_body
    from healthzip.analytics.report_observations import body_reading

    points = rows([8, 9])
    for p in points:
        p["sleep"] = [{"minutes": 450, "protocol": ["same-watch", "main"], "record_refs": [p["id"] + "-sleep"]}]
    facts, _ = describe_case(points, [], {"kind": "month"})
    sleep = facts[0]["body"]["sleep"]
    assert sleep["status"] == "observed_pairs" and not sleep["support"] and not sleep["counterexamples"]
    reading = "\n".join(body_reading(facts[0]))
    assert "记录值未变" not in reading and "相反观察" not in reading
    text, _ = selected_body("H1", {"H1": {"metric": "previous_main_sleep", "status": sleep["status"],
                                        "records": [p["id"] for p in points]}}, {p["id"]: p for p in points})
    assert "相反观察" not in text["text"]
