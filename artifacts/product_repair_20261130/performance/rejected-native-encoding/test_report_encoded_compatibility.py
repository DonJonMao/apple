"""Numeric eligibility of actual frozen bytes, including escaped strings."""

import json
import math
import random

import pytest

from healthzip.workflows.period_report import _fast_json_compatible
from healthzip.workflows.report_objects import _encoded_json_fast_compatible


@pytest.mark.parametrize("value", [
    -2**63, 2**64 - 1, -2**63 - 1, 2**64, 2**100, -(2**100),
    float("nan"), float("inf"), -float("inf"), math.nextafter(0, 1),
    1.7976931348623157e308, -0.0, 1e20, -1e20, 1e-20,
    'NaN Infinity -Infinity 123456789012345678901234567890',
    '\\" NaN \\" -Infinity " 999999999999999999999999999999',
    "中文🧪\n\t", None, True, [], {},
])
def test_encoded_gate_matches_object_gate_without_changing_any_bytes(value):
    key = "escaped " + chr(92) + chr(34) + " key"
    payload = {"observations": [value, {key: value}]}
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    assert _encoded_json_fast_compatible(encoded) is _fast_json_compatible(payload)
    assert json.dumps(payload, ensure_ascii=False, sort_keys=True) == encoded


def test_integer_looking_object_keys_are_strings_in_the_frozen_json():
    payload = {2**100: "a key is not a numeric measurement", float("nan"): "NaN is also a key"}
    encoded = json.dumps(payload, ensure_ascii=False)
    assert _encoded_json_fast_compatible(encoded) and _fast_json_compatible(payload)


def test_many_nested_numeric_boundaries_and_escaped_strings_match_the_original_gate():
    randomizer = random.Random(20261130)
    values = [-(2**63), 2**64 - 1, -(2**63) - 1, 2**64, 1.5e100, -1.5e100,
        "Infinity", "NaN", '"9999999999999999999999"', "\\" * 6 + '" NaN', None, True]
    for _ in range(120):
        sample = randomizer.choices(values, k=6)
        payload = {"original": sample, "nested": [{"same": sample}, [sample]]}
        assert _encoded_json_fast_compatible(json.dumps(payload, ensure_ascii=False)) is _fast_json_compatible(payload)
