"""Run from checkout with tests and src on PYTHONPATH. One isolated synthetic database per history."""

import gzip
import json
import sys
from contextlib import chdir, closing
from pathlib import Path
from tempfile import TemporaryDirectory

from healthzip.db.repository import Repository
from healthzip.workflows.period_report import load_report
from tests.report_fixture_421 import CASES, replay


def write(path, data):
    path.write_bytes(
        gzip.compress(json.dumps(data, ensure_ascii=False, default=str).encode(), mtime=0)
    )


def main(folder, cases):
    for case in cases:
        directory = folder / case
        directory.mkdir(parents=True, exist_ok=True)
        with (
            TemporaryDirectory() as tmp,
            chdir(tmp),
            closing(Repository(Path(tmp) / "synthetic.db")) as repo,
        ):
            inputs, docs = replay(repo, case)
            write(directory / "input.json.gz", inputs)
            for cutoff, (doc, summary) in docs.items():
                rid = doc["report_id"]
                prefix = directory / cutoff[:10]
                raw, markdown = repo.one(
                    "SELECT payload_json,markdown FROM joint_period_report WHERE report_id=?",
                    (rid,),
                )
                assert markdown == doc["markdown"] == load_report(repo, rid)["markdown"]
                prefix.with_suffix(".json.gz").write_bytes(gzip.compress(raw.encode(), mtime=0))
                prefix.with_suffix(".md").write_text(markdown)
                write(prefix.with_suffix(".summary.json.gz"), summary)
                print(case, cutoff[:10], rid)
                print(*summary["brief"].values(), sep="\n", flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), sys.argv[2:] or CASES)
