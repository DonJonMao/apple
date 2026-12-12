"""Offline only. No model endpoint, credentials, reservations, retries or authorization.

Run with PYTHONPATH=src:. python tools/monthly_offline_matrix.py --out NEW_DIR.
An optional --sources directory uses the existing licensed publisher fixture.
"""
from __future__ import annotations

import argparse
import json
import socket
from contextlib import ExitStack, closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from jsonschema import Draft202012Validator

from healthzip.ai.client import AIConfig
from healthzip.ai.consent import NetworkConsent
from healthzip.ai.muscle_judgment import PROMPT_VERSION, MuscleJudgmentClient
from healthzip.db.repository import Repository
from healthzip.knowledge import KnowledgeWorkbench
from healthzip.workflows.muscle_judgment import JudgmentRequest
from healthzip.workflows.muscle_judgment_reading import headline
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_muscle_judgment
from tests.monthly_report_v3_fixture import CASES, REPORT_MONTH, seed_monthly_v3
from tests.muscle_judgment_fixture import CHEST
from tests.muscle_judgment_knowledge_fixture import seed_muscle_judgment_knowledge
from tests.muscle_judgment_public_fixture import FIXTURE_AT, seed_public_judgment_knowledge
from tests.muscle_judgment_selection_fixture import controlled_selection_response
from tools.monthly_report_v3_acceptance import ai_contract_digest, reorder_payload, write_json


def _seed(stack, root, endpoint, sources):
    if sources:
        seed_public_judgment_knowledge(root, endpoint=endpoint, sources=sources)
        return
    with ExitStack() as clock:
        for module in ("store", "core", "muscle_judgment"):
            clock.enter_context(patch(f"healthzip.knowledge.{module}.now", return_value=FIXTURE_AT))
        clock.enter_context(patch("tests.muscle_judgment_knowledge_fixture.now", return_value=FIXTURE_AT))
        seed_muscle_judgment_knowledge(root, endpoint=endpoint)
    stack.enter_context(patch("healthzip.knowledge.KnowledgeWorkbench",
        lambda root, **kw: KnowledgeWorkbench(root, environment_kind="synthetic_test", **kw)))


def _run(folder, knowledge, repo, name, config):
    fixture = seed_monthly_v3(repo, name)
    changed = fixture["reordered_model_input"]
    calls = []

    def transport(_endpoint, _config, wire, timeout):
        assert not calls and 0 < timeout <= 120
        sent = reorder_payload(wire) if changed else wire
        before = wire["messages"][1]["content"]
        after = sent["messages"][1]["content"]
        assert (before != after) is changed and json.loads(before) == json.loads(after)
        if changed:
            for key in ("records", "comparisons", "tracks", "observation_options"):
                assert list(json.loads(after)["case"][key]) == list(reversed(json.loads(before)["case"][key]))
        case = json.loads(after)["case"]
        options = case["action_options"]
        declining = [ref for ref in case.get("focus_actions", ()) if any(
            finding["trailing_decreases"] for finding in options[ref].get("monthly_findings", ()))]
        action = min(declining, key=lambda ref: options[ref].get("position", 0), default=None)
        selection = controlled_selection_response(sent, direction="declining" if name == "M03" else "indeterminate",
                                                 action=action)
        if action and selection["judgment_scope"] == "target_tasks":
            exercise = options[action]["exercise"]
            paired = [ref for ref, item in case["body_options"].items() if item.get("exercise") == exercise]
            if paired:
                selection["body_explanation"] = next((ref for ref in paired if
                    case["body_options"][ref]["metric"] == "previous_main_sleep"), paired[0])
        schema = sent["response_format"]["json_schema"]["schema"]
        Draft202012Validator.check_schema(schema)
        Draft202012Validator(schema).validate(selection)
        calls.append({"before_sha256":sha256(before.encode()).hexdigest(), "sent_sha256":sha256(after.encode()).hexdigest(),
                      "reordered":changed, "schema_passed":True, "reply":selection})
        return selection

    request = JudgmentRequest(MuscleJudgmentClient(config, transport=transport), NetworkConsent(True).grant())
    report = create_report(repo, fixture["analysis"], period="month", report_month=REPORT_MONTH,
                           knowledge_root=knowledge, judgment_request=request)
    result = read_muscle_judgment(repo, report, CHEST)
    assert result["status"] == "completed", (name, result.get("reason_code"), result.get("audit"))
    assert result["audit"]["contract_satisfiable"] is True
    assert len(calls) == 1 and result["audit"]["attempts"][0]["publication_valid"]
    assert result["audit"]["model_calls"] == 1 and result["audit"]["report_repairs_used"] == 0
    assert result["audit"]["request_bytes"] <= 75000
    assert len(result["input_record_refs"]) >= 24
    assert all(r["id"] and r["revision"] and r["occurred_at"] for r in result["personal_refs"].values())
    original = report["markdown"]
    reopened = load_report(repo, report["report_id"])
    assert reopened["markdown"] == original and len(calls) == 1
    assert headline(reopened["muscle_judgments"][0]) == headline(result)
    assert headline(result) in original and result["body_explanation"]["text"] in original
    (folder / "month.md").write_text(original, encoding="utf-8")
    write_json(folder / "controlled.json", {"mode":"software_controlled_no_model", **calls[0]})
    summary = result["summary"]
    step = result["next_step"]
    body = result["body_selection"]

    def row(ref):
        point = result["personal_refs"][ref]
        return [point[key] for key in ("exercise_id", "set_position", "date", "revision", "value", "unit")]

    semantic = {
        "direction":result["direction"], "scope":result["judgment_scope"], "headline":headline(result),
        "date_ranges_and_patterns":sorted([item["exercise_id"], item["from_date"], item["to_date"], item["pattern"]]
                                          for item in result["scope_inventory"]),
        "support":sorted(row(ref) for ref in summary["records"]),
        "recent":sorted(row(ref) for ref in result["recent"]["records"]),
        "body":[body["metric"], body["status"], body.get("supporting_changes"), body.get("contrary_changes")],
        "action":[step["exercise"]["exercise_id"], step["focus"], row(step["baseline_record_ref"])],
        "plan_status":step["exercise"]["applicability"],
    }
    if name in {"M04", "M05"}:
        assert "分化" in semantic["headline"]
    if name == "M06":
        assert step["focus"] == "order" and row(step["condition_reference_ref"]) != row(step["baseline_record_ref"])
    write_json(folder / "reading.json", semantic)
    return {"case":name, "software_only":True, "external_calls":0, "reordered":changed,
            "schema_passed":True, "publication_valid":True, "reopened_headline_exact":True, "request_bytes":result["audit"]["request_bytes"],
            "markdown_sha256":sha256(original.encode()).hexdigest(), "semantic":semantic}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--sources", type=Path)
    parser.add_argument("--ledger", type=Path, help="Optional, read-only SHA-256 check")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    ledger = sha256(args.ledger.read_bytes()).hexdigest() if args.ledger else None
    positions = [{"case":name, "repeat":round_no, "real_model":"unverified", "reserved":False}
                 for round_no in (1, 2) for name in CASES]
    assert len(positions) == 18
    write_json(args.out / "positions.json", positions)
    results = []
    contract = ai_contract_digest()
    blocked = []

    def no_network(*args, **kwargs):
        blocked.append(True)
        raise AssertionError("External network disabled for all offline checks")

    with TemporaryDirectory() as tmp, ExitStack() as stack:
        stack.enter_context(patch.object(socket.socket, "connect", no_network))
        stack.enter_context(patch.object(socket.socket, "connect_ex", no_network))
        stack.enter_context(patch.object(socket, "create_connection", no_network))
        config = AIConfig("http://127.0.0.1:9/v1", "software-controlled-not-real-model", "synthetic",
                          timeout_seconds=120, muscle_judgment_selection=True)
        knowledge = Path(tmp) / "isolated-knowledge"
        _seed(stack, knowledge, MuscleJudgmentClient(config, transport=no_network).endpoint, args.sources)
        for position in positions:
            slot = f"{position['case']}-{position['repeat']}"
            folder = args.out / slot
            folder.mkdir()
            with closing(Repository(Path(tmp) / (slot + ".db"))) as repo:
                row = _run(folder, knowledge, repo, position["case"], config)
            results.append({"slot":slot, **row})
            print(slot, row["request_bytes"], row["semantic"]["headline"], flush=True)
    by_name = {r["slot"]:r["semantic"] for r in results}
    for n in (1, 2):
        for first, other in (("M01", "M02"), ("M04", "M05")):
            assert by_name[f"{first}-{n}"] == by_name[f"{other}-{n}"]
    assert all(by_name[f"{name}-1"] == by_name[f"{name}-2"] for name in CASES)
    assert not blocked and contract == ai_contract_digest()
    if args.ledger:
        assert sha256(args.ledger.read_bytes()).hexdigest() == ledger
    write_json(args.out / "summary.json", {
        "identity":"synthetic_service_with_controlled_responses", "prompt_version":PROMPT_VERSION,
        "ai_contract_sha256":contract, "knowledge":"licensed_public_fixture" if args.sources else "synthetic_fixture",
        "real_model_matrix_verified":False, "new_real_model_calls":0, "new_real_budget_reservations":0,
        "outbound_socket_attempts":len(blocked), "ledger_before_sha256":ledger, "ledger_after_sha256":ledger,
        "software_checks":len(results), "permutation_pairs_verified":4, "results":results})


if __name__ == "__main__":
    main()
