"""Synthetic reference copies retain the original per-row isolation contract."""

from contextlib import closing
from copy import deepcopy
from unittest.mock import patch

import pytest

from healthzip.analytics import sleep_strength
from healthzip.copying import isolated_copy
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.multi_period import build_multi_period
from tests.sleep_strength_fixture import CUTOFF, START, make_sleep_strength


def test_rows_keep_cycles_aliases_order_and_independent_mutable_nodes():
    shared = ["source"]
    prototype = {"second": shared, "first": shared, "nested": {"same": shared}}
    prototype["self"] = prototype
    shared.append(prototype)
    copies = sleep_strength._ReferenceCopies(prototype)
    first, second, third = (copies.copy() for _ in range(3))
    for row in (first, second, third):
        assert list(row) == list(prototype)
        assert row["self"] is row
        assert row["second"] is row["first"] is row["nested"]["same"]
        assert row["first"][1] is row
        assert row is not prototype and row["first"] is not shared
        assert row["nested"] is not prototype["nested"]
    first["first"].append("consumer")
    second["nested"]["extra"] = []
    assert len(shared) == len(third["first"]) == 2
    assert "extra" not in prototype["nested"] and "extra" not in third["nested"]
    assert first["first"] is not second["first"] is not third["first"]


def test_all_original_atomic_objects_and_atomic_keys_retain_identity():
    atoms = [None, True, False, int("123456789012345678901234567890"),
             float("3.125"), float("-0.0"), float("nan"), float("inf"),
             float("-inf"), "".join(["synthetic-", "noninterned-reference"])]
    prototype = {atom: [atom, atom] for atom in atoms}
    plan = sleep_strength._reference_copy_plan(prototype)
    assert plan is not None and plan.prototype is prototype
    for row in (plan.copy(), plan.copy()):
        for (source_key, source_values), (key, values) in zip(prototype.items(), row.items()):
            assert key is source_key
            assert values is not source_values
            assert values[0] is values[1] is source_values[0]


def test_one_use_does_not_compile_and_repeated_use_compiles_once_per_prototype():
    prototype = {"points": [{"source_ids": ["synthetic:1"]}]}
    with patch.object(sleep_strength, "_reference_copy_plan",
                      wraps=sleep_strength._reference_copy_plan) as compile_plan:
        first_build = sleep_strength._ReferenceCopies(prototype)
        first_build.copy()
        assert compile_plan.call_count == 0
        first_build.copy()
        first_build.copy()
        assert compile_plan.call_count == 1
        second_build = sleep_strength._ReferenceCopies(prototype)
        second_build.copy()
        second_build.copy()
        assert compile_plan.call_count == 2
        assert first_build._plan is not second_build._plan


def extension_graph(events, kind):
    shared = ["source"]

    class Extension:
        def __deepcopy__(self, memo):
            events.append("value")
            return deepcopy(shared, memo)

    class Key:
        def __deepcopy__(self, memo):
            events.append("key_after_value" if id(shared) in memo else "key_before_value")
            return "copied-key"

    class CustomDict(dict):
        def __deepcopy__(self, memo):
            events.append("dict")
            return {"copied": deepcopy(shared, memo)}

    class CustomList(list):
        def __deepcopy__(self, memo):
            events.append("list")
            return [deepcopy(shared, memo)]

    class CustomText(str):
        def __deepcopy__(self, memo):
            events.append("text")
            return "copied-text"

    return {"extension": {"early": shared, Key(): Extension()},
            "dict": {"early": shared, "custom": CustomDict()},
            "list": {"early": shared, "custom": CustomList()},
            "atomic_subclass_key": {CustomText("key"): shared}}[kind]


@pytest.mark.parametrize("kind", ["extension", "dict", "list", "atomic_subclass_key"])
def test_extensions_reject_without_hooks_and_use_original_copy_hook_order(kind):
    expected_events = []
    expected = deepcopy(extension_graph(expected_events, kind))
    events = []
    prototype = extension_graph(events, kind)
    assert sleep_strength._reference_copy_plan(prototype) is None
    assert events == []
    copies = sleep_strength._ReferenceCopies(prototype)
    with patch.object(sleep_strength, "_reference_copy_plan",
                      wraps=sleep_strength._reference_copy_plan) as compile_plan:
        actual = [copies.copy() for _ in range(3)]
    assert actual == [expected] * 3
    assert events == expected_events * 3
    assert compile_plan.call_count == 1


def test_later_extension_that_mutates_source_keeps_original_fallback_order():
    def source(events):
        class ReplaceLater:
            def __deepcopy__(self, memo):
                events.append("replace")
                self.parent[0] = None
                self.parent[2] = {"stamp": 2}
                return "replacement-event"

        marker = ReplaceLater()
        marker.parent = [{"stamp": 1}, marker, None]
        return marker.parent

    expected_events, events = [], []
    expected = deepcopy(source(expected_events))
    prototype = source(events)
    assert sleep_strength._reference_copy_plan(prototype) is None
    assert events == []
    # Exercise rejected-plan fallback, after the first-use copy has happened.
    copies = sleep_strength._ReferenceCopies(prototype)
    copies._used = True
    assert copies.copy() == expected == [{"stamp": 1}, "replacement-event", {"stamp": 2}]
    assert events == expected_events == ["replace"]


def test_type_certification_cannot_invoke_custom_metaclass_hooks():
    events = []

    class HookedType(type):
        def __hash__(cls):
            events.append("type-hash")
            return type.__hash__(cls)

        def __eq__(cls, other):
            events.append("type-equality")
            return type.__eq__(cls, other)

    class Extension(metaclass=HookedType):
        pass

    class CustomDict(dict, metaclass=HookedType):
        pass

    item = Extension()
    for prototype in (item, CustomDict(), {"item": item}, {item: "value"}):
        assert sleep_strength._reference_copy_plan(prototype) is None
    assert events == []


def test_tuple_extension_keeps_original_cross_container_aliases_on_fallback():
    shared = ["source"]
    prototype = {"direct": shared, "extension": (shared,)}
    copies = sleep_strength._ReferenceCopies(prototype)
    for row in (copies.copy(), copies.copy(), copies.copy()):
        assert row["direct"] is row["extension"][0]
        assert row["direct"] is not shared
    assert copies._plan is False


@pytest.mark.parametrize(("limit", "prototype"), [
    ("_REFERENCE_COPY_MAX_DEPTH", {"a": {"b": []}}),
    ("_REFERENCE_COPY_MAX_NODES", {"a": [], "b": []}),
    ("_REFERENCE_COPY_MAX_ENTRIES", {"a": [1, 2]}),
])
def test_conservative_eligibility_limits_fall_back_to_original(limit, prototype, monkeypatch):
    monkeypatch.setattr(sleep_strength, limit, 2)
    assert sleep_strength._reference_copy_plan(prototype) is None
    copies = sleep_strength._ReferenceCopies(prototype)
    with patch.object(sleep_strength, "isolated_copy", wraps=isolated_copy) as original:
        assert copies.copy() == isolated_copy(prototype)
        assert copies.copy() == isolated_copy(prototype)
    assert original.call_count == 2


def test_deep_graph_still_raises_original_recursion_error_on_repeated_use():
    prototype = []
    for _ in range(1500):
        prototype = [prototype]
    copies = sleep_strength._ReferenceCopies(prototype)
    with pytest.raises(RecursionError):
        copies.copy()
    assert sleep_strength._reference_copy_plan(prototype) is None
    with pytest.raises(RecursionError):
        copies.copy()


def test_complete_metric_and_fact_ids_match_original_row_copy_path(tmp_path):
    path = tmp_path / "synthetic-reference-plan.sqlite3"
    fields = make_sleep_strength(path, extra_sets=True)
    with closing(Repository(path)) as repo:
        multi = build_multi_period(repo, fields, period="week")
        sessions = TrainingService(repo).sessions_as_of(cutoff_time=CUTOFF)
        kwargs = dict(window_start=START, window_end=CUTOFF, cutoff_time=CUTOFF)
        with patch.object(sleep_strength, "_reference_copy_plan",
                          wraps=sleep_strength._reference_copy_plan) as compile_plan:
            actual = sleep_strength.build_sleep_strength(repo, multi["strength"], sessions, **kwargs)
        assert compile_plan.call_count > 0
        with patch.object(sleep_strength._ReferenceCopies, "copy",
                          lambda self: isolated_copy(self.prototype)):
            expected = sleep_strength.build_sleep_strength(repo, multi["strength"], sessions, **kwargs)
    assert actual == expected
    episodes_before_mutation = deepcopy(actual["value"]["sleep_episodes"])
    first, second = (group["rows"][0]["reference"] for group in actual["value"]["groups"][:2])
    assert first == second and first is not second
    first["daily_points"][0]["source_revisions"][0]["record_ref"] = "consumer mutation"
    assert first != second
    assert actual["value"]["sleep_episodes"] == episodes_before_mutation
