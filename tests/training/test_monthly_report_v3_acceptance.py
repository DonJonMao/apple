"""The v3 evidence driver must preserve controls and bounded attempt ledgers."""
import json
from hashlib import sha256
from pathlib import Path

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


def _staged_setup(tmp_path, monkeypatch, *, scope="probe_then_formal4"):
    from healthzip.ai.client import AIConfig
    from tools import monthly_report_v3_acceptance as runner
    from tools import monthly_report_v3_real_browser as ui

    # Freeze a controlled source identity, independent of concurrent development.
    monkeypatch.setattr(runner, "source_tree_digest", lambda: "synthetic-source-digest")
    monkeypatch.setattr(ui, "source_tree_digest", runner.source_tree_digest)
    ledger = tmp_path / "ledger.json"
    entries = [(case, repeat) for case in runner.CASES for repeat in (1, 2)]
    reserve_requests(ledger, "diagnostic", [("M01", n) for n in range(12)], 0)
    reserve_requests(ledger, "formal", entries, 1)
    reserve_requests(ledger, "formal", entries, 2)
    reserve_requests(ledger, "formal", entries, 3, additional_authorization=_extra_authorization(tmp_path))
    config = AIConfig("http://127.0.0.1:9/v1", "controlled-no-network", "synthetic-never-send",
                      muscle_judgment_selection=True)
    authorization_path = tmp_path / "synthetic-staged-instruction.json"
    authorization_path.write_text(json.dumps({"version": "monthly-v3-probe-formal4-budget-2",
        "authorization_source": "explicit_user_instruction", "scope": scope, "probe_case": "M01",
        "response_format": "selection", "prompt_version": runner.PROMPT_VERSION,
        "ai_contract_sha256": runner.ai_contract_digest(), "report_model_seconds": 120,
        "maximum_additional_repairs_per_report": 1,
        "additional_report_requests": 1 if scope == "probe_only" else 19,
        "maximum_additional_calls": 2 if scope == "probe_only" else 38,
        "user_instruction": "Synthetic unit-test instruction only; never permits real network use."}))
    authorization = runner.staged_model_authorization(authorization_path)
    return ledger, entries, config, authorization_path, authorization, runner.execution_identity(config)


def _reserve_probe(tmp_path, monkeypatch, *, scope="probe_then_formal4"):
    from tools import monthly_report_v3_acceptance as runner

    setup = _staged_setup(tmp_path, monkeypatch, scope=scope)
    ledger, _, _, _, authorization, execution = setup
    output = tmp_path / "probe"
    reservation = runner.reserve_requests(ledger, "compatibility_probe", [("M01", 1)], 0,
        staged_authorization=authorization, execution=execution, probe_output=output)
    return (*setup, output, reservation)


def _complete_probe(output, reservation, execution, review_path):
    from healthzip.ai.muscle_selection_input import selection_prompt, selection_schema
    from tests.muscle_judgment_fixture import CHEST
    from tools import monthly_report_v3_acceptance as runner

    fixtures = Path("tests/fixtures/monthly_v3/selection_schema_contract")
    original = next(row for row in json.loads((fixtures / "manifest.json").read_text())["attempts"]
                    if row["publication_valid"])
    packet = json.loads((fixtures / original["packet"]).read_text())
    raw = (fixtures / original["response"]).read_text()
    request = {"model": execution["model"]["model"], "response_format": selection_schema(packet), "messages": [
        {"role": "system", "content": selection_prompt(packet["case"])},
        {"role": "user", "content": json.dumps(packet, ensure_ascii=False)}]}
    entry = output / "M01-1"
    entry.mkdir(parents=True)
    runner.write_json(entry / "request-1.json", request)
    (entry / "response-1.txt").write_text(raw)
    call = {"real_outbound": True, "timeout_seconds": 119, "response_sha256": sha256(raw.encode()).hexdigest(),
            "wire_sha256": sha256((entry / "request-1.json").read_bytes()).hexdigest()}
    runner.write_json(entry / "attempt-1.json", call)
    judgment = {"status": "completed", "target_id": CHEST, "audit": {"model": execution["model"],
        "model_calls": 1, "report_repairs_used": 0, "report_budget_seconds": 120,
        "attempts": [{"response_raw": raw, "publication_valid": True}]}}
    report = {"report_id": "synthetic-probe-report", "muscle_judgments": [judgment], "markdown": "合成测试报告\n"}
    receipt = {"case": "M01", "repeat": 1, "finished_at": "synthetic-finished", "report_id": report["report_id"],
        "actual_call_count": 1, "calls": [call], "model_released": True, "judgment_status": "completed"}
    for name, value in (("receipt.json", receipt), ("judgment.json", judgment), ("report.json", report),
                        ("fixture.json", {"case": "M01", "version": runner.VERSION})):
        runner.write_json(entry / name, value)
    (entry / "month.md").write_text(report["markdown"])
    runner.write_json(output / "manifest.json", {"mode": "compatibility_probe", "finished_at": "synthetic-finished",
        "execution_identity": execution, "staged_budget": reservation,
        "source_tree_unchanged_during_run": True, "execution_identity_unchanged_during_run": True,
        "matrix": [{"case": "M01", "repeat": 1}], "results": [receipt]})
    runner.freeze_probe_evidence(output.parent / "ledger.json", output, execution)
    runner.write_json(review_path, {"version": "monthly-v3-probe-semantic-review-1",
        "review_identity": "independent_assistant_semantic_review_not_human_or_professional_training_review",
        "reviewer_task": "synthetic-independent-reviewer", "findings": ["Controlled gate fixture; no model was called."],
        "reviewed_report_id": report["report_id"], "source_tree_sha256": execution["source_tree_sha256"],
        "evidence_sha256": runner.probe_evidence_sha256(output), "final_structure": "pass",
        "original_references": "pass", "publication_guard": "pass", "complete_semantics": "pass"})


def test_unknown_mode_and_unauthorized_staged_entries_do_not_touch_ledger(tmp_path):
    ledger = tmp_path / "absent.json"
    for mode, batch in (("unbounded", 0), ("compatibility_probe", 0), ("formal", 4)):
        with pytest.raises(ValueError):
            reserve_requests(ledger, mode, [("M01", 1)], batch)
        assert not ledger.exists()


def test_probe_keeps_original_caps_and_visible_thirteen_diagnostic_class_reservations(tmp_path, monkeypatch):
    from tools import monthly_report_v3_acceptance as runner

    ledger, _, _, _, authorization, execution, output, reservation = _reserve_probe(tmp_path, monkeypatch)
    saved = json.loads(ledger.read_text())
    assert len(saved["reservations"]) == 67
    assert saved["additional_formal_authorization"]["authorized_batch"] == 3
    assert reservation["reserved_counts"] == {"original_diagnostic": 12, "additional_compatibility_probe": 1,
                                               "diagnostic_class_total": 13, "formal": 54}
    before = ledger.read_bytes()
    with pytest.raises(ValueError, match="12 diagnostic"):
        reserve_requests(ledger, "diagnostic", [("M01", 13)], 0)
    with pytest.raises(ValueError, match="already been reserved"):
        runner.reserve_requests(ledger, "compatibility_probe", [("M01", 1)], 0,
            staged_authorization=authorization, execution=execution, probe_output=output)
    assert ledger.read_bytes() == before and not output.exists()


def test_concurrent_probe_reservation_consumes_exactly_one_slot(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    from tools import monthly_report_v3_acceptance as runner

    ledger, _, _, _, authorization, execution = _staged_setup(tmp_path, monkeypatch)

    def reserve(number):
        try:
            runner.reserve_requests(ledger, "compatibility_probe", [("M01", 1)], 0,
                staged_authorization=authorization, execution=execution, probe_output=tmp_path / f"probe-{number}")
            return "reserved"
        except ValueError:
            return "rejected"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(reserve, (1, 2))) == ["rejected", "reserved"]
    assert sum(row["mode"] == "compatibility_probe" for row in json.loads(ledger.read_text())["reservations"]) == 1


@pytest.mark.parametrize("damage", ["unfinished", "failed", "unreviewed", "semantic_fail", "references_fail",
                                    "tampered_response", "tampered_source", "tampered_driver", "config_changed",
                                    "only_probe", "partial_matrix", "duplicate_matrix"])
def test_formal4_gate_refuses_incomplete_or_changed_evidence_without_consuming_slots(tmp_path, monkeypatch, damage):
    from copy import deepcopy

    from tools import monthly_report_v3_acceptance as runner

    ledger, entries, _, _, authorization, execution, output, reservation = _reserve_probe(
        tmp_path, monkeypatch, scope="probe_only" if damage == "only_probe" else "probe_then_formal4")
    review_path = tmp_path / "independent-review.json"
    _complete_probe(output, reservation, execution, review_path)
    if damage in {"unfinished", "failed"}:
        path = output / "M01-1/receipt.json"
        value = json.loads(path.read_text())
        value["finished_at"] = None if damage == "unfinished" else value["finished_at"]
        value["model_released"] = damage != "failed"
        runner.write_json(path, value)
    elif damage == "unreviewed":
        review_path.unlink()
    elif damage in {"semantic_fail", "references_fail"}:
        value = json.loads(review_path.read_text())
        value["complete_semantics" if damage == "semantic_fail" else "original_references"] = "fail"
        runner.write_json(review_path, value)
    elif damage == "tampered_response":
        (output / "M01-1/response-1.txt").write_text('{}')
    elif damage in {"tampered_source", "tampered_driver", "config_changed"}:
        execution = deepcopy(execution)
        if damage == "tampered_source":
            monkeypatch.setattr(runner, "source_tree_digest", lambda: "changed-source")
        elif damage == "tampered_driver":
            execution["driver_fixture_sha256"][next(iter(execution["driver_fixture_sha256"]))] = "changed"
        else:
            execution["model"]["model"] = "another-model"
    elif damage == "partial_matrix":
        entries = entries[:-1]
    elif damage == "duplicate_matrix":
        entries = [entries[0]] * 18
    before = ledger.read_bytes()
    with pytest.raises((ValueError, FileNotFoundError)):
        runner.reserve_requests(ledger, "formal", entries, 4, staged_authorization=authorization,
                                execution=execution, probe_review=review_path)
    assert ledger.read_bytes() == before


def test_reviewed_probe_reserves_full_formal4_once_without_overwriting_third_authorization(tmp_path, monkeypatch):
    from tools import monthly_report_v3_acceptance as runner

    ledger, entries, _, _, authorization, execution, output, reservation = _reserve_probe(tmp_path, monkeypatch)
    review_path = tmp_path / "review.json"
    _complete_probe(output, reservation, execution, review_path)
    previous_third = json.loads(ledger.read_text())["additional_formal_authorization"]
    fourth = runner.reserve_requests(ledger, "formal", entries, 4, staged_authorization=authorization,
                                     execution=execution, probe_review=review_path)
    saved = json.loads(ledger.read_text())
    assert len(saved["reservations"]) == 85 and saved["additional_formal_authorization"] == previous_third
    assert fourth["reserved_counts"]["formal"] == 72 and fourth["reserved_counts"]["diagnostic_class_total"] == 13
    before = ledger.read_bytes()
    with pytest.raises(ValueError, match="already been reserved"):
        runner.reserve_requests(ledger, "formal", entries, 4, staged_authorization=authorization,
                                execution=execution, probe_review=review_path)
    with pytest.raises(ValueError, match="only to one probe"):
        runner.reserve_requests(ledger, "formal", entries, 5, staged_authorization=authorization,
                                execution=execution, probe_review=review_path)
    assert ledger.read_bytes() == before


@pytest.mark.parametrize("mode,extra", [("compatibility_probe", []), ("formal", ["--batch", "4", "--first-formal-ui"])])
def test_staged_cli_without_user_instruction_refuses_before_config_or_network(tmp_path, monkeypatch, mode, extra):
    import sys

    from tools import monthly_report_v3_acceptance as runner

    monkeypatch.setattr(runner, "configured_loopback", lambda **_: pytest.fail("No configured service may be accessed"))
    monkeypatch.setattr(sys, "argv", ["runner", "--output", str(tmp_path / "output"), "--ledger", str(tmp_path / "ledger"),
                                     "--mode", mode, *extra])
    with pytest.raises(ValueError, match="actual new user instruction"):
        runner.main()
    assert not (tmp_path / "ledger").exists() and not (tmp_path / "output").exists()


@pytest.mark.parametrize("changes", [
    {"scope": "unlimited"}, {"additional_report_requests": 20}, {"maximum_additional_calls": 39},
    {"maximum_additional_repairs_per_report": True}, {"report_model_seconds": 121},
    {"response_format": "json"}, {"probe_case": "M02"}, {"user_instruction": ""},
    {"authorization_source": "inferred_from_goal"}, {"prompt_version": "muscle-training-judgment-prompt-2.7.1"},
])
def test_staged_receipt_rejects_inferred_or_expanded_authorization(tmp_path, monkeypatch, changes):
    from tools import monthly_report_v3_acceptance as runner

    ledger, _, _, path, _, _ = _staged_setup(tmp_path, monkeypatch)
    before = ledger.read_bytes()
    runner.write_json(path, {**json.loads(path.read_text()), **changes})
    with pytest.raises(ValueError, match="explicit bounded"):
        runner.staged_model_authorization(path)
    assert ledger.read_bytes() == before


def test_probe_only_cli_reserves_one_and_never_starts_a_formal_batch(tmp_path, monkeypatch):
    import sys

    from tools import monthly_report_v3_acceptance as runner

    ledger, _, config, path, _, _ = _staged_setup(tmp_path, monkeypatch, scope="probe_only")
    output = tmp_path / "probe"
    visited = []

    def generate(folder, case, repeat, settings, sources):
        assert settings is config
        visited.append((case, repeat))
        folder.mkdir()
        return {"case": case, "repeat": repeat, "calls": [], "actual_call_count": 0}

    monkeypatch.setattr(runner, "configured_loopback", lambda **_: config)
    monkeypatch.setattr(runner, "generate_case", generate)
    monkeypatch.setattr(runner, "_send", lambda *_: pytest.fail("Real requests are forbidden in this test"))
    monkeypatch.setattr(sys, "argv", ["runner", "--output", str(output), "--ledger", str(ledger),
        "--mode", "compatibility_probe", "--staged-model-authorization", str(path)])
    runner.main()
    assert visited == [("M01", 1)]
    value = json.loads(ledger.read_text())
    assert len(value["reservations"]) == 67 and "conditional_formal4" not in value
    manifest = json.loads((output / "manifest.json").read_text())
    assert manifest["staged_budget"]["reserved_counts"]["diagnostic_class_total"] == 13
    assert manifest["staged_budget"]["reserved_counts"]["formal"] == 54
    assert manifest["execution_identity_unchanged_during_run"] and not manifest["acceptance_complete"]
    assert value["compatibility_probe_evidence"]["evidence_sha256"] == runner.probe_evidence_sha256(output)


def test_probe_freeze_blocks_rewritten_originals_even_if_review_hashes_are_updated(tmp_path, monkeypatch):
    from tools import monthly_report_v3_acceptance as runner

    ledger, entries, _, _, authorization, execution, output, reservation = _reserve_probe(tmp_path, monkeypatch)
    review = tmp_path / "review.json"
    _complete_probe(output, reservation, execution, review)
    path = output / "M01-1/fixture.json"
    runner.write_json(path, {**json.loads(path.read_text()), "rewritten_after_finish": True})
    value = json.loads(review.read_text())
    value["evidence_sha256"] = runner.probe_evidence_sha256(output)
    runner.write_json(review, value)
    before = ledger.read_bytes()
    with pytest.raises(ValueError, match="terminated ledger freeze"):
        runner.reserve_requests(ledger, "formal", entries, 4, staged_authorization=authorization,
                                execution=execution, probe_review=review)
    with pytest.raises(ValueError, match="cannot be replaced"):
        runner.freeze_probe_evidence(ledger, output, execution)
    assert ledger.read_bytes() == before


def test_public_source_content_is_part_of_the_frozen_probe_configuration(tmp_path, monkeypatch):
    from tools import monthly_report_v3_acceptance as runner

    ledger, entries, config, _, authorization, _ = _staged_setup(tmp_path, monkeypatch)
    sources = tmp_path / "public-sources"
    sources.mkdir()
    (sources / "synthetic-public-passage.txt").write_text("Synthetic public source, version one.")
    execution = runner.execution_identity(config, sources)
    output = tmp_path / "probe"
    reservation = runner.reserve_requests(ledger, "compatibility_probe", [("M01", 1)], 0,
        staged_authorization=authorization, execution=execution, probe_output=output)
    review = tmp_path / "review.json"
    _complete_probe(output, reservation, execution, review)
    (sources / "synthetic-public-passage.txt").write_text("Changed public source.")
    before = ledger.read_bytes()
    with pytest.raises(ValueError, match="current AI contract"):
        runner.reserve_requests(ledger, "formal", entries, 4, staged_authorization=authorization,
                                execution=execution, probe_review=review)
    assert ledger.read_bytes() == before
