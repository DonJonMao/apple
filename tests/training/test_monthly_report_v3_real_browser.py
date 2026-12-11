"""Offline checks for the one-request UI driver and its transport recorder."""
import json

from healthzip.ai import muscle_judgment
from healthzip.ai.client import AIConfig
from healthzip.ai.consent import NetworkConsent
from tests.muscle_judgment_browser_trace import install
from tests.muscle_judgment_model_fixture import controlled_response
from tests.unit.test_muscle_judgment_model import _case, _source
from tools.monthly_report_v3_real_browser import instrument_wrapper_source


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
    assert "healthzip.workflows.period_report" not in source
    assert "HEALTHZIP_AI_API_KEY" not in source and "Bearer" not in source
