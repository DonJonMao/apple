"""The v3 evidence driver must preserve controls and bounded attempt ledgers."""
import json

import pytest

from tools.monthly_report_v3_acceptance import (
    _normalized_payload,
    additional_formal_authorization,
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


def _extra_authorization(tmp_path, **changes):
    value = {"version": "monthly-v3-additional-formal-budget-1",
             "authorization_source": "explicit_user_instruction", "authorized_batch": 3,
             "additional_report_requests": 18, "maximum_additional_repairs_per_report": 1,
             "report_model_seconds": 120, "user_instruction": "Synthetic test instruction for one extra batch"}
    path = tmp_path / "synthetic-authorization.json"
    path.write_text(json.dumps({**value, **changes}))
    return additional_formal_authorization(path)


def test_explicit_extra_budget_preserves_original_cap_and_complete_denominator(tmp_path):
    path = tmp_path / "budget.json"
    formal = [("M" + str(n).zfill(2), repeat) for n in range(1, 10) for repeat in (1, 2)]
    authorization = _extra_authorization(tmp_path)
    with pytest.raises(ValueError, match="follows two complete"):
        reserve_requests(path, "formal", formal, 3, additional_authorization=authorization)
    for batch in (1, 2):
        reserve_requests(path, "formal", formal, batch)
    with pytest.raises(ValueError, match="batches 1 and 2"):
        reserve_requests(path, "formal", formal, 3)
    before = path.read_bytes()
    with pytest.raises(ValueError, match="exactly 18"):
        reserve_requests(path, "formal", formal[:-1], 3, additional_authorization=authorization)
    with pytest.raises(ValueError, match="complete original matrix"):
        reserve_requests(path, "formal", [formal[0]] * 18, 3, additional_authorization=authorization)
    assert path.read_bytes() == before
    reserve_requests(path, "formal", formal, 3, additional_authorization=authorization)
    saved = json.loads(path.read_text())
    assert len(saved["reservations"]) == 54
    assert saved["additional_formal_authorization"] == authorization
    with pytest.raises(ValueError, match="already been reserved"):
        reserve_requests(path, "formal", formal, 3, additional_authorization=authorization)
    with pytest.raises(ValueError, match="only to the complete third"):
        reserve_requests(path, "formal", formal, 4, additional_authorization=authorization)


@pytest.mark.parametrize("changes", [
    {"user_instruction": ""}, {"additional_report_requests": 36}, {"authorized_batch": 4},
    {"maximum_additional_repairs_per_report": 2}, {"report_model_seconds": 180},
    {"maximum_additional_repairs_per_report": True},
    {"authorization_source": "inferred_from_goal"},
])
def test_extra_budget_rejects_missing_instruction_or_expanded_scope(tmp_path, changes):
    with pytest.raises(ValueError, match="explicit instruction"):
        _extra_authorization(tmp_path, **changes)


@pytest.mark.parametrize("ui_failure", [False, True])
def test_full_formal_matrix_routes_ui_once_without_fallback_or_extra_reservations(tmp_path, monkeypatch, ui_failure):
    import sys

    from healthzip.ai.client import AIConfig
    from tools import monthly_report_v3_acceptance as runner
    from tools import monthly_report_v3_real_browser as ui

    path = tmp_path / "budget.json"
    reserve_requests(path, "diagnostic", [("M01", n) for n in range(12)], 0)
    output = tmp_path / "formal"
    entries = [(case, repeat) for case in runner.CASES for repeat in (1, 2)]
    visited = []
    config = AIConfig("http://127.0.0.1:9/v1", "controlled-no-network", "synthetic-test-key")

    def generate(folder, case, repeat, settings, sources):
        assert settings is config
        folder.mkdir()
        visited.append((case, repeat, "service"))
        return {"case": case, "repeat": repeat, "calls": [], "actual_call_count": 0}

    def generate_ui(folder, settings, sources, ledger, batch, *, width):
        assert settings is config and ledger == path and batch == 1
        before = path.read_bytes()
        reservation = ui.formal_ui_reservation(folder, ledger, batch)
        assert reservation["reservation_count"] == 18 and reservation["new_diagnostic_reservations"] == 0
        assert path.read_bytes() == before
        visited.append(("M01", 1, "ui"))
        if ui_failure:
            raise RuntimeError("controlled UI failure; do not retry")
        folder.mkdir()
        return {"case": "M01", "repeat": 1, "calls": [], "actual_call_count": 0}

    monkeypatch.setattr(runner, "configured_loopback", lambda **kwargs: config)
    monkeypatch.setattr(runner, "generate_case", generate)
    monkeypatch.setattr(ui, "generate_formal_ui_case", generate_ui)
    monkeypatch.setattr(sys, "argv", ["runner", "--output", str(output), "--mode", "formal",
                                     "--ledger", str(path), "--first-formal-ui"])
    runner.main()
    assert [(case, repeat) for case, repeat, _ in visited] == entries
    assert visited[0] == ("M01", 1, "ui")
    assert all(route == "service" for _, _, route in visited[1:])
    reservations = json.loads(path.read_text())["reservations"]
    assert len(reservations) == 30 and sum(row["mode"] == "diagnostic" for row in reservations) == 12
    manifest = json.loads((output / "manifest.json").read_text())
    assert len(manifest["results"]) == 18 and manifest["source_tree_unchanged_during_run"]
    assert not manifest["acceptance_complete"]
    if ui_failure:
        assert manifest["results"][0]["error_type"] == "RuntimeError"
        assert (output / "M01-1/generation-error.json").is_file()


def test_first_ui_option_rejects_nonformal_execution_before_reservation(tmp_path, monkeypatch):
    import sys

    from tools import monthly_report_v3_acceptance as runner

    path = tmp_path / "budget.json"
    monkeypatch.setattr(sys, "argv", ["runner", "--output", str(tmp_path / "run"),
                                     "--ledger", str(path), "--first-formal-ui"])
    with pytest.raises(ValueError, match="only to a complete formal batch"):
        runner.main()
    assert not path.exists()
