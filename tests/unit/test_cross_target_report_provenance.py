"""Cross-target joins need original body records and current task evidence.

These are pure-function fault controls, not end-to-end service validation.
The facts themselves come from the existing full-sequence description service.
"""
from copy import deepcopy

import pytest

from healthzip.analytics.cross_target_report import cross_target_review
from healthzip.analytics.report_observations import describe_case
from healthzip.science.state import physiology_stream_key
from healthzip.training.ontology import muscle_target_registry
from tests.muscle_judgment_fixture import BACK, CHEST, UPPER_CHEST
from tests.unit.test_report_observations import rows

DELTOID = "muscle.deltoid"
ANTERIOR_DELTOID = "muscle.deltoid.anterior"
POSTERIOR_DELTOID = "muscle.deltoid.posterior"
LOWER_CHEST = "muscle.pectoralis_major.sternocostal_portion"
TRICEPS = "muscle.triceps_brachii"
PROTOCOL = ("synthetic-watch", "synthetic-device", "morning-rhr", "synthetic-v1")
LABELS = {row["target_id"]: row["label_zh"] for row in muscle_target_registry()["entities"]}


def case(target, exercise, values=(10, 8), heart_rates=(60, 70), *, protocol=PROTOCOL):
    points = rows(values)
    for index, (point, heart_rate) in enumerate(zip(points, heart_rates, strict=True)):
        point.update(id=f"{exercise}-set-{index}", series_id=f"{exercise}-series",
                     exercise_id=exercise, exercise=exercise)
        point["physiology"] = [{"metric": "resting_heart_rate_bpm", "value": heart_rate,
                                 "record_ref": f"rhr-{index}",
                                 "source_protocol": protocol}]
    facts, _ = describe_case(points, [], {"kind": "month"})
    return {"target_id": target, "target_label": LABELS.get(target, target), "descriptive_facts": facts}


def joint_cases():
    return [case(CHEST, "bench"), case(BACK, "pulldown")]


def assert_no_combined_priority(cases):
    review = cross_target_review(cases)
    assert review["status"] == "not_established"
    assert review["priority"] == "individual_task_review"
    assert review["pairs"] == [] and review["reading"] == []
    assert review["target_ids"] == [] and review["exercise_ids"] == []


def test_distinct_tasks_share_one_original_body_pair_without_inflating_observations():
    cases = joint_cases()
    originals = deepcopy(cases)
    review = cross_target_review(cases)
    assert review["status"] == "cochange_observed"
    assert review["priority"] == "day_state_and_overall_arrangement"
    pair, = review["pairs"]
    assert pair["body_refs"] == [["rhr-0"], ["rhr-1"]]
    assert pair["body_before"] == 60 and pair["body_after"] == 70
    assert {task["target_id"] for task in pair["supports"]} == {CHEST, BACK}
    assert {task["exercise_id"] for task in pair["supports"]} == {"bench", "pulldown"}
    assert pair["counterexamples"] == []
    assert any("不增加独立身体样本" in line for line in review["reading"])
    assert review == cross_target_review(list(reversed(cases)))
    assert cases == originals


@pytest.mark.parametrize("references", [
    None, [], [[], []], [[None], [None]], [["rhr-0"]], [["rhr-0"], []],
    [[""], ["rhr-1"]], [[False], ["rhr-1"]], ["rhr-0", "rhr-1"],
    [["rhr-0"], ["rhr-1"], ["rhr-2"]],
])
def test_untraceable_or_incomplete_body_references_never_establish_cross_target_support(references):
    cases = joint_cases()
    for item in cases:
        item["descriptive_facts"][0]["body"]["physiology"][0]["support"][0]["body_refs"] = references
    assert_no_combined_priority(cases)


def test_same_body_values_with_different_original_records_do_not_form_a_shared_observation():
    cases = joint_cases()
    cases[1]["descriptive_facts"][0]["body"]["physiology"][0]["support"][0]["body_refs"] = [
        ["different-rhr-0"], ["different-rhr-1"]]
    assert_no_combined_priority(cases)


def test_same_compound_task_repeated_under_two_muscle_attributions_is_one_task():
    chest = case(CHEST, "bench")
    triceps = {**deepcopy(chest), "target_id": TRICEPS, "target_label": LABELS[TRICEPS]}
    assert_no_combined_priority([chest, triceps])


@pytest.mark.parametrize("both_rebound", [False, True])
def test_later_rebound_retires_old_joint_decline_priority_without_erasing_historical_facts(both_rebound):
    cases = [case(CHEST, "bench", (10, 8, 10 if both_rebound else 7), (60, 70, 75)),
             case(BACK, "pulldown", (10, 8, 10), (60, 70, 75))]
    original_pairs = [deepcopy(item["descriptive_facts"][0]["body"]) for item in cases]
    assert all(body["physiology"][0]["support"] for body in original_pairs)
    assert_no_combined_priority(cases)
    assert [item["descriptive_facts"][0]["body"] for item in cases] == original_pairs


def test_opposing_third_task_remains_in_the_same_body_pair_instead_of_being_voted_away():
    cases = [*joint_cases(), case(DELTOID, "overhead-press", (8, 10))]
    review = cross_target_review(cases)
    assert review["status"] == "mixed_observations"
    assert review["priority"] == "day_state_and_overall_arrangement"
    pair, = review["pairs"]
    assert {task["exercise_id"] for task in pair["supports"]} == {"bench", "pulldown"}
    contrary, = pair["counterexamples"]
    assert contrary["target_id"] == DELTOID and contrary["exercise_id"] == "overhead-press"
    assert contrary["outcome_before"] == 8 and contrary["outcome_after"] == 10
    assert any("overhead-press" in line and "相反观察" in line for line in review["reading"])
    assert any("不证明全身或局部恢复异常" in line for line in review["reading"])


@pytest.mark.parametrize("protocol", [
    None, (), ("synthetic-watch", "morning-rhr"),
    ("synthetic-watch", "synthetic-device", None, "synthetic-v1"),
    ("synthetic-watch", "synthetic-device", "", "synthetic-v1"),
    ("synthetic-watch", "synthetic-device", "unknown", "synthetic-v1"),
    ("synthetic-watch", "synthetic-device", "context:{\"posture\":\"seated\"}", "synthetic-v1"),
    ("synthetic-watch", "synthetic-device", '[null,{"posture":"seated"}]', "synthetic-v1"),
    ("synthetic-watch", "synthetic-device", '["unknown",{"posture":"seated"}]', "synthetic-v1"),
    (None, "synthetic-device", "morning-rhr", "synthetic-v1"),
    ("unknown_source:unidentified", "synthetic-device", "morning-rhr", "synthetic-v1"),
])
def test_unknown_or_context_only_protocol_never_becomes_shared_protocol_evidence(protocol):
    assert_no_combined_priority([case(CHEST, "bench", protocol=protocol),
                                 case(BACK, "pulldown", protocol=protocol)])


@pytest.mark.parametrize("base_protocol", [None, "unknown", " Unknown "])
def test_physiology_context_does_not_promote_an_unknown_base_protocol(base_protocol):
    protocol = physiology_stream_key({"source_name": "synthetic-watch", "device": "synthetic-device",
        "source_version": "synthetic-v1", "protocol_id": base_protocol, "posture": "seated"})
    assert_no_combined_priority([case(CHEST, "bench", protocol=protocol),
                                 case(BACK, "pulldown", protocol=protocol)])


@pytest.mark.parametrize("targets", [
    (CHEST, UPPER_CHEST), (UPPER_CHEST, LOWER_CHEST),
    (DELTOID, ANTERIOR_DELTOID), (ANTERIOR_DELTOID, POSTERIOR_DELTOID),
])
def test_parent_and_portions_of_one_muscle_do_not_establish_multiple_muscle_support(targets):
    assert_no_combined_priority([case(targets[0], "first-task"), case(targets[1], "second-task")])


@pytest.mark.parametrize("targets", [(CHEST, "muscle.not_registered"),
                                     ("muscle.unknown_one", "muscle.unknown_two")])
def test_unknown_targets_never_establish_multiple_muscle_support(targets):
    assert_no_combined_priority([case(targets[0], "first-task"), case(targets[1], "second-task")])


def test_known_protocol_with_context_and_distinct_muscle_family_portion_keeps_original_identity():
    protocol = physiology_stream_key({"source_name": "synthetic-watch", "device": "synthetic-device",
        "source_version": "synthetic-v1", "protocol_id": "morning-rhr", "posture": "seated"})
    cases = [case(UPPER_CHEST, "incline-bench", protocol=protocol),
             case(BACK, "pulldown", protocol=protocol)]
    review = cross_target_review(cases)
    assert review["status"] == "cochange_observed"
    assert set(review["target_ids"]) == {UPPER_CHEST, BACK}
    pair, = review["pairs"]
    assert pair["source_protocol"] == protocol
    assert review == cross_target_review(list(reversed(cases)))
