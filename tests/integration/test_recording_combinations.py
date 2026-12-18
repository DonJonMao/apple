"""Fast hand-picked sentinels. Full cross and pair coverage run from the release tool."""

from itertools import combinations, product

import pytest

from tools.recording_combinations import GENERAL, RISK, covering_array, grid, run_case


def test_each_physically_valid_pair_has_a_concrete_fixture():
    cases, manifest = covering_array()
    expected, excluded = set(), set()
    for left, right in combinations(GENERAL, 2):
        for a, b in product(GENERAL[left], GENERAL[right]):
            pair = ((left, a), (right, b))
            if (left, right) == ("items", "order") and a != "three" and b == "swap_aux":
                excluded.add(pair)
            else:
                expected.add(pair)
    assert set(manifest["excluded"]) == excluded
    assert {entry["pair"] for entry in manifest["covered"]} == expected
    for entry in manifest["covered"]:
        assert entry["rows"]
        for index in entry["rows"]:
            assert set(entry["pair"]) <= cases[index - 1].items()
    assert len({tuple(c.values()) for c in grid(RISK)}) == 2 * 2 * 4 * 2 * 3


@pytest.mark.parametrize(
    "decline,redistribute,execution,missing",
    [
        (False, False, "fixed", "none"),
        (True, True, "longer_rest", "rest"),
        (True, False, "less_reserve", "rir"),
    ],
)
def test_two_press_variations_share_targets_without_sharing_evidence(
    decline, redistribute, execution, missing
):
    case = dict(
        decline=decline,
        redistribute=redistribute,
        execution=execution,
        shared=True,
        missing=missing,
    )
    assert run_case(case)["counts"] == [4, 4, 2, 24]


def test_quick_same_name_partial_attribution_and_source_backfill():
    result = run_case(
        dict(
            record="quick",
            items="same_name",
            targets="partial",
            order="same",
            gap="middle",
            equipment="changed",
            maximum="tied",
            boundary="month",
            source="late",
        )
    )
    # Six groups per session, less the two completed in October and one draft.
    assert result["counts"] == [3, 3, 1, 15]


@pytest.mark.parametrize("items,exercises", [("same_name", 1), ("two", 2)])
def test_two_instances_do_not_gain_a_sleep_pair_from_sharing_a_visit(items, exercises):
    result = run_case(
        dict(
            record="quick",
            items=items,
            targets="single",
            order="same",
            gap="none",
            equipment="same",
            maximum="once",
            boundary="midnight",
            source="before",
        )
    )
    assert result["counts"] == [4, 3, exercises, 18]
