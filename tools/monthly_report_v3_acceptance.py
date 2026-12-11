"""Generate isolated v3 monthly reports and freeze every real-model attempt.

Facts mode makes no network request. Diagnostic and formal modes explicitly use
an already configured, authorized loopback model; they never start a service.
Run with PYTHONPATH=src:. .venv/bin/python tools/monthly_report_v3_acceptance.py.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import subprocess
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from urllib.parse import urlsplit

from healthzip.ai.client import AIConfig
from healthzip.ai.consent import NetworkConsent
from healthzip.ai.muscle_judgment import PROMPT_VERSION, MuscleJudgmentClient, _send
from healthzip.db.repository import Repository
from healthzip.workflows.muscle_judgment import JudgmentRequest
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_muscle_judgment
from tests.monthly_report_v3_fixture import CASES, REPORT_MONTH, VERSION, seed_monthly_v3
from tests.muscle_judgment_fixture import CHEST
from tests.muscle_judgment_public_fixture import seed_public_judgment_knowledge


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False, default=str) + "\n",
                    encoding="utf-8")


def stamp():
    return datetime.now(timezone.utc).isoformat()


def source_tree_digest():
    digest = hashlib.sha256()
    for path in sorted(Path("src").rglob("*.py")):
        digest.update(str(path).encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()


def configured_loopback(*, schema=False, response_format=None):
    """Keep existing credentials in memory; never put process arguments in logs."""
    selected = response_format or ("schema" if schema else None)

    def with_format(config):
        if selected is None:
            return config
        updates = {"muscle_judgment_schema": selected == "schema"}
        if hasattr(config, "muscle_judgment_selection"):
            updates["muscle_judgment_selection"] = selected == "selection"
        elif selected == "selection":
            raise ValueError("The current client does not support selection format")
        return replace(config, **updates)

    configured = AIConfig.from_env()
    if configured is not None:
        if urlsplit(configured.base_url).hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("This synthetic runner only grants a loopback endpoint")
        return with_format(replace(configured, timeout_seconds=min(120.0, configured.timeout_seconds)))
    for process in Path("/proc").iterdir():
        if not process.name.isdigit():
            continue
        try:
            args = [value.decode() for value in (process / "cmdline").read_bytes().split(b"\0") if value]
        except (OSError, UnicodeError):
            continue
        if not any(value == "vllm" or value.endswith("/vllm") for value in args) or "serve" not in args:
            continue
        if not all(field in args for field in ("--port", "--served-model-name", "--api-key")):
            continue
        port = args[args.index("--port") + 1]
        if port != "8006":
            continue
        model = args[args.index("--served-model-name") + 1]
        secret = args[args.index("--api-key") + 1]
        return with_format(AIConfig(f"http://127.0.0.1:{port}/v1", model, secret, 120.0))
    raise RuntimeError("No already configured authorized loopback model is available")


def reorder_payload(payload):
    """Only reorder JSON presentation, retaining actual sequence and alias IDs."""
    messages = []
    for message in payload["messages"]:
        if message["role"] != "user":
            messages.append(message)
            continue
        packet = json.loads(message["content"])
        packet = dict(reversed(list(packet.items())))
        if isinstance(packet.get("sources"), dict):
            packet["sources"] = dict(reversed(list(packet["sources"].items())))
        if isinstance(packet.get("case"), dict):
            case = dict(reversed(list(packet["case"].items())))
            for field in ("tracks", "records", "actions", "body", "comparisons", "action_options", "observation_options"):
                if isinstance(case.get(field), dict):
                    case[field] = dict(reversed(list(case[field].items())))
            packet["case"] = case
        messages.append({**message, "content": json.dumps(packet, ensure_ascii=False, separators=(",", ":"))})
    return {**payload, "messages": messages}


def _normalized_payload(payload):
    messages = []
    for message in payload["messages"]:
        try:
            content = json.loads(message["content"])
        except (ValueError, TypeError):
            content = message["content"]
        messages.append({**message, "content": content})
    return {**payload, "messages": messages}


def response_structure(payload, response):
    """Schema-only evidence; this never grants release or semantic correctness."""
    try:
        parsed = json.loads(response)
    except (ValueError, TypeError):
        return {"json_object": False, "schema_valid": False, "failure": "invalid_json"}
    if not isinstance(parsed, dict):
        return {"json_object": False, "schema_valid": False, "failure": "not_an_object"}
    try:
        from jsonschema import ValidationError, validate

        from healthzip.ai.muscle_judgment import _response_schema

        schema_format = payload.get("response_format") or {}
        schema = (schema_format.get("json_schema") or {}).get("schema")
        if not schema:
            user = next(message for message in payload["messages"] if message["role"] == "user")
            local = _response_schema(json.loads(user["content"]))
            schema = local["json_schema"]["schema"]
        validate(parsed, schema)
    except ImportError:
        return {"json_object": True, "schema_valid": None, "failure": "jsonschema_not_installed"}
    except ValidationError as exc:
        return {"json_object": True, "schema_valid": False, "failure": exc.validator,
                "path": list(exc.absolute_path)}
    except (KeyError, TypeError, ValueError, StopIteration):
        return {"json_object": True, "schema_valid": None, "failure": "schema_unavailable"}
    return {"json_object": True, "schema_valid": True}


def _validate_additional_formal_authorization(value):
    quantities = {"authorized_batch": 3, "additional_report_requests": 18,
                  "maximum_additional_repairs_per_report": 1, "report_model_seconds": 120}
    if (not isinstance(value, dict)
            or value.get("version") != "monthly-v3-additional-formal-budget-1"
            or value.get("authorization_source") != "explicit_user_instruction"
            or any(type(value.get(key)) is not int or value[key] != expected for key, expected in quantities.items())
            or not isinstance(value.get("user_instruction"), str)
            or not value["user_instruction"].strip()):
        raise ValueError("An explicit instruction for exactly one additional 18-report batch is required")


def additional_formal_authorization(path):
    """Read an explicit extra-batch instruction; the default v3 cap stays two.

    The operator must obtain actual user authorization before creating this
    receipt or using it. A file is an audit record, not permission by itself.
    """
    if path is None:
        return None
    raw = path.read_bytes()
    value = json.loads(raw)
    _validate_additional_formal_authorization(value)
    return {**value, "authorization_receipt_sha256": hashlib.sha256(raw).hexdigest()}


def ai_contract_digest():
    digest = hashlib.sha256()
    for path in sorted(Path("src/healthzip/ai").glob("muscle*.py")):
        digest.update(str(path).encode() + b"\0" + path.read_bytes())
    return digest.hexdigest()


def _validate_staged_authorization(value):
    scope = value.get("scope") if isinstance(value, dict) else None
    quantities = {"additional_report_requests": 1 if scope == "probe_only" else 19,
                  "maximum_additional_calls": 2 if scope == "probe_only" else 38,
                  "report_model_seconds": 120, "maximum_additional_repairs_per_report": 1}
    if (scope not in {"probe_only", "probe_then_formal4"}
            or value.get("version") != "monthly-v3-probe-formal4-budget-2"
            or value.get("authorization_source") != "explicit_user_instruction"
            or value.get("probe_case") != "M01" or value.get("response_format") != "selection"
            or value.get("prompt_version") != "muscle-training-judgment-prompt-2.7.1"
            or any(type(value.get(key)) is not int or value[key] != expected for key, expected in quantities.items())
            or not isinstance(value.get("user_instruction"), str) or not value["user_instruction"].strip()
            or not isinstance(value.get("ai_contract_sha256"), str)
            or len(value["ai_contract_sha256"]) != 64):
        raise ValueError("An explicit bounded probe/formal4 user instruction is required")


def staged_model_authorization(path):
    """Read only an actual user's instruction; a receipt never creates permission.

    Do not create an actual receipt before the user replies. Synthetic test
    receipts authorize only the injected, network-free test transports.
    """
    if path is None:
        return None
    raw = path.read_bytes()
    value = json.loads(raw)
    _validate_staged_authorization(value)
    return {**value, "authorization_receipt_sha256": hashlib.sha256(raw).hexdigest()}


def _execution_sources():
    paths = [Path(name) for name in (
        "tools/monthly_report_v3_acceptance.py", "tools/monthly_report_v3_real_browser.py",
        "tools/monthly_report_v3_browser.py", "tests/monthly_report_v3_fixture.py",
        "tests/muscle_judgment_fixture.py", "tests/muscle_judgment_public_fixture.py",
        "tests/muscle_judgment_browser_trace.py", "tests/muscle_judgment_selection_fixture.py",
        "tests/muscle_judgment_model_fixture.py",
    )]
    return {"source_tree_sha256": source_tree_digest(), "ai_contract_sha256": ai_contract_digest(),
            "driver_fixture_sha256": {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}}


def _public_source_snapshot(folder):
    return {"directory": str(folder.resolve()), "exists": folder.is_dir(),
            "files_sha256": {path.relative_to(folder).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                             for path in sorted(folder.rglob("*")) if path.is_file()}}


def execution_identity(config, sources=Path("/dev/shm/healthzip-muscle-judgment-run/public-sources")):
    identity = MuscleJudgmentClient(config).identity
    if (identity["response_format"] != "json_schema:selection" or identity["prompt_version"] != PROMPT_VERSION
            or not 0 < config.timeout_seconds <= 120):
        raise ValueError("The staged request requires selection format and the shared 120-second bound")
    return {**_execution_sources(), "model": identity, "public_sources": _public_source_snapshot(sources)}


def probe_evidence_sha256(folder):
    """Hash every probe original, including failed attempts; review lives outside."""
    result = {}
    for path in sorted(folder.rglob("*")):
        if path.is_symlink():
            raise ValueError("Probe originals must be regular local files")
        if path.is_file():
            result[path.relative_to(folder).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def freeze_probe_evidence(ledger, folder, execution):
    """Freeze all originals once after termination, even when generation failed."""
    manifest = json.loads((folder / "manifest.json").read_text())
    if not manifest.get("finished_at") or manifest.get("execution_identity") != execution:
        raise ValueError("Only a terminated probe can freeze its original evidence")
    with ledger.open("r+", encoding="utf-8") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        value = json.load(stream)
        probe = value.get("compatibility_probe") or {}
        if (probe.get("output_directory") != str(folder.resolve()) or probe.get("execution_identity") != execution
                or "compatibility_probe_evidence" in value):
            raise ValueError("Probe evidence cannot be replaced or frozen under another reservation")
        value["compatibility_probe_evidence"] = {"finished_at": manifest["finished_at"],
                                                "evidence_sha256": probe_evidence_sha256(folder)}
        stream.seek(0)
        stream.truncate()
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def _prior_formal_matrix(old):
    expected = {(case, repeat) for case in CASES for repeat in (1, 2)}
    formal = [row for row in old if row["mode"] == "formal"]
    if len(formal) != 54 or {row["batch"] for row in formal} != {1, 2, 3}:
        raise ValueError("The staged budget follows three complete recorded formal batches")
    for batch in (1, 2, 3):
        rows = [(row["case"], row["repeat"]) for row in formal if row["batch"] == batch]
        if len(rows) != 18 or set(rows) != expected:
            raise ValueError("The original formal matrices cannot be replaced or reset")


def checked_probe_gate(value, authorization, execution, review_path):
    """Verify frozen software evidence AND the independent assistant's review."""
    _validate_staged_authorization(authorization)
    probe = value.get("compatibility_probe") or {}
    if (probe.get("authorization") != authorization or probe.get("execution_identity") != execution
            or authorization["scope"] != "probe_then_formal4"):
        raise ValueError("Formal4 requires the same authorized probe candidate and configuration")
    folder = Path(probe["output_directory"])
    if review_path is None or review_path.resolve().is_relative_to(folder.resolve()):
        raise ValueError("An independent review outside the frozen probe is required")
    originals = probe_evidence_sha256(folder)
    if (value.get("compatibility_probe_evidence") or {}).get("evidence_sha256") != originals:
        raise ValueError("The complete probe originals must match their terminated ledger freeze")
    review_raw = review_path.read_bytes()
    review = json.loads(review_raw)
    manifest = json.loads((folder / "manifest.json").read_text())
    entry = folder / "M01-1"
    receipt = json.loads((entry / "receipt.json").read_text())
    judgment = json.loads((entry / "judgment.json").read_text())
    report = json.loads((entry / "report.json").read_text())
    fixture = json.loads((entry / "fixture.json").read_text())
    calls = receipt.get("calls", [])
    audit = judgment.get("audit", {})
    if (not manifest.get("finished_at") or manifest.get("mode") != "compatibility_probe"
            or manifest.get("execution_identity") != execution
            or manifest.get("staged_budget") != probe
            or manifest.get("matrix") != [{"case": "M01", "repeat": 1}]
            or manifest.get("source_tree_unchanged_during_run") is not True
            or manifest.get("execution_identity_unchanged_during_run") is not True
            or manifest.get("results") != [receipt]
            or not receipt.get("finished_at") or receipt.get("error_type")
            or receipt.get("case") != "M01" or receipt.get("repeat") != 1
            or receipt.get("model_released") is not True or receipt.get("judgment_status") != "completed"
            or fixture.get("case") != "M01" or fixture.get("version") != VERSION
            or receipt.get("actual_call_count") != len(calls) or len(calls) not in (1, 2)
            or judgment.get("status") != "completed" or judgment.get("target_id") != CHEST
            or audit.get("model") != execution["model"] or audit.get("model_calls") != len(calls)
            or len(audit.get("attempts", [])) != len(calls)
            or audit.get("report_repairs_used") != len(calls) - 1
            or not 0 < audit.get("report_budget_seconds", 0) <= 120
            or audit["attempts"][-1].get("publication_valid") is not True
            or report.get("report_id") != receipt.get("report_id")
            or report.get("muscle_judgments") != [judgment]
            or report.get("markdown") != (entry / "month.md").read_text()):
        raise ValueError("The probe must finish with a complete guarded model report")
    for number, call in enumerate(calls, 1):
        from healthzip.ai.muscle_selection_input import selection_prompt, selection_schema

        request_raw = (entry / f"request-{number}.json").read_bytes()
        request = json.loads(request_raw)
        packet = json.loads(next(message["content"] for message in request["messages"] if message["role"] == "user"))
        raw = (entry / f"response-{number}.txt").read_text()
        attempt = json.loads((entry / f"attempt-{number}.json").read_text())
        if (call.get("real_outbound") is not True
                or attempt != call
                or not 0 < call.get("timeout_seconds", 0) <= 120
                or hashlib.sha256(request_raw).hexdigest() != call.get("wire_sha256")
                or request.get("response_format") != selection_schema(packet)
                or request.get("model") != execution["model"]["model"]
                or request["messages"][0].get("content") != selection_prompt(packet["case"])
                or hashlib.sha256(raw.encode()).hexdigest() != call.get("response_sha256")
                or audit["attempts"][number - 1].get("response_raw") != raw):
            raise ValueError("Every probe attempt must retain its original response")
        if number == len(calls) and response_structure(request, raw).get("schema_valid") is not True:
            raise ValueError("The final probe response must satisfy its complete schema")
    if (review.get("version") != "monthly-v3-probe-semantic-review-1"
            or review.get("review_identity") != "independent_assistant_semantic_review_not_human_or_professional_training_review"
            or not isinstance(review.get("reviewer_task"), str) or not review["reviewer_task"].strip()
            or not isinstance(review.get("findings"), list) or not review["findings"]
            or not all(isinstance(finding, str) and finding.strip() for finding in review["findings"])
            or review.get("reviewed_report_id") != report["report_id"]
            or review.get("source_tree_sha256") != execution["source_tree_sha256"]
            or review.get("evidence_sha256") != originals
            or any(review.get(field) != "pass" for field in
                   ("final_structure", "original_references", "publication_guard", "complete_semantics"))):
        raise ValueError("The complete independently reviewed probe evidence must pass unchanged")
    return {"review_path": str(review_path.resolve()), "review_sha256": hashlib.sha256(review_raw).hexdigest(),
            "evidence_sha256": originals, "reviewed_report_id": report["report_id"]}


def reserve_requests(ledger, mode, entries, batch, *, additional_authorization=None,
                     staged_authorization=None, execution=None, probe_output=None, probe_review=None):
    if mode not in {"facts", "diagnostic", "formal", "compatibility_probe"}:
        raise ValueError("Unknown model budget mode")
    if staged_authorization is not None:
        _validate_staged_authorization(staged_authorization)
        if additional_authorization is not None or not (mode == "compatibility_probe" or mode == "formal" and batch == 4):
            raise ValueError("The staged instruction applies only to one probe and conditional formal4")
        if (staged_authorization["ai_contract_sha256"] != ai_contract_digest()
                or staged_authorization["prompt_version"] != PROMPT_VERSION
                or not execution or execution != {
                    **_execution_sources(), "model": execution.get("model"),
                    "public_sources": _public_source_snapshot(Path(execution["public_sources"]["directory"]))}):
            raise ValueError("The user instruction must match the current AI contract")
    elif additional_authorization is None and (mode == "compatibility_probe" or mode == "formal" and batch == 4):
        raise ValueError("An actual new user instruction is required for the probe or formal4")
    if mode == "facts":
        return
    if additional_authorization is not None:
        _validate_additional_formal_authorization(additional_authorization)
        if mode != "formal" or batch != 3:
            raise ValueError("An additional authorization applies only to the complete third formal batch")
    ledger.parent.mkdir(parents=True, exist_ok=True)
    with ledger.open("a+", encoding="utf-8") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        stream.seek(0)
        existing = stream.read()
        value = json.loads(existing) if existing else {"version": VERSION, "reservations": []}
        old = value["reservations"]
        staged = None
        if mode == "compatibility_probe":
            if entries != [("M01", 1)] or batch != 0 or probe_output is None:
                raise ValueError("The compatibility probe is exactly one fresh M01 request")
            if probe_output.exists():
                raise FileExistsError("The compatibility probe requires a fresh output directory")
            if any(row["mode"] == "compatibility_probe" for row in old) or "compatibility_probe" in value:
                raise ValueError("The compatibility probe has already been reserved; failure cannot reclaim it")
            _prior_formal_matrix(old)
            _validate_additional_formal_authorization(value.get("additional_formal_authorization"))
            staged = {"authorization": staged_authorization, "execution_identity": execution,
                      "output_directory": str(probe_output.resolve())}
            value["compatibility_probe"] = staged
        if mode == "diagnostic" and sum(row["mode"] == mode for row in old) + len(entries) > 12:
            raise ValueError("The v3 budget permits at most 12 diagnostic report requests")
        if mode == "formal":
            extra = batch == 3 and additional_authorization is not None
            fourth = batch == 4 and staged_authorization is not None
            if batch not in (1, 2) and not extra and not fourth:
                raise ValueError("The v3 budget permits formal batches 1 and 2 only")
            if any(row["mode"] == mode and row["batch"] == batch for row in old):
                raise ValueError("A formal batch has already been reserved; results cannot be overwritten")
            count = sum(row["mode"] == mode for row in old)
            if fourth:
                _prior_formal_matrix(old)
                if sum(row["mode"] == "compatibility_probe" for row in old) != 1:
                    raise ValueError("Formal4 requires the one recorded compatibility probe")
                gate = checked_probe_gate(value, staged_authorization, execution, probe_review)
                staged = {"authorization": staged_authorization, "execution_identity": execution, "probe_gate": gate}
                value["conditional_formal4"] = staged
            if extra and (count != 36 or {row["batch"] for row in old if row["mode"] == mode} != {1, 2}):
                raise ValueError("The additional batch follows two complete original reservations")
            if len(entries) != 18 or count + 18 > (72 if fourth else 54 if extra else 36):
                raise ValueError("A formal batch is exactly 18 requests; at most two whole batches")
            if extra or fourth:
                expected = {(case, repeat) for case in CASES for repeat in (1, 2)}
                if len(set(entries)) != 18 or set(entries) != expected:
                    raise ValueError("The additional batch must retain the complete original matrix")
                if extra:
                    value["additional_formal_authorization"] = additional_authorization
        old.extend({"mode": mode, "case": case, "repeat": repeat, "batch": batch,
                    "reserved_at": stamp()} for case, repeat in entries)
        if staged is not None:
            diagnostic = sum(row["mode"] == "diagnostic" for row in old)
            probes = sum(row["mode"] == "compatibility_probe" for row in old)
            staged["reserved_counts"] = {"original_diagnostic": diagnostic, "additional_compatibility_probe": probes,
                                         "diagnostic_class_total": diagnostic + probes,
                                         "formal": sum(row["mode"] == "formal" for row in old)}
        stream.seek(0)
        stream.truncate()
        stream.write(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
        stream.flush()
        return staged


def generate_case(folder, case, repeat, config, sources):
    folder.mkdir()
    calls = []

    def actual(endpoint, settings, payload, timeout):
        if CASES[case].get("reordered"):
            payload = reorder_payload(payload)
        number = len(calls) + 1
        request_bytes = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
        semantic_bytes = json.dumps(_normalized_payload(payload), ensure_ascii=False,
                                    sort_keys=True, allow_nan=False).encode()
        call = {"number": number, "started_at": stamp(), "timeout_seconds": timeout,
                "wire_sha256": hashlib.sha256(request_bytes).hexdigest(),
                "semantic_sha256": hashlib.sha256(semantic_bytes).hexdigest(),
                "real_outbound": True}
        calls.append(call)
        (folder / f"request-{number}.json").write_bytes(request_bytes)
        started = perf_counter()
        try:
            response = _send(endpoint, settings, payload, timeout)
            content = response.content
            text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False, allow_nan=False)
            (folder / f"response-{number}.txt").write_text(text, encoding="utf-8")
            call.update(response_sha256=hashlib.sha256(text.encode()).hexdigest(),
                        response_characters=len(text), finish_reason=response.finish_reason, usage=response.usage)
            call["structure"] = response_structure(payload, text)
            call["json_object"] = call["structure"]["json_object"]
            return response
        except Exception as exc:
            call["error_type"] = type(exc).__name__
            raise
        finally:
            call.update(finished_at=stamp(), seconds=round(perf_counter() - started, 3))
            write_json(folder / f"attempt-{number}.json", call)

    provider = MuscleJudgmentClient(config, transport=actual) if config else None
    request = JudgmentRequest(provider, NetworkConsent(True).grant()) if provider else None
    knowledge = folder / "knowledge"
    registered = seed_public_judgment_knowledge(knowledge, endpoint=provider.endpoint, sources=sources) if provider else []
    started_at = stamp()
    with closing(Repository(folder / "synthetic.sqlite3")) as repo:
        fixture = seed_monthly_v3(repo, case)
        write_json(folder / "fixture.json", fixture)
        start = perf_counter()
        progress = []
        report = create_report(repo, fixture["analysis"], period="month", report_month=REPORT_MONTH,
            knowledge_root=knowledge, judgment_request=request, include_details=True,
            request_id=f"monthly-v3-{case}-{repeat}",
            progress=lambda stage: progress.append({"stage": stage, "seconds": round(perf_counter() - start, 3)}))
        elapsed = perf_counter() - start
        judgment = read_muscle_judgment(repo, report, CHEST)
        (folder / "month.md").write_text(report["markdown"], encoding="utf-8")
        write_json(folder / "report.json", report)
        write_json(folder / "judgment.json", judgment)
        before = len(calls)
        reopened = load_report(repo, report["report_id"])
        same = reopened["markdown"].encode() == report["markdown"].encode() and len(calls) == before
        if not same:
            raise AssertionError("Historical reopening changed content or made a model call")
    released = isinstance(judgment, dict) and judgment.get("status") == "completed"
    receipt = {"case": case, "repeat": repeat, "title": CASES[case]["title"],
               "synthetic_only": True, "fixture_version": VERSION, "started_at": started_at,
               "finished_at": stamp(), "report_id": report["report_id"], "generation_seconds": round(elapsed, 3),
               "progress": progress, "model": provider.identity if provider else None,
               "source_registration": registered, "calls": calls, "actual_call_count": len(calls),
               "model_released": released, "judgment_status": judgment.get("status") if judgment else None,
               "judgment_reason": judgment.get("reason_code") if judgment else None,
               "reopen_identical_and_zero_model_calls": same,
               "independent_semantic_review": {"status": "pending", "reviewer_kind": None},
               "acceptance_complete": False}
    write_json(folder / "receipt.json", receipt)
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--mode", choices=("facts", "diagnostic", "formal", "compatibility_probe"), default="facts")
    parser.add_argument("--cases", nargs="+", choices=tuple(CASES))
    parser.add_argument("--batch", type=int)
    parser.add_argument("--schema", action="store_true")
    parser.add_argument("--format", choices=("json", "schema", "selection"),
                        help="Explicit client format; omitted preserves the configured format")
    parser.add_argument("--ledger", type=Path, default=Path(".local/monthly-report-v3/model-budget.json"))
    parser.add_argument("--additional-formal-authorization", type=Path,
                        help="Audit receipt of an actual user instruction for batch 3 only; default cap remains two")
    parser.add_argument("--staged-model-authorization", type=Path,
                        help="Actual new user instruction for one M01 probe, optionally then conditional formal4")
    parser.add_argument("--probe-review", type=Path,
                        help="Independent complete semantic review of the frozen probe; formal4 only")
    parser.add_argument("--first-formal-ui", action="store_true",
                        help="Use the real isolated UI for M01-1 within the same complete formal reservation")
    parser.add_argument("--ui-width", type=int, default=1440)
    parser.add_argument("--sources", type=Path, default=Path("/dev/shm/healthzip-muscle-judgment-run/public-sources"))
    args = parser.parse_args()
    args.batch = args.batch if args.batch is not None else (0 if args.mode == "compatibility_probe" else 1)
    if args.output.exists():
        raise FileExistsError("Use a fresh output directory; frozen receipts cannot be overwritten")
    if args.mode == "formal" and args.cases:
        raise ValueError("Formal verification always runs the whole fixed nine-case matrix")
    if args.first_formal_ui and args.mode != "formal":
        raise ValueError("--first-formal-ui applies only to a complete formal batch")
    if args.mode == "compatibility_probe" and (args.cases or args.batch != 0
            or args.schema or args.format not in (None, "selection")):
        raise ValueError("The compatibility probe is one fixed M01 selection-format request")
    if args.mode == "formal" and args.batch == 4 and (not args.first_formal_ui or args.format not in (None, "selection")
                                                     or args.schema):
        raise ValueError("Formal4 requires the first real UI entry and selection format")
    selected = ["M01"] if args.mode == "compatibility_probe" else args.cases or list(CASES)
    repeats = 2 if args.mode == "formal" else 1
    entries = [(case, repeat) for case in selected for repeat in range(1, repeats + 1)]
    if args.schema and args.format not in (None, "schema"):
        raise ValueError("--schema cannot be combined with another --format")
    authorization = additional_formal_authorization(args.additional_formal_authorization)
    staged_authorization = staged_model_authorization(args.staged_model_authorization)
    if (args.mode == "compatibility_probe" or args.mode == "formal" and args.batch == 4) and staged_authorization is None:
        raise ValueError("An actual new user instruction is required for the probe or formal4")
    if args.probe_review is not None and not (args.mode == "formal" and args.batch == 4):
        raise ValueError("A probe review applies only to conditional formal4")
    if authorization is not None and (args.mode != "formal" or args.batch != 3):
        raise ValueError("An additional authorization applies only to the complete third formal batch")
    selected_format = "selection" if staged_authorization is not None else args.format
    config = configured_loopback(schema=args.schema, response_format=selected_format) if args.mode != "facts" else None
    execution = execution_identity(config, args.sources) if staged_authorization is not None and config else None
    reservation = reserve_requests(args.ledger, args.mode, entries, args.batch, additional_authorization=authorization,
                                   staged_authorization=staged_authorization, execution=execution,
                                   probe_output=args.output if args.mode == "compatibility_probe" else None,
                                   probe_review=args.probe_review)
    args.output.mkdir(parents=True)
    result = {"version": VERSION, "synthetic_only": True, "mode": args.mode, "batch": args.batch,
              "started_at": stamp(), "code_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
              "tracked_worktree": subprocess.check_output(["git", "diff", "--stat"], text=True),
              "source_tree_sha256": source_tree_digest(),
              "matrix": [{"case": case, "repeat": repeat} for case, repeat in entries],
              "first_formal_ui": args.first_formal_ui,
              "execution_identity": execution, "staged_budget": reservation,
              "budgets": {"report_model_seconds": min(config.timeout_seconds, 120) if config else None,
                          "additional_repairs_per_report": 1, "diagnostic_reports_total": 12,
                          "original_diagnostic_reports_total": 12,
                          "additional_compatibility_probe_reports": 1 if reservation else 0,
                          "diagnostic_class_reports_total": 13 if reservation else 12,
                          "formal_reports_per_batch": 18,
                          "formal_batches_total": 4 if args.batch == 4 and reservation else 3 if authorization else 2,
                          "original_formal_batches_total": 2, "additional_authorization": authorization},
              "results": []}
    write_json(args.output / "manifest.json", result)
    for case, repeat in entries:
        folder = args.output / f"{case}-{repeat}"
        try:
            if args.first_formal_ui and (case, repeat) == ("M01", 1):
                from tools.monthly_report_v3_real_browser import generate_formal_ui_case

                receipt = generate_formal_ui_case(folder, config, args.sources, args.ledger,
                                                  args.batch, width=args.ui_width)
            else:
                receipt = generate_case(folder, case, repeat, config, args.sources)
        except Exception as exc:
            folder.mkdir(exist_ok=True)
            attempts = [json.loads(path.read_text(encoding="utf-8")) for path in sorted(folder.glob("attempt-*.json"))]
            message = str(exc)
            if config and config.api_key:
                message = message.replace(config.api_key, "[redacted]")
            saved = folder / "receipt.json"
            frozen = json.loads(saved.read_text(encoding="utf-8")) if saved.is_file() else {}
            receipt = {**frozen, "case": case, "repeat": repeat, "error_type": type(exc).__name__,
                       "error": message, "calls": attempts, "actual_call_count": len(attempts),
                       "acceptance_complete": False}
            write_json(folder / "generation-error.json", receipt)
        result["results"].append(receipt)
        write_json(args.output / "manifest.json", result)
        print(json.dumps({key: receipt.get(key) for key in (
            "case", "repeat", "generation_seconds", "actual_call_count", "judgment_status", "error_type")}), flush=True)
    result["finished_at"] = stamp()
    result["source_tree_sha256_after"] = source_tree_digest()
    result["source_tree_unchanged_during_run"] = result["source_tree_sha256"] == result["source_tree_sha256_after"]
    if execution is not None:
        result["execution_identity_after"] = execution_identity(config, args.sources)
        result["execution_identity_unchanged_during_run"] = result["execution_identity_after"] == execution
    result["released_reports"] = sum(bool(row.get("model_released")) for row in result["results"])
    result["independent_review_status"] = "pending"
    result["acceptance_complete"] = False
    write_json(args.output / "manifest.json", result)
    if args.mode == "compatibility_probe":
        freeze_probe_evidence(args.ledger, args.output, execution)


if __name__ == "__main__":
    main()
