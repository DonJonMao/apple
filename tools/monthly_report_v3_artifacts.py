"""Export only synthetic monthly evidence and build a content-hash inventory.

No database, model credential, request header or private absolute path is copied.
An inventory identifies artifacts; it does not certify model semantics or finish
the task. Final requirements still need their individual evidence reviewed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

BASE_COMMIT = "499c2db9347be0dff86393548679004b0784f6dd"
PRIVATE_PATH = re.compile(r"/(?:home|tmp|dev/shm)/[^\s\"'<>]+")
SENSITIVE_KEYS = {"api_key", "authorization", "password", "secret", "access_token", "headers", "credentials"}
REQUIREMENTS = (
    "specified_month_and_time_identity", "complete_fact_sequence_and_scope", "core_turning_report",
    "body_joint_opposite_missing_controls", "current_plan_and_two_action_links", "independent_followup_updates",
    "real_model_first_responses_and_bounded_repairs", "independent_semantic_review", "mobile_desktop_originals_exports",
    "personal_and_declared_target_scale_performance", "pytest_ruff_and_frontend_checks", "frozen_history_compatibility",
    "local_commits_and_github_push",
)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
    immutable_write(path, data)


def immutable_write(path, data):
    if path.exists():
        if path.read_bytes() != data:
            raise FileExistsError(f"Refusing to replace frozen evidence: {path.name}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def public_json(value):
    if isinstance(value, dict):
        return {key: public_json(item) for key, item in value.items()
                if key.lower() not in SENSITIVE_KEYS and key != "response_raw"}
    if isinstance(value, list):
        return [public_json(item) for item in value]
    if isinstance(value, str):
        return PRIVATE_PATH.sub("<local-synthetic-path>", value)
    return value


def export_historical(args):
    evidence = read_json(args.baseline_source.parent / "evidence.json")
    assert evidence["synthetic_only"] and evidence["commit"] == BASE_COMMIT
    raw = args.baseline_source.read_bytes()
    assert sha256(raw) == evidence["current_report_sha256"]
    original = args.baseline_source.parent.parent / "scenarios/04_turning/month.md"
    assert original.read_bytes() == raw
    assert not PRIVATE_PATH.search(raw.decode()), "The byte-identical baseline cannot be silently redacted"
    immutable_write(args.output / "baseline/month.md", raw)
    write_json(args.output / "baseline/receipt.json", {
        "identity": "historical_synthetic_fact_report_before_v3", "synthetic_only": True,
        "commit": BASE_COMMIT, "case": "04_turning", "report_id": evidence["current_report_id"],
        "source": "month-report-review-20261210/assessment/current-month.md",
        "original_source": "month-report-review-20261210/scenarios/04_turning/month.md",
        "copied_bytes_identical_to_both_sources": True, "bytes": len(raw), "sha256": sha256(raw),
        "timezone": "Asia/Shanghai", "window_start": "2026-11-01T00:00:00+08:00",
        "window_end_exclusive": "2026-11-30T23:59:59+08:00", "complete_calendar_month": False,
        "model_identity": "unconfigured_fact_report", "current_product_or_final_acceptance": False,
        "limitation": "Original cutoff is one second before December; preserve its exact text and bytes. V3 has explicit new plan and temporal fixture inputs, so this is a historical comparison, not a strict same-input A/B test.",
    })
    source_manifest = read_json(args.diagnostic_root / "manifest.json")
    assert source_manifest["mode"] == "diagnostic" and source_manifest["synthetic_only"]
    results = []
    for entry in source_manifest["results"]:
        name = f"{entry['case']}-{entry['repeat']}"
        source = args.diagnostic_root / name
        receipt = read_json(source / "receipt.json")
        judgment = read_json(source / "judgment.json")
        assert receipt["synthetic_only"] and not receipt["model_released"]
        attempts = judgment["audit"]["attempts"]
        exported = []
        for number, call in enumerate(receipt["calls"], 1):
            response = (source / f"response-{number}.txt").read_bytes()
            assert sha256(response) == call["response_sha256"]
            assert not PRIVATE_PATH.search(response.decode()), "Refusing to export an unexpected private path in a response"
            immutable_write(args.output / "diagnostic-01" / name / f"response-{number}.txt", response)
            audit = attempts[number - 1]
            item = {**public_json(call), "kind": audit["kind"],
                    "publication_valid": audit["publication_valid"],
                    "validation_errors": public_json(audit.get("validation_errors", [])),
                    "audit_request_sha256": audit.get("request_sha256"),
                    "response_file": f"{name}/response-{number}.txt"}
            exported.append(item)
        safe = {key: public_json(receipt[key]) for key in (
            "case", "repeat", "title", "fixture_version", "started_at", "finished_at", "report_id",
            "generation_seconds", "model", "source_registration", "actual_call_count",
            "model_released", "judgment_status", "reopen_identical_and_zero_model_calls")}
        safe.update(synthetic_only=True, identity="rejected_development_diagnostic_not_final_generation",
                    reason_code=judgment["reason_code"], calls=exported,
                    first_response_published=False, final_response_published=False,
                    independent_semantic_review="not_completed_as_final_acceptance",
                    report_shared_model_budget_seconds=source_manifest["budgets"]["report_model_seconds"],
                    maximum_additional_repairs=source_manifest["budgets"]["additional_repairs_per_report"],
                    audit=public_json(judgment["audit"]))
        write_json(args.output / "diagnostic-01" / name / "receipt.json", safe)
        results.append({"case": receipt["case"], "repeat": receipt["repeat"],
                        "calls": len(exported), "status": judgment["status"], "reason_code": judgment["reason_code"],
                        "generation_seconds": receipt["generation_seconds"],
                        "receipt": f"{name}/receipt.json"})
    manifest = {key: public_json(source_manifest[key]) for key in (
        "version", "synthetic_only", "mode", "batch", "started_at", "code_commit", "source_tree_sha256", "matrix", "budgets")}
    manifest.update(identity="historical_pre_merge_v3_contract_diagnostic", results=results,
                    initial_report_requests=len(results), real_outbound_calls=sum(row["calls"] for row in results),
                    first_response_publication_passes=0, final_publication_passes=0,
                    final_acceptance=False, response_configuration="json_schema:bounded; prompt 1.5.0 before selection-chain merge",
                    code_identity_limit="Recorded base commit plus uncommitted candidate source hash; not final merged source.",
                    budget_usage="These three report requests consume 3 of the 12 diagnostic requests; repairs are separately counted calls.")
    write_json(args.output / "diagnostic-01/manifest.json", manifest)


def inventory(args):
    files = []
    for path in sorted(args.output.rglob("*")):
        if not path.is_file() or path.name == "delivery-manifest.json":
            continue
        if path.suffix not in {".json", ".md", ".txt", ".png"}:
            raise ValueError(f"Unexpected artifact type: {path.name}")
        raw = path.read_bytes()
        if path.suffix != ".png" and PRIVATE_PATH.search(raw.decode()):
            raise ValueError(f"A private absolute path remains in {path.name}")
        files.append({"path": str(path.relative_to(args.output)), "bytes": len(raw), "sha256": sha256(raw)})
    assessment = read_json(args.assessment) if args.assessment else {}
    requirements = []
    for name in REQUIREMENTS:
        item = assessment.get(name) or {}
        refs = item.get("evidence", [])
        existing = [str(path.relative_to(args.output)) for ref in refs
                    if (path := args.output / ref).is_file() and path.resolve().is_relative_to(args.output.resolve())]
        requirements.append({"requirement": name, "reported_status": item.get("status", "pending"),
                             "evidence": existing, "missing_evidence": [ref for ref in refs if ref not in existing],
                             "note": item.get("note")})
    value = {"version": "monthly-v3-delivery-inventory-1", "synthetic_only": True,
             "identity": "artifact_inventory_not_an_automatic_completion_or_semantic_certification",
             "files": files, "requirements": requirements,
             "assessment_provided": bool(args.assessment),
             "final_completion_requires_review_of_each_requirement": True}
    (args.output / "delivery-manifest.json").write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"artifact_files": len(files), "inventory": str(args.output / "delivery-manifest.json")}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("artifacts/monthly_report_v3"))
    parser.add_argument("--baseline-source", type=Path,
                        default=Path(".local/month-report-review-20261210/assessment/current-month.md"))
    parser.add_argument("--diagnostic-root", type=Path, default=Path(".local/monthly-report-v3/diagnostic-01"))
    parser.add_argument("--inventory-only", action="store_true")
    parser.add_argument("--assessment", type=Path,
                        help="Requirement-to-status/evidence map; statuses remain reported claims requiring review")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    if not args.inventory_only:
        export_historical(args)
    inventory(args)


if __name__ == "__main__":
    main()
