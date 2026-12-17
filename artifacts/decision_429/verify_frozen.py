"""Verify the 40 + 18 closed replay databases in their original issuing directories."""

import argparse
import json
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from healthzip.db.repository import Repository
from healthzip.science.contracts import canonical_hash
from healthzip.workflows.period_report import load_report
from healthzip.workflows.report_objects import read_multi_period


def require(condition, check):
    if not condition:
        raise ValueError(check)


def snapshot(connection, source=None):
    """Hash every column, including metadata. Object IDs bind to the issuing path and inode."""
    results = {}
    for table in ("joint_period_report", "report_content_object"):
        digest = sha256()
        count = 0
        for row in connection.execute(f"SELECT * FROM {table} ORDER BY 1"):
            if source and table == "report_content_object":
                identity, owner, kind, payload, _ = row
                scope = json.dumps([str(source), source.stat().st_ino, owner, kind])
                require(sha256((scope + "\0" + payload).encode()).hexdigest() == identity, "object_id")
            digest.update(canonical_hash(tuple(row)).encode())
            count += 1
        results[table] = (count, digest.hexdigest())
    return results


def reopen(folder, area):
    source = (folder / (".local/healthzip.sqlite3" if area == "strength" else "records.db")).resolve()
    require(source.is_file(), "missing_database")
    for suffix in ("-wal", "-journal"):
        sidecar = Path(str(source) + suffix)
        require(not sidecar.exists() or sidecar.stat().st_size == 0, "close_replay_database_first")
    with TemporaryDirectory() as tmp:
        copy = Path(tmp) / "copy.sqlite3"
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro&immutable=1", uri=True)) as original:
            with closing(sqlite3.connect(copy)) as backup:
                original.backup(backup)
                before = snapshot(backup, source)
                require(before["joint_period_report"][0] == 1, "report_count")
                rid, raw, md = backup.execute(
                    "SELECT report_id,payload_json,markdown FROM joint_period_report"
                ).fetchone()
        saved = json.loads(raw)
        require(md.encode() == (folder / "month.md").read_bytes(), "issued_markdown")
        # The issuer appends metadata after signing the original JSON and Markdown.
        unsigned = raw.rsplit(', "created_at":', 1)[0] + "}"
        signature = sha256((unsigned + "\0" + md).encode()).hexdigest()
        require(signature == saved["content_signature"], "content_signature")
        fields = ("version", "created_at", "content_signature", "freeze_request_id", "report_id_signature_algorithm")
        require(canonical_hash({k: saved[k] for k in fields}) == rid == saved["report_id"], "report_id")
        if area == "strength":
            result = json.loads((folder / "result.json").read_bytes())
            require(result["report"] == rid and result["sha256"] == sha256(md.encode()).hexdigest(), "receipt")
            summary = json.loads((folder / "summary.json").read_bytes())
        else:
            summary = json.loads((folder / "body.json").read_bytes())["summary"]
        with closing(Repository(copy)) as repo:
            view = load_report(repo, rid)
            require(view["markdown"] == md and view["content_signature"] == signature, "loaded_markdown")
            multi = read_multi_period(repo, view)
            require(canonical_hash(multi["observation_summary"]) == canonical_hash(summary), "issued_summary")
            root = repo.one("SELECT payload_json FROM report_content_object WHERE object_id=?", (saved["content_ref"],))
            ref = json.loads(root[0])["multi_period"]
            require(view["multi_period_details_ref"] == ref, "details_reference")
            stored = repo.one("SELECT kind,payload_json FROM report_content_object WHERE object_id=?",
                              (ref["$frozen_object"],))
            require(stored[0] == "report-multi-period", "unexpected_storage_format")
            digest = sha256(stored[1].encode()).hexdigest()
            require(canonical_hash(multi) == digest, "full_multi_period")
        with closing(Repository(copy)) as repo:
            detail = load_report(repo, rid, include_details=True)
            require(detail["markdown"] == md and canonical_hash(detail["multi_period"]) == digest, "detail_reopen")
            require(snapshot(repo.conn) == before, "frozen_tables_changed")
        return saved["version"], signature, digest, before


def verify(root):
    rows = []
    for area, expected in (("strength", 40), ("body", 18)):
        cases = sorted((root / area).glob("*/month.md"))
        require(len(cases) == expected, area + "_case_count")
        rows.extend(reopen(path.parent, area) for path in cases)
    return {
        "versions": sorted({r[0] for r in rows}), "strength": 40, "body": 18,
        "markdown_and_summary_verified": len(rows), "multi_period_verified_twice": len(rows),
        "unchanged_databases": len(rows),
        "verified_content_objects": sum(r[3]["report_content_object"][0] for r in rows),
        "signatures_sha256": canonical_hash([r[1] for r in rows]),
        "multi_period_sha256": canonical_hash([r[2] for r in rows]),
        "frozen_tables_sha256": canonical_hash([r[3] for r in rows]),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("roots", nargs="+", type=Path)
    args = parser.parse_args()
    print(json.dumps([verify(root) for root in args.roots], indent=2))
