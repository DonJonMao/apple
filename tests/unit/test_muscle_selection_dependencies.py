"""Historical model bytes must satisfy the same coupled contract as release."""
import json
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from urllib.error import HTTPError

import pytest
from jsonschema import Draft202012Validator

from healthzip.ai.muscle_judgment import JudgmentBudget
from healthzip.ai.muscle_selection_input import selection_schema
from tests.muscle_judgment_model_fixture import controlled_response
from tests.unit.test_muscle_judgment_model import _case, _judge

FIXTURES = Path(__file__).parents[1] / "fixtures/monthly_v3/selection_schema_contract"
MANIFEST = json.loads((FIXTURES / "manifest.json").read_text())
ATTEMPTS = MANIFEST["attempts"]
PUBLISHED = [entry for entry in ATTEMPTS if entry["publication_valid"]]


def _load(entry):
    packet = json.loads((FIXTURES / entry["packet"]).read_text())
    canonical = json.dumps(packet, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    assert sha256(canonical).hexdigest() == entry["packet_sha256"]
    raw = (FIXTURES / entry["response"]).read_bytes()
    assert sha256(raw).hexdigest() == entry["response_sha256"]
    return packet, json.loads(raw)


@pytest.fixture(scope="module")
def validators():
    result = {}
    for entry in ATTEMPTS:
        if entry["packet"] not in result:
            packet, _ = _load(entry)
            schema = selection_schema(packet)["json_schema"]["schema"]
            Draft202012Validator.check_schema(schema)
            original = deepcopy(schema)
            original.pop("allOf")
            result[entry["packet"]] = Draft202012Validator(schema), Draft202012Validator(original)
    return result


def _identity(entry):
    return f"{entry['batch']}-{entry['run']}-attempt-{entry['attempt']}"


@pytest.mark.parametrize("entry", ATTEMPTS, ids=_identity)
def test_all_formal_originals_keep_published_compatibility_and_reject_conflicting_choices(entry, validators):
    _, response = _load(entry)
    validator, original = validators[entry["packet"]]
    assert original.is_valid(response)
    assert validator.is_valid(response) is entry["publication_valid"]
    if entry["publication_valid"]:
        assert entry["original_final_semantic_result"] == "pass"
        assert entry["review_identity"] == "model_assisted_semantic_review_independent_of_ai_implementation"


def _existing_dependencies(response, packet):
    # This test oracle spells out the pre-existing release contract instead of
    # reusing the schema builder's implementation or choosing a new direction.
    required = {"improving": {"up", "continuous_up"}, "declining": {"down", "continuous_down"},
                "stable": {"steady"}}
    direction, scope = response["direction"], response["judgment_scope"]
    if direction == "indeterminate" and response["confidence"] == "strong":
        return False
    if direction != "indeterminate" and scope == "insufficient":
        return False
    evidence = response["evidence"]
    if scope == "target_tasks" and len(evidence["secondary"]) != 1:
        return False
    support = [evidence["primary"]]
    if scope != "single_action":
        support.extend(evidence["secondary"])
    if direction in required:
        for index, item in enumerate(support):
            allowed = required[direction] | ({"steady"} if index else set())
            if not packet["case"]["comparisons"][item["comparison"]]["matched"] or item["pattern"] not in allowed:
                return False
    return True


@pytest.mark.parametrize("entry", PUBLISHED, ids=_identity)
def test_all_32_reviewed_published_originals_cover_1152_dependent_field_combinations(entry, validators):
    assert len(PUBLISHED) == MANIFEST["published_reviewed_pass_attempts"] == 32
    packet, response = _load(entry)
    validator, original = validators[entry["packet"]]
    checked = 0
    for direction in ("improving", "stable", "declining", "indeterminate"):
        for scope in ("single_action", "target_tasks", "insufficient"):
            for confidence in ("limited", "moderate", "strong"):
                value = deepcopy(response)
                value.update(direction=direction, judgment_scope=scope, confidence=confidence)
                expected = original.is_valid(value) and _existing_dependencies(value, packet)
                assert validator.is_valid(value) is expected, (direction, scope, confidence)
                checked += 1
    assert checked == 36


def test_single_action_keeps_real_opposite_secondary_as_independent_context(validators):
    for entry in PUBLISHED:
        _, response = _load(entry)
        evidence = response["evidence"]
        if (response["direction"] == "declining" and response["judgment_scope"] == "single_action"
                and evidence["primary"]["pattern"] == "down"
                and [item["pattern"] for item in evidence["secondary"]] == ["up"]):
            validator, _ = validators[entry["packet"]]
            assert validator.is_valid(response)
            wider = deepcopy(response)
            wider["judgment_scope"] = "target_tasks"
            assert not validator.is_valid(wider)
            break
    else:
        pytest.fail("The real, reviewed opposite-direction secondary witness is missing")


@pytest.mark.parametrize("direction,values", [
    ("improving", ((8, 9, 10), (8, 9, 10))),
    ("declining", ((10, 9, 8), (10, 9, 8))),
    ("stable", ((8, 8, 8), (8, 8, 8))),
])
def test_joint_schema_preserves_each_supported_determinate_direction_and_strong_confidence(direction, values):
    sent = []

    def respond(_, __, wire, ___):
        sent.append(wire)
        return controlled_response(wire, direction=direction)

    result = _judge(respond, case=_case(values), selection=True)
    assert result["status"] == "completed" and result["direction"] == direction
    response = deepcopy(result["audit"]["attempts"][0]["response_raw"])
    response["confidence"] = "strong"
    schema = sent[0]["response_format"]["json_schema"]["schema"]
    assert schema["type"] == "object" and "anyOf" not in schema
    assert schema["properties"]["direction"]["enum"] == ["improving", "stable", "declining", "indeterminate"]
    Draft202012Validator(schema).validate(response)


def test_schema_http_rejection_preserves_failed_attempt_without_retry_or_format_downgrade():
    sent = []

    def unsupported(endpoint, _, wire, ___):
        sent.append(deepcopy(wire))
        assert wire["response_format"]["json_schema"]["schema"]["allOf"]
        raise HTTPError(endpoint, 400, "Unsupported schema keyword", None, None)

    budget = JudgmentBudget(20)
    result = _judge(unsupported, selection=True, budget=budget)
    assert len(sent) == 1 and budget.repairs_used == 0
    assert result["status"] == "unavailable" and result["reason_code"] == "model_unreachable"
    assert "direction" not in result and "next_step" not in result
    assert result["audit"]["model_calls"] == 1
    attempt, = result["audit"]["attempts"]
    assert attempt["error"] == "model_unreachable" and attempt["response_raw"] is None
