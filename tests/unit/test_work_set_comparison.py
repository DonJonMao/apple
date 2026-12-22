"""The same originals may have several independent reasons to stay separate."""

import pytest

from healthzip.analytics.report_observations import actual_neighbors, segment
from healthzip.analytics.weekly_observations import _barrier
from healthzip.analytics.work_set_reading import comparison_evidence
from healthzip.workflows.report_graph import _restriction


@pytest.fixture
def pair():
    left = dict(
        id="r1", occurred_at="2026-12-01T09:00:00+08:00", date="2026-12-01",
        series_id="a", set_position=1, load=60, load_basis="external_total_kg",
        load_unit="kg", unit="reps", mode="repetitions", comparison_eligible=True,
        revision=2, session_exercise_id="x1", exercise_position=1,
        prior_completed_work_sets=0, value=8, condition={"side": "bilateral"},
    )
    right = dict(left, id="r2", revision=1, previous_actual_ref="r1",
                 occurred_at="2026-12-08T09:00:00+08:00", session_exercise_id="x2",
                 date="2026-12-08", value=12)
    return left, right


@pytest.mark.parametrize("updates, blockers, labels, message", [
    ({}, [], [], ""),
    ({"load": 65}, ["conditions"], ["重量"], "换重"),
    ({"exercise_position": 2}, ["order"], ["动作顺序"], "动作换序"),
    ({"load": 65, "exercise_position": 2}, ["conditions", "order"], ["重量", "动作顺序"], "换重、动作换序"),
])
def test_all_condition_changes_are_bound_to_both_originals(pair, updates, blockers, labels, message):
    left, right = pair
    right.update(updates)
    result = comparison_evidence(left, right)
    assert result["changes"] == labels
    assert result["barriers"] == blockers
    assert result["endpoints"] == [["r1", 2], ["r2", 1]]
    assert _barrier(left, right) == next(iter(blockers), None)
    if message:
        assert _restriction(left, right) == message


def test_unknowns_and_restrictions_survive_a_change_in_load(pair):
    left, right = pair
    right.update(prior_completed_work_sets=None, comparison_eligible=False,
                 limitations=["daily_missing_equipment_instance_id"], load=65, pain_flag=True)
    details = comparison_evidence(left, right)
    assert details["barriers"] == ["conditions", "eligibility", "prior_work"]
    assert details["missing"] == [[], ["器械", "此前完成的工作组数"]]
    assert details["changes"] == ["重量"]
    assert "受限" in _restriction(left, right)
    assert "换重" in _restriction(left, right)



@pytest.mark.parametrize("links", [
    {}, {"previous_actual_ref": None}, {"previous_actual_ref": "another"},
    {"previous_actual_ref": "r1", "previous_uncertain": True},
    {"previous_actual_ref": "r1", "interrupted_by_missing_slot": True},
])
def test_source_rows_never_infer_neighbors_after_projection(pair, links):
    left, right = pair
    del right["previous_actual_ref"]
    right.update(links)
    left["session_id"], right["session_id"] = "s1", "s2"
    assert not actual_neighbors(left, right)
    assert _barrier(left, right) == "interrupted"
    for descriptive in (False, True):
        assert not segment([left, right], recorded_values=descriptive)["transitions"]
