"""The v3 evidence driver must preserve controls and bounded attempt ledgers."""
import json

import pytest

from tools.monthly_report_v3_acceptance import (
    _normalized_payload,
    reorder_payload,
    reserve_requests,
    response_structure,
)


def test_reordered_control_preserves_actual_timeline_and_semantics():
    packet = {"case": {"tracks": {"G1": {"timeline": [["P1", -20], ["P2", -5]]},
                                  "G2": {"timeline": [["P3", -15], ["P4", -1]]}},
                       "records": {"P1": {"value": 8}, "P2": {"value": 10}},
                       "actions": {"A1": {}, "A2": {}}, "plan": ["A1", "A2"]},
              "sources": {"S1": {"text": "method one"}, "S2": {"text": "method two"}}}
    wire = {"messages": [{"role": "system", "content": "fixture instruction"},
                         {"role": "user", "content": json.dumps(packet)}]}
    changed = reorder_payload(wire)
    assert _normalized_payload(changed) == _normalized_payload(wire)
    decoded = json.loads(changed["messages"][1]["content"])
    assert list(decoded["case"]["tracks"]) == ["G2", "G1"]
    assert decoded["case"]["tracks"]["G1"]["timeline"] == [["P1", -20], ["P2", -5]]
    assert decoded["case"]["plan"] == ["A1", "A2"]


def test_budget_rejects_silent_diagnostic_retries_and_reused_batches(tmp_path):
    path = tmp_path / "budget.json"
    reserve_requests(path, "diagnostic", [("M01", n) for n in range(12)], 1)
    with pytest.raises(ValueError, match="12 diagnostic"):
        reserve_requests(path, "diagnostic", [("M01", 13)], 1)
    formal = [("M" + str(n).zfill(2), repeat) for n in range(1, 10) for repeat in (1, 2)]
    reserve_requests(path, "formal", formal, 1)
    with pytest.raises(ValueError, match="already been reserved"):
        reserve_requests(path, "formal", formal, 1)
    reserve_requests(path, "formal", formal, 2)
    with pytest.raises(ValueError, match="batches 1 and 2"):
        reserve_requests(path, "formal", formal, 3)
    saved = json.loads(path.read_text())
    assert len(saved["reservations"]) == 48


def test_structure_receipt_does_not_count_json_object_as_schema_success():
    payload = {"response_format": {"type": "json_schema", "json_schema": {"schema": {
        "type": "object", "required": ["decision"], "properties": {"decision": {"enum": ["observe"]}},
        "additionalProperties": False}}}}
    assert response_structure(payload, '{"decision":"observe"}')["schema_valid"] is True
    assert response_structure(payload, '{}')["schema_valid"] is False
    assert response_structure(payload, '{"decision":"prescribe"}')["schema_valid"] is False
    assert response_structure(payload, '[]')["json_object"] is False
