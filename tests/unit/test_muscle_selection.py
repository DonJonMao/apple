"""Controlled transport coverage for the production selection profile."""

import json
from copy import deepcopy
from hashlib import sha256

import pytest

from healthzip.ai.client import AIConfig
from healthzip.ai.consent import NetworkConsent
from healthzip.ai.muscle_judgment import MuscleJudgmentClient, existing_candidates
from healthzip.science.contracts import canonical_hash
from tests.muscle_judgment_model_fixture import controlled_response
from tests.muscle_judgment_selection_fixture import controlled_selection_response
from tests.unit.test_muscle_judgment_model import _case, _source


def _judge(transport, *, case=None, sources=None, selection=True):
    config = AIConfig("https://controlled.invalid", "controlled-model", "synthetic-key",
                      muscle_judgment_selection=selection)
    client = MuscleJudgmentClient(config, transport=transport)
    return client.judge(
        _case() if case is None else case,
        [_source("specificity"), _source("order")] if sources is None else sources,
        allow_network=NetworkConsent(True).grant(),
    )


def _mixed_reply(request, **kwargs):
    reply = controlled_selection_response(request, **kwargs)
    if "judgment_scope" in reply:
        reply["judgment_scope"] = "single_action"
    return reply


def test_same_mixed_facts_allow_opposite_model_verdicts():
    case = _case()
    assert case["cross_exercise_pattern"] == "heterogeneous"
    requests = []

    def ask(direction):
        def respond(_, __, request, ___):
            requests.append(request)
            return _mixed_reply(request, direction=direction)

        return _judge(respond, case=case)

    opposing = [ask(direction) for direction in ("improving", "declining")]
    first, second = requests
    assert first == second
    facts = json.loads(first["messages"][1]["content"])["case"]
    assert {"direction", "confidence", "judgment_scope", "cross_exercise_pattern"}.isdisjoint(facts)
    assert all({"direction", "confidence", "verdict"}.isdisjoint(choice)
               for choice in facts["comparisons"].values())
    schema = first["response_format"]["json_schema"]["schema"]
    assert schema["properties"]["direction"] == {
        "type": "string", "enum": ["improving", "stable", "declining", "indeterminate"],
    }

    assert [result["direction"] for result in opposing] == ["improving", "declining"]
    for result, supporting, counter in zip(opposing, ("P1", "P4"), ("P4", "P1"), strict=True):
        assert result["status"] == "completed" and result["audit"]["model_calls"] == 1
        assert result["audit"]["model"]["response_format"] == "json_schema:selection"
        assert result["support"][0]["records"][0] == supporting
        assert result["counterevidence"][0]["records"][0] == counter
        assert set(result["personal_refs"]) >= {"P1", "P2", "P3", "P4", "P5", "P6"}


@pytest.mark.parametrize("failure", ["false-steady", "same-day", "same-session", "unknown-comparison",
                                      "unknown-original", "missing-recent", "missing-condition-exception",
                                      "passage-alias", "mismatched-method"])
def test_selection_rejects_invalid_evidence_after_one_call(failure):
    case = _case()
    if failure in ("same-day", "same-session"):
        first = case["points"][0]
        for duplicate in case["points"][1:3]:
            duplicate["session_id"] = first["session_id"]
            if failure == "same-day":
                duplicate.update(date=first["date"], relative_day=first["relative_day"])
    if failure == "missing-condition-exception":
        case["points"][-1]["exercise_position"] += 1
    calls = []

    def respond(_, __, request, ___):
        calls.append(request)
        reply = _mixed_reply(request)
        # Hold the selected first trajectory constant even after reducing its independent dates.
        primary = {"comparison": "T1", "pattern": "up", "weight": "representative", "method": "M1"}
        reply["evidence"] = {"primary": primary, "secondary": [], "exception": None}
        reply["sensitivity"] = "T1"
        if failure == "false-steady":
            reply["direction"] = "stable"
            primary["pattern"] = "steady"
        elif failure == "unknown-comparison":
            primary["comparison"] = "T999"
        elif failure == "unknown-original":
            reply["recent"] = ["P999"]
        elif failure == "missing-recent":
            reply["recent"] = []
        elif failure == "passage-alias":
            primary["method"] = "S1"
        elif failure == "mismatched-method":
            primary["method"] = "M2"
        return reply

    result = _judge(respond, case=case)
    assert len(calls) == result["audit"]["model_calls"] == 1
    assert result["status"] == "unavailable" and result["reason_code"] == "model_response_invalid"
    assert "direction" not in result and result["coverage"] == case["coverage"]


def test_selection_preserves_exact_source_bytes_and_requires_the_companion_span():
    primary = _source("specificity")
    companion = deepcopy(primary)
    companion.update(span_id=primary["source_version_id"] + ":companion", grant_id="fixture-companion-grant")
    exact = "\n" + companion["text"] + " Context retained: 特异性。\n"
    companion.update(text=exact, text_hash=sha256(exact.encode("utf-8")).hexdigest(),
                     context=["Adjacent unmodified context."])
    required = [primary["span_id"], companion["span_id"]]
    for span in (primary, companion):
        span["claims"][0]["scope"]["required_span_ids"] = required
    order = _source("order")

    def respond(_, __, request, ___):
        supplied = json.loads(request["messages"][1]["content"])["sources"]
        assert supplied["S1"]["text"].encode("utf-8") == primary["text"].encode("utf-8")
        assert supplied["S2"]["text"].encode("utf-8") == exact.encode("utf-8")
        assert supplied["S2"]["context"] == companion["context"]
        assert supplied["S1"]["study"] == supplied["S2"]["study"] != supplied["S3"]["study"]
        for passage, alias in (("S1", "M1"), ("S2", "M2")):
            assert supplied[passage]["method_claims"][alias]["companion_methods"] == ["M1", "M2"]
        return _mixed_reply(request)

    result = _judge(respond, sources=[primary, companion, order])
    assert result["status"] == "completed"
    assert result["support"][0]["sources"] == ["M1", "M2"]
    assert {ref["span_id"] for ref in result["source_refs"].values()} == set(required)
    assert all("text" not in ref for ref in result["source_refs"].values())
    supplied = {span["span_id"]: span for span in result["audit"]["supplied_sources"]}
    exact_receipt = supplied[companion["span_id"]]
    assert exact_receipt["text_hash"] == companion["text_hash"]
    assert exact_receipt["supplied_hash"] == canonical_hash([exact, companion["context"]])

    def unexpected(*_):
        pytest.fail("A broken required pair must never reach the transport")

    changed = {**companion, "text": exact + " Modified body without a matching hash."}
    for sources in ([primary, order], [primary, changed, order]):
        missing = _judge(unexpected, sources=sources)
        assert missing["status"] == "unavailable"
        assert missing["reason_code"] == "insufficient_applicable_authorized_source_methods"


def test_selection_candidate_must_belong_to_the_selected_action():
    case = _case(kind="pretraining")
    options = [{"strategy": "double_progression", "load": 62.5, "reps": 8, "rir": 2, "load_unit": "kg",
                "metric": {"data_status": "valid", "candidate_applicability": {"applicable": True}},
                "basis": {"target_set_uuid": "fixture-set", "rules": [{"id": "fixture-rule"}]}}]
    case["candidates"] = existing_candidates([
        {**case["plan"][0], "groups": [{"set_uuid": "fixture-set", "options": options}]},
    ])

    def ask(action):
        def respond(_, __, request, ___):
            candidates = json.loads(request["messages"][1]["content"])["case"]["numeric_options"]
            assert candidates["C1"]["action"] == "A1"
            return _mixed_reply(request, action=action, candidate="C1")

        return _judge(respond, case=case)

    accepted = ask("A1")
    assert accepted["status"] == "completed" and accepted["audit"]["model_calls"] == 1
    step = accepted["next_step"]
    assert step["candidate"]["target_set_uuid"] == "fixture-set"
    assert step["candidate"]["load"] == 62.5
    assert step["baseline_record_ref"] in accepted["personal_refs"]

    rejected = ask("A2")
    assert rejected["status"] == "unavailable" and rejected["audit"]["model_calls"] == 1
    assert rejected["reason_code"] == "model_response_invalid" and "next_step" not in rejected


def test_selection_naming_an_order_exception_uses_the_authorized_method_and_original_positions():
    case = _case()
    case["points"][-1]["exercise_position"] += 1

    def ask(weight, sources=None):
        def respond(_, __, request, ___):
            reply = _mixed_reply(request, action="A2")
            assert reply["evidence"]["exception"]["weight"] in {"order", "limited"}
            reply["evidence"]["exception"].update(weight=weight, method="M2" if weight == "order" else "M1")
            reply["observe"].update(kind="record_missing_condition", record=["reps"])
            return reply

        return _judge(respond, case=case, sources=sources)

    valid = ask("order")
    assert valid["status"] == "completed"
    assert "第 3 项" in valid["counterevidence"][0]["text"] and "第 4 项" in valid["counterevidence"][0]["text"]
    assert valid["counterevidence"][0]["sources"] == ["M2"]
    assert "按参照原组的动作顺序复测" in valid["next_step"]["condition"]
    assert valid["next_step"]["record"] == ["reps", "exercise_position", "rir"]

    unauthorized_generic = ask("limited")
    assert unauthorized_generic["reason_code"] == "model_response_invalid"
    with_no_order_method = ask("limited", [_source("specificity"), _source("reliability")])
    assert with_no_order_method["status"] == "completed"
    assert with_no_order_method["counterevidence"][0]["sources"] == ["M1"]


@pytest.mark.parametrize(("last", "pattern", "direction"), [(8, "mixed", "indeterminate"), (9, "up", "improving")])
def test_month_selection_requires_the_actual_turn_in_the_chosen_period_comparison(last, pattern, direction):
    case = _case(values=((8, 12, last), (8, 8, 8)))
    baseline = {**case["points"][0], "id": "prior-original", "date": "2026-10-26",
                "session_id": "prior-session", "relative_day": -35, "phase": "reference", "value": 7}
    case["points"].insert(0, baseline)
    case["tracks"][0]["point_ids"].insert(0, baseline["id"])
    case["prior"] = {"direction": direction, "confidence": "limited", "kind": "week"}

    def ask(include_turn):
        def respond(_, __, request, ___):
            reply = _mixed_reply(request, direction=direction, confidence="limited")
            options = json.loads(request["messages"][1]["content"])["case"]["comparisons"]
            ref, turn = next((key, row["turning_points"][0]) for key, row in options.items()
                             if row.get("turning_points"))
            reply["evidence"] = {"primary": {"comparison": ref, "pattern": pattern, "weight": "representative",
                                             "method": "M1"}, "secondary": [], "exception": None}
            reply["sensitivity"] = ref
            reply["transition"] = turn if include_turn else None
            return reply

        return _judge(respond, case=case)

    valid = ask(True)
    assert valid["status"] == "completed" and valid["direction"] == direction
    assert "先升后降" in valid["transition"]["text"] and "12 次" in valid["transition"]["text"]
    assert all(valid["personal_refs"][ref]["phase"] == "in_period" for ref in valid["summary"]["records"])
    assert "方向与此前相同" in valid["change"]["statement"]["text"]
    assert "新实绩" not in valid["change"]["statement"]["text"]

    omitted = ask(False)
    assert omitted["reason_code"] == "model_response_invalid" and omitted["audit"]["model_calls"] == 1


def test_pretraining_does_not_offer_an_order_retest_on_another_apparatus():
    case = _case(kind="pretraining")
    case["points"][-1]["exercise_position"] += 1
    planned = case["plan"][1]
    planned["condition"] = {**planned["condition"], "equipment_instance_id": "another-apparatus"}

    def respond(_, __, request, ___):
        reply = controlled_selection_response(request, action="A2")
        options = json.loads(request["messages"][1]["content"])["case"]["action_options"]["A2"]
        assert "order_baseline_options" not in options
        reply["observe"].update(focus="order", baseline="P4")
        return reply

    rejected = _judge(respond, case=case)
    assert rejected["status"] == "unavailable" and rejected["reason_code"] == "model_response_invalid"


def test_month_without_a_turn_disallows_a_false_one_on_real_originals():
    def respond(_, __, request, ___):
        schema = request["response_format"]["json_schema"]["schema"]["properties"]["transition"]
        assert schema == {"type": "null"}
        reply = _mixed_reply(request)
        reply["transition"] = {"points": ["P1", "P2", "P3"], "kind": "trough"}
        return reply

    rejected = _judge(respond)
    assert rejected["reason_code"] == "model_response_invalid" and rejected["audit"]["model_calls"] == 1


def test_selection_profile_leaves_native_json_and_source_payload_isolated():
    requests = {}

    def native(_, __, request, ___):
        requests["native"] = request
        return controlled_response(request)

    def selection(_, __, request, ___):
        requests["selection"] = request
        return _mixed_reply(request)

    legacy = _judge(native, selection=False)
    selected = _judge(selection)
    assert legacy["status"] == selected["status"] == "completed"
    assert requests["native"]["response_format"] == {"type": "json_object"}
    assert requests["selection"]["response_format"]["type"] == "json_schema"
    old, new = (json.loads(requests[profile]["messages"][1]["content"]) for profile in ("native", "selection"))
    assert "comparisons" not in old["case"] and new["case"]["comparisons"]
    assert old["sources"] == new["sources"]
    assert legacy["audit"]["model"]["response_format"] == "json_object"
    assert legacy["audit"]["model"]["prompt_version"] != selected["audit"]["model"]["prompt_version"]
