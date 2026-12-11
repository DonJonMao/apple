"""Historical model bytes must satisfy the same coupled contract as release."""
import json
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from urllib.error import HTTPError

import pytest
from jsonschema import Draft202012Validator

from healthzip.ai.muscle_judgment import JudgmentBudget
from healthzip.ai.muscle_selection_input import selection_prompt, selection_schema
from tests.muscle_judgment_model_fixture import controlled_response
from tests.unit.test_muscle_judgment_model import _case, _judge

FIXTURES = Path(__file__).parents[1] / "fixtures/monthly_v3/selection_schema_contract"
MANIFEST = json.loads((FIXTURES / "manifest.json").read_text())
ATTEMPTS = MANIFEST["attempts"]
PUBLISHED = [entry for entry in ATTEMPTS if entry["publication_valid"]]
FORMAL03 = FIXTURES.parent / "formal_03_incomplete"
FORMAL03_MANIFEST = json.loads((FORMAL03 / "manifest.json").read_text())
INCOMPLETE = FORMAL03_MANIFEST["responses"]


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def _formal03_contract(entry):
    contract = json.loads((FORMAL03 / entry["contract"]).read_text())
    assert sha256(_canonical(contract)).hexdigest() == entry["contract_canonical_sha256"]
    return contract


@pytest.fixture(scope="module")
def captured_contracts():
    contracts = {}
    for entry in INCOMPLETE:
        if entry["contract"] not in contracts:
            contract = _formal03_contract(entry)
            legacy = contract["schema_2_7_0"]
            current = selection_schema(contract["packet"])["json_schema"]["schema"]
            Draft202012Validator.check_schema(legacy)
            Draft202012Validator.check_schema(current)
            contracts[entry["contract"]] = contract, Draft202012Validator(legacy), Draft202012Validator(current)
    return contracts


@pytest.fixture(scope="module")
def legacy_validators(captured_contracts):
    return {sha256(_canonical(contract["packet"])).hexdigest(): legacy
            for contract, legacy, _ in captured_contracts.values()}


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
            original.pop("anyOf")
            result[entry["packet"]] = Draft202012Validator(schema), Draft202012Validator(original)
    return result


def _identity(entry):
    return f"{entry['batch']}-{entry['run']}-attempt-{entry['attempt']}"


@pytest.mark.parametrize("entry", ATTEMPTS, ids=_identity)
def test_all_formal_originals_keep_published_compatibility_and_reject_conflicting_choices(
    entry, validators, legacy_validators,
):
    packet, response = _load(entry)
    validator, original = validators[entry["packet"]]
    assert original.is_valid(response)
    assert validator.is_valid(response) is entry["publication_valid"]
    assert legacy_validators[sha256(_canonical(packet)).hexdigest()].is_valid(response) is entry["publication_valid"]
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
def test_all_32_reviewed_published_originals_cover_1152_dependent_field_combinations(
    entry, validators, legacy_validators,
):
    assert len(PUBLISHED) == MANIFEST["published_reviewed_pass_attempts"] == 32
    packet, response = _load(entry)
    validator, original = validators[entry["packet"]]
    legacy = legacy_validators[sha256(_canonical(packet)).hexdigest()]
    checked = 0
    for direction in ("improving", "stable", "declining", "indeterminate"):
        for scope in ("single_action", "target_tasks", "insufficient"):
            for confidence in ("limited", "moderate", "strong"):
                value = deepcopy(response)
                value.update(direction=direction, judgment_scope=scope, confidence=confidence)
                expected = original.is_valid(value) and _existing_dependencies(value, packet)
                assert validator.is_valid(value) is expected, (direction, scope, confidence)
                assert legacy.is_valid(value) is expected, (direction, scope, confidence)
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
    assert schema["type"] == "object" and schema["anyOf"] and "allOf" not in schema
    for branch in schema["anyOf"]:
        assert branch["type"] == "object" and branch["additionalProperties"] is False
        assert set(branch["required"]) == set(schema["required"]) == set(branch["properties"])
    assert schema["properties"]["direction"]["enum"] == ["improving", "stable", "declining", "indeterminate"]
    Draft202012Validator(schema).validate(response)


def test_schema_http_rejection_preserves_failed_attempt_without_retry_or_format_downgrade():
    sent = []

    def unsupported(endpoint, _, wire, ___):
        sent.append(deepcopy(wire))
        assert wire["response_format"]["json_schema"]["schema"]["anyOf"]
        raise HTTPError(endpoint, 400, "Unsupported schema keyword", None, None)

    budget = JudgmentBudget(20)
    result = _judge(unsupported, selection=True, budget=budget)
    assert len(sent) == 1 and budget.repairs_used == 0
    assert result["status"] == "unavailable" and result["reason_code"] == "model_unreachable"
    assert "direction" not in result and "next_step" not in result
    assert result["audit"]["model_calls"] == 1
    attempt, = result["audit"]["attempts"]
    assert attempt["error"] == "model_unreachable" and attempt["response_raw"] is None


@pytest.mark.parametrize("entry", INCOMPLETE, ids=lambda entry: f"{entry['run']}-{entry['kind']}")
def test_all_36_formal03_incomplete_originals_stay_rejected_without_local_repair(entry, captured_contracts):
    raw = (FORMAL03 / entry["response"]).read_bytes()
    assert sha256(raw).hexdigest() == entry["response_sha256"]
    response = json.loads(raw)
    assert set(response) == {"evidence"}  # Independently observed incomplete original content.
    _, legacy, current = captured_contracts[entry["contract"]]
    assert not legacy.is_valid(response) and not current.is_valid(response)
    result = _judge(lambda *_: raw.decode(), selection=True)
    assert result["status"] == "unavailable" and "direction" not in result
    assert result["reason_code"] == "model_response_invalid"
    assert result["audit"]["model_calls"] == 1
    assert result["audit"]["attempts"][0]["response_raw"] == raw.decode()
    assert result["audit"]["attempts"][0]["validation_errors"] == ["selection_fields_must_match_output_contract"]


def test_each_union_branch_is_a_complete_response_and_uses_only_local_references(captured_contracts):
    def inspect(rule, definitions):
        if isinstance(rule, list):
            for item in rule:
                inspect(item, definitions)
        elif isinstance(rule, dict):
            assert "allOf" not in rule
            if "$ref" in rule:
                assert set(rule) == {"$ref"} and rule["$ref"].startswith("#/$defs/")
                assert rule["$ref"][len("#/$defs/"):] in definitions
            for value in rule.values():
                inspect(value, definitions)

    for _, _, current in captured_contracts.values():
        schema = current.schema
        assert schema["type"] == "object" and schema["additionalProperties"] is False
        assert set(schema["required"]) == set(schema["properties"])
        inspect(schema, schema["$defs"])
        for branch in schema["anyOf"]:
            assert branch["type"] == "object" and branch["additionalProperties"] is False
            assert set(branch["required"]) == set(schema["required"]) == set(branch["properties"])
            validator = Draft202012Validator({**branch, "$defs": schema["$defs"]})
            assert not validator.is_valid({})
            assert not validator.is_valid({"evidence": {"secondary": []}})


@pytest.mark.parametrize("entry", INCOMPLETE, ids=lambda entry: f"{entry['run']}-{entry['kind']}")
def test_formal03_first_and_repair_wire_schema_replacement_preserves_75kb_boundary(entry, captured_contracts):
    contract, _, current = captured_contracts[entry["contract"]]
    # Prompt text and all other request bytes remain the captured 2.7.0 inputs;
    # only the schema representation changes in this offline measurement.
    assert sha256(selection_prompt(contract["packet"]["case"]).encode()).hexdigest() == entry["system_prompt_sha256"]
    def serialize(schema):
        return json.dumps(schema, ensure_ascii=False, allow_nan=False).encode()
    assert len(serialize(contract["schema_2_7_0"])) == entry["schema_2_7_0_wire_bytes"]
    replacement_bytes = (entry["original_wire_bytes"] - entry["schema_2_7_0_wire_bytes"]
                         + len(serialize(current.schema)))
    assert replacement_bytes <= 75000


def test_formal03_fixture_keeps_the_complete_original_denominator():
    assert len(INCOMPLETE) == FORMAL03_MANIFEST["original_response_count"] == 36
    assert {(row["run"], row["attempt"]) for row in INCOMPLETE} == {
        (f"M{case:02}-{repeat}", attempt) for case in range(1, 10) for repeat in (1, 2) for attempt in (1, 2)
    }
