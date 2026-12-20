"""The two clocks for observed sleep must survive signing and historical reopen."""
from contextlib import closing
from datetime import datetime

import pytest

from artifacts.decision_425.periods import build as f
from healthzip.importers.incremental import import_json_payload
from healthzip.workflows.period_report import load_report
from tests.synthetic_arrival import fixture_sql


@pytest.mark.parametrize(("arrival", "known", "total"), [
    (None, 420, 420),
    ("2026-11-07T14:35:00+08:00", 450, 450),
    ("2026-11-07T18:00:00+08:00", 450, 450),
    ("2026-11-07T20:35:00+08:00", 420, 450),
    ("2026-12-07T20:35:00+08:00", 420, 420),
])
def test_sleep_visibility_clocks(tmp_path, monkeypatch, arrival, known, total):
    monkeypatch.chdir(tmp_path)
    with closing(f.Repository(tmp_path / "session.db")) as repo:
        f.import_sleep(repo, datetime.fromisoformat("2026-11-03T18:00:00+08:00"), 450)
        primary = f.import_sleep(repo, datetime.fromisoformat("2026-11-07T18:00:00+08:00"), 420)
        if arrival:
            nap = dict(primary, id="other", start="2026-11-07T14:00:00+08:00", end="2026-11-07T14:30:00+08:00")
            nap["sleep_episode"] = dict(primary["sleep_episode"], id="other", classification="nap",
                start=nap["start"], end=nap["end"], declared_at="2026-11-07T14:31:00+08:00")
            revision = repo.one("SELECT max(revision_id) FROM source_revision")[0]
            result = import_json_payload({"samples": [nap]}, repo, source_name="synthetic-sleep-exporter",
                                         source_kind="canonical")
            assert result.new == 1
            fixture_sql(repo.conn, "UPDATE source_revision SET available_at=? WHERE revision_id>?", (arrival, revision))
            repo.conn.commit()
        f.make(repo, [dict(day=day, hour=18, entries=[(f.B, [n])]) for day, n in [(3, 10), (7, 9)]])
        doc, summary = f.issue(repo, f.MONTH_CUTOFF)
        reopened = load_report(repo, doc["report_id"])
        assert doc["markdown"] == reopened["markdown"]
        metric = f.read_multi_period(repo, reopened, fields=("sleep_strength",))["sleep_strength"]
        row, = [r for g in metric["value"]["groups"] for r in g["rows"] if r["date"] == "2026-11-07"]
        assert row["sleep_minutes"] == 420 and row["known_before_training"] is True
        assert row["sleep_24h_observed_minutes"] == total
        pair, = [summary["evidence"][i] for i in summary["brief_links"]["body"]]
        assert pair["body_values"] == [450, 420]
        assert row["sleep_24h_known_minutes"] == known
        assert len(row["sleep_24h_known_revisions"]) == (2 if known == 450 else 1)
        assert len(row["sleep_24h_source_record_ids"]) == (2 if total == 450 else 1)
        lines = [line for line in doc["markdown"].splitlines() if line.startswith("|2026-11-07|已确认完整")]
        assert lines
        assert all(f"练前已知 {known} 分钟" in line and f"截止回看 {total} 分钟" in line for line in lines)
        assert ("事后补入 30 分钟" in lines[0]) == (known != total)
