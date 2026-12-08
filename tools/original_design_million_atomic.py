"""Inject a mid-member SQLite write failure in a synthetic million-row month."""

import argparse
import hashlib
import json
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path
from time import perf_counter

from healthzip.db.repository import Repository
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_catalog import trajectory_detail, trajectory_page
from healthzip.workflows.report_objects import read_multi_period


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--synthetic", type=Path, required=True)
    parser.add_argument("--knowledge-root", type=Path, required=True)
    args = parser.parse_args()
    root = args.output.resolve()
    root.mkdir(parents=True)
    knowledge = root / "public-knowledge"
    knowledge.mkdir()
    fixture = args.synthetic.resolve()
    database = root / ".local/healthzip.sqlite3"
    database.parent.mkdir()
    cutoff = "2026-11-22T00:00:00+08:00"
    tables = ("joint_period_report", "analysis_run", "workflow_run", "report_content_object")

    def copy(source, destination):
        with closing(
            sqlite3.connect(source.as_uri() + "?mode=ro&immutable=1", uri=True)
        ) as original:
            with closing(sqlite3.connect(destination)) as target:
                original.backup(target)
                target.execute("PRAGMA journal_mode=DELETE")

    with closing(sqlite3.connect(fixture.as_uri() + "?mode=ro&immutable=1", uri=True)) as original:
        assert original.execute("SELECT file_sha256 FROM import_batch").fetchall() == [
            ("synthetic-1000000",)
        ]
    copy(fixture, database)
    for name in ("sources.sqlite3", "theories.sqlite3"):
        copy(args.knowledge_root.resolve() / name, knowledge / name)

    def counts():
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as independent:
            return {
                table: independent.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                for table in tables
            }

    def issue(repo, start):
        def progress(stage):
            receipt.setdefault("progress", []).append([stage, round(perf_counter() - start, 3)])
            print(stage, receipt["progress"][-1][1], flush=True)

        return create_report(
            repo,
            {"cutoff_time": cutoff, "timezone": "Asia/Shanghai"},
            period="month",
            knowledge_root=knowledge,
            request_id="original-v171-million-atomic",
            progress=progress,
        )

    receipt = {
        "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "fixture": "synthetic-1000000",
        "cutoff": cutoff,
    }
    with closing(Repository(database)) as repo:
        assert repo.one("SELECT file_sha256 FROM import_batch")[0] == "synthetic-1000000"
        receipt["inputs"] = {
            "health_sample": repo.count("health_sample"),
            "actual_work_groups": repo.count("strength_set"),
        }
        receipt["initial"] = counts()
        assert all(value == 0 for value in receipt["initial"].values())
        repo.conn.execute("""CREATE TEMP TRIGGER stop_multi_insert BEFORE INSERT ON report_content_object
            WHEN NEW.kind='report-multi-period-part' AND
                 (SELECT count(*) FROM report_content_object WHERE kind=NEW.kind)>=3
            BEGIN SELECT RAISE(ABORT, 'synthetic mid-member insert failure'); END""")
        try:
            issue(repo, perf_counter())
        except sqlite3.IntegrityError as failure:
            assert str(failure) == "synthetic mid-member insert failure"
            receipt["trigger_failure"] = str(failure)
        else:
            raise AssertionError("The injected failure did not occur")
        receipt["after_rollback"] = counts()
        assert receipt["after_rollback"] == receipt["initial"]
        (root / "atomic-receipt.json").write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2) + "\n"
        )
        repo.conn.execute("DROP TRIGGER stop_multi_insert")
        report = issue(repo, perf_counter())
        report_id = report["report_id"]
        receipt["after_retry"] = counts()
        assert (
            receipt["after_retry"]["joint_period_report"]
            == receipt["after_retry"]["analysis_run"]
            == 1
        )
        assert issue(repo, perf_counter()) == report
        assert counts() == receipt["after_retry"]
        multi = read_multi_period(repo, report, fields=("raw_training_records",))
        assert (
            len(multi["raw_training_records"])
            == len({row["set_uuid"] for row in multi["raw_training_records"]})
            == 10_000
        )
        receipt["verified_originals"] = {}
        for kind in ("strength", "body"):
            entries = trajectory_page(repo, report_id, kind=kind)["items"]
            for entry in entries:
                result = trajectory_detail(repo, report_id, entry["series_id"])
                row = next(
                    (
                        item
                        for item in result["items"]
                        if item.get("row")
                        and (kind == "strength" or item["row"].get("source_revision_id"))
                    ),
                    None,
                )
                if row:
                    receipt["verified_originals"][kind] = {
                        "series_id": entry["series_id"],
                        "ref": row["record_ref"],
                        "source_revision_id": row["row"].get("source_revision_id"),
                        "date": row["date"],
                    }
                    break
        assert set(receipt["verified_originals"]) == {"strength", "body"}
        assert load_report(repo, report_id)["markdown"] == report["markdown"]
        receipt["report_id"] = report_id
        receipt["markdown_sha256"] = hashlib.sha256(report["markdown"].encode()).hexdigest()
        receipt["markdown_bytes"] = len(report["markdown"].encode())
        receipt["parts"] = dict(
            repo.one(
                "SELECT count(*) AS objects, max(length(CAST(payload_json AS BLOB))) AS max_bytes "
                "FROM report_content_object WHERE kind='report-multi-period-part'"
            )
        )
        assert counts() == receipt["after_retry"]
        receipt["after_reads"] = counts()
        (root / "atomic-receipt.json").write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2) + "\n"
        )


if __name__ == "__main__":
    main()
