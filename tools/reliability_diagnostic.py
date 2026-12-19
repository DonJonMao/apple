"""Inspect a local schema-5 database in one read-only snapshot. No automatic repairs."""

import argparse
import json
from contextlib import closing
from pathlib import Path

from healthzip.db.repository import Repository
from healthzip.importers.diagnostic import diagnose as check_imports
from healthzip.training.diagnostic import diagnose as check_training
from healthzip.workflows.report_objects import audit_bundle, reconstruct_report


def _reports(repo):
    broken, legacy, references, verified = [], [], {}, set()
    for row in repo.rows(
        "SELECT report_id FROM joint_period_report WHERE user_id='local' ORDER BY rowid"
    ):
        rid = row[0]
        try:
            report = reconstruct_report(audit_bundle(repo, rid))
            summary = (report.get("multi_period") or {}).get("observation_summary") or {}
            if summary.get("actions") and "action_focus" not in summary:
                legacy.append(rid)
            references[rid] = {
                src["source_id"]
                for a in summary.get("actions", ())
                if (prior := a.get("prior_observation"))
                for src in [prior, *prior.get("sources", ())]
                if src.get("kind") in {"week", "month"} and src.get("source_id")
            }
            verified.add(rid)
        except (ValueError, TypeError, KeyError, IndexError, AttributeError) as exc:
            broken.append(dict(report_id=rid, error=type(exc).__name__))
    suspect = [
        dict(report_id=rid, source_id=source)
        for rid, sources in references.items()
        for source in sorted(sources - verified)
    ]
    return {
        "confirmed": {"failed_integrity": broken},
        "review": {"unverified_sources": suspect, "without_explicit_focus": legacy},
        "unrecoverable": "签发对象缺失时须查原始备份，不能用当前训练行重建旧报告。旧版导航不能单独证明当时关注对象。",
    }


def inspect_database(path):
    with closing(Repository(path, read_only=True)) as repo:
        repo.conn.execute("BEGIN")
        training = check_training(repo.conn)
        imports = check_imports(repo.conn)
        reports = _reports(repo)
        return {
            "scope": "local",
            "confirmed": dict(
                training=training["confirmed"],
                imports=imports["confirmed"],
                reports=reports["confirmed"],
            ),
            "review": dict(
                training=training["review"],
                imports=imports["needs_review"],
                reports=reports["review"],
            ),
            "unrecoverable": dict(
                training=training["unrecoverable"],
                imports=imports["not_recoverable"],
                reports=reports["unrecoverable"],
            ),
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    print(json.dumps(inspect_database(parser.parse_args().database), ensure_ascii=False, indent=2))
