"""Literal five-week freeze followed by insertion of the sixth actual session."""
from __future__ import annotations

import hashlib
import json
import tempfile
from contextlib import closing
from datetime import datetime
from pathlib import Path

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report, load_report
from tests.product_refresh_fixture import make_trajectory, training_session

folder = Path(tempfile.mkdtemp(prefix="healthzip-literal-week-six-"))
database = folder / "synthetic.sqlite3"
fields = make_trajectory(database, [5, 6, 7, 8, 9])
knowledge = Path("/home/sn_maozhifang/.cache/healthzip-product-validation-20261130/public-knowledge")
with closing(Repository(database)) as repo:
    old = create_report(repo, fields, period="week", knowledge_root=knowledge, include_details=True)
    original = next(s for s in old["multi_period"]["strength"] if s["position"] == 1)
    assert [p["value"] for p in original["points"]] == [5, 6, 7, 8, 9]
    original_ids = [p["record_id"] for p in original["points"]]
    source_count = repo.one("SELECT COUNT(*) FROM strength_session")[0]
    assert source_count == 5
    training_session(TrainingService(repo), datetime.fromisoformat("2026-12-06T17:00:00+08:00"), 10)
    assert repo.one("SELECT COUNT(*) FROM strength_session")[0] == 6
    assert load_report(repo, old["report_id"], include_details=True) == old
    newer = create_report(repo, {**fields, "cutoff_time": "2026-12-06T23:00:00+08:00"},
                          period="week", knowledge_root=knowledge, include_details=True)
    six = next(s for s in newer["multi_period"]["strength"] if s["position"] == 1)
    assert [p["value"] for p in six["points"]] == [5, 6, 7, 8, 9, 10]
    assert [p["record_id"] for p in six["points"][:5]] == original_ids
    assert newer["report_id"] != old["report_id"]
    assert load_report(repo, old["report_id"], include_details=True)["markdown"] == old["markdown"]
    assert repo.one("SELECT COUNT(*) FROM review_action")[0] == 0
    receipt = {"synthetic_only": True, "workspace": str(folder), "first_cutoff": fields["cutoff_time"],
        "second_cutoff": newer["cutoff_time"], "sessions_at_freeze": 5, "sessions_after_insertion": 6,
        "fifth_week_report": old["report_id"], "sixth_week_report": newer["report_id"],
        "first_five_values": [5, 6, 7, 8, 9], "after_sixth_values": [5, 6, 7, 8, 9, 10],
        "old_markdown_sha256": hashlib.sha256(old["markdown"].encode()).hexdigest(),
        "old_complete_payload_exactly_equal": True, "old_markdown_exactly_equal": True,
        "action_count": 0, "source_sha256": {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in Path("src").rglob("*.py")}, "complete": True}
    Path("artifacts/product_20261130/validation/week5-week6-replay.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
print("Literal fifth-week freeze / sixth-week insertion: passed")
