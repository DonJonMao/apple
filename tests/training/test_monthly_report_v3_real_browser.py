"""Offline checks for the one-request UI driver and its transport recorder."""
import json
import sqlite3
from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest

from healthzip.ai import muscle_judgment
from healthzip.ai.client import AIConfig
from healthzip.ai.consent import NetworkConsent
from tests.muscle_judgment_browser_trace import install
from tests.muscle_judgment_model_fixture import controlled_response
from tests.unit.test_muscle_judgment_model import _case, _source
from tools.monthly_report_v3_real_browser import (
    formal_ui_reservation,
    generate_formal_ui_case,
    instrument_wrapper_source,
    normalize_ui_artifacts,
    real_wrapper,
    recover_frozen_reports,
)


def test_browser_trace_preserves_completion_metadata_and_records_one_bounded_repair(tmp_path, monkeypatch):
    calls = []

    def controlled_send(_, __, payload, ___):
        calls.append(payload)
        content = "{invalid-json" if len(calls) == 1 else controlled_response(payload, direction="indeterminate")
        return muscle_judgment._Completion(content, "stop", {"completion_tokens":123})

    monkeypatch.setattr(muscle_judgment, "_send", controlled_send)
    trace = tmp_path / "synthetic.jsonl"
    install(trace, paired=True)
    client = muscle_judgment.MuscleJudgmentClient(AIConfig(
        "http://127.0.0.1:9", "controlled", "do-not-write-this-key", muscle_judgment_selection=True))
    result = client.judge(_case(), [_source("specificity"), _source("order")],
        allow_network=NetworkConsent(True).grant(), budget=muscle_judgment.JudgmentBudget(5))
    assert result["status"] == "completed" and len(calls) == 2
    entries = [json.loads(line) for line in trace.read_text().splitlines()]
    assert [row["kind"] for row in entries] == ["first", "repair"]
    assert all(row["finish_reason"] == "stop" and row["usage"] == {"completion_tokens":123} for row in entries)
    assert entries[0]["response_text"] == "{invalid-json"
    assert json.loads(entries[1]["response_text"])["body_explanation"] == "H1"
    assert all(row["started_at"] and row["finished_at"] for row in entries)
    assert "do-not-write-this-key" not in trace.read_text()


def test_isolated_wrapper_sets_only_request_clock_and_synthetic_consent(tmp_path):
    trace = tmp_path / "trace.jsonl"
    original = "import runpy\nimport streamlit as st\nrequest_cutoff='2026-12-01T00:00:00+08:00'\nrunpy.run_path('app.py')\n"
    source = instrument_wrapper_source(original, trace)
    compile(source, "synthetic-clock-app.py", "exec")
    assert "health_explanation_network_consent" in source and "setdefault" in source
    assert "paired=True" in source and "2026-12-01T00:00:00+08:00" in source
    assert "capture_payload=True" in source
    assert "healthzip.workflows.period_report" not in source
    assert "HEALTHZIP_AI_API_KEY" not in source and "Bearer" not in source


def test_actual_generated_real_wrapper_reaches_transport_and_readonly_wrapper_blocks_it(tmp_path, monkeypatch):
    """Execute the wrappers: string checks missed a deny guard before tracing."""
    import importlib
    import runpy
    import sys

    import pytest

    from tools.monthly_report_v3_browser import wrapper

    calls = []
    model = SimpleNamespace(_send=lambda *args: calls.append(args))
    streamlit = SimpleNamespace(session_state={}, markdown=lambda *args, **kwargs: None)
    monkeypatch.setitem(sys.modules, "streamlit", streamlit)
    original_import = importlib.import_module

    def fake_import(name, *args):
        if name == "healthzip.ai.muscle_judgment":
            return model
        if name.startswith("healthzip.analytics.workspace"):
            return SimpleNamespace()
        return original_import(name, *args)

    def fake_run(path, **kwargs):
        if str(path).endswith("muscle_judgment_browser_trace.py"):
            return {"install": lambda *args, **kwargs: None}
        model._send("controlled_transport_no_network")

    monkeypatch.setattr(importlib, "import_module", fake_import)
    monkeypatch.setattr(runpy, "run_path", fake_run)
    actual = real_wrapper(tmp_path, tmp_path / "trace.jsonl")
    exec(compile(actual.read_text(), str(actual), "exec"), {})
    assert calls == [("controlled_transport_no_network",)]
    assert streamlit.session_state["health_explanation_network_consent"] is True
    readonly = wrapper(tmp_path, cutoff="2026-12-01T00:00:00+08:00")
    with pytest.raises(RuntimeError, match="frozen_report_read_attempted_model_request"):
        exec(compile(readonly.read_text(), str(readonly), "exec"), {})
    assert len(calls) == 1 and model._monthly_v3_read_calls == 1


def test_browser_schema_rejection_keeps_exact_payload_and_bounded_redacted_error(tmp_path, monkeypatch):
    secret = "do-not-write-this-key"
    raw_error = ('{"error":"schema unsupported; ' + secret + '"}').encode()
    sent_payloads = []

    def rejected(endpoint, _, payload, __):
        schema = payload["response_format"]["json_schema"]["schema"]
        assert schema["anyOf"] and schema["$defs"] and "allOf" not in schema
        sent_payloads.append(json.loads(json.dumps(payload, ensure_ascii=False)))
        raise HTTPError(endpoint, 400, "Invalid schema", None, BytesIO(raw_error))

    monkeypatch.setattr(muscle_judgment, "_send", rejected)
    trace = tmp_path / "failure.jsonl"
    install(trace, paired=True, capture_payload=True)
    client = muscle_judgment.MuscleJudgmentClient(AIConfig(
        "http://127.0.0.1:9", "controlled", secret, muscle_judgment_selection=True))
    budget = muscle_judgment.JudgmentBudget(5)
    result = client.judge(_case(), [_source("specificity"), _source("order")],
        allow_network=NetworkConsent(True).grant(), budget=budget)
    assert result["status"] == "unavailable" and result["audit"]["model_calls"] == 1
    assert budget.repairs_used == 0
    entry, = [json.loads(line) for line in trace.read_text().splitlines()]
    assert entry["error_type"] == "HTTPError" and entry["http_status"] == 400
    assert entry["http_error_body"] == '{"error":"schema unsupported; [REDACTED]"}'
    assert entry["http_error_body_sha256"] == sha256(raw_error).hexdigest()
    assert len(sent_payloads) == 1 and entry["request_payload"] == sent_payloads[0]
    wire = json.dumps(sent_payloads[0], ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    assert entry["wire_sha256"] == sha256(wire).hexdigest()
    assert secret not in trace.read_text() and "Authorization" not in entry["request_payload"]


def test_ui_failure_recovery_uses_read_only_sqlite_and_keeps_both_frozen_versions(tmp_path, monkeypatch):
    database = tmp_path / "synthetic.db"
    fact = {"report_id": "facts", "period": "month", "muscle_judgments": []}
    unavailable = {"report_id": "model", "period": "month", "preceding_fact_report_id": "facts",
                   "muscle_judgments": [{"target_id": "synthetic", "status": "unavailable",
                      "reason_code": "model_unreachable", "audit": {"model_calls": 1, "attempts": [{"error": "model_unreachable"}]}}]}
    with sqlite3.connect(database) as conn:
        conn.execute("CREATE TABLE joint_period_report(report_id,user_id,created_at,payload_json,markdown)")
        conn.executemany("INSERT INTO joint_period_report VALUES(?,?,?,?,?)", [
            ("facts", "local", "2026-12-01T00:00:00Z", json.dumps(fact), "冻结事实\n"),
            ("model", "local", "2026-12-01T00:00:01Z", json.dumps(unavailable), "解释未完成\n")])
    before = database.read_bytes()

    def forbidden(*_, **__):
        raise AssertionError("Recovery must not initialize or modify the product database")

    monkeypatch.setattr("tools.monthly_report_v3_real_browser.Repository", forbidden)
    recovered = recover_frozen_reports(database, tmp_path)
    assert database.read_bytes() == before and len(recovered) == 2
    assert [entry["preceding_fact_report_id"] for entry in recovered] == [None, "facts"]
    assert (tmp_path / recovered[0]["markdown"]).read_bytes() == "冻结事实\n".encode()
    assert recovered[0]["sha256"] == sha256("冻结事实\n".encode()).hexdigest()
    assert recovered[1]["judgments"] == [{"status": "unavailable", "reason_code": "model_unreachable", "model_calls": 1}]
    manifest = json.loads((tmp_path / "recovered-frozen-reports.json").read_text())
    assert manifest["read_only_recovery"] and not manifest["ui_success_proven"] and not manifest["acceptance_complete"]
    assert json.loads((tmp_path / "recovered-model-judgments.json").read_text()) == unavailable["muscle_judgments"]
    (tmp_path / "synthetic-transport.jsonl").touch()
    receipt = normalize_ui_artifacts(tmp_path, database, tmp_path / "absent-knowledge", {
        "repeat": 1, "mode": "formal", "recovered_frozen_reports": recovered,
        "error_type": "TimeoutError", "fact_first_and_frozen_reads_pass": False}, real_outbound=False)
    assert receipt["canonical_report_recovered_read_only"] and not receipt["model_released"]
    assert not receipt["reopen_identical_and_zero_model_calls"] and not receipt["acceptance_complete"]
    assert (tmp_path / "month.md").read_bytes() == "解释未完成\n".encode()
    assert json.loads((tmp_path / "report.json").read_text())["preceding_fact_report_id"] == "facts"
    assert json.loads((tmp_path / "judgment.json").read_text())["status"] == "unavailable"


def _reserved_formal(tmp_path):
    from tools.monthly_report_v3_acceptance import (
        CASES,
        reserve_requests,
        source_tree_digest,
        write_json,
    )

    ledger = tmp_path / "ledger.json"
    entries = [(case, repeat) for case in CASES for repeat in (1, 2)]
    reserve_requests(ledger, "diagnostic", [("M01", n) for n in range(12)], 0)
    reserve_requests(ledger, "formal", entries, 1)
    write_json(tmp_path / "manifest.json", {"mode": "formal", "batch": 1, "first_formal_ui": True,
        "results": [], "matrix": [{"case": case, "repeat": repeat} for case, repeat in entries],
        "source_tree_sha256": source_tree_digest()})
    return tmp_path / "M01-1", ledger


def test_formal_ui_consumes_existing_matrix_entry_without_mutating_budget(tmp_path, monkeypatch):
    from tools import monthly_report_v3_real_browser as ui

    folder, ledger = _reserved_formal(tmp_path)
    before = ledger.read_bytes()
    config = AIConfig("http://127.0.0.1:9/v1", "controlled-no-network", "never-send", muscle_judgment_selection=True)
    calls = []

    def controlled_run(args, *, config, formal_reservation):
        calls.append((args, config, formal_reservation))
        args.output.mkdir()
        return {"controlled": True}

    monkeypatch.setattr(ui, "run", controlled_run)
    assert generate_formal_ui_case(folder, config, tmp_path / "sources", ledger, 1) == {"controlled": True}
    assert len(calls) == 1 and calls[0][0].format == "selection" and calls[0][1] is config
    assert calls[0][2]["reservation_count"] == 18 and calls[0][2]["new_diagnostic_reservations"] == 0
    assert ledger.read_bytes() == before
    with pytest.raises(ValueError, match="fresh M01-1"):
        generate_formal_ui_case(folder, config, tmp_path / "sources", ledger, 1)
    assert len(calls) == 1


def test_third_formal_ui_requires_the_original_recorded_additional_authorization(tmp_path):
    from tools.monthly_report_v3_acceptance import CASES, reserve_requests

    folder, ledger = _reserved_formal(tmp_path)
    entries = [(case, repeat) for case in CASES for repeat in (1, 2)]
    reserve_requests(ledger, "formal", entries, 2)
    authorization = {"version": "monthly-v3-additional-formal-budget-1",
        "authorization_source": "explicit_user_instruction", "authorized_batch": 3,
        "additional_report_requests": 18, "maximum_additional_repairs_per_report": 1,
        "report_model_seconds": 120, "user_instruction": "Synthetic controlled authorization fixture only"}
    reserve_requests(ledger, "formal", entries, 3, additional_authorization=authorization)
    manifest_path = tmp_path / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["batch"] = 3
    manifest_path.write_text(json.dumps(manifest))
    before = ledger.read_bytes()
    assert formal_ui_reservation(folder, ledger, 3)["batch"] == 3
    assert ledger.read_bytes() == before
    value = json.loads(before)
    del value["additional_formal_authorization"]
    ledger.write_text(json.dumps(value))
    without = ledger.read_bytes()
    with pytest.raises(ValueError, match="explicit instruction"):
        formal_ui_reservation(folder, ledger, 3)
    assert ledger.read_bytes() == without


@pytest.mark.parametrize("ui_failure", [False, True])
def test_conditional_fourth_batch_consumes_the_first_ui_entry_without_retry(tmp_path, monkeypatch, ui_failure):
    import sys

    from tests.training.test_monthly_report_v3_acceptance import _complete_probe, _reserve_probe
    from tools import monthly_report_v3_acceptance as runner
    from tools import monthly_report_v3_real_browser as ui

    ledger, entries, config, authorization_path, _, execution, probe, reservation = _reserve_probe(tmp_path, monkeypatch)
    review = tmp_path / "review.json"
    _complete_probe(probe, reservation, execution, review)
    output = tmp_path / "formal4"
    visited = []

    def generate(folder, case, repeat, settings, sources):
        assert settings is config
        folder.mkdir()
        visited.append((case, repeat, "service"))
        return {"case": case, "repeat": repeat, "calls": [], "actual_call_count": 0}

    def controlled_ui(args, *, config, formal_reservation):
        assert formal_reservation["batch"] == 4 and formal_reservation["reservation_count"] == 18
        assert formal_reservation["new_diagnostic_reservations"] == 0
        visited.append(("M01", 1, "ui"))
        if ui_failure:
            raise RuntimeError("Controlled failure: the reserved UI entry cannot be retried via service")
        args.output.mkdir()
        return {"case": "M01", "repeat": 1, "calls": [], "actual_call_count": 0}

    monkeypatch.setattr(runner, "configured_loopback", lambda **_: config)
    monkeypatch.setattr(runner, "generate_case", generate)
    monkeypatch.setattr(runner, "_send", lambda *_: pytest.fail("No real model request is permitted"))
    monkeypatch.setattr(ui, "run", controlled_ui)
    monkeypatch.setattr(sys, "argv", ["runner", "--output", str(output), "--mode", "formal", "--batch", "4",
        "--ledger", str(ledger), "--first-formal-ui", "--staged-model-authorization", str(authorization_path),
        "--probe-review", str(review)])
    runner.main()
    assert [(case, repeat) for case, repeat, _ in visited] == entries
    assert visited[0] == ("M01", 1, "ui") and all(route == "service" for _, _, route in visited[1:])
    saved = json.loads(ledger.read_text())
    assert len(saved["reservations"]) == 85
    assert saved["conditional_formal4"]["reserved_counts"]["diagnostic_class_total"] == 13
    manifest = json.loads((output / "manifest.json").read_text())
    assert len(manifest["results"]) == 18 and manifest["execution_identity_unchanged_during_run"]
    assert manifest["staged_budget"]["reserved_counts"]["formal"] == 72
    assert not manifest["acceptance_complete"]
    if ui_failure:
        assert manifest["results"][0]["error_type"] == "RuntimeError"
        assert (output / "M01-1/generation-error.json").is_file()


def test_formal4_ui_rechecks_the_review_sha_after_reservation(tmp_path, monkeypatch):
    from tests.training.test_monthly_report_v3_acceptance import _complete_probe, _reserve_probe
    from tools import monthly_report_v3_acceptance as runner
    from tools import monthly_report_v3_real_browser as ui

    ledger, entries, config, _, authorization, execution, probe, reservation = _reserve_probe(tmp_path, monkeypatch)
    review = tmp_path / "review.json"
    _complete_probe(probe, reservation, execution, review)
    runner.reserve_requests(ledger, "formal", entries, 4, staged_authorization=authorization,
                            execution=execution, probe_review=review)
    output = tmp_path / "formal4"
    output.mkdir()
    runner.write_json(output / "manifest.json", {"mode": "formal", "batch": 4, "first_formal_ui": True,
        "results": [], "matrix": [{"case": case, "repeat": repeat} for case, repeat in entries],
        "source_tree_sha256": execution["source_tree_sha256"]})
    folder = output / "M01-1"
    before = ledger.read_bytes()
    assert ui.formal_ui_reservation(folder, ledger, 4, config=config)["reservation_count"] == 18
    value = json.loads(review.read_text())
    value["findings"].append("A changed review is not the frozen approval evidence.")
    runner.write_json(review, value)
    with pytest.raises(ValueError, match="changed after"):
        ui.formal_ui_reservation(folder, ledger, 4, config=config)
    assert ledger.read_bytes() == before and not folder.exists()


@pytest.mark.parametrize("damage", ["incomplete", "duplicate", "late_entry", "wrong_route", "source_changed"])
def test_formal_ui_refuses_unreserved_or_changed_batch_before_execution(tmp_path, damage):
    folder, ledger = _reserved_formal(tmp_path)
    value = json.loads(ledger.read_text())
    manifest_path = tmp_path / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    if damage == "incomplete":
        value["reservations"].pop()
    elif damage == "duplicate":
        value["reservations"][-1] = value["reservations"][-2]
    elif damage == "late_entry":
        manifest["results"] = [{"case": "M01", "repeat": 1}]
    elif damage == "wrong_route":
        manifest["first_formal_ui"] = False
    else:
        manifest["source_tree_sha256"] = "changed"
    ledger.write_text(json.dumps(value))
    manifest_path.write_text(json.dumps(manifest))
    before = ledger.read_bytes()
    with pytest.raises(ValueError):
        formal_ui_reservation(folder, ledger, 1)
    assert ledger.read_bytes() == before and not folder.exists()


def test_normalized_ui_artifacts_preserve_controlled_trace_and_both_frozen_versions(tmp_path, monkeypatch):
    from tools.monthly_report_v3_acceptance import write_json

    trace = tmp_path / "synthetic-transport.jsonl"
    payloads = []

    def controlled_send(_, __, payload, ___):
        payloads.append(payload)
        text = "{invalid" if len(payloads) == 1 else controlled_response(payload, direction="indeterminate")
        return muscle_judgment._Completion(text, "stop", {"completion_tokens": 3})

    monkeypatch.setattr(muscle_judgment, "_send", controlled_send)
    install(trace, paired=True, capture_payload=True)
    config = AIConfig("http://127.0.0.1:9/v1", "controlled-no-network", "never-log-this", muscle_judgment_selection=True)
    client = muscle_judgment.MuscleJudgmentClient(config)
    judgment = client.judge(_case(), [_source("specificity"), _source("order")],
        allow_network=NetworkConsent(True).grant(), budget=muscle_judgment.JudgmentBudget(5))
    assert judgment["status"] == "completed"
    database = tmp_path / "native.sqlite3"
    with sqlite3.connect(database) as conn:
        conn.execute("CREATE TABLE frozen(report_id,markdown)")
        conn.executemany("INSERT INTO frozen VALUES(?,?)", [("facts", "事实\n"), ("final", "解释\n")])
    knowledge = tmp_path / "native-knowledge"
    knowledge.mkdir()
    (knowledge / "source.txt").write_text("public method")
    final = {"report_id": "final", "preceding_fact_report_id": "facts", "markdown": "解释\n"}
    (tmp_path / "first-facts.md").write_text("事实\n")
    write_json(tmp_path / "fixture.json", {"synthetic_only": True})
    result = {"synthetic_only": True, "repeat": 1, "mode": "formal", "calls": [],
              "fact_first_and_frozen_reads_pass": True, "final_report": final, "final_judgment": judgment,
              "reopened": [{"report_id": identity, "new_model_calls": 0} for identity in ("facts", "final")]}
    before = trace.read_bytes()
    receipt = normalize_ui_artifacts(tmp_path, database, knowledge, result, real_outbound=False)
    assert trace.read_bytes() == before and len(payloads) == 2
    assert receipt["actual_call_count"] == 2 and receipt["reopen_identical_and_zero_model_calls"]
    assert receipt["model_released"] and not receipt["acceptance_complete"]
    assert all(not row["real_outbound"] for row in receipt["calls"])
    assert receipt["simulation_only"] and receipt["verification_kind"] == "software-controlled-not-real-model"
    assert (tmp_path / "month.md").read_bytes() == "解释\n".encode()
    assert (tmp_path / "first-facts.md").read_bytes() == "事实\n".encode()
    assert json.loads((tmp_path / "report.json").read_text())["preceding_fact_report_id"] == "facts"
    with sqlite3.connect(tmp_path / "synthetic.sqlite3") as conn:
        assert conn.execute("SELECT * FROM frozen ORDER BY report_id").fetchall() == [("facts", "事实\n"), ("final", "解释\n")]
    assert (tmp_path / "knowledge/source.txt").read_text() == "public method"
    assert json.loads((tmp_path / "ui-receipt.json").read_text())["reopened"] == result["reopened"]
    for number, payload in enumerate(payloads, 1):
        raw = (tmp_path / f"request-{number}.json").read_bytes()
        attempt = json.loads((tmp_path / f"attempt-{number}.json").read_text())
        assert json.loads(raw) == payload and attempt["wire_sha256"] == sha256(raw).hexdigest()
        assert attempt["finish_reason"] == "stop" and attempt["usage"] == {"completion_tokens": 3}
    assert not json.loads((tmp_path / "attempt-1.json").read_text())["structure"]["json_object"]
    assert "never-log-this" not in (tmp_path / "receipt.json").read_text()


def test_normalized_ui_failure_does_not_invent_response_or_claim_ui_success(tmp_path, monkeypatch):
    def rejected(*args):
        raise HTTPError("http://127.0.0.1:9", 400, "Invalid schema", None, BytesIO(b'{"error":"unsupported"}'))

    monkeypatch.setattr(muscle_judgment, "_send", rejected)
    install(tmp_path / "synthetic-transport.jsonl", paired=True, capture_payload=True)
    client = muscle_judgment.MuscleJudgmentClient(AIConfig("http://127.0.0.1:9/v1", "controlled", "synthetic-key",
                                                        muscle_judgment_selection=True))
    rejected_result = client.judge(_case(), [_source("specificity"), _source("order")],
        allow_network=NetworkConsent(True).grant(), budget=muscle_judgment.JudgmentBudget(5))
    assert rejected_result["status"] == "unavailable"
    receipt = normalize_ui_artifacts(tmp_path, tmp_path / "absent.db", tmp_path / "absent-knowledge",
        {"mode": "formal", "repeat": 1, "error_type": "AssertionError", "fact_first_and_frozen_reads_pass": False},
        real_outbound=False)
    assert receipt["actual_call_count"] == 1 and not receipt["model_released"]
    assert not receipt["reopen_identical_and_zero_model_calls"] and not receipt["acceptance_complete"]
    attempt = json.loads((tmp_path / "attempt-1.json").read_text())
    assert attempt["http_status"] == 400 and attempt["error_type"] == "HTTPError"
    assert not (tmp_path / "response-1.txt").exists() and not (tmp_path / "month.md").exists()
