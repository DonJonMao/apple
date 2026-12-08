"""Read an actual prior-version review with the new product and verify its ledger bytes."""
import argparse
import hashlib
import json
import os
import subprocess
import sys
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from healthzip.db.repository import Repository
from healthzip.training import service as training_service
from healthzip.training import session_review
from healthzip.training.semantics import timestamp
from healthzip.training.service import TrainingService
from tests.f1f4_target_fixture import issue_target_review, seed_target_history, two_action_history

CUTOFF = datetime.fromisoformat("2026-11-22T22:00:00+08:00")


def packet(repo, session_id, review_id, *, knowledge_root):
    review = session_review.load_review(repo, session_id, review_id)
    row = repo.one("SELECT result_json FROM training_event WHERE event_id=? AND user_id='local'", (review_id,))
    assert json.loads(row[0])["review"] == review
    binding = session_review.review_state(repo, session_id, knowledge_root=knowledge_root)
    assert binding["status"] == "locked" and binding["review"] == review
    ledger = [tuple(row) for row in repo.rows("SELECT event_id,result_json FROM training_event ORDER BY rowid")]
    return {"review_id": review_id, "session_id": session_id, "schema_version": review["schema_version"],
            "cutoff": review["cutoff_time"], "target": review["target_performance"]["targets"][0],
            "binding_kind": binding["boundary"]["kind"], "binding_receipt": binding["binding"]["receipt_event_id"],
            "frozen_event_sha256": hashlib.sha256(row[0].encode()).hexdigest(),
            "training_event_count": len(ledger), "training_event_sha256": hashlib.sha256(
                json.dumps(ledger, ensure_ascii=False).encode()).hexdigest()}


def issue(database):
    template, _ = seed_target_history(database, CUTOFF, two_action_history())
    review = issue_target_review(database, template, CUTOFF)
    assert review["schema_version"] == "session-pretraining-review-1.0.0"
    start = CUTOFF + timedelta(minutes=1)

    def stamp(value=None):
        return timestamp(value) if value is not None else start.isoformat()

    with closing(Repository(database)) as repo, patch.object(training_service, "timestamp", stamp):
        svc = TrainingService(repo)
        action = svc.get_session(review["session_id"])["exercises"][0]
        first = action["sets"][0]
        svc.edit_set(first["set_uuid"], {"started_at": stamp(), "completion_state": "in_progress"},
                     base_revision=first["revision"])
        return packet(repo, review["session_id"], review["review_id"], knowledge_root=database.parent / "knowledge")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sign", type=Path)
    parser.add_argument("--issuer", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.sign:
        print(json.dumps(issue(args.sign), ensure_ascii=False))
        return
    if args.issuer is None or args.output is None:
        parser.error("--issuer and --output are required to check a previous signer")
    code = Path(__file__).resolve().parents[2]
    with TemporaryDirectory(prefix="synthetic-f4-replay-") as directory:
        database = Path(directory) / "synthetic.sqlite3"
        source = args.issuer.resolve()
        output = subprocess.check_output([sys.executable, str(Path(__file__).resolve()), "--sign", str(database)],
            cwd=directory, text=True, env={**os.environ, "PYTHONPATH": f"{source / 'src'}:{code}"})
        original = json.loads(output)
        with closing(Repository(database)) as repo:
            opened = packet(repo, original["session_id"], original["review_id"], knowledge_root=database.parent / "knowledge")
        assert original == opened
    args.output.parent.mkdir(parents=True, exist_ok=True)
    reader = Path(session_review.__file__).resolve().parents[3]
    args.output.write_text(json.dumps({"synthetic_only": True,
        "issuer_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source, text=True).strip(),
        "reader_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=reader, text=True).strip(),
        "reader_schema_version": session_review.VERSION, "read_same_frozen_review": True, "old_review": opened},
        ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
