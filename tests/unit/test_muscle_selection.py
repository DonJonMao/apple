"""Controlled transport coverage for the production selection profile."""

import json
from copy import deepcopy
from hashlib import sha256

import pytest
from jsonschema import ValidationError, validate

from healthzip.ai.client import AIConfig
from healthzip.ai.consent import NetworkConsent
from healthzip.ai.muscle_judgment import MuscleJudgmentClient, existing_candidates
from healthzip.science.contracts import canonical_hash
from tests.muscle_judgment_model_fixture import controlled_response
from tests.muscle_judgment_selection_fixture import (
    controlled_selection_response,
    selection_schema_fields,
)
from tests.unit.test_muscle_judgment_model import _case, _source


def _judge(transport, *, case=None, sources=None, selection=True, schema=False):
    config = AIConfig("https://controlled.invalid", "controlled-model", "synthetic-key",
                      muscle_judgment_selection=selection, muscle_judgment_schema=schema)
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
            return reply

        return _judge(respond, case=case, sources=sources)

    valid = ask("order")
    assert valid["status"] == "completed"
    assert "第 3 项" in valid["counterevidence"][0]["text"] and "第 4 项" in valid["counterevidence"][0]["text"]
    assert valid["counterevidence"][0]["sources"] == ["M2"]
    assert "按参照原组的动作顺序复测" in valid["next_step"]["condition"]
    assert set(valid["next_step"]["record"]) == {"reps", "exercise_position", "rir"}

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
    assert valid["change"]["status"] == "unchanged"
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
        packet = json.loads(request["messages"][1]["content"])["case"]
        assert all(row["focus"] != "order" for row in packet["observation_options"].values() if row["action_ref"] == "A2")
        reply["observe"].update(focus="order", baseline="P4")
        return reply

    rejected = _judge(respond, case=case)
    assert rejected["status"] == "unavailable" and rejected["reason_code"] == "model_response_invalid"


def test_month_without_a_turn_disallows_a_false_one_on_real_originals():
    def respond(_, __, request, ___):
        schema = selection_schema_fields(request["response_format"]["json_schema"]["schema"])["transition"]
        assert schema == {"type": "null"}
        reply = _mixed_reply(request)
        reply["transition"] = {"points": ["P1", "P2", "P3"], "kind": "trough"}
        return reply

    rejected = _judge(respond)
    assert rejected["reason_code"] == "model_response_invalid" and rejected["audit"]["model_calls"] == 1


def test_selection_and_native_json_share_fact_contract():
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
    assert old["case"] == new["case"] and new["case"]["comparisons"]
    assert old["sources"] == new["sources"]
    assert legacy["audit"]["model"]["response_format"] == "json_object"
    assert legacy["audit"]["model"]["prompt_version"] == selected["audit"]["model"]["prompt_version"]


@pytest.mark.parametrize("action", ["A1", "A2"])
def test_pretraining_restored_order_does_not_force_a_competing_planned_action(action):
    case = _case(kind="pretraining", values=((10, 9, 8), (10, 8, 8)))
    for plan in case["plan"]:
        plan["applicability"] = "included_in_current_plan"
    case["points"][4]["exercise_position"] += 1
    case["prior"] = {"direction": "declining", "confidence": "moderate", "kind": "pretraining",
                     "new_record_ids": [case["points"][2]["id"], case["points"][5]["id"]]}
    requests = []

    def respond(_, __, request, ___):
        requests.append(request)
        wire_case = json.loads(request["messages"][1]["content"])["case"]
        probes = [probe for choice in wire_case["comparisons"].values()
                  if (probe := choice.get("planned_order_probe"))]
        assert probes and any("A2" in probe for probe in probes)
        schema = selection_schema_fields(request["response_format"]["json_schema"]["schema"])
        observations = wire_case["observation_options"]
        allowed = {observations[ref]["action_ref"] for option in schema["observe"]["anyOf"]
                   for ref in option["properties"]["choice"]["enum"]}
        assert allowed == {"A1", "A2"}
        reply = controlled_selection_response(request, direction="declining", action=action)
        assert observations[reply["observe"]["choice"]]["action_ref"] == action
        # The bench result can carry the latest observation and change even when
        # the selected action is to retest incline in its earlier position.
        reply.update(recent=["P3"], change={"basis": "new_observations", "original": "P3"})
        validate(reply, request["response_format"]["json_schema"]["schema"])
        return reply

    result = _judge(respond, case=case)
    assert len(requests) == 1 and result["status"] == "completed"
    step = result["next_step"]
    assert step["action_ref"] == action and step["reason"] and step["alternative"]
    assert set(step["reason_records"] + step["alternative_records"]) <= set(result["personal_refs"])
    assert result["recent"]["records"] == ["P3"] and result["change"]["statement"]["records"] == ["P3"]
    if action == "A1":
        assert step["reason_sources"] == ["M1"] and step["alternative_sources"] == ["M2"]
        assert step["alternative_basis"] == "still_open" and "M2" in result["source_refs"]
    if action == "A2":
        assert "按参照原组的动作顺序复测" in step["condition"]
        baseline = result["personal_refs"][step["baseline_record_ref"]]
        assert baseline["exercise_position"] == case["plan"][1]["position"]
        assert step["reason_sources"] == ["M2"] and "单凭位置变化不足以解释" in step["reason"]


@pytest.mark.parametrize("invalid", ["non_plan", "unauthorized_method", "shifted_baseline", "other_action_evidence",
                                     "invented_kg", "false_restore", "same_action_competitor"])
def test_pretraining_action_rechecks_model_selection_against_the_plan_and_actual_sets(invalid):
    case = _case(kind="pretraining", values=((10, 9, 8), (10, 8, 8)))
    case["points"][4]["exercise_position"] += 1
    if invalid == "non_plan":
        case["plan"][1]["applicability"] = "observed_action_only"

    def respond(_, __, request, ___):
        reply = controlled_selection_response(request, direction="declining", action="A2")
        step = reply["observe"]
        options = json.loads(request["messages"][1]["content"])["case"]["observation_options"]
        if invalid == "non_plan":
            assert all(row["action_ref"] == "A1" for row in options.values()) and step["choice"] not in options
            return reply
        selected = options[step["choice"]]
        assert selected["focus"] == "order"
        for option in options.values():
            if option["focus"] == "order":
                assert option["method"] == "M2" and option["baseline"] != "P5"
                assert option["action_ref"] == "A2" and option["reason"]["comparison"] != "T1"
        if invalid == "unauthorized_method":
            step["method"] = "M1"
        if invalid == "shifted_baseline":
            step["baseline"] = "P5"
        if invalid == "other_action_evidence":
            step["reason"] = {"code": "matched_difference", "comparison": "T1"}
        if invalid == "invented_kg":
            step["load"] = 65
        if invalid == "false_restore":
            assert not any(row["reason"]["code"] == "restored_reference" for row in options.values())
            step["reason"] = {"code": "restored_reference", "comparison": selected["reason"]["comparison"]}
        if invalid == "same_action_competitor":
            step["alternative"] = step["choice"]
        return reply

    result = _judge(respond, case=case)
    assert result["status"] == "unavailable" and result["reason_code"] == "model_response_invalid"
    assert "next_step" not in result


def test_pretraining_accepts_retaining_the_plan_when_the_chosen_action_has_no_comparable_history():
    case = _case(kind="pretraining", values=((10, 9, 8), (10, 8, 8)))
    case["points"] = case["points"][:3]
    case["tracks"] = case["tracks"][:1]

    def respond(_, __, request, ___):
        reply = controlled_selection_response(request, direction="declining", action="A2")
        options = json.loads(request["messages"][1]["content"])["case"]["observation_options"]
        selected = options[reply["observe"]["choice"]]
        assert selected["baseline"] is None and selected["kind"] == "retain_plan"
        return reply

    result = _judge(respond, case=case)
    assert result["status"] == "completed"
    step = result["next_step"]
    assert step["action_ref"] == "A2" and step["candidate_ref"] is None
    assert "沿用原安排" in step["reason"] and "reps" in step["record"]


@pytest.mark.parametrize(("selection", "schema"), [(True, False), (False, True), (False, False)])
@pytest.mark.parametrize(("action", "reason", "priority_basis", "alternative_basis"), [
    ("A1", "matched_stability", "confirm_reference", "still_open"),
    ("A2", "matched_difference", "test_unresolved_result", "already_repeated"),
])
def test_pretraining_accepts_either_observation_with_a_grounded_tradeoff(
        action, reason, priority_basis, alternative_basis, selection, schema):
    case = _case(kind="pretraining", values=((10, 10, 10), (10, 9, 8)))

    def respond(_, __, request, ___):
        wire = json.loads(request["messages"][1]["content"])["case"]
        reply = controlled_selection_response(request, direction="stable", action=action)
        observation = reply["observe"]
        options = wire["observation_options"]
        selected, alternate = options[observation["choice"]], options[observation["alternative"]]
        assert selected["action_ref"] == action and selected["reason"]["code"] == reason
        assert observation["priority_basis"] in selected["priority_bases"]
        assert observation["alternative_basis"] in alternate["alternative_bases"]
        if request["response_format"]["type"] == "json_schema":
            validate(reply, request["response_format"]["json_schema"]["schema"])
        return reply

    result = _judge(respond, case=case, selection=selection, schema=schema)
    assert result["status"] == "completed" and result["audit"]["model_calls"] == 1
    step = result["next_step"]
    assert step["action_ref"] == action and step["alternative_action_ref"] != action
    assert step["priority_basis"] == priority_basis and step["priority_reason"]
    assert step["alternative_basis"] == alternative_basis and step["alternative_reason"]
    assert set(step["reason_records"] + step["alternative_records"]) <= set(result["personal_refs"])
    assert set(step["reason_sources"] + step["alternative_sources"]) <= set(result["source_refs"])


@pytest.mark.parametrize("field", ["priority_basis", "alternative_basis"])
@pytest.mark.parametrize("invalid", ["foreign_option_basis", "missing"])
def test_pretraining_rejects_a_basis_that_is_unbound_to_the_selected_observation(field, invalid):
    case = _case(kind="pretraining", values=((10, 10, 10), (10, 9, 8)))

    def respond(_, __, request, ___):
        wire = json.loads(request["messages"][1]["content"])["case"]
        reply = controlled_selection_response(request, direction="stable", action="A1")
        observe = reply["observe"]
        if invalid == "missing":
            del observe[field]
        else:
            options = wire["observation_options"]
            selected, alternate = options[observe["choice"]], options[observe["alternative"]]
            if field == "priority_basis":
                assert "test_unresolved_result" in alternate["priority_bases"]
                assert "test_unresolved_result" not in selected["priority_bases"]
                observe[field] = "test_unresolved_result"
            else:
                assert "already_repeated" in selected["alternative_bases"]
                assert "already_repeated" not in alternate["alternative_bases"]
                observe[field] = "already_repeated"
        return reply

    result = _judge(respond, case=case)
    assert result["status"] == "unavailable" and result["reason_code"] == "model_response_invalid"
    assert result["audit"]["model_calls"] == 1 and "next_step" not in result


@pytest.mark.parametrize(("selection", "schema"), [(True, False), (False, True), (False, False)])
@pytest.mark.parametrize("wrong_role", [None, "priority", "alternative"])
def test_pretraining_schema_and_service_bind_each_basis_to_its_exact_option(wrong_role, selection, schema):
    case = _case(kind="pretraining", values=((10, 10, 9, 8), (10, 8, 10, 10)))
    case["points"][5]["exercise_position"] += 1

    def respond(_, __, request, ___):
        reply = controlled_selection_response(request, direction="declining", action="A1")
        observe = reply["observe"]
        wire = json.loads(request["messages"][1]["content"])["case"]
        options = wire["observation_options"]
        # A recent return to the earlier result offers both an order comparison and
        # a same-position stability comparison for the exact same competing action.
        stable_ref = next(ref for ref, option in options.items()
                          if option["action_ref"] == "A2" and option["reason"]["code"] == "matched_stability")
        observe.update(alternative=stable_ref, alternative_basis="already_repeated")
        primary = options[observe["choice"]]
        alternate = options[stable_ref]
        assert primary["action_ref"] == "A1" and primary["reason"]["code"] == "matched_difference"
        response_format = request["response_format"]
        output_schema = response_format["json_schema"]["schema"] if response_format["type"] == "json_schema" else None
        if output_schema is not None:
            validate(reply, output_schema)

        if wrong_role is not None:
            option = primary if wrong_role == "priority" else alternate
            basis = "collect_missing_condition" if wrong_role == "priority" else "still_open"
            bases_field = f"{wrong_role}_bases"
            assert basis not in option[bases_field]
            assert any(row["action_ref"] == option["action_ref"] and basis in row[bases_field]
                       for row in options.values())
            observe[f"{wrong_role}_basis"] = basis
            if output_schema is not None:
                with pytest.raises(ValidationError):
                    validate(reply, output_schema)
        return reply

    result = _judge(respond, case=case, selection=selection, schema=schema)
    assert result["audit"]["model_calls"] == 1
    if wrong_role is None:
        assert result["status"] == "completed"
        assert result["next_step"]["action_ref"] == "A1"
        assert result["next_step"]["alternative_basis"] == "already_repeated"
    else:
        assert result["status"] == "unavailable" and result["reason_code"] == "model_response_invalid"
        assert "next_step" not in result


@pytest.mark.parametrize("with_basis", [False, True])
def test_pretraining_binds_a_null_alternative_basis_to_no_competing_action(with_basis):
    case = _case(kind="pretraining", values=((10, 10, 10), (10, 9, 8)))
    case["plan"][1]["applicability"] = "observed_action_only"

    def respond(_, __, request, ___):
        reply = controlled_selection_response(request, direction="stable")
        observe = reply["observe"]
        assert observe["alternative"] is None and observe["alternative_basis"] is None
        if with_basis:
            observe["alternative_basis"] = "already_repeated"
        return reply

    result = _judge(respond, case=case)
    if with_basis:
        assert result["reason_code"] == "model_response_invalid" and "next_step" not in result
    else:
        assert result["status"] == "completed" and result["next_step"]["action_ref"] == "A1"
