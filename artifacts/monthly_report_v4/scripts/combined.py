"""Sign combined synthetic body histories from the same training input, offline."""
import json
import socket
import sys
import tempfile
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from healthzip.db.repository import Repository
from healthzip.importers.incremental import import_json_payload
from healthzip.workflows.period_report import create_report, load_report
from tests.integration.test_monthly_combined_evidence import mixed_input


def extra(repo):
    before = repo.one("SELECT MAX(revision_id) FROM source_revision")[0]
    sample = {"type": "HKQuantityTypeIdentifierRespiratoryRate", "id": "synthetic-other",
              "date": "2026-11-29T12:00:00+08:00", "value": 16, "unit": "count/min",
              "source": "Synthetic daytime respiration", "sourceVersion": "synthetic-1",
              "device": "synthetic-respiration-device", "protocol_id": "daytime-spot-observation"}
    imported = import_json_payload({"samples": [sample]}, repo, source_name="unpaired", source_kind="canonical_json")
    assert imported.status == "completed" and imported.new == 1
    repo.conn.execute("UPDATE source_revision SET available_at=? WHERE revision_id>?",
                      ("2026-11-29T12:05:00+08:00", before))
    repo.conn.commit()


def sign(repo, analysis, key, out):
    report = create_report(repo, analysis, period="month", report_month="2026-11",
                           knowledge_root=repo.path.parent / "missing", include_details=True)
    md = report["markdown"]
    assert load_report(repo, report["report_id"])["markdown"] == md
    summary = report["multi_period"]["observation_summary"]
    (out / (key + ".md")).write_text(md)
    results[key] = {"sha256": sha256(md.encode()).hexdigest(), "focus": summary["review_focus"],
                    "brief": summary["brief"], "reopened": True, "body": summary["body"]}
    return summary


out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=False)
results = {}
with tempfile.TemporaryDirectory() as directory, patch.object(socket.socket, "connect", side_effect=AssertionError):
    for scenario in ("aligned", "opposed", "missing", "changed", "no_protocol", "late"):
        with closing(Repository(Path(directory) / (scenario + ".db"))) as repo:
            inputs = mixed_input(repo, scenario)
            current = sign(repo, inputs, scenario, out)
            if scenario == "aligned":
                extra(repo)
                with_extra = sign(repo, inputs, "unpaired_respiration", out)
                assert current == with_extra
                assert results[scenario]["sha256"] != results["unpaired_respiration"]["sha256"]
                results["unpaired_respiration"]["summary_identical_to_aligned"] = True
(out / "receipt.json").write_text(json.dumps(results, ensure_ascii=False, indent=2))
print({k: v["focus"] for k, v in results.items()})
