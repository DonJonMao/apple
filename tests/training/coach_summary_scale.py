"""Measure two signed report targets in existing personal and million-row synthetic fixtures."""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from contextlib import ExitStack, closing
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from healthzip.ai.client import AIConfig
from healthzip.ai.consent import NetworkConsent
from healthzip.ai.muscle_judgment import MuscleJudgmentClient
from healthzip.db.repository import Repository
from healthzip.knowledge import KnowledgeWorkbench
from healthzip.workflows.coach_summary import summary_markdown
from healthzip.workflows.muscle_judgment import JudgmentRequest
from healthzip.workflows.period_report import create_report, load_report
from tests.muscle_judgment_fixture import (
    BACK,
    CHEST,
    PULLDOWN,
    ROW,
    ZONE,
    _session,
    seed_judgment_user,
)
from tests.muscle_judgment_knowledge_fixture import ENDPOINT, seed_muscle_judgment_knowledge
from tests.muscle_judgment_selection_fixture import controlled_selection_response

FIXTURES = {"synthetic-1000000", "synthetic-personal-two-years-27112026"}
CUTOFF = "2026-11-22T00:00:00+08:00"
TABLES = ("health_sample", "strength_set", "source_revision")


def measure(source, output):
    output.mkdir()
    database = output / "synthetic.sqlite3"
    knowledge = output / "knowledge"
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as original:
        (fixture,), = original.execute("SELECT file_sha256 FROM import_batch").fetchall()
        assert fixture in FIXTURES
        with closing(sqlite3.connect(database)) as copied:
            original.backup(copied)
    with ExitStack() as clock:
        for module in ("healthzip.knowledge.store", "healthzip.knowledge.core",
                       "healthzip.knowledge.muscle_judgment", "tests.muscle_judgment_knowledge_fixture"):
            clock.enter_context(patch(module + ".now", return_value="2026-10-01T00:00:00+00:00"))
        seed_muscle_judgment_knowledge(knowledge)
    calls, previews, progress = [], [], []
    started = None

    def answer(_, __, request, timeout):
        case = json.loads(request["messages"][1]["content"])["case"]
        title = case["target"]
        direction = "declining" if "背" in title else "improving"
        response = controlled_selection_response(request, direction=direction)
        calls.append({"target": title, "seconds_since_start": round(perf_counter() - started, 4),
                      "effective_request_budget_seconds": timeout})
        return response

    consent = NetworkConsent(True)
    client = MuscleJudgmentClient(AIConfig(ENDPOINT, "controlled", "synthetic", muscle_judgment_selection=True),
                                  transport=answer)
    runtime = JudgmentRequest(client, consent.grant())
    inputs = {"cutoff_time": CUTOFF, "timezone": ZONE}
    options = {"period": "month", "knowledge_root": knowledge, "request_id": "mapped-coach-scale",
               "judgment_request": runtime}
    with closing(Repository(database)) as repo:
        seed_judgment_user(repo, fly=(None,) * 6, incline=(8, 8, 9, 9, 10, 11), incline_last_after=99)
        for day, reps in (("2026-11-03", 11), ("2026-11-10", 9), ("2026-11-17", 7)):
            _session(repo, day, {PULLDOWN: reps, ROW: reps}, order=(PULLDOWN, ROW), target=BACK,
                     representative=PULLDOWN)
        counts = {name: repo.one(f"SELECT COUNT(*) FROM {name}")[0] for name in TABLES}

        def library(root, **kwargs):
            return KnowledgeWorkbench(root, environment_kind="synthetic_test", **kwargs)

        with patch("healthzip.knowledge.KnowledgeWorkbench", library):
            started = perf_counter()

            def notify(stage):
                progress.append({"stage": stage, "seconds": round(perf_counter() - started, 4)})
                print(progress[-1], flush=True)

            def preview(summary):
                previews.append({"seconds": round(perf_counter() - started, 4),
                                 "targets": len(summary["parts"])})

            frozen = create_report(repo, inputs, **options, progress=notify, fact_preview=preview)
            first_use = round(perf_counter() - started, 4)
            start = perf_counter()
            replay = create_report(repo, inputs, **options)
            ready_replay = round(perf_counter() - start, 4)
        assert frozen == replay
        report_id = frozen["report_id"]
        summary = frozen["coach_summary"]
        targets = {row["target_id"]: row["direction"] for row in summary["parts"] if row["signed"]}
        assert targets == {CHEST: "进步", BACK: "退步"}, (targets, frozen.get("muscle_judgments"))
        assert len(calls) == 2 and previews[0]["targets"] == 2

    with closing(Repository(database)) as repo:
        start = perf_counter()
        reopened = load_report(repo, report_id)
        reopen = round(perf_counter() - start, 4)
        assert len(calls) == 2 and reopened["coach_summary"] == summary
        assert reopened["markdown"].encode() == frozen["markdown"].encode()
        assert {name: repo.one(f"SELECT COUNT(*) FROM {name}")[0] for name in TABLES} == counts
    receipt = {"fixture": fixture, "synthetic_only": True, "provider": "controlled_in_process",
               "cutoff": CUTOFF, "display_count_months": 6, "records": counts, "targets": targets,
               "first_use_seconds": first_use, "first_facts_ready": previews[0], "controlled_answer_times": calls,
               "both_signed_available_in_loaded_report_seconds": first_use, "timed_out_targets": 0,
               "same_request_replay_seconds": ready_replay, "fresh_connection_reopen_seconds": reopen,
               "extra_calls_after_reopen": 0, "progress": progress,
               "brief_bytes": len(summary_markdown(summary, report_id).encode()),
               "full_sha256": hashlib.sha256(frozen["markdown"].encode()).hexdigest()}
    (output / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    print(receipt, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--synthetic", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    measure(args.synthetic, args.output)
