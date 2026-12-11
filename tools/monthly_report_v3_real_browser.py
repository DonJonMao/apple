"""One budgeted, synthetic M01 UI generation on the existing model.

Prepare with --help; only --execute-real reserves and sends the diagnostic.
The formal runner may instead consume its already reserved M01-1 entry. It
reserves the complete matrix first; this module never adds a formal reservation.
Credentials remain in the parent/child process environment and are never written
to the wrapper, manifest or transport trace. This starts only an isolated app.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests/training"))

from healthzip.ai.muscle_judgment import MuscleJudgmentClient  # noqa: E402
from healthzip.db.repository import Repository  # noqa: E402
from healthzip.workflows.period_report import load_report  # noqa: E402
from healthzip.workflows.report_objects import read_muscle_judgment  # noqa: E402
from tests.monthly_report_v3_fixture import CASES, CUTOFF, VERSION, seed_monthly_v3  # noqa: E402
from tests.muscle_judgment_fixture import CHEST  # noqa: E402
from tests.muscle_judgment_public_fixture import seed_public_judgment_knowledge  # noqa: E402
from tools.monthly_report_v3_acceptance import (  # noqa: E402
    _normalized_payload,
    _validate_additional_formal_authorization,
    checked_probe_gate,
    configured_loopback,
    execution_identity,
    reserve_requests,
    response_structure,
    source_tree_digest,
    stamp,
    write_json,
)


def instrument_wrapper_source(source, trace):
    """Preserve the shared request clock wrapper and add isolated trace/consent."""
    before = (
        "from pathlib import Path\n"
        f"runpy.run_path({str(ROOT / 'tests/muscle_judgment_browser_trace.py')!r})['install']"
        f"(Path({str(trace)!r}),paired=True,capture_payload=True)\n"
        "st.session_state.setdefault('health_explanation_network_consent',True)\n"
    )
    return source.replace("runpy.run_path(", before + "runpy.run_path(", 1)


def real_wrapper(folder, trace):
    from monthly_report_v3_browser import wrapper

    script = wrapper(folder, cutoff=CUTOFF, allow_model=True)
    script.write_text(instrument_wrapper_source(script.read_text(encoding="utf-8"), trace), encoding="utf-8")
    return script


def _download(page, report, target, *, live=False):
    label = "下载身体与力量联合报告" if live else "下载这份复盘"
    with page.expect_download() as event:
        page.get_by_role("button", name=label, exact=True).click()
    event.value.save_as(target)
    data = target.read_bytes()
    assert data == report["markdown"].encode()
    return {"bytes":len(data), "sha256":hashlib.sha256(data).hexdigest(), "frozen_exact":True}


def _trace_rows(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def formal_ui_reservation(folder, ledger, batch, *, config=None,
                          sources=Path("/dev/shm/healthzip-muscle-judgment-run/public-sources")):
    """Read the full reservation and frozen manifest; never reserve or reclaim.

    This is deliberately available only through the complete formal runner,
    before any matrix entry has run. An existing output folder cannot be retried.
    """
    if folder.exists() or folder.name != "M01-1":
        raise ValueError("The formal UI entry must be a fresh M01-1 folder")
    raw = ledger.read_bytes()
    value = json.loads(raw)
    expected = [(case, repeat) for case in CASES for repeat in (1, 2)]
    reserved = [(row["case"], row["repeat"]) for row in value["reservations"]
                if row["mode"] == "formal" and row["batch"] == batch]
    if len(reserved) != 18 or set(reserved) != set(expected):
        raise ValueError("The UI entry requires an existing complete 18-report formal reservation")
    if batch == 3:
        _validate_additional_formal_authorization(value.get("additional_formal_authorization"))
    elif batch == 4:
        fourth = value.get("conditional_formal4") or {}
        if config is None or fourth.get("execution_identity") != execution_identity(config, sources):
            raise ValueError("The formal4 UI must use the frozen probe source and configuration")
        proof = fourth.get("probe_gate") or {}
        if proof != checked_probe_gate(value, fourth.get("authorization"), execution_identity(config, sources),
                                       Path(proof["review_path"]) if proof.get("review_path") else None):
            raise ValueError("The reviewed probe changed after the complete formal4 reservation")
    elif batch not in (1, 2):
        raise ValueError("The UI entry is outside the authorized formal batches")
    manifest_bytes = (folder.parent / "manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    if (manifest.get("mode") != "formal" or manifest.get("batch") != batch
            or manifest.get("first_formal_ui") is not True or manifest.get("results") != []
            or manifest.get("matrix") != [{"case": case, "repeat": repeat} for case, repeat in expected]):
        raise ValueError("The UI entry must be the first entry in the complete formal manifest")
    if manifest.get("source_tree_sha256") != source_tree_digest():
        raise ValueError("Product source changed after the complete formal manifest was frozen")
    return {"mode": "formal", "batch": batch, "case": "M01", "repeat": 1,
            "execution_identity": value["conditional_formal4"]["execution_identity"] if batch == 4 else None,
            "reservation_count": len(reserved), "new_diagnostic_reservations": 0,
            "source_tree_sha256": manifest["source_tree_sha256"],
            "ledger_sha256_before": hashlib.sha256(raw).hexdigest(),
            "batch_manifest_sha256_before": hashlib.sha256(manifest_bytes).hexdigest()}


def normalize_ui_artifacts(output, database, knowledge, result, *, real_outbound=True):
    """Keep native UI evidence and add the same frozen layout as service cases.

    This also runs on failure. Missing responses remain missing and a recovered
    report never turns a failed UI check into a success.
    """
    from monthly_report_v3_browser import copy_database

    calls = []
    for number, row in enumerate(_trace_rows(output / "synthetic-transport.jsonl"), 1):
        payload = row["request_payload"]
        wire = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
        assert hashlib.sha256(wire).hexdigest() == row["wire_sha256"]
        (output / f"request-{number}.json").write_bytes(wire)
        semantic = json.dumps(_normalized_payload(payload), ensure_ascii=False, sort_keys=True,
                              allow_nan=False).encode()
        call = {"number": number, "started_at": row["started_at"], "finished_at": row["finished_at"],
                "seconds": row["seconds"], "timeout_seconds": row["timeout"],
                "wire_sha256": row["wire_sha256"], "semantic_sha256": hashlib.sha256(semantic).hexdigest(),
                "real_outbound": real_outbound, "kind": row["kind"], "ui_trace_entry": number}
        for key in ("error_type", "http_status", "http_error_body", "http_error_body_sha256",
                    "http_error_body_truncated", "http_error_body_unavailable", "finish_reason", "usage"):
            if key in row:
                call[key] = row[key]
        if "response_text" in row:
            text = row["response_text"]
            (output / f"response-{number}.txt").write_text(text, encoding="utf-8")
            call.update(response_sha256=hashlib.sha256(text.encode()).hexdigest(),
                        response_characters=len(text), structure=response_structure(payload, text))
            call["json_object"] = call["structure"]["json_object"]
        write_json(output / f"attempt-{number}.json", call)
        calls.append(call)
    if database.is_file():
        copy_database(database, output / "synthetic.sqlite3")
    if knowledge.is_dir():
        shutil.copytree(knowledge, output / "knowledge", ignore=shutil.ignore_patterns(
            "*.sqlite3", "*.sqlite3-wal", "*.sqlite3-shm", "*.sqlite3-journal"))
        for filename in ("sources.sqlite3", "theories.sqlite3"):
            if (knowledge / filename).is_file():
                copy_database(knowledge / filename, output / "knowledge" / filename)
    final = result.get("final_report")
    judgment = result.get("final_judgment")
    recovered_version = None
    if final is None:
        recovered = result.get("recovered_frozen_reports", [])
        linked = [row for row in recovered if row.get("preceding_fact_report_id")]
        if recovered_version := next(iter(reversed(linked or recovered)), None):
            report_path = output / recovered_version["report"]
            final = json.loads(report_path.read_text(encoding="utf-8"))
            entries = json.loads((output / recovered_version["judgment_file"]).read_text(encoding="utf-8"))
            judgment = next((entry for entry in entries if entry.get("target_id") == CHEST),
                            entries[0] if entries else None)
    public_result = {key: value for key, value in result.items() if key not in {"final_report", "final_judgment"}}
    write_json(output / "ui-receipt.json", public_result)
    receipt = {**public_result, "case": "M01", "repeat": result.get("repeat", "ui-M01-1"),
               "title": CASES["M01"]["title"], "fixture_version": VERSION,
               "verification_kind": "real_model" if real_outbound else "software-controlled-not-real-model",
               "simulation_only": not real_outbound,
               "generation_entrypoint": "real_isolated_ui", "calls": calls, "actual_call_count": len(calls),
               "model_released": bool(judgment and judgment.get("status") == "completed"),
               "judgment_status": judgment.get("status") if judgment else None,
               "judgment_reason": judgment.get("reason_code") if judgment else None,
               "reopen_identical_and_zero_model_calls": bool(result.get("fact_first_and_frozen_reads_pass")),
               "canonical_report_recovered_read_only": recovered_version is not None,
               "acceptance_complete": False}
    if final:
        (output / "month.md").write_text(final["markdown"], encoding="utf-8")
        write_json(output / "report.json", final)
        write_json(output / "judgment.json", judgment)
        receipt["report_id"] = final["report_id"]
    write_json(output / "receipt.json", receipt)
    return receipt


def generate_formal_ui_case(folder, config, sources, ledger, batch, *, width=1440):
    """Consume the pre-reserved first matrix entry once, without a fallback."""
    reservation = formal_ui_reservation(folder, ledger, batch, config=config, sources=sources)
    args = SimpleNamespace(output=folder, sources=sources, ledger=ledger, width=width,
                           format="selection" if config.muscle_judgment_selection else
                                  "schema" if config.muscle_judgment_schema else "json")
    return run(args, config=config, formal_reservation=reservation)


def recover_frozen_reports(database, output):
    """Read saved evidence even when a fast rejection skipped the pending UI."""
    if not database.is_file():
        return []

    class Reader:
        def __init__(self, conn):
            self.conn = conn

        def one(self, sql, args=()):
            return self.conn.execute(sql, args).fetchone()

        def rows(self, sql, args=()):
            return self.conn.execute(sql, args).fetchall()

    recovered = []
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        reader = Reader(conn)
        if reader.one("SELECT name FROM sqlite_master WHERE type='table' AND name='joint_period_report'") is None:
            return []
        for row in reader.rows("SELECT report_id FROM joint_period_report WHERE user_id='local' ORDER BY created_at,report_id"):
            report = load_report(reader, row["report_id"])
            data = report["markdown"].encode()
            filename = f"recovered-{row['report_id']}.md"
            (output / filename).write_bytes(data)
            report_file = f"recovered-{row['report_id']}-report.json"
            write_json(output / report_file, report)
            judgments = [read_muscle_judgment(reader, report, entry["target_id"])
                         for entry in report.get("muscle_judgments", ())]
            judgment_file = f"recovered-{row['report_id']}-judgments.json"
            write_json(output / judgment_file, judgments)
            recovered.append({"report_id": row["report_id"], "markdown": filename, "report": report_file,
                "judgment_file": judgment_file,
                "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
                "preceding_fact_report_id": report.get("preceding_fact_report_id"),
                "judgments": [{"status": entry["status"], "reason_code": entry.get("reason_code"),
                               "model_calls": entry.get("audit", {}).get("model_calls", 0)} for entry in judgments]})
    write_json(output / "recovered-frozen-reports.json", {"read_only_recovery": True,
               "ui_success_proven": False, "acceptance_complete": False, "reports": recovered})
    return recovered


def run(args, *, config=None, formal_reservation=None):
    from monthly_report_v3_browser import browser_launch, check_reading, connect_page, settled
    from playwright.sync_api import sync_playwright
    from strength_workbench_browser_check import isolated_app, product_source_hashes

    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    work = output / "workspace"
    work.mkdir()
    trace = output / "synthetic-transport.jsonl"
    trace.touch(mode=0o600)
    if config is None:
        config = configured_loopback(schema=args.format != "json")
        config = replace(config, muscle_judgment_schema=args.format == "schema",
                         muscle_judgment_selection=args.format == "selection")
    provider = MuscleJudgmentClient(config)
    database = work / ".local/healthzip.sqlite3"
    with closing(Repository(database)) as repo:
        fixture = seed_monthly_v3(repo, "M01")
    source_registration = seed_public_judgment_knowledge(database.parent / "knowledge", endpoint=provider.endpoint,
                                                        sources=args.sources)
    script = real_wrapper(work, trace)
    write_json(output / "fixture.json", fixture)
    result = {"synthetic_only":True, "case":"M01", "repeat":1 if formal_reservation else "ui-M01-1",
              "mode":"formal" if formal_reservation else "diagnostic", "reservation": formal_reservation,
              "model":provider.identity, "source_tree_sha256":source_tree_digest(), "started_at":stamp(),
              "ui_source_hashes":product_source_hashes(ROOT),
              "ui_driver_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              "clock_wrapper_sha256":hashlib.sha256(script.read_bytes()).hexdigest(),
              "transport_trace_driver_sha256":hashlib.sha256((ROOT / "tests/muscle_judgment_browser_trace.py").read_bytes()).hexdigest(),
              "business_cutoff":CUTOFF, "actual_execution_clock":"UTC wall clock recorded independently",
              "isolated_consent_setup":True, "source_registration":source_registration,
              "independent_semantic_review":{"status":"pending", "reviewer_kind":None},
              "acceptance_complete":False}
    write_json(output / "receipt.json", result)
    env = {"HEALTHZIP_AI_API_KEY":config.api_key, "HEALTHZIP_AI_BASE_URL":config.base_url,
           "HEALTHZIP_AI_MODEL":config.model, "HEALTHZIP_AI_TIMEOUT_SECONDS":str(config.timeout_seconds),
           "HEALTHZIP_AI_ALLOW_SENSITIVE":"1" if config.allow_sensitive else "0",
           "HEALTHZIP_AI_MUSCLE_JUDGMENT_SCHEMA":{"selection":"selection", "schema":"1", "json":"0"}[args.format],
           "NO_PROXY":"127.0.0.1,localhost", "no_proxy":"127.0.0.1,localhost"}
    libraries = Path("/tmp/healthzip-browser-libs/extracted/usr/lib/aarch64-linux-gnu")
    if libraries.exists():
        env["LD_LIBRARY_PATH"] = str(libraries)
    public_env = {key:env[key] for key in ("LD_LIBRARY_PATH", "NO_PROXY", "no_proxy") if key in env}
    failure = None
    with patch.dict(os.environ, public_env), sync_playwright() as playwright:
        browser = browser_launch(playwright)
        result["chromium_version"] = browser.version
        try:
            with patch.dict(os.environ, env), isolated_app(ROOT, work, script=script) as base:
                context, page, errors = connect_page(browser, base, width=args.width)
                page.goto(base + "/?workspace=review&report_mode=month&report_month=2026-11")
                generate = page.get_by_role("button", name="生成 2026-11 月报", exact=True)
                generate.wait_for(timeout=90000)
                settled(page)
                chooser = page.get_by_role("combobox", name="本次建议参考的计划会话", exact=True)
                chooser.click()
                page.get_by_role("option", name="v3 已选择的下一次计划 · 2026-11-30", exact=True).click()
                settled(page)
                assert not _trace_rows(trace)
                # A formal UI request consumes only its original matrix entry.
                # Internal repair shares the production deadline and allowance.
                if formal_reservation is None:
                    reserve_requests(args.ledger, "diagnostic", [("M01", "ui-M01-1")], 0)
                elif hashlib.sha256(args.ledger.read_bytes()).hexdigest() != formal_reservation["ledger_sha256_before"]:
                    raise ValueError("The existing formal reservation changed before the UI generation")
                if formal_reservation and source_tree_digest() != formal_reservation["source_tree_sha256"]:
                    raise ValueError("Product source changed before the reserved formal UI request")
                if (formal_reservation and formal_reservation.get("execution_identity") is not None
                        and formal_reservation["execution_identity"] != execution_identity(config, args.sources)):
                    raise ValueError("The frozen formal4 source, drivers or configuration changed before generation")
                result["reserved_at"] = stamp()
                result["selected_plan_session_id"] = fixture["plan_session_id"]
                write_json(output / "receipt.json", result)
                started = perf_counter()
                generate.click()
                fact_link = page.get_by_role("link", name="打开已保存的事实版", exact=True)
                fact_link.wait_for(timeout=int((config.timeout_seconds + 45) * 1000))
                result["first_fact_visible_seconds"] = perf_counter() - started
                fact_id = parse_qs(urlsplit(fact_link.get_attribute("href")).query)["report"][0]
                with closing(Repository(database)) as repo:
                    fact = load_report(repo, fact_id)
                fact_bytes = fact["markdown"].encode()
                (output / "first-facts.md").write_bytes(fact_bytes)
                result.update(fact_report_id=fact_id, fact_sha256=hashlib.sha256(fact_bytes).hexdigest(),
                              fact_visible_at=stamp())
                page.screenshot(path=str(output / "facts-visible-before-model.png"))
                write_json(output / "receipt.json", result)
                page.locator("[data-hz-report-id]").wait_for(state="attached", timeout=int((config.timeout_seconds + 45) * 1000))
                result["final_report_visible_seconds"] = perf_counter() - started
                final_id = page.locator("[data-hz-report-id]").get_attribute("data-hz-report-id")
                final, _, _ = check_reading(page, database, final_id)
                with closing(Repository(database)) as repo:
                    judgment = read_muscle_judgment(repo, final, CHEST)
                    reopened_facts = load_report(repo, fact_id)
                result.update(final_report=final, final_judgment=judgment,
                              generation_seconds=round(result["final_report_visible_seconds"], 3))
                assert final_id != fact_id and final.get("preceding_fact_report_id") == fact_id
                assert reopened_facts["markdown"].encode() == fact_bytes
                assert result["first_fact_visible_seconds"] < result["final_report_visible_seconds"]
                result.update(final_report_id=final_id, preceding_fact_report_id=final["preceding_fact_report_id"],
                    model_status=judgment["status"], model_reason=judgment.get("reason_code"),
                    facts_unchanged_after_model=True, final_visible_at=stamp())
                write_json(output / "judgment.json", judgment)
                (output / "model-month.md").write_text(final["markdown"], encoding="utf-8")
                before_reads = trace.read_bytes()
                result["live_download"] = _download(page, final, output / "live-download.md", live=True)
                assert trace.read_bytes() == before_reads
                page.screenshot(path=str(output / "model-result.png"))
                result["reopened"] = []
                for identity, expected, name in ((fact_id, fact, "facts"), (final_id, final, "model")):
                    page.goto(base + "/?workspace=review&report=" + identity)
                    check_reading(page, database, identity)
                    download = _download(page, expected, output / (name + "-reopened.md"))
                    assert trace.read_bytes() == before_reads
                    result["reopened"].append({"report_id":identity, "download":download, "new_model_calls":0})
                result["console_errors"] = errors
                result["calls"] = _trace_rows(trace)
                result["actual_call_count"] = len(result["calls"])
                assert result["actual_call_count"] == judgment.get("audit", {}).get("model_calls")
                assert 1 <= result["actual_call_count"] <= 2 and not errors
                result["fact_first_and_frozen_reads_pass"] = True
                result["finished_at"] = stamp()
                write_json(output / "receipt.json", result)
                context.close()
        except Exception as exc:
            message = str(exc).replace(config.api_key, "[REDACTED]") if config.api_key else str(exc)
            result.update(error_type=type(exc).__name__, error=message, finished_at=stamp(),
                          calls=_trace_rows(trace), fact_first_and_frozen_reads_pass=False)
            try:
                result["recovered_frozen_reports"] = recover_frozen_reports(database, output)
            except Exception as recovery_error:
                result["recovery_error_type"] = type(recovery_error).__name__
            write_json(output / "receipt.json", result)
            failure = exc
        finally:
            browser.close()
    result["source_tree_sha256_after"] = source_tree_digest()
    result["source_tree_unchanged_during_run"] = result["source_tree_sha256"] == result["source_tree_sha256_after"]
    result["ui_source_hashes_after"] = product_source_hashes(ROOT)
    result["ui_source_unchanged_during_run"] = result["ui_source_hashes"] == result["ui_source_hashes_after"]
    if formal_reservation:
        result["reservation"]["ledger_sha256_after"] = hashlib.sha256(args.ledger.read_bytes()).hexdigest()
        result["reservation"]["ledger_unchanged"] = (
            result["reservation"]["ledger_sha256_after"] == formal_reservation["ledger_sha256_before"])
    receipt = normalize_ui_artifacts(output, database, database.parent / "knowledge", result)
    if failure:
        raise failure
    if not result["source_tree_unchanged_during_run"] or not result["ui_source_unchanged_during_run"]:
        raise AssertionError("Product source changed during real UI generation")
    if formal_reservation and not result["reservation"]["ledger_unchanged"]:
        raise AssertionError("The UI generation changed its pre-existing formal reservation")
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--sources", type=Path, default=Path("/dev/shm/healthzip-muscle-judgment-run/public-sources"))
    parser.add_argument("--ledger", type=Path, default=Path(".local/monthly-report-v3/model-budget.json"))
    parser.add_argument("--width", type=int, default=1440)
    parser.add_argument("--format", choices=("selection", "schema", "json"), default="selection")
    parser.add_argument("--execute-real", action="store_true")
    args = parser.parse_args()
    if not args.execute_real:
        parser.error("--execute-real is required to reserve and send the final UI diagnostic")
    run(args)


if __name__ == "__main__":
    main()
