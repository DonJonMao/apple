"""Reissue the training decision matrix with the source selected via PYTHONPATH.

Run in a clean synthetic working directory. Only temporary SQLite databases are
used. The exact UTF-8 ledger JSON and human-readable reports are kept separately.
"""

import argparse
import gzip
import hashlib
import json
from contextlib import chdir, closing
from pathlib import Path
from tempfile import TemporaryDirectory

from healthzip.db.repository import Repository
from healthzip.training import session_review
from tests.pretraining_fixture_419 import CASES, scenario


def _save(path, data):
    raw = data.encode("utf-8")
    path.write_bytes(gzip.compress(raw, mtime=0) if path.suffix == ".gz" else raw)
    return {"file": path.name, "raw_sha256": hashlib.sha256(raw).hexdigest()}


def replay(repo, directory, name):
    data = scenario(repo, name)
    review = data["review"]
    reading = review["today_reading"]
    summary = {k: review[k] for k in ("review_id", "session_id", "plan_revision", "schema_version",
                                       "cutoff_time", "generated_at", "today_reading")}
    issued = repo.one("SELECT result_json FROM training_event WHERE event_id=? AND user_id='local' "
                      "AND action='issue_session_pretraining_review'", (review["review_id"],))[0]
    assert json.loads(issued)["review"] == review
    summary["ledger"] = _save(directory / f"{name}.json.gz", issued)
    summary["input"] = _save(directory / f"{name}.input.json", json.dumps(
        data["inputs"], ensure_ascii=False, indent=2))
    summary["visible"] = _save(directory / f"{name}.txt", "\n".join(
        reading[key] for key in ("headline", "action", "brief", "followup", "body", "reason", "reassess")
        if reading.get(key)))
    summary["observations"] = [{k: item.get(k) for k in ("id", "exercise", "set_position", "plan_status", "status",
                                                       "baseline", "prior_observation", "followup")}
                               for entry in review.get("muscle_judgments", []) for item in entry["observation_actions"]]
    summary["reports"] = []
    for report in data["reports"]:
        entry = {k: report[k] for k in ("period", "version", "cutoff_time", "created_at", "report_id", "content_signature")}
        entry["report"] = _save(directory / f"{name}.{report['period']}.md", report["markdown"])
        original = repo.one("SELECT payload_json FROM joint_period_report WHERE report_id=? AND user_id='local'",
                            (report["report_id"],))[0]
        entry["receipt"] = _save(directory / f"{name}.{report['period']}.json.gz", original)
        summary["reports"].append(entry)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cases", nargs="+", choices=CASES, default=CASES)
    options = parser.parse_args()
    destination = options.output.resolve()
    destination.mkdir(exist_ok=False, parents=True)
    summary = {"synthetic": True, "model_calls": 0, "version": session_review.VERSION, "runs": {}}
    for name in options.cases:
        with TemporaryDirectory(prefix="synthetic-419-") as work, chdir(work), closing(Repository("sample.db")) as repo:
            summary["runs"][name] = replay(repo, destination, name)
            print(name, summary["runs"][name]["today_reading"]["headline"], flush=True)
    (destination / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
