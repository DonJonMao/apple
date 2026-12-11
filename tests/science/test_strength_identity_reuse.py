"""Owned normalized snapshots reuse identities without caching eligibility."""

import gc
import json
import weakref
from copy import deepcopy
from unittest.mock import patch

import pytest

from healthzip.science import engine, semantics
from healthzip.science.strength import reference_rows
from tests.science.test_contracts_and_strength import CUTOFF, END, START, row


def without_clock(value):
    if isinstance(value, dict):
        return {key: without_clock(item) for key, item in value.items() if key != "computed_at"}
    if isinstance(value, list):
        return [without_clock(item) for item in value]
    return value


def test_identity_memo_preserves_every_physical_and_protocol_dimension_and_row_name():
    base = row(exercise_name="本行名称")
    changes = [
        {"user_id": "other-user"}, {"exercise_id": "other-exercise"}, {"variant_id": "other-variant"},
        {"definition_version": 2}, {"equipment_instance_id": "other-bar"},
        {"load_basis": "per_dumbbell_kg"}, {"side": "left"}, {"repetition_semantics": "per_side"},
        {"rom_protocol": "partial"}, {"settings": {"seat": 3}}, {"measurement_mode": "duration"},
        {"symmetric_loading": True}, {"implement_count": 2}, {"effective_bar_mass_kg": 20},
        {"assistance_method": "band"},
        {"reference_protocol": {**base["reference_protocol"], "version": "2"}},
        {"set_position": 2}, {"observation_segment": "other-segment"}, {"load_value": 65},
        {"equipment_instance_id": None, "set_id": "unknown-a"},
        {"equipment_instance_id": None, "set_id": "unknown-b"},
        {"exercise_name": "另一行名称"},
    ]
    records = [base, *[{**base, **change} for change in changes]]
    normalized = [semantics.flatten_record(record) for record in records]
    cache = {}
    tasks = []
    for record, prepared in zip(records, normalized):
        assert semantics._condition_key(prepared, _identity_cache=cache) == semantics.condition_key(record)
        task = semantics._analysis_task(prepared, _identity_cache=cache)
        assert task == semantics.analysis_task(record)
        tasks.append(task)
        assert semantics._outcome_series(prepared, _identity_cache=cache) == semantics.outcome_series(record)
        assert semantics._comparable(normalized[0], prepared, protocol=True, _identity_cache=cache) == (
            semantics.comparable(records[0], record, protocol=True))
    # Physical fields, including structured protocol, remain independently identified.
    assert len({task["condition_key"] for task in tasks[:17]}) == 17
    assert tasks[-3]["condition_key"] is tasks[-2]["condition_key"] is None
    assert tasks[-3]["task_id"] != tasks[-2]["task_id"]
    assert tasks[0]["task_id"] == tasks[-1]["task_id"]
    assert [tasks[0]["exercise_name"], tasks[-1]["exercise_name"]] == ["本行名称", "另一行名称"]


def test_condition_and_task_work_is_reused_only_for_the_same_owned_row():
    prepared = semantics.flatten_record(row())
    cache = {}
    with patch.object(semantics, "condition_snapshot", wraps=semantics.condition_snapshot) as condition, \
            patch.object(semantics, "canonical_hash", wraps=semantics.canonical_hash) as identity:
        semantics._condition_key(prepared, _identity_cache=cache)
        semantics._analysis_task(prepared, _identity_cache=cache)
        semantics._outcome_series(prepared, _identity_cache=cache)
        semantics._comparable(prepared, prepared, protocol=True, _identity_cache=cache)
        semantics._outcome_series(prepared, _identity_cache=cache)
    assert condition.call_count == 1
    assert identity.call_count == 2  # One task identity and one outcome identity.
    assert set(cache) == {(kind, id(prepared)) for kind in ("condition", "task", "series")}
    assert all(entry[0] is prepared for entry in cache.values())


def test_identity_memo_retains_the_row_until_the_request_cache_is_released():
    class OwnedRow(dict):
        pass

    prepared = OwnedRow(semantics.flatten_record(row()))
    reference = weakref.ref(prepared)
    cache = {}
    semantics._analysis_task(prepared, _identity_cache=cache)
    del prepared
    gc.collect()
    assert reference() is not None
    assert all(entry[0] is reference() for entry in cache.values())
    del cache
    gc.collect()
    assert reference() is None


def test_mutating_returned_protocol_reasons_or_legacy_metadata_cannot_poison_identity_memo():
    prepared = semantics.flatten_record(row(equipment_instance_id=None, exercise_name={"labels": ["original"]},
                                              observation_segment={"nested": ["original"]}))
    cache = {}
    task = semantics._analysis_task(prepared, _identity_cache=cache)
    task["protocol"]["tempo"] = "caller mutation"
    task["exercise_name"]["labels"].append("caller mutation")
    series = semantics._outcome_series(prepared, _identity_cache=cache)
    series["reason_codes"].append("caller mutation")
    series["observation_segment"]["nested"].append("caller mutation")
    later_task = semantics._analysis_task(prepared, _identity_cache=cache)
    later_series = semantics._outcome_series(prepared, _identity_cache=cache)
    assert later_task["protocol"]["tempo"] == "controlled"
    assert later_task["exercise_name"] == {"labels": ["original"]}
    assert "caller mutation" not in later_series["reason_codes"]
    assert later_series["observation_segment"] == {"nested": ["original"]}
    later_task["protocol"]["tempo"] = "second caller mutation"
    later_series["reason_codes"].append("second caller mutation")
    assert semantics._analysis_task(prepared, _identity_cache=cache)["protocol"]["tempo"] == "controlled"
    assert "second caller mutation" not in semantics._outcome_series(prepared, _identity_cache=cache)["reason_codes"]


def test_shared_identity_memo_does_not_cache_nomination_or_declaration_context():
    prepared = semantics.flatten_record(row(is_reference=False, reference_declared_at=None))
    cache = {}

    def selected(context):
        return reference_rows([prepared], context, _normalized=True, _identity_cache=cache)

    declared = {"reference_protocol_declared_at": START}
    assert selected(declared) == []
    nominated = {**declared, "reference_set_ids": [prepared["set_id"]]}
    assert selected(nominated) == [prepared]
    assert selected({**nominated, "reference_protocol_declared_at": END}) == []
    assert selected(declared) == []
    assert selected(nominated) == [prepared]


def test_shared_identity_memo_rechecks_first_position_inventory_and_reference_conflicts():
    candidate = row(2, set_position=2, session_id="one")
    candidate["reference_protocol"]["reference_policy_id"] = "first-work-set"
    prepared = semantics.flatten_record(candidate)
    first = {**prepared, "id": "first", "set_id": "first", "set_position": 1, "status": "draft"}
    cache = {}
    options = {"_normalized": True, "_identity_cache": cache}
    assert reference_rows([prepared], {"reference_inventory": [prepared]}, **options) == [prepared]
    assert reference_rows([prepared], {"reference_inventory": [first, prepared]}, **options) == []
    assert reference_rows([prepared], {"reference_inventory": [prepared]}, **options) == [prepared]
    conflicting = {**prepared, "reference_policy_id": "first-work-v1"}
    other = {**conflicting, "id": "duplicate", "set_id": "duplicate"}
    conflicts = []
    # This policy has no first-position rule, allowing the conflict detector to run.
    assert reference_rows([conflicting, other], {}, conflicts=conflicts, **options) == []
    assert conflicts == [conflicting, other]
    assert reference_rows([conflicting], {}, **options) == [conflicting]


def varied_records():
    return [row(i, reps=8 + i % 3) for i in range(1, 6)] + [
        row(6, equipment_instance_id="other-bar", exercise_name="另一器械"),
        row(7, equipment_instance_id=None), row(8, equipment_instance_id=None),
        row(9, user_id="other-user"), row(10, definition_version=2),
        row(11, condition_json=json.dumps({"load_basis": "assistance_positive", "measurement_mode": "dynamic_reps"}),
            actual_json=json.dumps({"load_value": 35, "rir": 0, "stop_reason": "target_rir"})),
        row(12, actual_json=json.dumps({"rir": 3, "rir_qualifier": "at_least"})),
        row(13, load_basis="per_dumbbell_kg", implement_count=2), row(14, available_at=None),
        row(15, record_status="deleted"), row(16, conflicted=True),
    ]


@pytest.mark.parametrize("retrospective", [False, True])
def test_cached_subset_matches_independent_public_execution_with_full_ids_and_hashes(retrospective):
    records = varied_records()
    frozen = deepcopy(records)
    mids = [f"STR-{index:02}" for index in range(1, 31)]
    arguments = dict(cutoff_time=CUTOFF, window_start=START, window_end=END,
                     context={"retrospective": retrospective, "data_version": "synthetic-identity-test"})
    actual = engine.evaluate_subset(mids, records, **arguments)
    expected = {mid: engine.evaluate(mid, records, **arguments) for mid in mids}
    assert without_clock(actual) == without_clock(expected)
    assert records == frozen


def test_complete_evaluate_all_matches_execution_with_request_reuse_disabled():
    records = varied_records()
    arguments = dict(cutoff_time=CUTOFF, window_start=START, window_end=END,
                     context={"data_version": "synthetic-identity-test"})
    actual = engine.evaluate_all(records, **arguments)
    execute = engine.evaluate

    def independent(*args, **kwargs):
        kwargs["_selection_cache"] = None
        return execute(*args, **kwargs)

    with patch.object(engine, "evaluate", independent):
        expected = engine.evaluate_all(records, **arguments)
    assert without_clock(actual) == without_clock(expected)


def test_next_request_and_public_wrappers_recompute_after_input_changes():
    records = [row(1), row(2)]
    args = dict(cutoff_time=CUTOFF, window_start=START, window_end=END)
    first = engine.evaluate_subset(["STR-11", "STR-12"], records, **args)
    old_task = semantics.analysis_task(records[0])
    records[0]["equipment_instance_id"] = "changed-between-requests"
    records[0]["exercise_name"] = "新名称"
    with patch.object(semantics, "condition_snapshot", wraps=semantics.condition_snapshot) as condition:
        later = engine.evaluate_subset(["STR-11", "STR-12"], records, **args)
    assert condition.call_count > 0
    assert without_clock(later) != without_clock(first)
    assert semantics.analysis_task(records[0])["task_id"] != old_task["task_id"]
    assert semantics.analysis_task(records[0])["exercise_name"] == "新名称"
