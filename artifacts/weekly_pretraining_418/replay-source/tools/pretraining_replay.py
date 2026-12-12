"""Issue both revisions against synthetic ledgers. No model client or user database is opened."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from healthzip.db.repository import Repository
from healthzip.training import session_review
from healthzip.training.service import TrainingService
from tests.integration.test_monthly_followup_handoff import CHECK, _ready, _save_state
from tests.monthly_report_v3_fixture import seed_monthly_v3
from tests.muscle_judgment_fixture import BENCH, CHEST, INCLINE, seed_judgment_user, training_clock

ASC, DESC, LEVEL = (10, 11, 12), (9, 8, 7), (8, 8, 8)
HISTORY = {"rise": (ASC,) * 3, "fall": (DESC,) * 3, "equal": (LEVEL,) * 3,
           "mixed": (ASC, DESC, LEVEL), "partial": (ASC, (None, None, 7), DESC),
           "turn": ((9, 12, 8),) * 3, "level_last": ((9, 8, 8),) * 3}


def _ledger(repo, identity):
    return repo.one("SELECT result_json FROM training_event WHERE event_id=? AND user_id='local' "
                    "AND action='issue_session_pretraining_review'", (identity,))[0].encode("utf-8")


def _sign(repo, session, at, name, destination):
    sid = session["id"]
    started = perf_counter()
    with training_clock(at), patch.object(session_review, "timestamp", return_value=at):
        request = session_review.capture_request(repo, sid, request_id=name, refresh=True)
        receipt = session_review.issue_review(repo, request)
        elapsed = perf_counter() - started
        assert receipt["status"] == "ready"
        signed = receipt["review"]
        identity = signed["review_id"]
        original = _ledger(repo, identity)
        assert session_review.issue_review(repo, request)["review"] == signed
        assert session_review.load_review(repo, sid, identity) == signed
        assert _ledger(repo, identity) == original
        output = f"{name}.json.gz"
        (destination / output).write_bytes(gzip.compress(original, mtime=0))
        target = signed["target_performance"]["targets"][0]
        questions = [q for entry in signed["muscle_judgments"] for q in entry.get("observation_actions", ())]
        return {"session_id": sid, "review_id": identity, "schema_version": signed["schema_version"],
                "frozen_result_json": output, "result_sha256": hashlib.sha256(original).hexdigest(),
                "cutoff": signed["cutoff_time"], "local_issue_seconds": elapsed,
                "today_reading": signed.get("today_reading"), "target_status": target["status"],
                "target_direction": target.get("direction"),
                "per_exercise": {row["exercise_id"]: row["direction"] for row in target["exercises"]},
                "observations": {q["exercise_id"]: {"status": q["status"], "plan": q.get("plan_status"),
                    "state": q.get("local_applicability", {}).get("status"),
                    "prior": q.get("prior_observation", {}).get("source_id"), "comparison": q.get("followup")}
                    for q in questions}}


def _seed(destination, baseline):
    assert session_review.VERSION == "session-pretraining-review-" + ("1.4.0" if baseline else "1.5.0")
    destination.mkdir(parents=True, exist_ok=True)
    runs = {}
    for name, (bench, incline, fly) in HISTORY.items():
        with closing(Repository(name + ".db")) as repo:
            seed = seed_judgment_user(repo, publication_dates=("2026-11-16", "2026-11-21", "2026-11-25"),
                                      bench=bench, incline=incline, fly=fly)
            svc = TrainingService(repo)
            with training_clock(CHECK):
                current = svc.start_session(template_id=seed["templates"][CHEST])
            runs[name] = _sign(repo, current, CHECK, name, destination)
    with closing(Repository("m01.db")) as repo:
        seed = seed_monthly_v3(repo)
        current = TrainingService(repo).get_session(seed["plan_session_id"])
        runs["m01"] = _sign(repo, current, CHECK, "m01", destination)
    with closing(Repository("sequence.db")) as repo:
        report, current = _ready(repo)
        first = runs["initial"] = _sign(repo, current, CHECK, "initial", destination)
        original = first["observations"][BENCH]
        assert original["prior"] == report["report_id"] and original["status"] == "observed_rise"
        assert first["observations"][INCLINE]["status"] == "awaiting_observation"
        runs["refresh"] = _sign(repo, current, "2026-12-05T17:11:00+08:00", "refresh", destination)
        _save_state(repo, "2026-12-05T17:12:00+08:00", fatigue=3, pain="reported", muscle="chest")
        runs["state"] = _sign(repo, current, "2026-12-05T17:13:00+08:00", "state", destination)
        svc = TrainingService(repo)
        row = current["exercises"][0]["sets"][0]
        with training_clock("2026-12-05T17:14:00+08:00"):
            svc.update_set_target(row["set_uuid"], {**row["planned"], "load_value": 65}, base_revision=row["revision"])
        plan = runs["plan"] = _sign(repo, current, "2026-12-05T17:15:00+08:00", "plan", destination)
        with training_clock("2026-12-05T17:16:00+08:00"):
            row = svc.get_set(row["set_uuid"])
            svc.edit_set(row["set_uuid"], {"completion_state": "in_progress", "started_at": "2026-12-05T17:16:00+08:00"},
                         base_revision=row["revision"])
        assert session_review.review_state(repo, current["id"])["status"] == "locked"
        assert _ledger(repo, plan["review_id"]) == gzip.decompress((destination / plan["frozen_result_json"]).read_bytes())
    (destination / "summary.json").write_text(json.dumps(runs, ensure_ascii=False, indent=2))


def _reopen(workspace, before):
    output = []
    for state, case, database in (("locked", "plan", "sequence.db"), ("stale", "fall", "fall.db")):
        with closing(Repository(workspace / database)) as repo:
            item = before[case]
            count = repo.one("SELECT count(*) FROM training_event")[0]
            signed = session_review.load_review(repo, item["session_id"], item["review_id"])
            now = session_review.review_state(repo, item["session_id"], knowledge_root=workspace / ".local/knowledge")
            assert now["status"] == state
            assert (now["review"] == signed if state == "locked" else now["previous_review_id"] == item["review_id"])
            digest = hashlib.sha256(_ledger(repo, item["review_id"])).hexdigest()
            assert digest == item["result_sha256"] and count == repo.one("SELECT count(*) FROM training_event")[0]
            output.append({"case": case, "review_id": item["review_id"], "after_upgrade_status": state,
                           "same_sha256": digest, "unchanged_training_event_count": count})
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--sign", choices=("before", "after"))
    args = parser.parse_args()
    destination = args.output.resolve()
    if args.sign:
        _seed(destination, args.sign == "before")
        return
    if not args.baseline:
        parser.error("Specify --baseline pointing to the 4.17 source tree.")
    source = Path(__file__).resolve().parents[1]
    results = {}
    with TemporaryDirectory(prefix="healthzip-daily-synthetic-") as directory:
        for phase, root in (("before", args.baseline.resolve()), ("after", source)):
            db_dir = Path(directory) / phase
            db_dir.mkdir()
            env = {**os.environ, "PYTHONPATH": os.pathsep.join(map(str, (root / "src", root)))}
            subprocess.run([sys.executable, str(Path(__file__).resolve()), "--sign", phase, "--output",
                            str(destination / phase)], cwd=db_dir, env=env, check=True)
            results[phase] = json.loads((destination / phase / "summary.json").read_text())
        before, after = results["before"], results["after"]
        reopened = _reopen(Path(directory) / "before", before)
    assert before["rise"]["target_status"] == before["fall"]["target_status"] == "concordant"
    assert before["rise"]["today_reading"] is before["fall"]["today_reading"] is None
    assert "都提高" in after["rise"]["today_reading"]["headline"] and "都回落" in after["fall"]["today_reading"]["headline"]
    assert "12、10、8 次" in after["m01"]["today_reading"]["brief"] and after["m01"]["target_status"] == "insufficient"
    for key in ("refresh", "state", "plan"):
        assert before[key]["observations"][BENCH]["status"] == "awaiting_observation"
        assert after[key]["observations"][BENCH]["comparison"] == after["initial"]["observations"][BENCH]["comparison"]
        assert after[key]["observations"][INCLINE]["status"] == "awaiting_observation"
    assert "65 kg" in after["plan"]["today_reading"]["action"] and "60 kg" in after["plan"]["today_reading"]["followup"]
    receipt = {"synthetic_only": True, "model_calls": 0, "reopen": reopened,
               "issues_per_build": len(after), "checks_passed": True}
    (destination / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2))
    print(receipt)


if __name__ == "__main__":
    main()
