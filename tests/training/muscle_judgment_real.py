"""One real model request on each preregistered synthetic muscle-judgment case."""
from __future__ import annotations

import argparse
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from pathlib import Path
from time import perf_counter
from unittest.mock import patch
from urllib.parse import urlsplit

from healthzip.ai.client import AIConfig
from healthzip.ai.consent import NetworkConsent
from healthzip.ai.muscle_judgment import (
    ACTION_TYPES,
    CHANGE_TYPES,
    CONFIDENCE,
    DIRECTIONS,
    JUDGMENT_SCOPES,
    RECORD_FIELDS,
    MuscleJudgmentClient,
    _send,
)
from healthzip.db.repository import Repository
from healthzip.knowledge import KnowledgeWorkbench
from healthzip.knowledge.muscle_judgment import set_muscle_judgment_permission
from healthzip.training import session_review
from healthzip.training.semantics import timestamp
from healthzip.training.service import TrainingService
from healthzip.workflows.muscle_judgment import JudgmentRequest
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_muscle_judgment
from tests.muscle_judgment_fixture import (
    BACK,
    BENCH,
    CHEST,
    FLY,
    INCLINE,
    MONTH_CUTOFF,
    SESSION_CUTOFF,
    UPPER_CHEST,
    WEEK_CUTOFF,
    ZONE,
    append_judgment_followup,
    seed_judgment_back_history,
    seed_judgment_user,
    training_clock,
)
from tests.muscle_judgment_public_fixture import seed_public_judgment_knowledge

CASES = {
    "J01": {"incline": (7, 8, 9, 10, 11, 12), "fly": (8, 8, 9, 9, 10, 10), "incline_last_after": 6},
    "J02": {},
    "J03": {"target": UPPER_CHEST, "incline": (12, 12, 11, 10, 9, 8), "fly": (12, 11, 10, 9, 8, 7),
            "representative": INCLINE, "alternate_bench_after": 2, "incline_last_after": 6,
            "ordinary_order": (INCLINE, BENCH, FLY)},
    "J03-target-only": {"target": UPPER_CHEST, "representative": INCLINE},
    "J03-condition-only": {"alternate_bench_after": 2},
    "J04-stable": {"bench": (9,) * 6, "incline": (10,) * 6, "fly": (12,) * 6, "incline_last_after": 6},
    "J04-conflict": {"bench": (8, 9, 10, 11, 12, 13), "incline": (13, 12, 11, 10, 9, 8), "fly": (None,) * 6,
                     "incline_last_after": 6, "representative": None},
    "J05-turn": {"bench": (8, 9, 10, 12, 10, 8), "incline": (8, 9, 11, 12, 10, 8), "incline_last_after": 6,
                 "publication_dates": ("2026-11-01", "2026-11-05", "2026-11-10", "2026-11-16", "2026-11-21", "2026-11-25")},
    "J05-single": {"incline": (None,) * 6, "fly": (None,) * 6},
    "J07-J13": {},
    "J09-without-order": {},
    "J09-without-specificity": {},
    "J12": {"through": "2026-10-01"},
    "J15-reverse": {"bench": (13, 12, 11, 10, 9, 8), "incline": (13, 12, 11, 10, 9, 8),
                    "fly": (8, 8, 8, 8, 12, 13), "alternate_fly_after": 4},
    "J15-stable": {"bench": (9,) * 6, "incline": (10,) * 6, "fly": (12,) * 6},
}
ABLATIONS = {"J09-without-order": "order", "J09-without-specificity": "specificity"}


def _output_schema(packet=None):
    def obj(fields):
        return {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}

    def array(items, max_items=12):
        return {"type": "array", "items": items, "maxItems": max_items}

    def optional(value):
        return {"anyOf": [value, {"type": "null"}]}

    text = {"type": "string"}
    case = (packet or {}).get("case", {})
    methods = [alias for source in (packet or {}).get("sources", {}).values() for alias in source["method_claims"]]

    def aliases(values):
        return {"enum": list(values)} if values else text

    description = {"type": "string", "minLength": 3, "maxLength": 28} if packet else text
    method_alias = aliases(methods)
    statement = obj({"text": description,
                     "records": array(aliases(list(case.get("records", ())) + list(case.get("body", ()))), 8 if packet else 12),
                     "sources": array(method_alias, 5)})
    schema = obj({
        "direction": {"enum": DIRECTIONS}, "confidence": {"enum": CONFIDENCE},
        "judgment_scope": {"enum": JUDGMENT_SCOPES}, "summary": statement,
        "support": array(statement, 1 if packet else 4), "counterevidence": array(statement, 1 if packet else 4),
        "recent": optional(statement), "transition": optional(statement),
        "change": optional(obj({"status": {"enum": CHANGE_TYPES}, "statement": statement})),
        "sensitivity": statement, "methods": array(obj({"source": method_alias, "text": description}), 5),
        "next_step": obj({"action_ref": aliases(case.get("action_options")), "kind": {"enum": ACTION_TYPES},
                         "condition": description, "record": array({"enum": RECORD_FIELDS}, 5),
                         "would_support": description, "would_weaken": description,
                         "candidate_ref": ({"type": "null"} if packet and not case.get("numeric_options")
                                           else optional(aliases(case.get("numeric_options"))))}),
    })
    return {"type": "json_schema", "json_schema": {"name": "muscle_judgment", "strict": True, "schema": schema}}


def main_case(folder, case, config, sources, *, schema_profile, diagnostic_timeout):
    folder.mkdir()
    calls = []

    def actual(endpoint, settings, payload, timeout):
        started = perf_counter()
        receipt = {"request_sha256": hashlib.sha256(payload["messages"][1]["content"].encode()).hexdigest()}
        calls.append(receipt)
        try:
            if schema_profile != "off":
                packet = json.loads(payload["messages"][1]["content"]) if schema_profile == "bounded" else None
                payload = {**payload, "response_format": _output_schema(packet)}
            answer = _send(endpoint, settings, payload, diagnostic_timeout or timeout)
            receipt["response_sha256"] = hashlib.sha256(answer.encode()).hexdigest()
            receipt["response_chars"] = len(answer)
            (folder / f"first-response-{len(calls)}.json").write_text(answer)
            return answer
        except (OSError, ValueError, KeyError) as exc:
            receipt["error_type"] = type(exc).__name__
            raise
        finally:
            receipt["seconds"] = round(perf_counter() - started, 3)

    provider = MuscleJudgmentClient(config, transport=actual)
    authority = NetworkConsent(True)
    request = JudgmentRequest(provider, authority.grant())
    knowledge = folder / "knowledge"
    registered = seed_public_judgment_knowledge(knowledge, endpoint=provider.endpoint, sources=sources)
    if topic := ABLATIONS.get(case):
        with closing(KnowledgeWorkbench(knowledge)) as library:
            for entry in (item for item in registered if item["topic"] == topic):
                for span_id in entry["span_sha256"]:
                    set_muscle_judgment_permission(library, span_id, endpoint=provider.endpoint,
                        reviewer="isolated ablation operator", rationale="Remove only this comparison method.",
                        model_input=False, commercial=True)
    with closing(Repository(folder / "synthetic.sqlite3")) as repo:
        seeded = seed_judgment_user(repo, **CASES[case])
        target = BACK if case == "J12" else CASES[case].get("target", CHEST)
        if target == BACK:
            seed_judgment_back_history(repo)
        period = "month" if case == "J05-turn" else "week"
        receipts = []

        def issue_period(kind):
            started = perf_counter()
            info = {"cutoff_time": WEEK_CUTOFF if kind == "week" else MONTH_CUTOFF, "timezone": ZONE}
            report = create_report(repo, info, period=kind, knowledge_root=knowledge, judgment_request=request,
                                   request_id=f"isolated-real-model-{kind}")
            judgment = read_muscle_judgment(repo, report, target)
            (folder / f"signed-{kind}.md").write_text(report["markdown"])
            return report, {"entry": kind, "seconds": round(perf_counter() - started, 3),
                            "identity": report["report_id"], "judgment": judgment}

        report, receipt = issue_period(period)
        receipts.append(receipt)
        if case == "J07-J13":
            _, receipt = issue_period("month")
            receipts.append(receipt)
            before = len(calls)
            saved = append_judgment_followup(repo)
            assert len(calls) == before
            at = datetime.fromisoformat(SESSION_CUTOFF)
            with training_clock(at), patch.object(session_review, "timestamp",
                    lambda value=None: timestamp(value) if value is not None else at.isoformat()):
                session = TrainingService(repo).start_session(template_id=seeded["templates"][target])
                captured = session_review.capture_request(repo, session["id"], request_id="isolated-real-model-review",
                    knowledge_root=knowledge, judgment_request=request)
                before_review = perf_counter()
                issued = session_review.issue_review(repo, captured, judgment_request=request)
            receipts.append({"entry": "pretraining", "seconds": round(perf_counter() - before_review, 3),
                "identity": issued.get("review_id"), "judgment": ((issued.get("review") or {}).get("muscle_judgments") or [None])[0],
                "new_actual_ids": [row["set_uuid"] for row in saved.values()], "saving_model_calls": 0})
            before = len(calls)
            reopened = load_report(repo, report["report_id"])
            assert reopened["markdown"].encode() == report["markdown"].encode() and len(calls) == before
    output = {"case": case, "synthetic_only": True, "real_loopback_model": provider.identity, "installed_sources": registered,
              "revoked_topic": ABLATIONS.get(case),
              "response_format": "json_object" if schema_profile == "off" else f"json_schema:{schema_profile}",
              "diagnostic_only_transport_timeout_seconds": diagnostic_timeout,
              "receipts": receipts, "calls": calls}
    (folder / "receipt.json").write_text(json.dumps(output, ensure_ascii=False, indent=2)+"\n")
    print(json.dumps({"case": case, "calls": len(calls), "states": [((row["judgment"] or {}).get("status"),
                      (row["judgment"] or {}).get("direction"), (row["judgment"] or {}).get("reason_code"))
                      for row in receipts]}, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--public-sources", type=Path, required=True)
    parser.add_argument("--case", choices=CASES, action="append")
    parser.add_argument("--workers", type=int, default=1, choices=(1, 2))
    parser.add_argument("--schema-profile", choices=("off", "shape", "bounded"), default="off",
                        help="Use backend-constrained JSON in this validation lane only")
    parser.add_argument("--diagnostic-timeout", type=int, choices=(240, 360),
                        help="Allow slow inference for diagnosis; does not certify production latency")
    args = parser.parse_args()
    config = AIConfig.from_env()
    if not config or urlsplit(config.base_url).hostname not in {"127.0.0.1", "localhost", "::1"}:
        parser.error("configure a real dedicated loopback model through the existing AI environment settings")
    args.output.mkdir(parents=True)
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(main_case, args.output / case, case, config, args.public_sources,
                               schema_profile=args.schema_profile, diagnostic_timeout=args.diagnostic_timeout)
                   for case in (args.case or CASES)]
        for future in futures:
            future.result()


if __name__ == "__main__":
    main()
