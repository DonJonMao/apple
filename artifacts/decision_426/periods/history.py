"""Open each earlier and new issuance in a fresh copy using the current reader."""

import argparse
import json
import sqlite3
from contextlib import chdir, closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from healthzip.db.repository import Repository
from healthzip.workflows.period_report import load_report


def originals(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        return db.execute(
            "SELECT report_id, markdown FROM joint_period_report ORDER BY report_id"
        ).fetchall()


def verify(source):
    for case in sorted(source.iterdir()):
        path = case / ".local/healthzip.sqlite3"
        original = originals(path)
        with TemporaryDirectory() as temp, chdir(temp):
            copy = Path(temp) / "reader.db"
            with (
                closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as src,
                closing(sqlite3.connect(copy)) as dest,
            ):
                src.backup(dest)
            with closing(Repository(copy)) as repo:
                for report_id, md in original:
                    kind = next(
                        k
                        for k in ("month", "week")
                        if json.loads((case / (k + ".json")).read_text())["report"] == report_id
                    )
                    expected = (case / (kind + ".md")).read_bytes()
                    assert md.encode() == expected
                    start = perf_counter()
                    doc = load_report(repo, report_id)
                    seconds = perf_counter() - start
                    assert doc["markdown"].encode() == expected
                    assert doc["report_id"] == report_id
                    yield dict(
                        case=case.name,
                        kind=kind,
                        version=doc["version"],
                        report=report_id,
                        sha256=sha256(expected).hexdigest(),
                        seconds=seconds,
                    )
            assert originals(copy) == original and originals(path) == original


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("before", type=Path)
    p.add_argument("after", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    result = {
        k: list(verify(d.resolve())) for k, d in (("before", args.before), ("after", args.after))
    }
    for version, docs in result.items():
        assert len(docs) == 36
        print(version, len(docs), max(d["seconds"] for d in docs))
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
